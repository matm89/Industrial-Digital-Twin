from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.api.catalog import Templates
from app.domain.components import ID_PATTERN, Component
from app.domain.digital import KIND_INFO as DIGITAL_KIND_INFO
from app.domain.digital import DigitalSensor, digital_plant_input
from app.domain.duplicate import DuplicateError, DuplicateRequest, duplicate
from app.domain.plant import (
    PROCESS_VARIABLES,
    Connection,
    Plant,
    ValidationReport,
    blocking_issues,
    plant_signals,
    validate_plant,
)
from app.domain.sensors import KIND_INFO, Sensor, plant_input
from app.domain.signals import Signal
from app.domain.templates import instantiate
from app.errors import ApiError
from app.store import PlantStore

router = APIRouter(prefix="/plant", tags=["plant"])


def get_store(request: Request) -> PlantStore:
    store: PlantStore = request.app.state.plant_store
    return store


Store = Annotated[PlantStore, Depends(get_store)]


@router.get("", response_model=Plant, response_model_by_alias=True)
def get_plant(store: Store) -> Plant:
    return store.get()


@router.put("", response_model=Plant)
def put_plant(plant: Plant, store: Store) -> Plant:
    blocking = blocking_issues(validate_plant(plant))
    if blocking:
        raise ApiError(
            422,
            "plant_invalid",
            "La planta tiene errores de integridad",
            [i.model_dump() for i in blocking],
        )
    return store.replace(plant)


@router.get("/validation", response_model=ValidationReport, summary="Valida la planta guardada")
def validate_stored(store: Store) -> ValidationReport:
    return validate_plant(store.get())


@router.post(
    "/validate", response_model=ValidationReport, summary="Valida una planta sin guardarla"
)
def validate_body(plant: Plant) -> ValidationReport:
    return validate_plant(plant)


@router.get("/components", response_model=list[Component])
def list_components(store: Store) -> list[Component]:
    return store.get().components


@router.post("/components", response_model=Component, status_code=201)
def create_component(component: Component, store: Store) -> Component:
    if store.component(component.id) is not None:
        raise ApiError(409, "component_exists", f"Ya existe el componente {component.id}")
    store.add_component(component)
    return component


class FromTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    template_id: str
    id: str = Field(pattern=ID_PATTERN)
    name: str | None = Field(default=None, min_length=1, max_length=80)
    overrides: dict[str, Any] = Field(default_factory=dict)


@router.post("/components/from-template", response_model=Component, status_code=201)
def create_component_from_template(
    body: FromTemplate, store: Store, templates: Templates
) -> Component:
    template = templates.get(body.template_id)
    if template is None:
        raise ApiError(404, "template_not_found", f"No existe la plantilla {body.template_id}")
    if store.component(body.id) is not None:
        raise ApiError(409, "component_exists", f"Ya existe el componente {body.id}")
    try:
        component = instantiate(template, body.id, body.name, body.overrides)
    except ValueError as exc:
        if isinstance(exc, ValidationError):
            raise ApiError(
                422,
                "validation_error",
                "Los parámetros resultantes no son válidos",
                [{"loc": list(e["loc"]), "message": e["msg"]} for e in exc.errors()],
            ) from exc
        raise ApiError(422, "override_not_allowed", str(exc)) from exc
    store.add_component(component)
    return component


_DUPLICATE_STATUS = {"source_not_found": 404, "id_exists": 409}


@router.post(
    "/duplicate",
    response_model=Plant,
    status_code=201,
    summary="Duplica un equipo (y los sensores elegidos) o una entrada de planta con ids nuevos",
)
def duplicate_equipment(body: DuplicateRequest, store: Store) -> Plant:
    """Copia la configuración. No copia conexiones, mapping al PLC, fallos ni forzados."""
    try:
        candidate = duplicate(store.get(), body)
    except DuplicateError as exc:
        raise ApiError(_DUPLICATE_STATUS.get(exc.code, 422), exc.code, str(exc)) from exc
    blocking = blocking_issues(validate_plant(candidate))
    if blocking:
        raise ApiError(
            422, "duplicate_invalid", "Duplicado no válido", [i.model_dump() for i in blocking]
        )
    return store.replace(candidate)


