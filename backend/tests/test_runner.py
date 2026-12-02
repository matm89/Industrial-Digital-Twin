"""Runner en tiempo real: bucle, cadencia, pausa, retrasos y puente con el PLC."""

import asyncio

import pytest

from app.domain.plant import Plant, plant_signals
from app.mapping.models import MappingSet, SignalMapping
from app.plc.bridge import MappingBridge
from app.plc.memory import InMemoryPlc
from app.sim.engine import SimulationError, StepResult
from app.sim.runner import RunnerConfig, SimulationRunner
from tests.test_engine_machines import motor_plant
from tests.test_mapping import s7


class FakeTime:
    """Reloj y sleep simulados: sleep avanza el reloj y, tras N pasos, pausa el motor."""

    def __init__(self, runner: SimulationRunner, stop_after: int) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []
        self.runner = runner
        self.stop_after = stop_after

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
        if self.runner.stats.steps >= self.stop_after and self.runner.engine.status == "running":
            self.runner.engine.pause()
        await asyncio.sleep(0)


def make(stop_after: int = 5, **cfg: float) -> tuple[SimulationRunner, FakeTime]:
    runner = SimulationRunner(config=RunnerConfig(**cfg))
    fake = FakeTime(runner, stop_after)
    runner._clock = fake.clock  # noqa: SLF001
    runner._sleep = fake.sleep  # noqa: SLF001
    runner.load(Plant.model_validate(motor_plant(accel_time_s=1.0)))
    return runner, fake


def test_config_validation() -> None:
    for bad in ({"tick_s": 0.0}, {"tick_s": 2.0}, {"speed": 0.0}, {"speed": 500.0}):
        with pytest.raises(ValueError):
            RunnerConfig(**bad)
    assert RunnerConfig(tick_s=0.1, speed=2.0).dt_s == pytest.approx(0.2)


def test_loop_steps_at_the_configured_cadence() -> None:
    async def scenario() -> None:
        runner, fake = make(stop_after=5, tick_s=0.1, speed=2.0)
        runner.set_inputs({"m1.run_cmd": True})
        runner.start()
        assert runner.is_running_loop
        await runner._task  # type: ignore[misc]  # noqa: SLF001
        assert runner.stats.steps == 5
        assert runner.last is not None and runner.last.time_s == pytest.approx(5 * 0.2)
        assert all(s == pytest.approx(0.1) for s in fake.sleeps)  # cálculo instantáneo
        assert runner.engine.status == "paused"
        assert runner.engine.get_state().speed["m1"] == 1.0  # la orden se aplicó

    asyncio.run(scenario())


def test_lag_is_dropped_not_accumulated() -> None:
    async def scenario() -> None:
        runner, fake = make(stop_after=3, tick_s=0.1)
        original = runner._tick  # noqa: SLF001

        def slow_tick(dt: float) -> StepResult:
            fake.now += 2.0  # un paso que "tarda" 2 s en un periodo de 0,1 s
            return original(dt)

        runner._tick = slow_tick  # type: ignore[method-assign,assignment]  # noqa: SLF001
        runner.start()
        await runner._task  # type: ignore[misc]  # noqa: SLF001
        assert runner.stats.overruns >= 1
        assert all(s >= 0.0 for s in fake.sleeps)  # nunca duerme negativo

    asyncio.run(scenario())


def test_pause_resume_and_reset() -> None:
    async def scenario() -> None:
        runner, fake = make(stop_after=3)
        runner.set_inputs({"m1.run_cmd": True})
        runner.start()
        await runner._task  # type: ignore[misc]  # noqa: SLF001
        assert runner.stats.steps == 3 and runner.engine.status == "paused"
        fake.stop_after = 6
        runner.resume()
        assert runner.is_running_loop
        await runner._task  # type: ignore[misc]  # noqa: SLF001
        assert runner.stats.steps == 6  # continúa donde estaba
        assert runner.last is not None and runner.last.time_s == pytest.approx(6 * 0.1)
        await runner.pause()  # pausar estando ya pausado

    with pytest.raises(SimulationError):  # pausar dos veces es un error de estado
        asyncio.run(scenario())

    async def reset_scenario() -> None:
        runner, _ = make(stop_after=3)
        runner.start()
        await runner._task  # type: ignore[misc]  # noqa: SLF001
        await runner.reset()
        assert runner.engine.status == "idle"
        assert runner.last is None and runner.stats.steps == 0

    asyncio.run(reset_scenario())


