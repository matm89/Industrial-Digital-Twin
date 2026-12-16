"""Qué equipo va en cada sitio del sinóptico.

Cada equipo o sensor de la planta se dibuja:

1. donde el usuario lo dejó al arrastrarlo (``Placement``), o
2. encima de su tag en el plano (``Anchor`` del texto del PDF o ubicado con IA): el ID del
   equipo es el tag (``tag_to_id``); también se aceptan sin guiones (``XV101`` = ``XV-101``).

Lo que no tiene sitio sale en la lista «sin colocar» para ponerlo a mano.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from app.domain.plant import Plant
from app.plant_import.rules import tag_to_id
from app.synoptic.models import Anchor, Placement, SynopticLayout

TargetKind = Literal[
    "water_tank", "gas_tank", "valve", "motor", "compressor", "sensor", "digital_sensor"
]


class Target(BaseModel):
    target: str
    kind: TargetKind
    subkind: str | None = Field(
        default=None, description="Válvula: on_off/proportional; sensor: PT, LT…"
    )
    name: str


class Item(Target):
    x: float
    y: float
    scale: float = 1.0
    source: Literal["manual", "text", "vision"]
    hidden: bool = False


class SynopticView(BaseModel):
    layout: SynopticLayout
    items: list[Item] = Field(description="Equipos con sitio en el plano")
    unplaced: list[Target] = Field(description="Equipos sin sitio: se colocan a mano")
    unknown_tags: list[str] = Field(description="Tags del plano que no son equipos de la planta")


def targets(plant: Plant) -> list[Target]:
    out: list[Target] = []
    for c in plant.components:
        sub = getattr(c, "actuation", None)
        out.append(Target(target=c.id, kind=c.kind, subkind=sub, name=c.name))
    for s in plant.sensors:
        out.append(Target(target=s.id, kind="sensor", subkind=s.kind, name=s.name))
    for d in plant.digital_sensors:
        out.append(Target(target=d.id, kind="digital_sensor", subkind=d.kind, name=d.name))
    return out


def _loose(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def build_view(layout: SynopticLayout, plant: Plant) -> SynopticView:
    placed = {p.target: p for p in layout.placements}
    exact: dict[str, Anchor] = {}
    loose: dict[str, Anchor] = {}
    for a in layout.anchors:
        cid = tag_to_id(a.tag) or a.tag
        # texto del PDF antes que IA; a igualdad, el primero
        for key, table in ((cid.lower(), exact), (_loose(cid), loose)):
            old = table.get(key)
            if old is None or (old.source == "vision" and a.source == "text"):
                table[key] = a
    items: list[Item] = []
    unplaced: list[Target] = []
    for t in targets(plant):
        p: Placement | None = placed.get(t.target)
        if p is not None:
            pos = {"x": p.x, "y": p.y, "scale": p.scale, "hidden": p.hidden}
            items.append(Item(**t.model_dump(), **pos, source="manual"))
            continue
        anchor = exact.get(t.target.lower()) or loose.get(_loose(t.target))
        if anchor is not None:
            items.append(Item(**t.model_dump(), x=anchor.x, y=anchor.y, source=anchor.source))
        else:
            unplaced.append(t)
    ids = {t.target.lower() for t in targets(plant)}
    loose_ids = {_loose(i) for i in ids}
    unknown = sorted(
        {
            a.tag
            for a in layout.anchors
            if (cid := tag_to_id(a.tag) or a.tag).lower() not in ids
            and _loose(cid) not in loose_ids
        }
    )[:500]
    return SynopticView(layout=layout, items=items, unplaced=unplaced, unknown_tags=unknown)


__all__ = ["Item", "SynopticView", "Target", "build_view", "targets"]
