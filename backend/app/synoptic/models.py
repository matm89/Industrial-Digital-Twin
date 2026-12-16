"""Modelo persistido del sinóptico (``synoptic/layout.json``, versionado)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.components import ID_PATTERN

DrawingKind = Literal["none", "pdf_vector", "pdf_raster", "image"]
AnchorSource = Literal["text", "vision"]


class Anchor(BaseModel):
    """Un tag encontrado en el plano y dónde está (fracciones de la página, origen arriba a la
    izquierda; ``x``/``y`` es el centro del texto)."""

    model_config = ConfigDict(extra="forbid")

    tag: str = Field(min_length=1, max_length=80)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(default=0.0, ge=0, le=1, description="Ancho del texto (fracción)")
    h: float = Field(default=0.0, ge=0, le=1, description="Alto del texto (fracción)")
    source: AnchorSource = Field(description="text = texto del PDF; vision = ubicado con IA")
    confidence: float = Field(default=1.0, ge=0, le=1)


class Placement(BaseModel):
    """Posición puesta a mano (arrastrando) o equipo quitado del sinóptico."""

    model_config = ConfigDict(extra="forbid")

    target: str = Field(pattern=ID_PATTERN, description="ID del equipo o sensor")
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    scale: float = Field(default=1.0, ge=0.25, le=4, description="Tamaño del símbolo (×)")
    hidden: bool = Field(default=False, description="No se dibuja en el sinóptico")


class SynopticLayout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    revision: int = Field(default=0, ge=0, description="Sube con cada plano cargado")
    source_name: str | None = None
    kind: DrawingKind = "none"
    media_type: str | None = Field(default=None, description="Tipo MIME del fondo")
    text_removed: bool = Field(default=False, description="Hay fondo con el texto borrado")
    page: int = Field(default=1, ge=1)
    page_count: int = Field(default=0, ge=0)
    width_px: int = Field(default=0, ge=0)
    height_px: int = Field(default=0, ge=0)
    symbol_scale: float = Field(default=1.0, ge=0.25, le=4, description="Tamaño de los símbolos")
    anchors: list[Anchor] = Field(default_factory=list, max_length=5000)
    placements: list[Placement] = Field(default_factory=list, max_length=5000)


__all__ = ["Anchor", "AnchorSource", "DrawingKind", "Placement", "SynopticLayout"]
