from collections.abc import Sequence

import pytest
from pydantic import ValidationError

from app.domain.curves import SimulatedCurve
from app.domain.measurement import MeasurementBank
from app.domain.plant import Plant, validate_plant
from app.domain.sensors import Sensor, SensorState, step_sensor
from tests.conftest import gas_tank, sensor

RAMP = {"start_value": 100_000.0, "end_value": 500_000.0, "rate_per_s": 100_000.0}
TRIG = {"sensor_id": "trig", "operator": "above", "threshold": 500_000.0}
STOP = {"sensor_id": "trig", "operator": "below", "threshold": 200_000.0}


def curve_sensor(**curve_over: object) -> Sensor:
    return Sensor(**sensor("ramp", "PT", "h2_02", mode="curve", curve={**RAMP, **curve_over}))


def trig_sensor() -> Sensor:
    return Sensor(**sensor("trig", "PT", "h2_01"))


def drive(bank: MeasurementBank, pressures: Sequence[float | None]) -> list[float | None]:
    out = []
    for p in pressures:
        values = {} if p is None else {"h2_01": {"pressure": p}}
        out.append(bank.step(values, 1.0)["ramp"].value)
    return out


# --- configuración ----------------------------------------------------------------------
def test_mode_curve_requires_curve() -> None:
    with pytest.raises(ValidationError):
        Sensor(**sensor(mode="curve"))


def test_curve_values_must_be_within_range() -> None:
    with pytest.raises(ValidationError):
        curve_sensor(end_value=9_999_999.0)
    with pytest.raises(ValidationError):
        curve_sensor(start_value=-1.0)


def test_curve_cannot_trigger_on_itself() -> None:
    with pytest.raises(ValidationError):
        curve_sensor(start_when={**TRIG, "sensor_id": "ramp"})


def test_curve_kept_when_mode_is_process() -> None:
    s = Sensor(**sensor(curve=RAMP))
    assert s.mode == "process" and s.curve is not None


# --- step_sensor ------------------------------------------------------------------------
def test_step_sensor_uses_curve_value_and_flags() -> None:
    r, _ = step_sensor(curve_sensor(), None, 1.0, SensorState(), curve_value=250_000.0)
    assert r.value == 250_000.0 and r.simulated and r.diagnostic == "curve"


def test_step_sensor_curve_requires_value() -> None:
    with pytest.raises(ValueError):
        step_sensor(curve_sensor(), None, 1.0, SensorState())


def test_curve_value_clamped_to_range() -> None:
    r, _ = step_sensor(curve_sensor(), None, 1.0, SensorState(), curve_value=9e9)
    assert r.value == 1_200_000.0


def test_line_fault_beats_curve() -> None:
    s = Sensor(**{**curve_sensor().model_dump(), "line_fault": "open_circuit"})
    r, _ = step_sensor(s, None, 1.0, SensorState(), curve_value=250_000.0)
    assert r.value is None and r.quality == "bad"


# --- banco ------------------------------------------------------------------------------
def test_auto_start_ramp_without_process_value_and_hold() -> None:
    bank = MeasurementBank([curve_sensor()], seed=0)
    values = [bank.step({}, 1.0)["ramp"].value for _ in range(7)]
    assert values == pytest.approx([200e3, 300e3, 400e3, 500e3, 500e3, 500e3, 500e3])


def test_start_trigger_uses_previous_step_reading() -> None:
    bank = MeasurementBank([curve_sensor(start_when=TRIG), trig_sensor()], seed=0)
    out = drive(bank, [100_000.0, 600_000.0, 600_000.0, 600_000.0, 600_000.0])
    # el disparador supera el umbral en el paso 2, pero se lee en el paso 3
    assert out == pytest.approx([100e3, 100e3, 200e3, 300e3, 400e3])


def test_stop_trigger_holds_value() -> None:
    bank = MeasurementBank([curve_sensor(stop_when=STOP), trig_sensor()], seed=0)
    out = drive(bank, [300_000.0, 300_000.0, 100_000.0, 100_000.0, 100_000.0, 100_000.0])
    assert out == pytest.approx([200e3, 300e3, 400e3, 400e3, 400e3, 400e3])
    assert bank.curve_phase("ramp") == "stopped"


