"""Runner con el PLC: pérdida/recuperación de comunicación, eventos y política de estado seguro."""

from collections.abc import Mapping

from app.plc.bridge import BridgeIssue, ReadResult, Value, WriteResult
from tests.test_runner import make


class ScriptedPort:
    """Puerto de PLC simulado: devuelve lo que se le indique en cada lectura."""

    def __init__(self) -> None:
        self.values: dict[str, Value] = {"m1.run_cmd": True}
        self.lost: set[str] = set()
        self.written: list[Mapping[str, Value | None]] = []

    def read_commands(self) -> ReadResult:
        if self.lost:
            return ReadResult(
                issues=[BridgeIssue("opcua", "comm_lost", "sin enlace")], comm_lost=set(self.lost)
            )
        return ReadResult(values=dict(self.values))

    def write_feedback(
        self, values: Mapping[str, Value | None], line_faults: Mapping[str, str] | None = None
    ) -> WriteResult:
        self.written.append(dict(values))
        return WriteResult()


def codes(runner: object) -> list[str]:
    return [e.code for e in runner.events]  # type: ignore[attr-defined]


def test_hold_policy_keeps_the_last_commands_and_reports_the_loss() -> None:
    runner, _ = make()
    port = ScriptedPort()
    runner.attach_bridge(port)
    runner.step(1.0)
    assert runner.engine.get_state().speed["m1"] == 1.0  # arrancado por el PLC
    port.lost = {"opcua"}
    runner.step(1.0)
    runner.step(1.0)
    assert runner.engine.get_state().speed["m1"] == 1.0  # hold: sigue como estaba
    assert runner.stats.plc_comm_lost == ["opcua"]
    assert codes(runner).count("plc_comm_lost") == 1  # el evento sale una sola vez
    port.lost = set()
    runner.step(1.0)
    assert runner.stats.plc_comm_lost == []
    assert codes(runner).count("plc_comm_restored") == 1
    assert "supply_lost" not in codes(runner)


def test_safe_state_policy_drops_actuators_and_does_not_restart_by_itself() -> None:
    runner, _ = make()
    runner.comm_loss_policy = "safe_state"
    port = ScriptedPort()
    runner.attach_bridge(port)
    runner.step(1.0)
    assert runner.engine.get_state().speed["m1"] == 1.0
    port.lost = {"opcua"}
    runner.step(1.0)
    assert runner.engine.get_state().speed["m1"] == 0.0  # parada de golpe
    assert "supply_lost" in codes(runner)
    port.lost = set()
    runner.step(1.0)
    runner.step(1.0)
    assert runner.engine.get_state().speed["m1"] == 0.0  # el PLC aún da marcha: no rearranca
    port.values = {"m1.run_cmd": False}
    runner.step(1.0)
    port.values = {"m1.run_cmd": True}
    runner.step(1.0)
    assert runner.engine.get_state().speed["m1"] > 0.0  # soltar y dar marcha de nuevo


def test_two_transports_are_tracked_independently() -> None:
    runner, _ = make()
    port = ScriptedPort()
    runner.attach_bridge(port)
    port.lost = {"s7"}
    runner.step(1.0)
    port.lost = {"s7", "opcua"}
    runner.step(1.0)
    assert runner.stats.plc_comm_lost == ["opcua", "s7"]
    assert codes(runner).count("plc_comm_lost") == 2
    port.lost = {"opcua"}
    runner.step(1.0)
    assert codes(runner).count("plc_comm_restored") == 1


def test_detaching_or_reloading_resets_the_comm_state() -> None:
    runner, _ = make()
    runner.attach_bridge(ScriptedPort())
    port = ScriptedPort()
    port.lost = {"opcua"}
    runner.attach_bridge(port)
    runner.step(1.0)
    assert runner.stats.plc_comm_lost == ["opcua"]
    runner.attach_bridge(None)
    assert runner.stats.plc_comm_lost == []
    runner.attach_bridge(port)
    runner.step(1.0)
    assert codes(runner).count("plc_comm_lost") == 2  # tras desacoplar se vuelve a avisar


def test_detaching_during_a_safe_state_loss_restores_the_supply() -> None:
    runner, _ = make()
    runner.comm_loss_policy = "safe_state"
    port = ScriptedPort()
    runner.attach_bridge(port)
    runner.step(1.0)
    port.lost = {"opcua"}
    runner.step(1.0)
    assert runner.engine.get_state().speed["m1"] == 0.0
    runner.attach_bridge(None)  # el usuario desconecta: ya no hay PLC que mande parar
    runner.set_inputs({"m1.run_cmd": False})
    runner.step(1.0)
    runner.set_inputs({"m1.run_cmd": True})
    runner.step(1.0)
    assert runner.engine.get_state().speed["m1"] > 0.0


def test_plc_commands_are_reported_each_step() -> None:
    runner, _ = make()
    port = ScriptedPort()
    runner.attach_bridge(port)
    assert runner.stats.plc_commands == {}
    runner.step(1.0)
    assert runner.stats.plc_commands == {"m1.run_cmd": True}
    port.values = {"m1.run_cmd": False}
    runner.step(1.0)
    assert runner.stats.plc_commands == {"m1.run_cmd": False}
    port.lost = {"opcua"}
    runner.step(1.0)
    assert runner.stats.plc_commands == {"m1.run_cmd": False}  # la última leída
    runner.attach_bridge(None)
    assert runner.stats.plc_commands == {}


class WritePort(ScriptedPort):
    def write_feedback(
        self, values: Mapping[str, Value | None], line_faults: Mapping[str, str] | None = None
    ) -> WriteResult:
        return WriteResult(
            written=["m1.run_fb"],
            skipped=[BridgeIssue("m1.fault", "not_authorized", "")],
            issues=[BridgeIssue("m1.speed", "write_failed", "BadNotWritable")],
        )


def test_plc_writes_report_each_signal() -> None:
    runner, _ = make()
    runner.attach_bridge(WritePort())
    runner.step(1.0)
    assert runner.stats.plc_writes == {
        "m1.run_fb": {"status": "written", "message": ""},
        "m1.fault": {"status": "not_authorized", "message": ""},
        "m1.speed": {"status": "write_failed", "message": "BadNotWritable"},
    }
    runner.attach_bridge(None)
    assert runner.stats.plc_writes == {}
