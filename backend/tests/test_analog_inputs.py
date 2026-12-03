"""Tipo de señal analógica (4-20 mA / 0-10 V) y crudo/valores de fallo de cada entrada (v0.15.0)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.plant import Plant, plant_signals, validate_plant
from app.domain.sensors import SHORT_CIRCUIT_MA, Sensor, SensorState, step_sensor
from app.domain.sensors import plant_input as new_plant_input
from app.mapping.codec import decode
from app.mapping.models import AnalogInput, MappingSet, SignalMapping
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


# --- crudo y valores de fallo de cada entrada (analog_input) ----------------------------
S7 = {"raw_min": 0, "raw_max": 27648, "open_circuit_raw": 32767, "short_circuit_raw": 32767}


def lt(plc_type: str = "INT", **over: Any) -> dict[str, Any]:
    base = {"byte_offset": 10, "access": "write_allowed", "analog_input": S7}
    return s7("lt_1", plc_type, **{**base, **over})


def plant(signal: str = "4-20mA") -> Plant:
    return Plant.model_validate(
        {
            "components": [water_tank("t1"), valve("v1", "water", actuation="on_off")],
            "connections": [{"id": "k1", "source": "t1.outlet", "target": "v1.inlet"}],
            "sensors": [sensor("lt_1", "LT", "t1", range_max=2.0, signal=signal)],
        }
    )


def mapping_with(*items: dict[str, Any]) -> MappingSet:
    return MappingSet.model_validate({"mappings": items})


def test_new_mapping_has_no_profiles() -> None:
    assert "analog_profiles" not in MappingSet().model_dump()


@pytest.mark.parametrize(
    "over",
    [
        {"raw_max": 0},
        {"open_circuit_raw": 40000},
        {"short_circuit_raw": -40000},
        {"raw_max": 70000},
    ],
)
def test_analog_input_values_must_fit_the_plc_type(over: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(lt(analog_input={**S7, **over}))


def test_real_analog_input_accepts_any_finite_value() -> None:
    m = SignalMapping.model_validate(
        lt("REAL", analog_input={"raw_min": 0, "raw_max": 10, "open_circuit_raw": -1})
    )
    assert m.analog_input == AnalogInput(raw_min=0, raw_max=10, open_circuit_raw=-1)


def test_analog_input_rules() -> None:
    with pytest.raises(ValidationError, match="excluyentes"):
        SignalMapping.model_validate(
            lt(scaling={"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 27648})
        )
    with pytest.raises(ValidationError, match="BOOL"):
        SignalMapping.model_validate(s7("v1.open_cmd", "BOOL", analog_input=S7))
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(lt(analog_profile="s7-1500-ai"))  # ya no existe


def test_analog_input_counts_as_scaling_but_only_for_analog_inputs() -> None:
    ok = validate_mapping(mapping_with(lt()), plant_signals(plant()))
    assert not [i for i in ok.issues if i.severity == "error"]
    proportional = Plant.model_validate(
        {
            "components": [water_tank("t1"), valve("v2", "water")],
            "connections": [{"id": "k1", "source": "t1.outlet", "target": "v2.inlet"}],
        }
    )
    order = s7("v2.position_sp", "INT", direction="plc_to_twin", analog_input=S7)
    report = validate_mapping(mapping_with(order), plant_signals(proportional))
    errs = {i.code for i in report.issues if i.severity == "error"}
    assert errs == {"analog_input_needs_sensor"}


def bridge(mapping: MappingSet, signal: str = "4-20mA") -> tuple[MappingBridge, InMemoryPlc]:
    mem = InMemoryPlc()
    return MappingBridge(mapping, plant_signals(plant(signal)), mem, write_enabled=True), mem


def int_at(mem: InMemoryPlc, offset: int = 10) -> float:
    return decode("INT", mem.read("M", None, offset, 2))


def test_analog_input_scales_from_the_input_range() -> None:
    b, mem = bridge(mapping_with(lt()))
    assert b.write_feedback({"lt_1": 1.0}).written == ["lt_1"]
    assert int_at(mem) == 13824


@pytest.mark.parametrize(("fault", "raw"), [("open_circuit", 32000), ("short_circuit", 31000)])
def test_fault_values_are_written_for_line_faults(fault: str, raw: int) -> None:
    ai = {**S7, "open_circuit_raw": 32000, "short_circuit_raw": 31000}
    b, mem = bridge(mapping_with(lt(analog_input=ai)))
    assert b.write_feedback({"lt_1": None}, {"lt_1": fault}).written == ["lt_1"]
    assert int_at(mem) == raw


def test_signal_bad_raw_wins_over_the_fault_values() -> None:
    b, mem = bridge(mapping_with(lt(bad_raw=-1)))
    b.write_feedback({"lt_1": None}, {"lt_1": "open_circuit"})
    assert int_at(mem) == -1


def test_bad_value_without_line_fault_or_fault_value_writes_nothing() -> None:
    b, _ = bridge(mapping_with(lt()))
    assert [i.code for i in b.write_feedback({"lt_1": None}).skipped] == ["bad_quality"]
    b2, _ = bridge(mapping_with(lt(analog_input={**S7, "open_circuit_raw": None})))
    assert b2.write_feedback({"lt_1": None}, {"lt_1": "open_circuit"}).written == []


def test_scale_follows_the_input_when_its_range_changes() -> None:
    changed = plant().model_copy(deep=True)
    changed.sensors[0].range_max = 4.0
    mem = InMemoryPlc()
    b = MappingBridge(mapping_with(lt()), plant_signals(changed), mem, write_enabled=True)
    b.write_feedback({"lt_1": 2.0})
    assert int_at(mem) == 13824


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


def test_api_saves_analog_input_with_the_signal_mapping(client: TestClient) -> None:
    setup_plant(client)
    r = client.put(f"{P}/mapping/signals/lt_1", json=lt())
    assert r.status_code == 200, r.text
    saved = next(m for m in r.json()["mapping"]["mappings"] if m["signal_id"] == "lt_1")
    assert saved["analog_input"]["raw_max"] == 27648
    assert client.get(f"{P}/mapping/analog-profiles").status_code in (404, 405)


def test_api_refuses_analog_input_out_of_type_range(client: TestClient) -> None:
    setup_plant(client)
    r = client.put(f"{P}/mapping/signals/lt_1", json=lt(analog_input={**S7, "raw_max": 99999}))
    assert r.status_code == 422


# --- entrada analógica de planta: componente con valor de proceso simulado ---------------
def plant_input(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "03-PT-201",
        "name": "Presión de red",
        "kind": "PT",
        "range_min": 0.0,
        "range_max": 1_000_000.0,
        "mode": "simulated",
        "simulated_value": 600_000.0,
    }
    return {**base, **over}


def test_plant_input_needs_no_target_but_a_simulated_value() -> None:
    s = Sensor.model_validate(plant_input())
    assert s.target is None and s.unit == "Pa"
    with pytest.raises(ValidationError, match="valor de proceso simulado"):
        Sensor.model_validate(plant_input(mode="process", simulated_value=None))
    with pytest.raises(ValidationError, match="source_variable ni port"):
        Sensor.model_validate(plant_input(port="discharge"))
    with pytest.raises(ValidationError, match="UT exige target"):
        Sensor.model_validate(plant_input(kind="UT", range_max=2.0, simulated_value=1.0))


def test_plant_input_with_curve_is_valid() -> None:
    curve = {"start_value": 0.0, "end_value": 500_000.0, "rate_per_s": 10_000.0}
    s = Sensor.model_validate(plant_input(mode="curve", simulated_value=None, curve=curve))
    assert s.mode == "curve"


def test_plant_input_in_the_engine_signals_and_mapping() -> None:
    base = plant().model_dump()
    p = Plant.model_validate({**base, "sensors": [plant_input(signal="0-10V")]})
    issues = validate_plant(p).issues
    assert not [i for i in issues if i.severity == "error"]
    assert not [i for i in issues if i.code in ("sensor_simulated", "sensor_curve")]
    sig = {s.id: s for s in plant_signals(p)}["03-PT-201"]
    assert (sig.owner_id, sig.direction, sig.electrical_signal) == (
        "03-PT-201",
        "feedback",
        "0-10V",
    )
    eng = SimulationEngine(EngineConfig())
    eng.load_model(p)
    eng.start()
    r = eng.step(DT)
    assert r.signals["03-PT-201"] == 600_000.0
    assert r.analog["03-PT-201"].electrical == pytest.approx(6.0)
    mem = InMemoryPlc()
    item = s7("03-PT-201", "INT", byte_offset=10, access="write_allowed", analog_input=S7)
    b = MappingBridge(mapping_with(item), plant_signals(p), mem, write_enabled=True)
    b.write_feedback(r.signals)
    assert int_at(mem) == round(0.6 * 27648)


def test_api_plant_input_and_forcing_back_to_process_is_refused(client: TestClient) -> None:
    body = {**plant().model_dump(), "sensors": []}
    assert client.put(f"{P}/plant", json=body).status_code == 200
    assert client.post(f"{P}/plant/sensors", json=plant_input()).status_code == 201
    signals = {s["id"] for s in client.get(f"{P}/plant/signals").json()}
    assert "03-PT-201" in signals
    assert client.post(f"{P}/simulation/load").status_code == 200
    ok = client.put(
        f"{P}/simulation/forcings/analog/03-PT-201", json={"simulated_value": 700_000.0}
    )
    assert ok.status_code == 200
    back = client.put(f"{P}/simulation/forcings/analog/03-PT-201", json={"simulated_value": None})
    assert back.status_code == 422


# --- alta como los demás componentes: id, tipo y nombre ----------------------------------
def test_sensor_has_no_tag_field() -> None:
    with pytest.raises(ValidationError):
        Sensor.model_validate(plant_input(tag="PT-201"))


@pytest.mark.parametrize("kind", ["LT", "PT", "TT", "FT", "MFT", "ZT", "ST", "AI", "PDT"])
def test_new_plant_input_gets_the_default_scale_of_its_kind(kind: str) -> None:
    s = new_plant_input("03-X-1", kind)
    assert s.target is None and s.mode == "simulated" and s.simulated_value == s.range_min
    assert s.name == "03-X-1" and s.signal == "4-20mA"


def test_ut_cannot_be_a_plant_input() -> None:
    with pytest.raises(ValueError, match="necesita medir un equipo"):
        new_plant_input("03-UT-1", "UT")


def test_api_create_analog_input(client: TestClient) -> None:
    body = {**plant().model_dump(), "sensors": []}
    assert client.put(f"{P}/plant", json=body).status_code == 200
    kinds = client.get(f"{P}/plant/sensor-kinds").json()
    assert kinds["PT"]["plant_input"] is True and kinds["UT"]["plant_input"] is False
    assert kinds["PT"]["default_range"] == [0.0, 1_000_000.0]
    r = client.post(f"{P}/plant/analog-inputs", json={"id": "03-PT-1", "kind": "PT", "name": "Red"})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "Red" and r.json()["range_max"] == 1_000_000.0
    assert "03-PT-1" in {s["id"] for s in client.get(f"{P}/plant/signals").json()}
    dup = client.post(f"{P}/plant/analog-inputs", json={"id": "03-PT-1", "kind": "PT"})
    assert dup.status_code == 409
    comp = client.post(f"{P}/plant/analog-inputs", json={"id": "t1", "kind": "PT"})
    assert comp.json()["error"]["code"] == "component_exists"
    ut = client.post(f"{P}/plant/analog-inputs", json={"id": "03-UT-1", "kind": "UT"})
    assert ut.json()["error"]["code"] == "not_a_plant_input"
    bad = client.post(f"{P}/plant/analog-inputs", json={"id": "03-X-1", "kind": "XX"})
    assert bad.json()["error"]["code"] == "unknown_kind"