@router.get("/components/{component_id}", response_model=Component)
def get_component(component_id: str, store: Store) -> Component:
    component = store.component(component_id)
    if component is None:
        raise ApiError(404, "component_not_found", f"No existe el componente {component_id}")
    return component


@router.put("/components/{component_id}", response_model=Component)
def update_component(component_id: str, component: Component, store: Store) -> Component:
    if component.id != component_id:
        raise ApiError(422, "id_mismatch", "El id del cuerpo no coincide con el de la ruta")
    existing = store.component(component_id)
    if existing is None:
        raise ApiError(404, "component_not_found", f"No existe el componente {component_id}")
    if existing.kind != component.kind:
        raise ApiError(422, "kind_change_not_allowed", "No se puede cambiar el tipo de componente")
    candidate = store.get()
    candidate.components = [component if c.id == component_id else c for c in candidate.components]
    blocking = blocking_issues(validate_plant(candidate))
    if blocking:
        raise ApiError(
            409,
            "component_conflict",
            "El cambio rompe la integridad de la planta",
            [i.model_dump() for i in blocking],
        )
    store.replace_component(component)
    return component


@router.delete("/components/{component_id}", status_code=204)
def delete_component(component_id: str, store: Store) -> Response:
    if store.component(component_id) is None:
        raise ApiError(404, "component_not_found", f"No existe el componente {component_id}")
    users = [
        c.id
        for c in store.get().connections
        if component_id in (c.source.split(".")[0], c.target.split(".")[0])
    ]
    plant = store.get()
    measuring = [s.id for s in plant.sensors if s.target == component_id]
    measuring += [s.id for s in plant.digital_sensors if s.target == component_id]
    if users or measuring:
        raise ApiError(
            409,
            "component_in_use",
            "El componente tiene conexiones o sensores asociados",
            {"connections": users, "sensors": measuring},
        )
    store.remove_component(component_id)
    return Response(status_code=204)


@router.get("/connections", response_model=list[Connection])
def list_connections(store: Store) -> list[Connection]:
    return store.get().connections


@router.post("/connections", response_model=Connection, status_code=201)
def create_connection(connection: Connection, store: Store) -> Connection:
    if store.connection(connection.id) is not None:
        raise ApiError(409, "connection_exists", f"Ya existe la conexión {connection.id}")
    candidate = store.get()
    candidate.connections.append(connection)
    blocking = blocking_issues(validate_plant(candidate))
    if blocking:
        raise ApiError(
            422, "connection_invalid", "Conexión no válida", [i.model_dump() for i in blocking]
        )
    store.add_connection(connection)
    return connection


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(connection_id: str, store: Store) -> Response:
    if store.connection(connection_id) is None:
        raise ApiError(404, "connection_not_found", f"No existe la conexión {connection_id}")
    plant = store.get()
    measuring = [s.id for s in plant.sensors if s.target == connection_id]
    measuring += [s.id for s in plant.digital_sensors if s.target == connection_id]
    if measuring:
        raise ApiError(
            409, "connection_in_use", "La conexión tiene sensores asociados", {"sensors": measuring}
        )
    store.remove_connection(connection_id)
    return Response(status_code=204)


@router.get("/signals", response_model=list[Signal], summary="Todas las señales de la planta")
def list_signals(store: Store) -> list[Signal]:
    return plant_signals(store.get())


@router.get("/sensor-kinds", summary="Tipos de instrumento soportados")
def sensor_kinds() -> dict[str, dict[str, object]]:
    return {
        k: {
            "description": v.description,
            "variable": v.variable,
            "unit": v.unit,
            "targets": sorted(v.targets),
            "fluids": sorted(v.fluids) if v.fluids is not None else None,
            "plant_input": v.default_range is not None,
            "default_range": list(v.default_range) if v.default_range is not None else None,
        }
        for k, v in KIND_INFO.items()
    }


