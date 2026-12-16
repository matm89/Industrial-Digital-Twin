"""Lector opcional de P&ID con IA (visión de Claude) para planos escaneados o en imagen.

**Desactivado por defecto.** Solo funciona si el usuario lo activa y guarda su propia API key de
Anthropic (se guarda en el almacén de credenciales del sistema, nunca en ficheros ni en la API).
Cada lectura envía imágenes del plano a la API de Anthropic: la interfaz lo avisa antes.

Cómo lee: cada página del PDF se renderiza y se divide en zonas (``grid``×``grid``) para que los
textos pequeños sigan legibles; cada zona se manda al modelo, que devuelve en JSON (salida
estructurada) los tags que ve, el símbolo dibujado y su confianza. Las imágenes sueltas (PNG,
JPEG, WebP, GIF) se mandan enteras. El resultado pasa por la misma vista previa y las mismas
reglas que el resto de fuentes: la IA solo propone, el usuario revisa y confirma.

El cliente de Anthropic se crea con ``client_factory`` (en los tests, uno falso), así el resto del
importador no depende del SDK ni de la red.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.plant_import.sources import IMAGE_EXTENSIONS, Extracted, RawTag, is_tag
from app.tabular import TableFormatError

log = logging.getLogger(__name__)

KEY_SERVICE = "IndustrialTwin Anthropic"
KEY_URL = "https://api.anthropic.com"
KEY_USER = "api_key"
DEFAULT_MODEL = "claude-opus-5-5"
MAX_IMAGE_BYTES = 5 * 1024 * 1024
VISION_CONFIDENCE_CAP = 0.9  # lo leído por la IA nunca pasa de «media-alta»: siempre se revisa
MEDIA_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
          "gif": "image/gif"}  # fmt: skip

Effort = Literal["low", "medium", "high"]


class VisionSettings(BaseModel):
    """Ajustes del lector con IA (``vision_settings.json``). La API key va aparte (keyring)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    enabled: bool = Field(default=False, description="El usuario lo activa explícitamente")
    model: str = Field(
        default=DEFAULT_MODEL,
        pattern=r"^claude-[a-z0-9.-]{1,60}$",
        description="Modelo de Claude con visión",
    )
    effort: Effort = Field(default="medium", description="Esfuerzo de razonamiento")
    max_pages: int = Field(default=3, ge=1, le=20, description="Páginas como máximo por lectura")
    grid: int = Field(default=2, ge=1, le=3, description="Zonas por lado de cada página")


class VisionError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Image:
    label: str
    page: int
    media_type: str
    data: bytes