def test_manual_step_while_paused_or_idle_and_not_while_looping() -> None:
    async def scenario() -> None:
        runner, _ = make()
        runner.set_inputs({"m1.run_cmd": True})
        result = runner.step(1.0)  # desde idle
        assert result.time_s == pytest.approx(1.0) and runner.engine.status == "paused"
        assert runner.step(1.0).time_s == pytest.approx(2.0)
        runner.resume()
        with pytest.raises(SimulationError, match="en marcha"):
            runner.step(0.1)
        with pytest.raises(SimulationError, match="antes de cargar"):
            runner.load(Plant.model_validate(motor_plant()))
        await runner.shutdown()
        assert runner.engine.status == "paused"

    asyncio.run(scenario())


def test_invalid_inputs_are_rejected_immediately_without_effect() -> None:
    runner, _ = make()
    with pytest.raises(SimulationError):
        runner.set_inputs({"m1.run_cmd": 1.0})
    with pytest.raises(SimulationError):
        runner.set_inputs({"nada.run_cmd": True})
    runner.step(0.5)  # no hay entradas pendientes que fallen
    assert runner.stats.last_error is None


def test_events_are_kept_and_cleared_on_reload() -> None:
    runner, _ = make()
    runner.engine.set_actuator_supply(False)
    runner.set_inputs({"m1.run_cmd": True})
    runner.step(0.5)
    assert any(e.code == "supply_lost" for e in runner.events)
    runner.load(Plant.model_validate(motor_plant()))
    assert len(runner.events) == 0 and runner.last is None


def test_plc_bridge_commands_override_manual_and_feedback_is_written() -> None:
    runner, _ = make()
    plant = Plant.model_validate(motor_plant())
    mem = InMemoryPlc()
    items = [
        s7("m1.run_cmd", "BOOL", direction="plc_to_twin", byte_offset=0),
        s7("m1.run_fb", "BOOL", byte_offset=1, access="write_allowed"),
    ]
    mapping = MappingSet(mappings=[SignalMapping.model_validate(i) for i in items])
    runner.attach_bridge(MappingBridge(mapping, plant_signals(plant), mem, write_enabled=True))

    runner.set_inputs({"m1.run_cmd": False})  # manual: parado
    mem.write("M", None, 0, b"\x01")  # el PLC da marcha
    runner.step(1.0)
    assert runner.engine.get_state().speed["m1"] == 1.0  # manda el PLC
    assert mem.read("M", None, 1, 1) == b"\x01"  # run_fb escrito al PLC

    mem.write("M", None, 0, b"\x00")
    for _ in range(5):  # la rampa de parada tarda unos segundos
        runner.step(1.0)
    assert mem.read("M", None, 1, 1) == b"\x00"


def test_bridge_without_write_permission_never_writes() -> None:
    runner, _ = make()
    plant = Plant.model_validate(motor_plant())
    mem = InMemoryPlc()
    item = s7("m1.run_fb", "BOOL", byte_offset=1, access="write_allowed")
    mapping = MappingSet(mappings=[SignalMapping.model_validate(item)])
    runner.attach_bridge(MappingBridge(mapping, plant_signals(plant), mem))  # write_enabled=False
    runner.set_inputs({"m1.run_cmd": True})
    runner.step(1.0)
    assert mem.read("M", None, 1, 1) == b"\x00"
