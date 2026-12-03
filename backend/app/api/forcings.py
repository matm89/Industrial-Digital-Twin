"""Forzados y fallos de sensores en caliente (sobre la simulación en marcha).

Cambian solo el estado en vivo del motor: **no tocan la planta guardada** ni el mapping. Un
reinicio (`/simulation/reset`) o una nueva carga los descarta. Los endpoints son ``async`` a
propósito: se ejecutan en el bucle de eventos, el mismo que calcula los pasos, así que un cambio
nunca se aplica a medias dentro de un paso.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, ValidationError

from app.domain.digital import DigitalFault, DigitalLineFault
from app.domain.sensors import Sensor
from app.errors import ApiError
from app.sim.engine import SimulationEngine, SimulationError
from app.sim.runner import SimulationRunner

router = APIRouter(prefix="/simulation/forcings", tags=["simulation"])


def get_engine(request: Request) -> SimulationEngine:
    runner: SimulationRunner = request.app.state.runner
    if runner.engine.status == "unloaded":
        raise ApiError(409, "no_model", "No hay modelo cargado en el motor")
    return runner.engine


Engine = Annotated[SimulationEngine, Depends(get_engine)]


class AnalogForcing(BaseModel):
    id: str
    name: str
    tag: str | None
    kind: str
    target: str | None
    unit: str
    signal: str
    mode: str
    simulated_value: float | None
    fault: str
    line_fault: str
    altered: bool  # distinto de lo guardado en la planta


class DigitalForcing(BaseModel):
    id: str
    name: str
    tag: str | None
    kind: str
    target: str | None
    is_operator: bool
    forced: bool | None
    fault: str
    line_fault: str
    altered: bool


class ForcingsView(BaseModel):
    analog: list[AnalogForcing]
    digital: list[DigitalForcing]
    altered: int


def _key(s: Sensor) -> tuple[str, float | None, str, str]:
    forced = s.simulated_value if s.mode == "simulated" else None
    return (s.mode, forced, s.fault, s.line_fault)


def _view(engine: SimulationEngine) -> ForcingsView:
    plant = engine.loaded_plant
    base_a = {s.id: s for s in plant.sensors}
    analog = []
    for s in engine.measurements.sensors():
        b = base_a[s.id]
        analog.append(
            AnalogForcing(
                id=s.id,
                name=s.name,
                tag=s.tag,
                kind=s.kind,
                target=s.target,
                unit=s.unit,
                signal=s.signal,
                mode=s.mode,
                simulated_value=s.simulated_value if s.mode == "simulated" else None,
                fault=s.fault,
                line_fault=s.line_fault,
                altered=_key(s) != _key(b),
            )
        )
    base_d = {s.id: s for s in plant.digital_sensors}
    digital = []
    for sid, (forced, fault, line) in engine.digital.overrides().items():
        d = base_d[sid]
        original = (d.forced_value if d.mode == "forced" else None, d.fault, d.line_fault)
        digital.append(
            DigitalForcing(
                id=sid,
                name=d.name,
                tag=d.tag,
                kind=d.kind,
                target=d.target,
                is_operator=d.is_operator,
                forced=forced,
                fault=fault,
                line_fault=line,
                altered=(forced, fault, line) != original,
            )
        )
    n = sum(a.altered for a in analog) + sum(d.altered for d in digital)
    return ForcingsView(analog=analog, digital=digital, altered=n)


@router.get("", response_model=ForcingsView, summary="Forzados y fallos de sensores")
async def get_forcings(engine: Engine) -> ForcingsView:
    return _view(engine)


class AnalogBody(BaseModel):
    """Solo se aplican los campos presentes. ``simulated_value: null`` vuelve al proceso."""

    model_config = ConfigDict(extra="forbid")

    simulated_value: float | None = None
    fault: Literal["none", "frozen"] | None = None
    line_fault: Literal["none", "open_circuit", "short_circuit", "intermittent"] | None = None


class DigitalBody(BaseModel):
    """Solo se aplican los campos presentes. ``forced: null`` vuelve al proceso."""

    model_config = ConfigDict(extra="forbid")

    forced: bool | None = None
    fault: DigitalFault | None = None
    line_fault: DigitalLineFault | None = None


@router.put(
    "/analog/{sensor_id}", response_model=ForcingsView, summary="Forzar un sensor analógico"
)
async def put_analog(sensor_id: str, body: AnalogBody, engine: Engine) -> ForcingsView:
    fields = body.model_fields_set
    if not fields:
        raise ApiError(422, "empty_body", "Indica simulated_value, fault o line_fault")
    bank = engine.measurements
    if sensor_id not in {s.id for s in bank.sensors()}:
        raise ApiError(404, "sensor_not_found", f"No existe el sensor {sensor_id}")
    try:
        if "simulated_value" in fields:
            bank.set_simulated(sensor_id, body.simulated_value)
        if body.fault is not None:
            bank.set_fault(sensor_id, body.fault)
        if body.line_fault is not None:
            bank.set_line_fault(sensor_id, body.line_fault)
    except (ValidationError, ValueError) as exc:
        raise ApiError(422, "invalid_forcing", str(exc)) from exc
    return _view(engine)


@router.put("/digital/{sensor_id}", response_model=ForcingsView, summary="Forzar un sensor digital")
async def put_digital(sensor_id: str, body: DigitalBody, engine: Engine) -> ForcingsView:
    fields = body.model_fields_set
    if not fields:
        raise ApiError(422, "empty_body", "Indica forced, fault o line_fault")
    bank = engine.digital
    if sensor_id not in bank.overrides():
        raise ApiError(404, "sensor_not_found", f"No existe el sensor digital {sensor_id}")
    if "forced" in fields:
        bank.set_forced(sensor_id, body.forced)
    if body.fault is not None:
        bank.set_fault(sensor_id, body.fault)
    if body.line_fault is not None:
        bank.set_line_fault(sensor_id, body.line_fault)
    return _view(engine)


@router.post("/clear", response_model=ForcingsView, summary="Quitar todos los forzados y fallos")
async def clear(engine: Engine) -> ForcingsView:
    try:
        engine.clear_forcings()
    except SimulationError as exc:
        raise ApiError(409, "simulation_state", str(exc)) from exc
    return _view(engine)