PROMPT = """You are reading one zone of a P&ID (piping and instrumentation diagram).
List every equipment and instrument tag that is written in this image: valves (XV-101,
03-FCV-201), pumps (P-201A), tanks and vessels (TK-01, HPS-01), motors, compressors and
instrument bubbles (FT-101, PT-305). In an instrument bubble the function letters and the loop
number are written one above the other: join them as LETTERS-NUMBER.

Rules:
- Copy each tag exactly as written (upper case). Do not invent or complete tags you cannot read.
- Skip pipe line numbers (2"-W-1001-A1A), drawing and document numbers, revision marks, notes
  and the title block.
- symbol: a short description in Spanish of the symbol drawn at the tag ("válvula de bola",
  "bomba centrífuga", "transmisor de presión", "depósito"); empty if there is none.
- service: the descriptive text written next to the equipment, if any; otherwise empty.
- confidence: from 0 to 1, how sure you are that the tag is read correctly and is equipment or
  an instrument.
If the zone has no tags, return an empty list."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tags": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tag": {"type": "string"},
                    "symbol": {"type": "string"},
                    "service": {"type": "string"},
                    "confidence": {"type": "number"},
                },
                "required": ["tag", "symbol", "service", "confidence"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["tags"],
    "additionalProperties": False,
}


def sdk_available() -> bool:
    try:
        import anthropic  # noqa: F401
    except ImportError:  # pragma: no cover - depende de la instalación
        return False
    return True


def anthropic_client(api_key: str) -> Any:
    """Cliente real del SDK oficial (reintenta solo 429/5xx/conexión)."""
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover
        raise VisionError(
            503, "vision_unavailable", "Falta la librería anthropic: pip install anthropic"
        ) from exc
    return anthropic.Anthropic(api_key=api_key, timeout=300.0, max_retries=2)


ClientFactory = Callable[[str], Any]


def _images(name: str, data: bytes, settings: VisionSettings) -> tuple[list[Image], list[str]]:
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    warnings: list[str] = []
    if ext == "pdf" or data.startswith(b"%PDF"):
        from app.plant_import.pdf_reader import render_tiles

        tiles, n_pages = render_tiles(name, data, settings.max_pages, settings.grid)
        if n_pages > settings.max_pages:
            warnings.append(
                f"La IA solo ha leído las primeras {settings.max_pages} de {n_pages} páginas "
                "(se cambia en los ajustes del lector con IA)"
            )
        return [Image(t.label, t.page, "image/png", t.png) for t in tiles], warnings
    if ext in MEDIA_TYPES:
        if len(data) > MAX_IMAGE_BYTES:
            raise TableFormatError(f"{name}: la imagen supera 5 MB; redúcela o usa un PDF")
        return [Image("imagen", 1, MEDIA_TYPES[ext], data)], warnings
    if ext in IMAGE_EXTENSIONS:
        raise TableFormatError(f"{name}: formato de imagen no admitido; guárdala como PNG o JPEG")
    raise TableFormatError(f"{name}: la IA lee PDF o imágenes (PNG, JPEG, WebP, GIF)")


def ask_json(
    client: Any, settings: VisionSettings, image: Image, prompt: str, schema: dict[str, Any]
) -> tuple[dict[str, Any], int, int]:
    """Una imagen + instrucciones → (JSON según ``schema``, tokens de entrada, de salida).

    Común al lector de tags y al sinóptico (ubicar tags en planos escaneados)."""
    response = client.beta.messages.create(
        model=settings.model,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={
            "effort": settings.effort,
            "format": {"type": "json_schema", "schema": schema},
        },
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": image.media_type,
                            "data": base64.standard_b64encode(image.data).decode(),
                        },
                    },
                    {"type": "text", "text": f"{prompt}\n\nZone: {image.label}."},
                ],
            }
        ],
    )
    usage = getattr(response, "usage", None)
    tokens_in = int(getattr(usage, "input_tokens", 0) or 0)
    tokens_out = int(getattr(usage, "output_tokens", 0) or 0)
    if response.stop_reason == "refusal":
        raise VisionError(502, "vision_refused", f"El modelo no ha leído la {image.label}")
    text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
    try:
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise TypeError
    except (ValueError, TypeError) as exc:
        if response.stop_reason == "max_tokens":
            raise VisionError(
                502, "vision_truncated", f"Respuesta cortada en la {image.label}: usa más zonas"
            ) from exc
        raise VisionError(
            502, "vision_bad_output", f"Respuesta no válida en la {image.label}"
        ) from exc
    return parsed, tokens_in, tokens_out


def _call(
    client: Any, settings: VisionSettings, image: Image
) -> tuple[list[dict[str, Any]], int, int]:
    """Una zona → (tags, tokens de entrada, tokens de salida)."""
    parsed, tokens_in, tokens_out = ask_json(client, settings, image, PROMPT, SCHEMA)
    tags = parsed.get("tags")
    if not isinstance(tags, list):
        raise VisionError(502, "vision_bad_output", f"Respuesta no válida en la {image.label}")
    return [t for t in tags if isinstance(t, dict)], tokens_in, tokens_out


def api_error(exc: Exception) -> VisionError:
    """Traduce los errores del SDK a mensajes claros (sin depender del SDK al importar)."""
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        return VisionError(502, "vision_api", f"Error de la IA: {exc}")

    if isinstance(exc, anthropic.AuthenticationError):
        return VisionError(502, "vision_auth", "La API key de Anthropic no es válida")
    if isinstance(exc, anthropic.PermissionDeniedError):
        return VisionError(502, "vision_auth", "La API key no tiene permiso para este modelo")
    if isinstance(exc, anthropic.NotFoundError):
        return VisionError(502, "vision_model", "El modelo indicado no existe")
    if isinstance(exc, anthropic.RateLimitError):
        return VisionError(
            502, "vision_rate_limit", "Límite de uso de la API alcanzado; reinténtalo"
        )
    if isinstance(exc, anthropic.APIStatusError):
        return VisionError(502, "vision_api", f"Error de la API de Anthropic ({exc.status_code})")
    if isinstance(exc, anthropic.APIConnectionError):
        return VisionError(502, "vision_offline", "Sin conexión con api.anthropic.com")
    return VisionError(502, "vision_api", f"Error de la IA: {type(exc).__name__}")


def _clean_tag(raw: object) -> str | None:
    tag = re.sub(r"\s+", "", str(raw)).upper().strip(".-_")
    return tag if is_tag(tag) else None


class VisionReader:
    """Lector de tags con IA. Implementa la misma salida (``Extracted``) que los demás lectores."""

    id = "vision"

    def __init__(
        self, settings: VisionSettings, api_key: str, client_factory: ClientFactory
    ) -> None:
        self.settings = settings
        self.api_key = api_key
        self.client_factory = client_factory

    def read(self, name: str, data: bytes) -> Extracted:
        images, warnings = _images(name, data, self.settings)
        client = self.client_factory(self.api_key)

        def one(image: Image) -> tuple[Image, list[dict[str, Any]], int, int]:
            try:
                tags, tin, tout = _call(client, self.settings, image)
            except VisionError:
                raise
            except Exception as exc:  # noqa: BLE001 - errores del SDK
                raise api_error(exc) from exc
            return image, tags, tin, tout

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(one, images))

        best: dict[str, RawTag] = {}
        order: list[str] = []
        dropped = tokens_in = tokens_out = 0
        for image, tags, tin, tout in results:
            tokens_in += tin
            tokens_out += tout
            for t in tags:
                tag = _clean_tag(t.get("tag", ""))
                if tag is None:
                    dropped += 1
                    continue
                try:
                    conf = float(t.get("confidence", 0.5))
                except (TypeError, ValueError):
                    conf = 0.5
                conf = round(max(0.0, min(conf, 1.0)) * VISION_CONFIDENCE_CAP, 2)
                symbol = str(t.get("symbol", "")).strip()[:60]
                raw = RawTag(
                    tag,
                    str(t.get("service", "")).strip()[:80],
                    page=image.page,
                    confidence=conf,
                    hint=f"IA: {symbol}" if symbol else "IA",
                )
                if tag not in best:
                    order.append(tag)
                    best[tag] = raw
                elif conf > best[tag].confidence:
                    best[tag] = raw
        if dropped:
            warnings.append(f"La IA devolvió {dropped} textos sin forma de tag; se descartan")
        log.info(
            "Lector IA: %s, %d zonas, %d tags, tokens %d/%d",
            self.settings.model, len(images), len(order), tokens_in, tokens_out,
        )  # fmt: skip
        detail = (
            f"leído con IA ({self.settings.model}, {len(images)} zonas, "
            f"{tokens_in} tokens de entrada y {tokens_out} de salida)"
        )
        return Extracted([best[k] for k in order], "text", detail, warnings)


__all__ = [
    "DEFAULT_MODEL",
    "MEDIA_TYPES",
    "Image",
    "KEY_SERVICE",
    "KEY_URL",
    "KEY_USER",
    "ClientFactory",
    "VisionError",
    "VisionReader",
    "VisionSettings",
    "anthropic_client",
    "api_error",
    "ask_json",
    "sdk_available",
]
