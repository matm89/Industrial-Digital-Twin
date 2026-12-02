import pytest
from pydantic import ValidationError

from app.domain.measurement import MeasurementBank
from app.domain.plant import Plant, validate_plant
from app.domain.sensors import Sensor, SensorState, step_sensor
from tests.conftest import gas_tank, sensor

VALUES = {"h2_01": {"pressure": 300_000.0}}


def make(**over: object) -> Sensor:
    return Sensor(**sensor(**over))


# --- valor simulado -------------------------------------------------------------------
def test_simulated_requires_value_within_range() -> None:
    with pytest.raises(ValidationError):
        make(mode="simulated")
    with pytest.raises(ValidationError):
        make(mode="simulated", simulated_value=2_000_000.0)
    with pytest.raises(ValidationError):
        make(simulated_value=-1.0)


def test_simulated_output_is_exact_and_ignores_process_noise_offset() -> None:
    s = make(mode="simulated", simulated_value=500_000.0, noise_std=1_000.0, offset=5_000.0)
    r, _ = step_sensor(s, 300_000.0, 0.1, SensorState(), noise_sample=2.0)
    assert r.value == 500_000.0 and r.simulated and r.diagnostic == "simulated"
    assert r.quality == "good"


def test_simulated_works_without_process_value() -> None:
    s = make(mode="simulated", simulated_value=123_456.0)
    r, _ = step_sensor(s, None, 0.1, SensorState())
    assert r.value == 123_456.0


def test_process_mode_requires_process_value() -> None:
    with pytest.raises(ValueError):
        step_sensor(make(), None, 0.1, SensorState())


def test_simulated_overrides_frozen() -> None:
    s = make(mode="simulated", simulated_value=400_000.0, fault="frozen")
    r, _ = step_sensor(s, 100.0, 0.1, SensorState(last=7.0))
    assert r.value == 400_000.0


def test_filter_keeps_tracking_process_during_override() -> None:
    s = make(mode="simulated", simulated_value=500_000.0, time_constant_s=1.0)
    _, st = step_sensor(s, 100_000.0, 0.1, SensorState())
    assert st.filtered == 100_000.0
    back, _ = step_sensor(make(time_constant_s=1.0), 100_000.0, 0.1, st)
    assert back.value == pytest.approx(100_000.0)  # vuelta suave, sin salto desde 0


def test_bank_simulated_holds_value_with_and_without_process() -> None:
    bank = MeasurementBank([make()], seed=0)
    bank.set_simulated("pt_101", 650_000.0)
    for values in (VALUES, {}):
        r = bank.step(values, 0.1)["pt_101"]
        assert r.value == 650_000.0 and r.simulated
    bank.set_simulated("pt_101", None)
    assert bank.step(VALUES, 0.1)["pt_101"].value == 300_000.0


def test_bank_set_simulated_out_of_range_rejected() -> None:
    bank = MeasurementBank([make()], seed=0)
    with pytest.raises(ValidationError):
        bank.set_simulated("pt_101", 9e9)
    with pytest.raises(KeyError):
        bank.set_simulated("nada", 1.0)


# --- fallo de línea -------------------------------------------------------------------
@pytest.mark.parametrize("fault", ["open_circuit", "short_circuit"])
def test_line_fault_gives_bad_without_value(fault: str) -> None:
    r, _ = step_sensor(make(line_fault=fault), 100.0, 0.1, SensorState())
    assert r.value is None and r.quality == "bad"
    assert r.line_state == fault and r.diagnostic == fault


def test_line_fault_beats_simulated_value() -> None:
    s = make(mode="simulated", simulated_value=1.0, line_fault="open_circuit")
    r, _ = step_sensor(s, None, 0.1, SensorState())
    assert r.value is None and r.quality == "bad" and r.simulated


def test_line_fault_keeps_transmitter_state_running() -> None:
    s = make(line_fault="open_circuit", time_constant_s=1.0)
    _, st = step_sensor(s, 100.0, 0.1, SensorState())
    assert st.filtered == 100.0 and st.elapsed_s == pytest.approx(0.1)


def test_intermittent_is_periodic_and_deterministic() -> None:
    s = make(line_fault="intermittent", intermittent_period_s=10.0, intermittent_open_fraction=0.3)
    st, states = SensorState(), []
    for _ in range(100):  # 10 s a 0,1 s
        r, st = step_sensor(s, 100.0, 0.1, st)
        states.append(r.line_state)
    assert states.count("open_circuit") == pytest.approx(30, abs=1)
    assert states[:69].count("open_circuit") == 0  # abierta al final del periodo
    again = []
    st = SensorState()
    for _ in range(100):
        r, st = step_sensor(s, 100.0, 0.1, st)
        again.append(r.line_state)
    assert again == states


def test_intermittent_extremes() -> None:
    never = make(line_fault="intermittent", intermittent_open_fraction=0.0)
    always = make(line_fault="intermittent", intermittent_open_fraction=1.0)
    assert step_sensor(never, 1.0, 0.1, SensorState())[0].line_state == "ok"
    assert step_sensor(always, 1.0, 0.1, SensorState())[0].line_state == "open_circuit"


def test_bank_line_fault_injection_and_recovery() -> None:
    bank = MeasurementBank([make()], seed=0)
    assert bank.step(VALUES, 0.1)["pt_101"].quality == "good"
    bank.set_line_fault("pt_101", "short_circuit")
    r = bank.step(VALUES, 0.1)["pt_101"]
    assert r.quality == "bad" and r.value is None and r.line_state == "short_circuit"
    bank.set_line_fault("pt_101", "none")
    assert bank.step(VALUES, 0.1)["pt_101"].value == 300_000.0


# --- visibilidad de los forzados --------------------------------------------------------
def test_active_forcings_reports_everything() -> None:
    a, b, c = make(), make(id="pt_102"), make(id="pt_103")
    bank = MeasurementBank([a, b, c], seed=0)
    assert not bank.active_forcings().any
    bank.set_simulated("pt_101", 1.0)
    bank.set_fault("pt_102", "frozen")
    bank.set_line_fault("pt_103", "open_circuit")
    f = bank.active_forcings()
    assert f.any
    assert f.simulated == {"pt_101": 1.0}
    assert f.transmitter_faults == {"pt_102": "frozen"}
    assert f.line_faults == {"pt_103": "open_circuit"}


def test_validation_warns_about_forced_sensors_but_stays_valid() -> None:
    p = Plant.model_validate(
        {
            "components": [gas_tank("h2_01")],
            "sensors": [
                sensor("a1", mode="simulated", simulated_value=1.0),
                sensor("a2", fault="frozen"),
                sensor("a3", line_fault="open_circuit"),
            ],
        }
    )
    rep = validate_plant(p)
    codes = {i.code for i in rep.issues if i.severity == "warning"}
    assert {"sensor_simulated", "sensor_fault_active", "sensor_line_fault_active"} <= codes
