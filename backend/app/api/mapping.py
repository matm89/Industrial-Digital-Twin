"""Mapping de señales gemelo ↔ PLC."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ValidationError

from app.domain.plant import Issue, ValidationReport, plant_signals
from app.domain.signals import Signal
from app.errors import ApiError
from app.mapping.models import PLC_TYPES, AnalogProfile, MappingSet, SignalMapping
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


def _errors(report: ValidationReport) -> list[Issue]:
    return [i for i in report.issues if i.severity == "error"]


def _check(candidate: MappingSet, plants: PlantStore) -> None:
    errors = _errors(validate_mapping(candidate, plant_signals(plants.get())))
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
    data = store.get().model_dump()
    data["mappings"] = [m for m in data["mappings"] if m["signal_id"] != signal_id] + [
        item.model_dump()
    ]
    candidate = _parse(data)
    _check(candidate, plants)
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


@router.put(
    "/analog-profiles/{profile_id}",
    response_model=MappingView,
    summary="Crear o cambiar un perfil de entrada analógica",
)
def upsert_profile(
    profile_id: str, item: AnalogProfile, store: Mappings, plants: Plants
) -> MappingView:
    if item.id != profile_id:
        raise ApiError(422, "id_mismatch", "El id del cuerpo no coincide con el de la ruta")
    data = store.get().model_dump()
    data["analog_profiles"] = [p for p in data["analog_profiles"] if p["id"] != profile_id] + [
        item.model_dump()
    ]
    candidate = _parse(data)
    _check(candidate, plants)
    store.replace(candidate)
    return _view(store)


@router.delete(
    "/analog-profiles/{profile_id}", status_code=204, summary="Borrar un perfil no usado"
)
def delete_profile(profile_id: str, store: Mappings) -> Response:
    current = store.get()
    if current.profile(profile_id) is None:
        raise ApiError(404, "profile_not_found", f"No existe el perfil {profile_id}")
    users = [m.signal_id for m in current.mappings if m.analog_profile == profile_id]
    if users:
        raise ApiError(409, "profile_in_use", "Hay señales que usan el perfil", {"signals": users})
    current.analog_profiles = [p for p in current.analog_profiles if p.id != profile_id]
    store.replace(current)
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
