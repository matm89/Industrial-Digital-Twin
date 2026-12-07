"""Control y consulta de la simulación en tiempo real."""

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.errors import ApiError
from app.sim.engine import SimEvent, SimSnapshot, SimulationError, Status
from app.sim.runner import RunnerConfig, SimulationRunner
from app.sim.topology import ModelError
from app.store import PlantStore

router = APIRouter(prefix="/simulation", tags=["simulation"])


def get_runner(request: Request) -> SimulationRunner:
    runner: SimulationRunner = request.app.state.runner
    return runner


def get_plant_store(request: Request) -> PlantStore:
    store: PlantStore = request.app.state.plant_store
    return store


Runner = Annotated[SimulationRunner, Depends(get_runner)]
Plants = Annotated[PlantStore, Depends(get_plant_store)]


class ConfigBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tick_s: float = Field(default=0.1, description="Periodo real entre pasos (0,005–1 s)")
    speed: float = Field(default=1.0, description="Tiempo simulado por tiempo real (0,01–100)")


class StepBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dt_s: float | None = Field(default=None, description="Paso en s; por defecto tick·speed")


class InputsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inputs: dict[str, bool | float]


class StatsView(BaseModel):
    steps: int
    overruns: int
    compute_time_s: float | None
    realtime_factor: float | None
    last_error: str | None
    plc_issues: list[dict[str, str]]
    plc_comm_lost: list[str]
    plc_commands: dict[str, bool | float]
    plc_writes: dict[str, dict[str, str]]


class StateView(BaseModel):
    status: Status
    time_s: float
    looping: bool
    config: ConfigBody
    stats: StatsView


def _state(runner: SimulationRunner) -> StateView:
    st = runner.stats
    metrics = st.last_metrics
    time_s = runner.last.time_s if runner.last else 0.0
    return StateView(
        status=runner.engine.status,
        time_s=time_s,
        looping=runner.is_running_loop,
        config=ConfigBody(tick_s=runner.config.tick_s, speed=runner.config.speed),
        stats=StatsView(
            steps=st.steps,
            overruns=st.overruns,
            compute_time_s=None if metrics is None else metrics.compute_time_s,
            realtime_factor=None if metrics is None else metrics.realtime_factor,
            last_error=st.last_error,
            plc_issues=[asdict(i) for i in st.plc_issues],
            plc_comm_lost=st.plc_comm_lost,
            plc_commands=st.plc_commands,
            plc_writes=st.plc_writes,
        ),
    )


def _conflict(exc: SimulationError) -> ApiError:
    return ApiError(409, "simulation_state", str(exc))


@router.get("", response_model=StateView, summary="Estado de la simulación")
def get_state(runner: Runner) -> StateView:
    return _state(runner)


@router.post("/load", response_model=StateView, summary="Cargar la planta actual en el motor")
def load(runner: Runner, plants: Plants) -> StateView:
    try:
        runner.load(plants.get())
    except ModelError as exc:
        raise ApiError(422, exc.code, exc.message, exc.details) from exc
    except SimulationError as exc:
        raise _conflict(exc) from exc
    return _state(runner)


@router.post("/start", response_model=StateView, summary="Iniciar en tiempo real")
async def start(runner: Runner) -> StateView:
    try:
        runner.start()
    except SimulationError as exc:
        raise _conflict(exc) from exc
    return _state(runner)


@router.post("/pause", response_model=StateView, summary="Pausar")
async def pause(runner: Runner) -> StateView:
    try:
        await runner.pause()
    except SimulationError as exc:
        raise _conflict(exc) from exc
    return _state(runner)


@router.post("/resume", response_model=StateView, summary="Reanudar")
async def resume(runner: Runner) -> StateView:
    try:
        runner.resume()
    except SimulationError as exc:
        raise _conflict(exc) from exc
    return _state(runner)


@router.post("/reset", response_model=StateView, summary="Volver al estado inicial")
async def reset(runner: Runner) -> StateView:
    try:
        await runner.reset()
    except SimulationError as exc:
        raise _conflict(exc) from exc
    return _state(runner)


@router.post("/step", response_model=StateView, summary="Avanzar un paso a mano (en pausa/reposo)")
def step(body: StepBody, runner: Runner) -> StateView:
    try:
        runner.step(body.dt_s)
    except SimulationError as exc:
        raise _conflict(exc) from exc
    return _state(runner)


@router.put("/config", response_model=StateView, summary="Cadencia y velocidad")
def put_config(body: ConfigBody, runner: Runner) -> StateView:
    try:
        runner.set_config(RunnerConfig(tick_s=body.tick_s, speed=body.speed))
    except ValueError as exc:
        raise ApiError(422, "invalid_config", str(exc)) from exc
    return _state(runner)


@router.put("/inputs", response_model=StateView, summary="Órdenes y pulsadores manuales")
def put_inputs(body: InputsBody, runner: Runner) -> StateView:
    try:
        runner.set_inputs(body.inputs)
    except SimulationError as exc:
        status = 409 if "No hay modelo" in str(exc) else 422
        raise ApiError(status, "invalid_input", str(exc)) from exc
    return _state(runner)


class SignalsView(BaseModel):
    time_s: float
    signals: dict[str, bool | float | None]
    analog: dict[str, dict[str, Any]]
    digital: dict[str, dict[str, Any]]
    process: dict[str, dict[str, float]]


@router.get("/signals", response_model=SignalsView, summary="Últimas señales y valores de proceso")
def signals(runner: Runner) -> SignalsView:
    last = runner.last
    if last is None:
        raise ApiError(409, "no_data", "Todavía no hay ningún paso calculado")
    return SignalsView(
        time_s=last.time_s,
        signals=last.signals,
        analog={k: asdict(v) for k, v in last.analog.items()},
        digital={k: asdict(v) for k, v in last.digital.items()},
        process=last.process,
    )


@router.get("/events", response_model=list[dict[str, str]], summary="Eventos recientes")
def events(runner: Runner) -> list[dict[str, str]]:
    return [asdict(e) for e in runner.events if isinstance(e, SimEvent)]


@router.get("/snapshot", response_model=SimSnapshot, summary="Estado dinámico completo")
def snapshot(runner: Runner) -> SimSnapshot:
    try:
        return runner.engine.get_state()
    except SimulationError as exc:
        raise _conflict(exc) from exc
