"""Ubicar tags con IA en planos escaneados o en imagen (opcional, desactivado por defecto).

En un PDF vectorial no hace falta: los tags salen del texto con su posición (``drawing.py``).
Usa los mismos ajustes y la misma API key que el lector de P&ID con IA (``vision.py``). Se manda
la página en ``grid``×``grid`` zonas y se pide, solo para los tags de la planta que faltan, el
centro de cada uno en la zona; aquí se pasa a la página completa.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from app.plant_import import vision
from app.plant_import.pdf_reader import render_tiles
from app.synoptic.models import Anchor
from app.tabular import TableFormatError

log = logging.getLogger(__name__)

MAX_TARGETS = 200

PROMPT = """This image is one zone of a P&ID (piping and instrumentation diagram).
Find where each of these equipment and instrument tags is written:
{tags}

For each tag of the list that you can see in this image, return:
- tag: exactly as written in the list above.
- x, y: the centre of the equipment symbol the tag belongs to (the valve, pump, tank or
  instrument bubble); if you cannot tell the symbol, the centre of the tag text. As fractions
  of this image: x from 0 (left edge) to 1 (right edge), y from 0 (top edge) to 1 (bottom).
- confidence: from 0 to 1, how sure you are of the tag and its position.
Skip the tags you cannot find. Do not return tags that are not in the list."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "found": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tag": {"type": "string"},
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                    "confidence": {"type": "number"},
                },
                "required": ["tag", "x", "y", "confidence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["found"],
    "additionalProperties": False,
}


@dataclass(frozen=True)
class Zone:
    image: vision.Image
    x0: float = 0.0
    y0: float = 0.0
    fw: float = 1.0
    fh: float = 1.0


@dataclass(frozen=True)
class LocateResult:
    anchors: list[Anchor]
    zones: int
    tokens_in: int
    tokens_out: int


def zones(
    name: str, data: bytes, media_type: str, page: int, settings: vision.VisionSettings
) -> list[Zone]:
    if media_type == "application/pdf":
        tiles, _ = render_tiles(name, data, 1, settings.grid, first_page=page)
        return [
            Zone(vision.Image(t.label, t.page, "image/png", t.png), t.x0, t.y0, t.fw, t.fh)
            for t in tiles
        ]
    if len(data) > vision.MAX_IMAGE_BYTES:
        raise TableFormatError(f"{name}: la imagen supera 5 MB; redúcela o usa un PDF")
    return [Zone(vision.Image("imagen", 1, media_type, data))]


def _norm(tag: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", tag.upper())


def locate(
    name: str,
    data: bytes,
    media_type: str,
    page: int,
    targets: list[str],
    settings: vision.VisionSettings,
    api_key: str,
    client_factory: vision.ClientFactory,
) -> LocateResult:
    """Posición en la página de los ``targets`` (tags) que la IA encuentra."""
    wanted = {_norm(t): t for t in targets[:MAX_TARGETS]}
    prompt = PROMPT.format(tags="\n".join(f"- {t}" for t in wanted.values()))
    client = client_factory(api_key)
    parts = zones(name, data, media_type, page, settings)

    def one(zone: Zone) -> tuple[Zone, dict[str, Any], int, int]:
        try:
            parsed, tin, tout = vision.ask_json(client, settings, zone.image, prompt, SCHEMA)
        except vision.VisionError:
            raise
        except Exception as exc:  # noqa: BLE001 - errores del SDK
            raise vision.api_error(exc) from exc
        return zone, parsed, tin, tout

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, parts))

    best: dict[str, Anchor] = {}
    tokens_in = tokens_out = 0
    for zone, parsed, tin, tout in results:
        tokens_in += tin
        tokens_out += tout
        found = parsed.get("found")
        if not isinstance(found, list):
            continue
        for f in found:
            if not isinstance(f, dict):
                continue
            target = wanted.get(_norm(str(f.get("tag", ""))))
            try:
                x, y = float(f["x"]), float(f["y"])
                conf = float(f.get("confidence", 0.5))
            except (KeyError, TypeError, ValueError):
                continue
            if target is None or not (0 <= x <= 1 and 0 <= y <= 1):
                continue
            conf = round(min(max(conf, 0.0), 1.0) * vision.VISION_CONFIDENCE_CAP, 2)
            anchor = Anchor(
                tag=target,
                x=min(max(zone.x0 + x * zone.fw, 0.0), 1.0),
                y=min(max(zone.y0 + y * zone.fh, 0.0), 1.0),
                source="vision",
                confidence=conf,
            )
            # en el solape de dos zonas se queda la más segura
            if target not in best or conf > best[target].confidence:
                best[target] = anchor
    log.info(
        "Sinóptico IA: %s, %d zonas, %d de %d tags, tokens %d/%d",
        settings.model, len(parts), len(best), len(wanted), tokens_in, tokens_out,
    )  # fmt: skip
    return LocateResult(list(best.values()), len(parts), tokens_in, tokens_out)


__all__ = ["MAX_TARGETS", "LocateResult", "Zone", "locate", "zones"]
