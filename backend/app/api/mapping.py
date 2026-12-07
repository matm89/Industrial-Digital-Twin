"""Mapping de señales gemelo ↔ PLC."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ValidationError

from app.domain.plant import Issue, ValidationReport, plant_signals
from app.domain.signals import Signal
from app.errors import ApiError
from app.mapping.models import PLC_TYPES, MappingSet, SignalMapping
from app.mapping.validate import validate_mapping
from app.store import MappingStore, PlantStore

router = APIRouter(prefix="/mapping", tags=["mapping"])


def get_mapping_store(request: Request) -> MappingStore:
    store: MappingStore = request.app.state.mapping_store
    return store


def get_plant_store(request: Request) -> PlantStore:
    store: PlantStore = request.app.state.plant_store
    return store


Mappings = Annotated[MappingStore, Depends(get_mapping_store)]
Plants = Annotated[PlantStore, Depends(get_plant_store)]


class MappingView(BaseModel):
    revision: int
    digest: str
    mapping: MappingSet


def _view(store: MappingStore) -> MappingView:
    return MappingView(revision=store.revision, digest=store.digest, mapping=store.get())


def _key(issue: Issue) -> tuple[str, str, str]:
    return issue.code, issue.message, issue.path


def _errors(report: ValidationReport) -> list[Issue]:
    return [i for i in report.issues if i.severity == "error"]


def _check(
    candidate: MappingSet,
    plants: PlantStore,
    baseline: MappingSet | None = None,
    signal_id: str | None = None,
) -> None:
    """Rechaza el mapping si tiene errores. Con ``baseline`` (el mapping guardado), solo cuentan
    los errores nuevos y los de la señal que se cambia (``signal_id``): así se pueden corregir las
    señales de una en una aunque otras sigan mal. Conectar exige el mapping entero sin errores."""
    signals = plant_signals(plants.get())
    errors = _errors(validate_mapping(candidate, signals))
    if baseline is not None:
        known = {_key(i) for i in _errors(validate_mapping(baseline, signals))}
        own = f"mappings.{signal_id}"
        errors = [i for i in errors if _key(i) not in known or i.path == own]
    if errors:
        raise ApiError(
            422, "mapping_invalid", "El mapping tiene errores", [i.model_dump() for i in errors]
        )


@router.get("", response_model=MappingView, summary="Mapping actual con su versión")
def get_mapping(store: Mappings) -> MappingView:
    return _view(store)


@router.put("", response_model=MappingView, summary="Reemplazar todo el mapping")
def put_mapping(mapping: MappingSet, store: Mappings, plants: Plants) -> MappingView:
    _check(mapping, plants)
    store.replace(mapping)
    return _view(store)


@router.get("/validate", response_model=ValidationReport, summary="Validar contra la planta")
def validate(store: Mappings, plants: Plants) -> ValidationReport:
    return validate_mapping(store.get(), plant_signals(plants.get()))


@router.get("/unmapped", response_model=list[Signal], summary="Señales sin mapping activo")
def unmapped(store: Mappings, plants: Plants) -> list[Signal]:
    mapped = {m.signal_id for m in store.get().mappings if m.enabled}
    return [s for s in plant_signals(plants.get()) if s.id not in mapped]


@router.get("/plc-types", summary="Tipos de dato del PLC (tamaño y rango)")
def plc_types() -> dict[str, dict[str, float]]:
    return {
        name: {"bytes": size, "min": low, "max": high}
        for name, (size, low, high) in PLC_TYPES.items()
    }


@router.put("/signals/{signal_id}", response_model=MappingView, summary="Crear o cambiar uno")
def upsert(signal_id: str, item: SignalMapping, store: Mappings, plants: Plants) -> MappingView:
    if item.signal_id != signal_id:
        raise ApiError(422, "id_mismatch", "El signal_id del cuerpo no coincide con el de la ruta")
    current = store.get()
    data = current.model_dump()
    data["mappings"] = [m for m in data["mappings"] if m["signal_id"] != signal_id] + [
        item.model_dump()
    ]
    candidate = _parse(data)
    _check(candidate, plants, baseline=current, signal_id=signal_id)
    store.replace(candidate)
    return _view(store)


@router.delete("/signals/{signal_id}", status_code=204, summary="Quitar el mapping de una señal")
def delete(signal_id: str, store: Mappings) -> Response:
    candidate = store.get()
    if candidate.get(signal_id) is None:
        raise ApiError(404, "mapping_not_found", f"No hay mapping para {signal_id}")
    candidate.mappings = [m for m in candidate.mappings if m.signal_id != signal_id]
    store.replace(candidate)
    return Response(status_code=204)


def _parse(data: dict[str, object]) -> MappingSet:
    try:
        return MappingSet.model_validate(data)
    except ValidationError as exc:
        raise ApiError(
            422,
            "mapping_invalid",
            "El mapping no es válido",
            exc.errors(include_url=False, include_context=False),
        ) from exc