class NewAnalogInput(BaseModel):
    """Alta de una entrada analógica de planta: como los demás componentes, id, tipo y nombre."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    kind: str
    name: str | None = Field(default=None, max_length=80)


@router.post(
    "/analog-inputs",
    response_model=Sensor,
    status_code=201,
    summary="Crear una entrada analógica de planta (escala inicial del tipo, valor simulado)",
)
def create_analog_input(body: NewAnalogInput, store: Store) -> Sensor:
    if body.kind not in KIND_INFO:
        raise ApiError(422, "unknown_kind", f"Tipo de transmisor desconocido: {body.kind}")
    if any(c.id == body.id for c in store.get().components):
        raise ApiError(409, "component_exists", f"Ya existe un equipo con id {body.id}")
    try:
        sensor = plant_input(body.id, body.kind, (body.name or "").strip() or None)
    except ValueError as exc:
        raise ApiError(422, "not_a_plant_input", str(exc)) from exc
    return create_sensor(sensor, store)


@router.get("/process-variables", summary="Variables de proceso que publica cada tipo de equipo")
def process_variables() -> dict[str, list[str]]:
    return {k: sorted(v) for k, v in PROCESS_VARIABLES.items()}


@router.get("/sensors", response_model=list[Sensor])
def list_sensors(store: Store) -> list[Sensor]:
    return store.get().sensors


@router.post("/sensors", response_model=Sensor, status_code=201)
def create_sensor(sensor: Sensor, store: Store) -> Sensor:
    if store.sensor(sensor.id) is not None:
        raise ApiError(409, "sensor_exists", f"Ya existe el sensor {sensor.id}")
    candidate = store.get()
    candidate.sensors.append(sensor)
    blocking = blocking_issues(validate_plant(candidate))
    if blocking:
        raise ApiError(
            422, "sensor_invalid", "Sensor no válido", [i.model_dump() for i in blocking]
        )
    store.add_sensor(sensor)
    return sensor


@router.get("/sensors/{sensor_id}", response_model=Sensor)
def get_sensor(sensor_id: str, store: Store) -> Sensor:
    sensor = store.sensor(sensor_id)
    if sensor is None:
        raise ApiError(404, "sensor_not_found", f"No existe el sensor {sensor_id}")
    return sensor


@router.put("/sensors/{sensor_id}", response_model=Sensor)
def update_sensor(sensor_id: str, sensor: Sensor, store: Store) -> Sensor:
    if sensor.id != sensor_id:
        raise ApiError(422, "id_mismatch", "El id del cuerpo no coincide con el de la ruta")
    if store.sensor(sensor_id) is None:
        raise ApiError(404, "sensor_not_found", f"No existe el sensor {sensor_id}")
    candidate = store.get()
    candidate.sensors = [sensor if s.id == sensor_id else s for s in candidate.sensors]
    blocking = blocking_issues(validate_plant(candidate))
    if blocking:
        raise ApiError(
            422, "sensor_invalid", "Sensor no válido", [i.model_dump() for i in blocking]
        )
    store.replace_sensor(sensor)
    return sensor


@router.delete("/sensors/{sensor_id}", status_code=204)
def delete_sensor(sensor_id: str, store: Store) -> Response:
    if store.sensor(sensor_id) is None:
        raise ApiError(404, "sensor_not_found", f"No existe el sensor {sensor_id}")
    store.remove_sensor(sensor_id)
    return Response(status_code=204)


@router.get("/digital-sensor-kinds", summary="Tipos de sensor digital soportados")
def digital_sensor_kinds() -> dict[str, dict[str, object]]:
    return {
        k: {
            "description": v.description,
            "variable": v.variable,
            "unit": v.unit,
            "gas_variable": v.gas_variable,
            "gas_unit": v.gas_unit,
            "targets": sorted(v.targets),
            "trips_when": None if v.variable is None else ("above" if v.high else "below"),
            "default_contact": v.default_contact,
            "operator": v.variable is None,
            "plant_input": v.variable is None,
        }
        for k, v in DIGITAL_KIND_INFO.items()
    }


def _check_digital(store: PlantStore, sensor: DigitalSensor) -> None:
    candidate = store.get()
    candidate.digital_sensors = [s for s in candidate.digital_sensors if s.id != sensor.id]
    candidate.digital_sensors.append(sensor)
    blocking = blocking_issues(validate_plant(candidate))
    if blocking:
        raise ApiError(
            422,
            "digital_sensor_invalid",
            "Sensor digital no válido",
            [i.model_dump() for i in blocking],
        )


@router.get("/digital-sensors", response_model=list[DigitalSensor])
def list_digital_sensors(store: Store) -> list[DigitalSensor]:
    return store.get().digital_sensors


@router.post("/digital-sensors", response_model=DigitalSensor, status_code=201)
def create_digital_sensor(sensor: DigitalSensor, store: Store) -> DigitalSensor:
    if store.digital_sensor(sensor.id) is not None:
        raise ApiError(409, "sensor_exists", f"Ya existe el sensor digital {sensor.id}")
    _check_digital(store, sensor)
    store.add_digital_sensor(sensor)
    return sensor


class NewDigitalInput(BaseModel):
    """Alta de una entrada digital de planta: como los demás componentes, id, tipo y nombre."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=ID_PATTERN)
    kind: str = "DI"
    name: str | None = Field(default=None, max_length=80)


