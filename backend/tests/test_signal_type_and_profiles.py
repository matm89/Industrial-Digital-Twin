"""v0.13.0: tipo de señal analógica (4-20 mA / 0-10 V) y perfiles de entrada analógica."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.plant import Plant, plant_signals
from app.domain.sensors import SHORT_CIRCUIT_MA, Sensor, SensorState, step_sensor
from app.mapping.codec import decode
from app.mapping.models import S7_1500_PROFILE, AnalogProfile, MappingSet, SignalMapping
from app.mapping.validate import validate_mapping
from app.plc.bridge import MappingBridge
from app.plc.memory import InMemoryPlc
from app.sim.engine import EngineConfig, SimulationEngine
from tests.conftest import sensor, valve, water_tank
from tests.test_mapping import s7

DT = 0.1


def make(**over: Any) -> Sensor:
    return Sensor.model_validate(sensor("pt_1", "PT", "t1", range_max=1_000_000.0, **over))


def read(s: Sensor, value: float) -> Any:
    reading, _ = step_sensor(s, value, DT, SensorState())
    return reading


# --- sensor: señal eléctrica ------------------------------------------------------------
def test_default_signal_is_4_20ma() -> None:
    assert make().signal == "4-20mA"


@pytest.mark.parametrize(
    ("signal", "value", "electrical", "unit"),
    [
        ("4-20mA", 0.0, 4.0, "mA"),
        ("4-20mA", 500_000.0, 12.0, "mA"),
        ("4-20mA", 1_000_000.0, 20.0, "mA"),
        ("0-10V", 0.0, 0.0, "V"),
        ("0-10V", 250_000.0, 2.5, "V"),
        ("0-10V", 1_000_000.0, 10.0, "V"),
    ],
)
def test_electrical_value_follows_the_scale(
    signal: str, value: float, electrical: float, unit: str
) -> None:
    r = read(make(signal=signal), value)
    assert r.quality == "good"
    assert r.electrical == pytest.approx(electrical)
    assert r.electrical_unit == unit


def test_electrical_value_with_offset_scale_and_saturation() -> None:
    s = Sensor.model_validate(sensor("pt_1", "PT", "t1", range_min=100_000.0, range_max=500_000.0))
    assert read(s, 300_000.0).electrical == pytest.approx(12.0)
    assert read(s, 900_000.0).electrical == pytest.approx(20.0)  # saturado a la escala


def test_simulated_value_also_drives_the_electrical_signal() -> None:
    r = read(make(mode="simulated", simulated_value=750_000.0), 0.0)
    assert r.value == 750_000.0 and r.electrical == pytest.approx(16.0) and r.simulated


@pytest.mark.parametrize(("line", "current"), [("open_circuit", 0.0), ("short_circuit", None)])
def test_4_20ma_line_fault_is_detected(line: str, current: float | None) -> None:
    r = read(make(line_fault=line), 500_000.0)
    assert r.value is None and r.quality == "bad"
    assert r.line_state == line and r.diagnostic == line
    assert r.electrical == pytest.approx(SHORT_CIRCUIT_MA if current is None else current)
    assert r.electrical_unit == "mA"


@pytest.mark.parametrize(
    ("line", "diagnostic"),
    [("open_circuit", "line_open_undetected"), ("short_circuit", "line_short_undetected")],
)
def test_0_10v_line_fault_reads_as_a_good_zero(line: str, diagnostic: str) -> None:
    r = read(make(signal="0-10V", line_fault=line), 500_000.0)
    assert r.quality == "good" and r.value == 0.0  # el PLC ve el inicio de escala
    assert r.electrical == 0.0 and r.electrical_unit == "V"
    assert r.line_state == line and r.diagnostic == diagnostic


def test_0_10v_reading_follows_range_min_not_zero() -> None:
    s = Sensor.model_validate(
        sensor("pt_1", "PT", "t1", range_min=100_000.0, range_max=500_000.0, signal="0-10V")
    )
    r = read(s.model_copy(update={"line_fault": "open_circuit"}), 300_000.0)
    assert r.value == 100_000.0


def test_invalid_signal_type_is_refused() -> None:
    with pytest.raises(ValidationError):
        make(signal="0-20mA")


def test_engine_reports_line_faults_only_for_bad_readings() -> None:
    plant = Plant.model_validate(
        {
            "components": [water_tank("t1"), valve("v1", "water", actuation="on_off")],
            "connections": [{"id": "k1", "source": "t1.outlet", "target": "v1.inlet"}],
            "sensors": [
                sensor("lt_a", "LT", "t1", range_max=2.0, line_fault="open_circuit"),
                sensor(
                    "lt_b", "LT", "t1", range_max=2.0, signal="0-10V", line_fault="open_circuit"
                ),
                sensor("lt_c", "LT", "t1", range_max=2.0, line_fault="short_circuit"),
            ],
        }
    )
    eng = SimulationEngine(EngineConfig())
    eng.load_model(plant)
    eng.start()
    result = eng.step(DT)
    assert result.line_faults == {"lt_a": "open_circuit", "lt_c": "short_circuit"}
    assert result.signals["lt_b"] == 0.0


# --- perfiles ---------------------------------------------------------------------------
def test_new_mapping_brings_the_editable_s7_1500_profile() -> None:
    m = MappingSet()
    assert [p.id for p in m.analog_profiles] == ["s7-1500-ai"]
    prof = m.analog_profiles[0]
    assert (prof.plc_type, prof.raw_min, prof.raw_max) == ("INT", 0, 27648)
    assert prof.open_circuit_raw == 32767 and prof.short_circuit_raw == 32767
    prof.raw_max = 1  # cada mapping tiene su copia: no altera el ejemplo
    assert S7_1500_PROFILE.raw_max == 27648


@pytest.mark.parametrize(
    "over",
    [
        {"plc_type": "BOOL"},
        {"raw_max": 0},
        {"open_circuit_raw": 40000},
        {"short_circuit_raw": -40000},
        {"raw_max": 70000},
    ],
)
def test_invalid_profile(over: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AnalogProfile.model_validate({**S7_1500_PROFILE.model_dump(), **over})


def test_real_profile_accepts_any_finite_value() -> None:
    p = AnalogProfile(
        id="opc-real", name="OPC UA REAL", plc_type="REAL", raw_min=0, raw_max=10,
        open_circuit_raw=-1,
    )  # fmt: skip
    assert p.open_circuit_raw == -1


def lt(plc_type: str = "INT", **over: Any) -> dict[str, Any]:
    base = {"byte_offset": 10, "access": "write_allowed", "analog_profile": "s7-1500-ai"}
    return s7("lt_1", plc_type, **{**base, **over})


def plant(signal: str = "4-20mA") -> Plant:
    return Plant.model_validate(
        {
            "components": [water_tank("t1"), valve("v1", "water", actuation="on_off")],
            "connections": [{"id": "k1", "source": "t1.outlet", "target": "v1.inlet"}],
            "sensors": [sensor("lt_1", "LT", "t1", range_max=2.0, signal=signal)],
        }
    )


def mapping_with(*items: dict[str, Any], profiles: list[AnalogProfile] | None = None) -> MappingSet:
    data: dict[str, Any] = {"mappings": items}
    if profiles is not None:
        data["analog_profiles"] = [p.model_dump() for p in profiles]
    return MappingSet.model_validate(data)


def test_mapping_profile_rules() -> None:
    with pytest.raises(ValidationError, match="no existe el perfil"):
        mapping_with(lt(analog_profile="otro"))
    with pytest.raises(ValidationError, match="excluyentes"):
        SignalMapping.model_validate(
            lt(scaling={"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 27648})
        )
    with pytest.raises(ValidationError, match="es INT"):
        mapping_with(lt(plc_type="DINT"))
    with pytest.raises(ValidationError, match="duplicados"):
        mapping_with(profiles=[S7_1500_PROFILE, S7_1500_PROFILE])
    with pytest.raises(ValidationError, match="BOOL"):
        SignalMapping.model_validate(s7("v1.open_cmd", "BOOL", analog_profile="s7-1500-ai"))


def test_profile_counts_as_scaling_but_only_for_analog_sensors() -> None:
    ok = validate_mapping(mapping_with(lt()), plant_signals(plant()))
    assert not [i for i in ok.issues if i.severity == "error"]
    proportional = Plant.model_validate(
        {
            "components": [water_tank("t1"), valve("v2", "water")],
            "connections": [{"id": "k1", "source": "t1.outlet", "target": "v2.inlet"}],
        }
    )
    order = s7("v2.position_sp", "INT", direction="plc_to_twin", analog_profile="s7-1500-ai")
    report = validate_mapping(mapping_with(order), plant_signals(proportional))
    errs = {i.code for i in report.issues if i.severity == "error"}
    assert errs == {"profile_needs_analog_sensor"}


def bridge(mapping: MappingSet, signal: str = "4-20mA") -> tuple[MappingBridge, InMemoryPlc]:
    mem = InMemoryPlc()
    return MappingBridge(mapping, plant_signals(plant(signal)), mem, write_enabled=True), mem


def int_at(mem: InMemoryPlc, offset: int = 10) -> float:
    return decode("INT", mem.read("M", None, offset, 2))


def test_profile_scales_from_the_sensor_range() -> None:
    b, mem = bridge(mapping_with(lt()))
    assert b.write_feedback({"lt_1": 1.0}).written == ["lt_1"]
    assert int_at(mem) == 13824


@pytest.mark.parametrize(("fault", "raw"), [("open_circuit", 32000), ("short_circuit", 31000)])
def test_profile_fault_values_are_written_for_line_faults(fault: str, raw: int) -> None:
    prof = S7_1500_PROFILE.model_copy(
        update={"open_circuit_raw": 32000, "short_circuit_raw": 31000}
    )
    b, mem = bridge(mapping_with(lt(), profiles=[prof]))
    assert b.write_feedback({"lt_1": None}, {"lt_1": fault}).written == ["lt_1"]
    assert int_at(mem) == raw


def test_signal_bad_raw_wins_over_the_profile() -> None:
    b, mem = bridge(mapping_with(lt(bad_raw=-1)))
    b.write_feedback({"lt_1": None}, {"lt_1": "open_circuit"})
    assert int_at(mem) == -1


def test_bad_value_without_line_fault_or_fault_value_writes_nothing() -> None:
    b, _ = bridge(mapping_with(lt()))
    assert [i.code for i in b.write_feedback({"lt_1": None}).skipped] == ["bad_quality"]
    prof = S7_1500_PROFILE.model_copy(update={"open_circuit_raw": None})
    b2, _ = bridge(mapping_with(lt(), profiles=[prof]))
    assert b2.write_feedback({"lt_1": None}, {"lt_1": "open_circuit"}).written == []


def test_changing_the_profile_changes_every_signal_that_uses_it() -> None:
    other = S7_1500_PROFILE.model_copy(update={"raw_max": 10000})
    b, mem = bridge(mapping_with(lt(), profiles=[other]))
    b.write_feedback({"lt_1": 2.0})
    assert int_at(mem) == 10000


# --- API --------------------------------------------------------------------------------
P = "/api/v1"


def setup_plant(client: TestClient) -> None:
    client.post(f"{P}/plant/components", json=water_tank("t1"))
    client.post(f"{P}/plant/components", json=valve("v1", "water", actuation="on_off"))
    client.post(
        f"{P}/plant/connections", json={"id": "k1", "source": "t1.outlet", "target": "v1.inlet"}
    )
    r = client.post(
        f"{P}/plant/sensors", json=sensor("lt_1", "LT", "t1", range_max=2.0, signal="0-10V")
    )
    assert r.status_code == 201, r.text


def test_api_signal_carries_scale_and_electrical_signal(client: TestClient) -> None:
    setup_plant(client)
    sig = {s["id"]: s for s in client.get(f"{P}/plant/signals").json()}["lt_1"]
    assert (sig["range_min"], sig["range_max"], sig["electrical_signal"]) == (0.0, 2.0, "0-10V")


def test_api_profiles_crud(client: TestClient) -> None:
    setup_plant(client)
    prof = {**S7_1500_PROFILE.model_dump(), "id": "openplc", "name": "OpenPLC", "raw_max": 65535}
    prof["plc_type"] = "UINT"
    r = client.put(f"{P}/mapping/analog-profiles/openplc", json=prof)
    assert r.status_code == 200, r.text
    assert [p["id"] for p in r.json()["mapping"]["analog_profiles"]] == ["s7-1500-ai", "openplc"]
    bad = client.put(f"{P}/mapping/analog-profiles/otro", json=prof)
    assert bad.json()["error"]["code"] == "id_mismatch"
    item = lt(plc_type="UINT", analog_profile="openplc")
    assert client.put(f"{P}/mapping/signals/lt_1", json=item).status_code == 200
    in_use = client.delete(f"{P}/mapping/analog-profiles/openplc")
    assert in_use.status_code == 409 and in_use.json()["error"]["code"] == "profile_in_use"
    assert client.delete(f"{P}/mapping/analog-profiles/s7-1500-ai").status_code == 204
    assert client.delete(f"{P}/mapping/analog-profiles/s7-1500-ai").status_code == 404


def test_api_refuses_signal_mapping_with_unknown_profile(client: TestClient) -> None:
    setup_plant(client)
    r = client.put(f"{P}/mapping/signals/lt_1", json=lt(analog_profile="nada"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "mapping_invalid"


def test_api_profile_type_change_must_match_its_signals(client: TestClient) -> None:
    setup_plant(client)
    assert client.put(f"{P}/mapping/signals/lt_1", json=lt()).status_code == 200
    prof = {**S7_1500_PROFILE.model_dump(), "plc_type": "DINT"}
    r = client.put(f"{P}/mapping/analog-profiles/s7-1500-ai", json=prof)
    assert r.status_code == 422