def test_bad_trigger_reading_counts_as_not_met() -> None:
    bank = MeasurementBank([curve_sensor(start_when=TRIG), trig_sensor()], seed=0)
    bank.set_line_fault("trig", "open_circuit")
    out = drive(bank, [600_000.0] * 4)
    assert out == pytest.approx([100e3] * 4)  # nunca arranca: el disparador está "ciego"


def test_missing_trigger_reading_counts_as_not_met() -> None:
    bank = MeasurementBank([curve_sensor(start_when=TRIG), trig_sensor()], seed=0)
    assert drive(bank, [None, None, None]) == pytest.approx([100e3] * 3)


def test_manual_start_and_stop() -> None:
    bank = MeasurementBank([curve_sensor(start_when=TRIG), trig_sensor()], seed=0)
    assert drive(bank, [100_000.0]) == pytest.approx([100e3])
    bank.start_curve("ramp")
    assert drive(bank, [100_000.0, 100_000.0]) == pytest.approx([200e3, 300e3])
    bank.stop_curve("ramp")
    assert drive(bank, [100_000.0, 100_000.0]) == pytest.approx([300e3, 300e3])
    assert bank.curve_phase("ramp") == "stopped"


def test_reset_curve_and_bank_reset() -> None:
    bank = MeasurementBank([curve_sensor()], seed=0)
    for _ in range(3):
        bank.step({}, 1.0)
    bank.reset_curve("ramp")
    assert bank.step({}, 1.0)["ramp"].value == pytest.approx(200e3)
    bank.reset()
    assert bank.step({}, 1.0)["ramp"].value == pytest.approx(200e3)


def test_set_curve_runtime_and_removal() -> None:
    bank = MeasurementBank([Sensor(**sensor("ramp", "PT", "h2_02"))], seed=0)
    bank.set_curve("ramp", SimulatedCurve(**RAMP))
    assert bank.step({}, 1.0)["ramp"].value == pytest.approx(200e3)
    assert bank.active_forcings().curves == {"ramp": "running"}
    bank.set_curve("ramp", None)
    assert bank.step({"h2_02": {"pressure": 321_000.0}}, 1.0)["ramp"].value == 321_000.0
    assert not bank.active_forcings().any


def test_curve_commands_require_curve_mode() -> None:
    bank = MeasurementBank([trig_sensor()], seed=0)
    for cmd in (bank.start_curve, bank.stop_curve, bank.reset_curve, bank.curve_phase):
        with pytest.raises(ValueError):
            cmd("trig")


def test_unknown_trigger_sensor_rejected_by_bank() -> None:
    with pytest.raises(ValueError):
        MeasurementBank([curve_sensor(start_when=TRIG)])
    bank = MeasurementBank([trig_sensor()])
    with pytest.raises(ValueError):
        bank.set_curve(
            "trig",
            SimulatedCurve.model_validate({**RAMP, "start_when": {**TRIG, "sensor_id": "nada"}}),
        )


def test_same_seed_same_curve_series() -> None:
    def series() -> list[float | None]:
        bank = MeasurementBank(
            [curve_sensor(on_end="bounce", start_when=TRIG), trig_sensor()], seed=4
        )
        return drive(bank, [100_000.0, *([600_000.0] * 13)])

    assert series() == series()


# --- validación de planta -----------------------------------------------------------------
def test_plant_flags_unknown_trigger_sensor_and_warns_on_curve() -> None:
    comps = [gas_tank("h2_02")]
    bad = Plant.model_validate(
        {"components": comps, "sensors": [curve_sensor(start_when=TRIG).model_dump()]}
    )
    assert "unknown_trigger_sensor" in {i.code for i in validate_plant(bad).issues}

    ok = Plant.model_validate(
        {
            "components": [gas_tank("h2_01"), gas_tank("h2_02")],
            "sensors": [curve_sensor(start_when=TRIG).model_dump(), trig_sensor().model_dump()],
        }
    )
    rep = validate_plant(ok)
    assert "unknown_trigger_sensor" not in {i.code for i in rep.issues}
    assert "sensor_curve" in {i.code for i in rep.issues if i.severity == "warning"}
