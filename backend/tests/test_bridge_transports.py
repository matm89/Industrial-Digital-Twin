"""Puente multi-transporte: OPC UA por nodos, corte por transporte y transporte no disponible."""

from typing import Any

import pytest

from app.domain.plant import Plant, plant_signals
from app.mapping.models import MappingSet, SignalMapping
from app.plc.bridge import MappingBridge
from app.plc.memory import InMemoryNodes, InMemoryPlc, PlcCommError, PlcMemoryError
from tests.conftest import sensor, valve, water_tank
from tests.test_mapping import s7

SCALE = {"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 27648}
OPEN = "ns=2;s=Valve.Open"
SETPOINT = "ns=2;s=Valve.Position"
LEVEL = "ns=2;s=Tank.Level"
ZSO = "ns=2;s=Valve.Zso"


def plant() -> Plant:
    """v1 on/off (open_cmd, zso, zsc), v2 modulante (position_sp) y lt_1 (nivel de t1)."""
    return Plant.model_validate(
        {
            "components": [
                water_tank("t1"),
                water_tank("t2"),
                valve("v1", "water", actuation="on_off"),
                valve("v2", "water"),
            ],
            "connections": [
                {"id": "k1", "source": "t1.outlet", "target": "v1.inlet"},
                {"id": "k2", "source": "t2.outlet", "target": "v2.inlet"},
            ],
            "sensors": [sensor("lt_1", "LT", "t1", range_max=2.0)],
        }
    )


def node(signal_id: str, plc_type: str, node_id: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "signal_id": signal_id,
        "transport": "opcua",
        "direction": "twin_to_plc",
        "plc_type": plc_type,
        "node_id": node_id,
    }
    return {**base, **over}


def command(signal_id: str, plc_type: str, node_id: str, **over: Any) -> dict[str, Any]:
    return node(signal_id, plc_type, node_id, direction="plc_to_twin", **over)


def bridge_of(
    *items: dict[str, Any],
    nodes: Any = None,
    memory: Any = None,
    write_enabled: bool = False,
) -> MappingBridge:
    mapping = MappingSet(mappings=[SignalMapping.model_validate(i) for i in items])
    return MappingBridge(
        mapping, plant_signals(plant()), memory, nodes=nodes, write_enabled=write_enabled
    )


class FailingNodes:
    """Nodos sin comunicación; cuenta los intentos."""

    def __init__(self) -> None:
        self.calls = 0

    def read(self, node_id: str) -> bool | int | float:
        self.calls += 1
        raise PlcCommError("sin enlace")

    def write(self, node_id: str, plc_type: str, value: bool | int | float) -> None:
        self.calls += 1
        raise PlcCommError("sin enlace")


def test_in_memory_nodes() -> None:
    nodes = InMemoryNodes({"a": 1.5})
    assert nodes.read("a") == 1.5
    nodes.write("a", "REAL", 2.0)
    assert nodes.read("a") == 2.0
    with pytest.raises(PlcMemoryError):
        nodes.read("b")
    with pytest.raises(PlcMemoryError):
        nodes.write("b", "REAL", 1.0)


def test_opcua_reads_bool_with_polarity_and_rejects_non_boolean() -> None:
    nodes = InMemoryNodes({OPEN: True})
    item = command("v1.open_cmd", "BOOL", OPEN)
    assert bridge_of(item, nodes=nodes).read_commands().values == {"v1.open_cmd": True}
    inverted = bridge_of({**item, "invert": True}, nodes=nodes)
    assert inverted.read_commands().values == {"v1.open_cmd": False}
    nodes.values[OPEN] = 1  # un 0/1 entero también vale
    assert bridge_of(item, nodes=nodes).read_commands().values == {"v1.open_cmd": True}
    nodes.values[OPEN] = 3.7
    result = bridge_of(item, nodes=nodes).read_commands()
    assert result.values == {} and [i.code for i in result.issues] == ["read_failed"]


def test_opcua_reads_scaled_analog_and_flags_bad_nodes() -> None:
    item = command(
        "v2.position_sp",
        "INT",
        SETPOINT,
        scaling={"si_min": 0, "si_max": 1, "raw_min": 0, "raw_max": 27648},
    )
    nodes = InMemoryNodes({SETPOINT: True})
    bridge = bridge_of(item, nodes=nodes)
    # nodo booleano para un mapping numérico: falla esa señal, no el enlace
    assert [i.code for i in bridge.read_commands().issues] == ["read_failed"]
    nodes.values[SETPOINT] = 13824
    assert bridge.read_commands().values["v2.position_sp"] == pytest.approx(0.5)
    nodes.values[SETPOINT] = float("nan")
    assert [i.code for i in bridge.read_commands().issues] == ["read_failed"]
    missing = bridge_of(item, nodes=InMemoryNodes())
    assert [i.code for i in missing.read_commands().issues] == ["read_failed"]


def test_opcua_write_policy_scaling_and_bad_quality() -> None:
    nodes = InMemoryNodes({LEVEL: 0.0})
    item = node("lt_1", "REAL", LEVEL, access="write_allowed")
    off = bridge_of(item, nodes=nodes)  # escritura desactivada en el puente
    assert [s.code for s in off.write_feedback({"lt_1": 1.0}).skipped] == ["writes_disabled"]
    assert nodes.values[LEVEL] == 0.0

    ro = bridge_of({**item, "access": "read_only"}, nodes=nodes, write_enabled=True)
    assert [s.code for s in ro.write_feedback({"lt_1": 1.0}).skipped] == ["not_authorized"]

    bridge = bridge_of(item, nodes=nodes, write_enabled=True)
    assert bridge.write_feedback({"lt_1": 1.25}).written == ["lt_1"]
    assert nodes.values[LEVEL] == 1.25
    bad = bridge.write_feedback({"lt_1": None})  # nunca se reutiliza el valor anterior
    assert bad.written == [] and [s.code for s in bad.skipped] == ["bad_quality"]
    assert nodes.values[LEVEL] == 1.25
    with_bad = bridge_of({**item, "bad_raw": -1.0}, nodes=nodes, write_enabled=True)
    assert with_bad.write_feedback({"lt_1": float("nan")}).written == ["lt_1"]
    assert nodes.values[LEVEL] == -1.0


def test_opcua_write_integer_is_scaled_and_range_checked() -> None:
    nodes = InMemoryNodes({LEVEL: 0})
    item = node("lt_1", "INT", LEVEL, access="write_allowed", scaling={**SCALE, "clamp": False})
    bridge = bridge_of(item, nodes=nodes, write_enabled=True)
    assert bridge.write_feedback({"lt_1": 1.0}).written == ["lt_1"]
    assert nodes.values[LEVEL] == 13824
    result = bridge.write_feedback({"lt_1": 9.0})  # fuera de INT y sin saturar
    assert result.written == [] and [i.code for i in result.issues] == ["write_failed"]
    assert nodes.values[LEVEL] == 13824


def test_opcua_bool_write_with_polarity() -> None:
    nodes = InMemoryNodes({ZSO: False})
    item = node("v1.zso", "BOOL", ZSO, access="write_allowed", invert=True)
    bridge = bridge_of(item, nodes=nodes, write_enabled=True)
    assert bridge.write_feedback({"v1.zso": True}).written == ["v1.zso"]
    assert nodes.values[ZSO] is False  # NC: activo = 0
    assert bridge.write_feedback({"v1.zso": None}).skipped[0].code == "bad_quality"


def test_comm_loss_cuts_only_that_transport_for_the_rest_of_the_pass() -> None:
    failing = FailingNodes()
    memory = InMemoryPlc()
    memory.write("M", None, 0, b"\x01")
    items = [
        command("v2.position_sp", "REAL", SETPOINT),
        s7("v1.open_cmd", "BOOL", direction="plc_to_twin"),
    ]
    bridge = bridge_of(*items, nodes=failing, memory=memory)
    result = bridge.read_commands()
    assert failing.calls == 1
    assert result.comm_lost == {"opcua"}
    assert [i.code for i in result.issues] == ["comm_lost"]
    assert result.values == {"v1.open_cmd": True}  # el otro transporte sigue funcionando


def test_comm_loss_cuts_remaining_reads_of_the_same_transport() -> None:
    failing = FailingNodes()
    items = [
        command("v1.open_cmd", "BOOL", OPEN),
        command("v2.position_sp", "REAL", SETPOINT),
    ]
    result = bridge_of(*items, nodes=failing).read_commands()
    assert failing.calls == 1  # no espera un timeout por señal
    assert [i.code for i in result.issues] == ["comm_lost"]


def test_comm_loss_on_write_is_reported_once() -> None:
    failing = FailingNodes()
    items = [
        node("lt_1", "REAL", LEVEL, access="write_allowed"),
        node("v1.zso", "BOOL", ZSO, access="write_allowed"),
    ]
    bridge = bridge_of(*items, nodes=failing, write_enabled=True)
    result = bridge.write_feedback({"lt_1": 1.0, "v1.zso": True})
    assert failing.calls == 1
    assert result.comm_lost == {"opcua"} and [i.code for i in result.issues] == ["comm_lost"]
    assert result.written == []


def test_unavailable_transport_is_reported_once() -> None:
    bridge = bridge_of(
        command("v1.open_cmd", "BOOL", OPEN), s7("lt_1", byte_offset=4, access="write_allowed")
    )
    read = bridge.read_commands()
    assert [(i.signal_id, i.code) for i in read.issues] == [("opcua", "transport_unavailable")]
    bridge.write_enabled = True
    written = bridge.write_feedback({"lt_1": 1.0})
    assert [(i.signal_id, i.code) for i in written.issues] == [("s7", "transport_unavailable")]
    assert bridge.transports == {"opcua", "s7"}
