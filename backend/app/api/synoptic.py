"""Vista SCADA (sinóptico): fondo del P&ID y posición de cada equipo.

Los estados y valores que se pintan encima salen de ``/simulation`` (el frontend los combina);
aquí solo se guarda el dibujo y dónde va cada equipo.
"""

import base64
import binascii
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.api.plant import Store
from app.api.plant_import import (
    MAX_IMPORT_BYTES,
    ClientFactory,
    ImportFileBody,
    VisionKeys,
    VisionStore,
    _get_key,
)
from app.domain.components import ID_PATTERN
from app.errors import ApiError
from app.plant_import import vision
from app.synoptic import drawing, locate
from app.synoptic.models import Placement, SynopticLayout
from app.synoptic.service import SynopticView, build_view
from app.synoptic.store import SynopticStore
from app.tabular import TableFormatError

router = APIRouter(prefix="/synoptic", tags=["synoptic"])


def get_synoptic_store(request: Request) -> SynopticStore:
    store: SynopticStore = request.app.state.synoptic_store
    return store


Synoptic = Annotated[SynopticStore, Depends(get_synoptic_store)]


@router.get("", response_model=SynopticView, summary="Plano, equipos colocados y sin colocar")
def get_view(syn: Synoptic, plant: Store) -> SynopticView:
    return build_view(syn.get(), plant.get())


class DrawingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: ImportFileBody
    page: int = Field(default=1, ge=1, le=500)


@router.post(
    "/drawing",
    response_model=SynopticView,
    summary="Carga el P&ID de fondo (PDF o imagen) y coloca los equipos sobre sus tags",
)
def put_drawing(body: DrawingBody, syn: Synoptic, plant: Store) -> SynopticView:
    try:
        data = base64.b64decode(body.file.content_base64, validate=True)
    except binascii.Error as exc:
        raise ApiError(422, "synoptic_invalid", "Contenido base64 no válido") from exc
    if len(data) > MAX_IMPORT_BYTES:
        raise ApiError(422, "synoptic_too_large", "El fichero supera 10 MB")
    return _load(syn, plant, body.file.name, data, body.page)


def _load(syn: SynopticStore, plant: Store, name: str, data: bytes, page: int) -> SynopticView:
    try:
        d = drawing.from_file(name, data, page)
    except TableFormatError as exc:
        raise ApiError(422, "synoptic_invalid", str(exc)) from exc
    old = syn.get()
    source_type = "application/pdf" if d.kind.startswith("pdf") else d.media_type
    syn.put_blob("source", source_type, data)
    syn.put_blob("background", d.media_type, d.background)
    syn.put_blob("background_text", "image/png", d.background_text)
    # plano nuevo u otra página: lo arrastrado a mano se descarta; el tamaño se conserva
    layout = SynopticLayout(
        revision=old.revision + 1,
        source_name=name,
        kind=d.kind,
        media_type=d.media_type,
        text_removed=d.background_text is not None,
        page=d.page,
        page_count=d.page_count,
        width_px=d.width_px,
        height_px=d.height_px,
        symbol_scale=old.symbol_scale,
        anchors=d.anchors,
    )
    return build_view(syn.replace(layout), plant.get())


class PageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1, le=500)


@router.post("/page", response_model=SynopticView, summary="Cambia de página del mismo PDF")
def put_page(body: PageBody, syn: Synoptic, plant: Store) -> SynopticView:
    layout = syn.get()
    source = syn.get_blob("source")
    if source is None or layout.source_name is None:
        raise ApiError(409, "synoptic_no_drawing", "Carga antes el P&ID de fondo")
    return _load(syn, plant, layout.source_name, source[1], body.page)


@router.get(
    "/background",
    summary="Imagen de fondo (sin texto salvo text=true)",
    response_class=Response,
    responses={200: {"content": {"image/png": {}, "image/jpeg": {}}}},
)
def get_background(syn: Synoptic, text: bool = False) -> Response:
    blob = syn.get_blob("background_text") if text else None
    blob = blob or syn.get_blob("background")
    if blob is None:
        raise ApiError(404, "synoptic_no_drawing", "No hay P&ID de fondo cargado")
    media, data = blob
    return Response(data, media_type=media, headers={"Cache-Control": "no-store"})


class PlacementBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    scale: float = Field(default=1.0, ge=0.25, le=4)
    hidden: bool = False


def _known(target: str, plant: Store) -> None:
    p = plant.get()
    ids = (
        {c.id for c in p.components} | {s.id for s in p.sensors} | {d.id for d in p.digital_sensors}
    )
    if target not in ids:
        raise ApiError(404, "synoptic_unknown_target", f"{target} no es un equipo de la planta")


@router.put(
    "/placements/{target}",
    response_model=SynopticView,
    summary="Coloca a mano un equipo (o lo oculta)",
)
def put_placement(
    target: Annotated[str, Field(pattern=ID_PATTERN)],
    body: PlacementBody,
    syn: Synoptic,
    plant: Store,
) -> SynopticView:
    _known(target, plant)
    layout = syn.get()
    layout.placements = [p for p in layout.placements if p.target != target]
    layout.placements.append(Placement(target=target, **body.model_dump()))
    return build_view(syn.replace(layout), plant.get())


@router.delete(
    "/placements/{target}",
    response_model=SynopticView,
    summary="Vuelve a la posición automática (sobre su tag) o a «sin colocar»",
)
def delete_placement(target: str, syn: Synoptic, plant: Store) -> SynopticView:
    layout = syn.get()
    layout.placements = [p for p in layout.placements if p.target != target]
    return build_view(syn.replace(layout), plant.get())


class SettingsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol_scale: float = Field(ge=0.25, le=4)


@router.put("/settings", response_model=SynopticView, summary="Tamaño de los símbolos")
def put_settings(body: SettingsBody, syn: Synoptic, plant: Store) -> SynopticView:
    layout = syn.get()
    layout.symbol_scale = body.symbol_scale
    return build_view(syn.replace(layout), plant.get())


@router.delete("", response_model=SynopticView, summary="Quita el plano y las posiciones")
def clear(syn: Synoptic, plant: Store) -> SynopticView:
    return build_view(syn.clear(), plant.get())


class LocateResult(BaseModel):
    view: SynopticView
    asked: int = Field(description="Equipos sin sitio que se pidieron a la IA")
    found: int = Field(description="Cuántos ha ubicado")
    detail: str


@router.post(
    "/locate",
    response_model=LocateResult,
    summary="Ubica con IA los equipos sin sitio (planos escaneados o en imagen; opcional)",
)
def post_locate(
    syn: Synoptic,
    plant: Store,
    vision_store: VisionStore,
    keys: VisionKeys,
    client_factory: ClientFactory,
) -> LocateResult:
    settings = vision_store.get()
    if not settings.enabled:
        raise ApiError(409, "vision_disabled", "El lector con IA está desactivado")
    api_key = _get_key(keys)
    if not api_key:
        raise ApiError(409, "vision_no_key", "Falta la API key de Anthropic")
    layout = syn.get()
    source = syn.get_blob("source")
    if source is None or layout.source_name is None:
        raise ApiError(409, "synoptic_no_drawing", "Carga antes el P&ID de fondo")
    view = build_view(layout, plant.get())
    wanted = [t.target for t in view.unplaced]
    if not wanted:
        return LocateResult(view=view, asked=0, found=0, detail="Todos los equipos tienen sitio")
    media, data = source
    try:
        result = locate.locate(
            layout.source_name,
            data,
            media,
            layout.page,
            wanted,
            settings,
            api_key,
            client_factory,
        )
    except TableFormatError as exc:
        raise ApiError(422, "synoptic_invalid", str(exc)) from exc
    except vision.VisionError as exc:
        raise ApiError(exc.status, exc.code, exc.message) from exc
    found = {a.tag for a in result.anchors}
    layout.anchors = [
        a for a in layout.anchors if not (a.source == "vision" and a.tag in found)
    ] + result.anchors
    view = build_view(syn.replace(layout), plant.get())
    detail = (
        f"IA ({settings.model}): {result.zones} zonas, {result.tokens_in} tokens de entrada y "
        f"{result.tokens_out} de salida"
    )
    return LocateResult(
        view=view, asked=len(wanted), found=len(result.anchors[: len(wanted)]), detail=detail
    )
