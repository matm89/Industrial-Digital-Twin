"""Ejecución en tiempo real del motor: bucle periódico, control y estado para la API.

El motor (`SimulationEngine`) es síncrono y no sabe de tiempo real ni de red. El runner añade:
- un bucle asyncio con cadencia fija (``tick_s``) y factor de velocidad (``speed``);
- detección de retraso (el cálculo no llega a tiempo): se salta el atraso en vez de acumularlo;
- entradas manuales y, si hay un puente con el PLC, las órdenes del PLC (que mandan sobre las
  manuales en las señales mapeadas) y la escritura de las medidas tras cada paso;
- un registro acotado de eventos y los últimos resultados para consultar.
"""

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

from app.domain.plant import Plant
from app.plc.bridge import BridgeIssue
from app.plc.link import PlcPort
from app.sim.engine import (
    Inputs,
    SimEvent,
    SimulationEngine,
    SimulationError,
    StepMetrics,
    StepResult,
)

Clock = Callable[[], float]
Sleep = Callable[[float], Awaitable[None]]

MAX_EVENTS = 200
MAX_LAG_TICKS = 5  # más atraso que esto se descarta (y se cuenta como overrun)


@dataclass(frozen=True)
class RunnerConfig:
    tick_s: float = 0.1  # periodo real entre pasos
    speed: float = 1.0  # tiempo simulado por tiempo real

    def __post_init__(self) -> None:
        if not 0.005 <= self.tick_s <= 1.0:
            raise ValueError("tick_s debe estar entre 0.005 y 1.0 s")
        if not 0.01 <= self.speed <= 100.0:
            raise ValueError("speed debe estar entre 0.01 y 100")

    @property
    def dt_s(self) -> float:
        return self.tick_s * self.speed


@dataclass
class RunnerStats:
    steps: int = 0
    overruns: int = 0  # ticks descartados por llegar tarde
    last_metrics: StepMetrics | None = None
    last_error: str | None = None
    plc_issues: list[BridgeIssue] = field(default_factory=list)
    plc_comm_lost: list[str] = field(default_factory=list)  # transportes sin comunicación
    # órdenes leídas del PLC en el último paso (las que mandan sobre la entrada manual)
    plc_commands: dict[str, bool | float] = field(default_factory=dict)
    # estado de la última escritura de cada señal hacia el PLC: written, writes_disabled,
    # not_authorized, no_value, bad_quality, write_failed, comm_lost (con su mensaje)
    plc_writes: dict[str, dict[str, str]] = field(default_factory=dict)


