"""Puente mapping ↔ memoria del PLC (con memoria simulada) y política de escritura."""

from typing import Any

import pytest

from app.domain.plant import Plant, plant_signals
from app.mapping.codec import decode, encode
from app.mapping.models import MappingSet, SignalMapping
from app.plc.bridge import MappingBridge
from app.plc.memory import InMemoryPlc, PlcMemoryError
from tests.conftest import valve, water_tank
from tests.test_mapping import plant, s7

SCALE = {"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 27648}


def build(*items: dict[str, Any], write_enabled: bool = False) -> tuple[MappingBridge, InMemoryPlc]:
    mem = InMemoryPlc()
    mapping = MappingSet(mappings=[SignalMapping.model_validate(i) for i in items])
    return MappingBridge(mapping, plant_signals(plant()), mem, write_enabled=write_enabled), mem


def cmd(**over: Any) -> dict[str, Any]:
    return s7("v1.open_cmd", "BOOL", direction="plc_to_twin", **over)


def lt(**over: Any) -> dict[str, Any]:
    base = {"byte_offset": 10, "access": "write_allowed", "scaling": SCALE}
    return s7("lt_1", "INT", **{**base, **over})


def test_memory_bounds_and_roundtrip() -> None:
    mem = InMemoryPlc(16)
    mem.write("M", None, 4, b"\x01\x02")
    assert mem.read("M", None, 4, 2) == b"\x01\x02"
    assert mem.read("DB", 1, 0, 2) == b"\x00\x00"  # DB aparte
    with pytest.raises(PlcMemoryError):
        mem.read("M", None, 15, 2)
    with pytest.raises(PlcMemoryError):
        mem.write("M", None, -1, b"\x00")
    with pytest.raises(ValueError):
        InMemoryPlc(0)


def test_invalid_mapping_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown_signal"):
        build(s7("no_existe"))


def test_reads_bool_command_with_polarity() -> None:
    bridge, mem = build(cmd(byte_offset=5, bit_offset=3))
    assert bridge.read_commands().values == {"v1.open_cmd": False}
    mem.write("M", None, 5, b"\x08")
    assert bridge.read_commands().values == {"v1.open_cmd": True}
    inverted, mem2 = build(cmd(byte_offset=5, bit_offset=3, invert=True))
    assert inverted.read_commands().values == {"v1.open_cmd": True}  # NC: 0 → activo
    mem2.write("M", None, 5, b"\x08")
    assert inverted.read_commands().values == {"v1.open_cmd": False}


def test_reads_scaled_analog_command_and_flags_saturation() -> None:
    proportional = Plant.model_validate(
        {
            "components": [water_tank("t1"), valve("v2", "water")],  # modulante: position_sp
            "connections": [{"id": "k1", "source": "t1.outlet", "target": "v2.inlet"}],
        }
    )
    item = s7(
        "v2.position_sp",
        "INT",
        direction="plc_to_twin",
        scaling={"si_min": 0, "si_max": 1, "raw_min": 0, "raw_max": 27648},
    )
    mem = InMemoryPlc()
    mapping = MappingSet(mappings=[SignalMapping.model_validate(item)])
    bridge = MappingBridge(mapping, plant_signals(proportional), mem)
    mem.write("M", None, 0, encode("INT", 13824))
    result = bridge.read_commands()
    assert result.values["v2.position_sp"] == pytest.approx(0.5)
    mem.write("M", None, 0, encode("INT", 30000))  # el PLC se sale de escala
    result = bridge.read_commands()
    assert result.values["v2.position_sp"] == 1.0
    assert [i.code for i in result.issues] == ["raw_out_of_range"]


def test_write_policy_needs_both_permissions() -> None:
    items = [lt(), s7("v1.zso", "BOOL", byte_offset=0, access="write_allowed")]
    bridge, mem = build(*items)  # write_enabled por defecto: False
    result = bridge.write_feedback({"lt_1": 1.0, "v1.zso": True})
    assert result.written == []
    assert {s.code for s in result.skipped} == {"writes_disabled"}
    assert mem.read("M", None, 10, 2) == b"\x00\x00"

    bridge, mem = build(lt(access="read_only"), write_enabled=True)
    result = bridge.write_feedback({"lt_1": 1.0})
    assert [s.code for s in result.skipped] == ["not_authorized"]
    assert mem.read("M", None, 10, 2) == b"\x00\x00"

    bridge, mem = build(*items, write_enabled=True)
    result = bridge.write_feedback({"lt_1": 1.0, "v1.zso": True})
    assert sorted(result.written) == ["lt_1", "v1.zso"]
    assert decode("INT", mem.read("M", None, 10, 2)) == 13824
    assert mem.read("M", None, 0, 1) == b"\x01"


def test_write_scales_and_saturates() -> None:
    bridge, mem = build(lt(), write_enabled=True)
    bridge.write_feedback({"lt_1": 5.0})  # fuera de escala: satura a 27648
    assert decode("INT", mem.read("M", None, 10, 2)) == 27648
    bridge.write_feedback({"lt_1": -3.0})
    assert decode("INT", mem.read("M", None, 10, 2)) == 0


def test_write_bool_keeps_neighbour_bits_and_polarity() -> None:
    bridge, mem = build(
        s7("v1.zso", "BOOL", byte_offset=2, bit_offset=1, access="write_allowed"),
        s7("v1.zsc", "BOOL", byte_offset=2, bit_offset=2, access="write_allowed", invert=True),
        write_enabled=True,
    )
    mem.write("M", None, 2, b"\x80")  # un bit ajeno ya activo
    bridge.write_feedback({"v1.zso": True, "v1.zsc": True})
    assert mem.read("M", None, 2, 1) == bytes([0x80 | 0b010])  # zsc invertido: bit a 0
    bridge.write_feedback({"v1.zso": False, "v1.zsc": False})
    assert mem.read("M", None, 2, 1) == bytes([0x80 | 0b100])


def test_bad_quality_never_reuses_old_values() -> None:
    bridge, mem = build(lt(), write_enabled=True)
    bridge.write_feedback({"lt_1": 1.0})
    old = mem.read("M", None, 10, 2)
    result = bridge.write_feedback({"lt_1": None})  # línea abierta
    assert [s.code for s in result.skipped] == ["bad_quality"]
    assert mem.read("M", None, 10, 2) == old  # sin bad_raw no se toca (y se informa)

    bridge, mem = build(lt(bad_raw=-1), write_enabled=True)
    result = bridge.write_feedback({"lt_1": float("nan")})
    assert result.written == ["lt_1"]
    assert decode("INT", mem.read("M", None, 10, 2)) == -1


def test_missing_value_and_errors_are_reported() -> None:
    bridge, _ = build(lt(), write_enabled=True)
    assert [s.code for s in bridge.write_feedback({}).skipped] == ["no_value"]

    bridge, _ = build(lt(byte_offset=2000), write_enabled=True)  # fuera de la memoria simulada
    result = bridge.write_feedback({"lt_1": 1.0})
    assert [i.code for i in result.issues] == ["write_failed"]

    unreadable, _ = build(cmd(byte_offset=5000, bit_offset=0))
    assert [i.code for i in unreadable.read_commands().issues] == ["read_failed"]


def test_disabled_and_opcua_mappings_are_ignored_by_the_s7_bridge() -> None:
    node = {
        "signal_id": "lt_1",
        "transport": "opcua",
        "direction": "twin_to_plc",
        "plc_type": "REAL",
        "node_id": "ns=3;s=x",
        "access": "write_allowed",
    }
    bridge, mem = build(node, cmd(byte_offset=0, enabled=False), write_enabled=True)
    assert bridge.write_feedback({"lt_1": 1.0}).written == []
    assert bridge.read_commands().values == {}
    assert mem.read("M", None, 0, 4) == encode("DWORD", 0)
