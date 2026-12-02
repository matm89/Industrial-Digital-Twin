import math

import pytest
from pydantic import ValidationError

from app.domain.sensors import KIND_INFO, Sensor, SensorState, step_sensor
from tests.conftest import sensor


def make(**over: object) -> Sensor:
    return Sensor(**sensor(**over))


def test_kind_info_units() -> None:
    assert {k: v.unit for k, v in KIND_INFO.items()} == {
        "LT": "m",
        "PT": "Pa",
        "TT": "K",
        "FT": "m3/s",
        "MFT": "kg/s",
        "ZT": "fraction",
        "PDT": "Pa",
        "ST": "fraction",
        "UT": "m",
        "AI": "",  # la unidad de AI la pone el usuario (unit_label)
    }
    s = make()
    assert (s.variable, s.unit) == ("pressure", "Pa")


@pytest.mark.parametrize(
    "over",
    [
        {"range_min": 5.0, "range_max": 5.0},
        {"kind": "LT", "range_min": -1.0, "range_max": 2.0},
        {"kind": "TT", "range_min": -10.0, "range_max": 400.0},
        {"kind": "ZT", "range_min": 0.0, "range_max": 1.5},
        {"noise_std": -0.1},
        {"time_constant_s": -1.0},
        {"range_max": math.inf},
        {"kind": "XT"},
        {"fault": "drifting"},
    ],
)
def test_sensor_invalid(over: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Sensor(**sensor(**over))


def test_passthrough_without_dynamics() -> None:
    r, st = step_sensor(make(), 300_000.0, 0.1, SensorState())
    assert r.value == 300_000.0 and r.quality == "good" and not r.saturated
    assert st.filtered == 300_000.0


def test_first_order_lag_63_percent() -> None:
    s = make(time_constant_s=10.0)
    r, _ = step_sensor(s, 1.0, 10.0, SensorState(filtered=0.0))
    assert r.value == pytest.approx(1 - math.exp(-1))


def test_lag_converges_monotonically() -> None:
    s = make(time_constant_s=5.0)
    st, prev = SensorState(filtered=0.0), 0.0
    for _ in range(100):
        r, st = step_sensor(s, 100.0, 0.5, st)
        assert r.value is not None and prev <= r.value <= 100.0
        prev = r.value
    assert prev == pytest.approx(100.0, rel=1e-3)


def test_offset_and_noise() -> None:
    s = make(offset=1_000.0, noise_std=200.0)
    r, _ = step_sensor(s, 300_000.0, 0.1, SensorState(), noise_sample=1.5)
    assert r.value == pytest.approx(300_000.0 + 1_000.0 + 300.0)


def test_saturation_flags_clipping() -> None:
    r, _ = step_sensor(make(), 2_000_000.0, 0.1, SensorState())
    assert r.value == 1_200_000.0 and r.saturated
    low, _ = step_sensor(make(), -5.0, 0.1, SensorState())
    assert low.value == 0.0 and low.saturated


def test_frozen_holds_value() -> None:
    s = make(fault="frozen")
    r1, st = step_sensor(s, 100.0, 0.1, SensorState())
    r2, st = step_sensor(s, 900.0, 0.1, st)
    assert r1.value == r2.value == 100.0
    assert r2.quality == "good" and r2.diagnostic == "frozen"


def test_frozen_released_when_fault_clears() -> None:
    _, st = step_sensor(make(fault="frozen"), 100.0, 0.1, SensorState())
    r, st = step_sensor(make(fault="none"), 900.0, 0.1, st)
    assert r.value == 900.0 and st.held is None


def test_bad_signal_has_no_value() -> None:
    r, _ = step_sensor(make(line_fault="open_circuit"), 100.0, 0.1, SensorState())
    assert (
        r.value is None
        and r.quality == "bad"
        and r.diagnostic == "open_circuit"
        and r.line_state == "open_circuit"
    )


def test_deterministic() -> None:
    s = make(time_constant_s=2.0, noise_std=10.0)
    a = step_sensor(s, 5.0, 0.1, SensorState(filtered=1.0), 0.3)
    b = step_sensor(s, 5.0, 0.1, SensorState(filtered=1.0), 0.3)
    assert a == b


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_non_finite_inputs(bad: float) -> None:
    with pytest.raises(ValueError):
        step_sensor(make(), bad, 0.1, SensorState())
    with pytest.raises(ValueError):
        step_sensor(make(), 1.0, 0.1, SensorState(), noise_sample=bad)


@pytest.mark.parametrize("dt", [0.0, -0.1, math.nan])
def test_bad_dt(dt: float) -> None:
    with pytest.raises(ValueError):
        step_sensor(make(), 1.0, dt, SensorState())


def test_freeze_retains_last_good_reading() -> None:
    _, st = step_sensor(make(), 100.0, 0.1, SensorState())
    r, st = step_sensor(make(fault="frozen"), 900.0, 0.1, st)
    assert r.value == 100.0 and r.diagnostic == "frozen"
    r2, _ = step_sensor(make(fault="frozen"), 500.0, 0.1, st)
    assert r2.value == 100.0