class SimulationRunner:
    def __init__(
        self,
        engine: SimulationEngine | None = None,
        config: RunnerConfig | None = None,
        *,
        clock: Clock = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.engine = engine or SimulationEngine()
        self.config = config or RunnerConfig()
        self._clock = clock
        self._sleep = sleep
        self._task: asyncio.Task[None] | None = None
        self._manual: dict[str, bool | float] = {}
        self._bridge: PlcPort | None = None
        self._comm_lost: set[str] = set()
        # qué hace el twin cuando se pierde la comunicación con el PLC:
        #   hold: mantiene las últimas órdenes (el PLC sigue mandando en la planta real)
        #   safe_state: como pérdida de alimentación de actuadores (válvulas a fallo seguro,
        #               motores y compresores paran de golpe y no rearrancan solos)
        self.comm_loss_policy: Literal["hold", "safe_state"] = "hold"
        self.stats = RunnerStats()
        self.last: StepResult | None = None
        self.events: deque[SimEvent] = deque(maxlen=MAX_EVENTS)

    # ------------------------------------------------------------------ control
    @property
    def bridge(self) -> PlcPort | None:
        return self._bridge

    def attach_bridge(self, bridge: PlcPort | None) -> None:
        if self._comm_lost and self.comm_loss_policy == "safe_state":
            try:  # no dejar los actuadores bloqueados al desacoplar con una pérdida activa
                self.engine.set_actuator_supply(True)
            except SimulationError:
                pass  # sin modelo cargado no hay nada que restaurar
        self._bridge = bridge
        self._comm_lost = set()
        self.stats.plc_comm_lost = []
        self.stats.plc_commands = {}
        self.stats.plc_writes = {}

    def load(self, plant: Plant) -> None:
        if self.is_running_loop:
            raise SimulationError("Pausa o detén la simulación antes de cargar otro modelo")
        self.engine.load_model(plant)
        self._clear()

    def _clear(self) -> None:
        self.stats = RunnerStats()
        self.last = None
        self.events.clear()
        self._manual.clear()
        self._comm_lost = set()

    def set_config(self, config: RunnerConfig) -> None:
        self.config = config

    def set_inputs(self, inputs: Inputs) -> None:
        """Entradas manuales: se validan ya (error inmediato) y se aplican en el siguiente paso."""
        self.engine.validate_inputs(inputs)
        self._manual.update(inputs)

    @property
    def is_running_loop(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        self.engine.start()
        self._spawn()

    def resume(self) -> None:
        self.engine.resume()
        self._spawn()

    def _spawn(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._loop())

    async def pause(self) -> None:
        self.engine.pause()
        await self._join()

    async def reset(self) -> None:
        if self.engine.status == "running":
            self.engine.pause()
        await self._join()
        self.engine.reset()
        self._clear()

    async def shutdown(self) -> None:
        if self.engine.status == "running":
            self.engine.pause()
        await self._join()

    async def _join(self) -> None:
        task, self._task = self._task, None
        if task is not None and not task.done():
            await task

    # ------------------------------------------------------------------ pasos
    def step(self, dt_s: float | None = None) -> StepResult:
        """Un paso manual (con el bucle detenido). Funciona en reposo o en pausa."""
        if self.is_running_loop:
            raise SimulationError("La simulación está en marcha: pausa antes de avanzar a mano")
        status = self.engine.status
        if status == "idle":
            self.engine.start()
        elif status == "paused":
            self.engine.resume()
        try:
            return self._tick(self.config.dt_s if dt_s is None else dt_s)
        finally:
            if self.engine.status == "running":
                self.engine.pause()

    def _tick(self, dt_s: float) -> StepResult:
        inputs: dict[str, bool | float] = dict(self._manual)
        if self._bridge is not None:
            read = self._bridge.read_commands()
            inputs.update(read.values)  # el PLC manda sobre lo manual en lo mapeado
            # sin comunicación se muestran las últimas leídas (como las mantiene la política hold)
            self.stats.plc_commands = {**self.stats.plc_commands, **read.values}
            self.stats.plc_issues = list(read.issues)
            self._track_comm(read.comm_lost)
        try:
            result = self.engine.step(dt_s, inputs)
        except SimulationError as exc:
            self.stats.last_error = str(exc)
            raise
        self._manual.clear()  # el motor ya guarda las órdenes: no se reenvían
        self.stats.steps += 1
        self.stats.last_metrics = result.metrics
        self.last = result
        self.events.extend(result.events)
        if self._bridge is not None:
            written = self._bridge.write_feedback(result.signals, result.line_faults)
            self.stats.plc_issues += written.issues
            writes = {sid: {"status": "written", "message": ""} for sid in written.written}
            for issue in [*written.skipped, *written.issues]:
                writes[issue.signal_id] = {"status": issue.code, "message": issue.message}
            self.stats.plc_writes = writes
        return result

    def _track_comm(self, lost: set[str]) -> None:
        """Eventos al perder/recuperar la comunicación y, si se pidió, paso a estado seguro."""
        previous = self._comm_lost
        self.stats.plc_comm_lost = sorted(lost)
        if lost == previous:
            return
        for name in sorted(lost - previous):
            self.events.append(
                SimEvent("plc_comm_lost", "plc", f"Se perdió la comunicación con el PLC ({name})")
            )
        for name in sorted(previous - lost):
            self.events.append(
                SimEvent("plc_comm_restored", "plc", f"Comunicación con el PLC recuperada ({name})")
            )
        if self.comm_loss_policy == "safe_state":
            if lost and not previous:
                self.engine.set_actuator_supply(False)
            elif previous and not lost:
                self.engine.set_actuator_supply(True)
        self._comm_lost = set(lost)

    async def _loop(self) -> None:
        tick = self.config.tick_s
        deadline = self._clock()  # el primer paso es inmediato; los siguientes cada tick
        while self.engine.status == "running":
            try:
                self._tick(self.config.dt_s)
            except SimulationError:
                if self.engine.status == "running":
                    self.engine.pause()  # queda en pausa con el error en stats.last_error
                return
            tick = self.config.tick_s
            deadline += tick
            now = self._clock()
            if now - deadline > MAX_LAG_TICKS * tick:
                self.stats.overruns += 1
                deadline = now  # se descarta el atraso: no se acumula
            await self._sleep(max(0.0, deadline - now))