@router.post(
    "/digital-inputs",
    response_model=DigitalSensor,
    status_code=201,
    summary="Crear una entrada digital de planta (sin equipo medido, en reposo)",
)
def create_digital_input(body: NewDigitalInput, store: Store) -> DigitalSensor:
    if body.kind not in DIGITAL_KIND_INFO:
        raise ApiError(422, "unknown_kind", f"Tipo de entrada digital desconocido: {body.kind}")
    if any(c.id == body.id for c in store.get().components):
        raise ApiError(409, "component_exists", f"Ya existe un equipo con id {body.id}")
    try:
        sensor = digital_plant_input(body.id, body.kind, (body.name or "").strip() or None)
    except ValueError as exc:
        raise ApiError(422, "not_a_plant_input", str(exc)) from exc
    return create_digital_sensor(sensor, store)


@router.get("/digital-sensors/{sensor_id}", response_model=DigitalSensor)
def get_digital_sensor(sensor_id: str, store: Store) -> DigitalSensor:
    sensor = store.digital_sensor(sensor_id)
    if sensor is None:
        raise ApiError(404, "sensor_not_found", f"No existe el sensor digital {sensor_id}")
    return sensor


@router.put("/digital-sensors/{sensor_id}", response_model=DigitalSensor)
def update_digital_sensor(sensor_id: str, sensor: DigitalSensor, store: Store) -> DigitalSensor:
    if sensor.id != sensor_id:
        raise ApiError(422, "id_mismatch", "El id del cuerpo no coincide con el de la ruta")
    if store.digital_sensor(sensor_id) is None:
        raise ApiError(404, "sensor_not_found", f"No existe el sensor digital {sensor_id}")
    _check_digital(store, sensor)
    store.remove_digital_sensor(sensor_id)
    store.add_digital_sensor(sensor)
    return sensor


@router.delete("/digital-sensors/{sensor_id}", status_code=204)
def delete_digital_sensor(sensor_id: str, store: Store) -> Response:
    if store.digital_sensor(sensor_id) is None:
        raise ApiError(404, "sensor_not_found", f"No existe el sensor digital {sensor_id}")
    store.remove_digital_sensor(sensor_id)
    return Response(status_code=204)
