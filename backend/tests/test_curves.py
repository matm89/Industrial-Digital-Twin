import math

import pytest
from pydantic import ValidationError

from app.domain.curves import CurveCondition, CurveState, SimulatedCurve, step_curve


def curve(**over: object) -> SimulatedCurve:
    base: dict[str, object] = {"start_value": 0.0, "end_value": 10.0, "rate_per_s": 2.0}
    return SimulatedCurve.model_validate({**base, **over})


def run(
    c: SimulatedCurve,
    n: int,
    dt: float = 1.0,
    start: list[bool] | None = None,
    stop: list[bool] | None = None,
    state: CurveState | None = None,
) -> tuple[list[float], CurveState]:
    st, out = state or CurveState(), []
    for i in range(n):
        v, st = step_curve(
            c,
            dt,
            st,
            start[i] if start else False,
            stop[i] if stop else False,
        )
        out.append(v)
    return out, st


def test_invalid_curves() -> None:
    with pytest.raises(ValidationError):
        curve(end_value=0.0)
    with pytest.raises(ValidationError):
        curve(rate_per_s=0.0)
    with pytest.raises(ValidationError):
        curve(rate_per_s=-1.0)
    with pytest.raises(ValidationError):
        curve(on_end="loop")
    with pytest.raises(ValidationError):
        curve(rate_per_s=math.inf)


def test_duration() -> None:
    assert curve().duration_s == pytest.approx(5.0)


def test_auto_start_ramp_and_hold_at_end() -> None:
    values, st = run(curve(), 8)
    assert values == pytest.approx([2, 4, 6, 8, 10, 10, 10, 10])
    assert st.phase == "finished"


def test_descending_ramp() -> None:
    values, _ = run(curve(start_value=10.0, end_value=0.0), 3)
    assert values == pytest.approx([8, 6, 4])


def test_ramp_is_monotonic_and_bounded() -> None:
    values, _ = run(curve(), 50, dt=0.37)
    assert all(a <= b for a, b in zip(values, values[1:], strict=False))
    assert 0.0 <= min(values) and max(values) <= 10.0


def test_large_step_does_not_overshoot() -> None:
    values, _ = run(curve(), 1, dt=100.0)
    assert values == [10.0]


def test_restart_makes_sawtooth() -> None:
    values, _ = run(curve(on_end="restart"), 8)
    assert values == pytest.approx([2, 4, 6, 8, 0, 2, 4, 6])


def test_bounce_makes_triangle() -> None:
    values, _ = run(curve(on_end="bounce"), 12)
    assert values == pytest.approx([2, 4, 6, 8, 10, 8, 6, 4, 2, 0, 2, 4])


def test_waits_for_start_condition_edge() -> None:
    c = curve(start_when=CurveCondition(sensor_id="trig", operator="above", threshold=1.0))
    start = [False, False, True, True, True, True]
    values, st = run(c, 6, start=start)
    assert values == pytest.approx([0, 0, 2, 4, 6, 8])
    assert st.phase == "running"


def test_condition_already_true_at_first_step_starts() -> None:
    c = curve(start_when=CurveCondition(sensor_id="trig", operator="above", threshold=1.0))
    values, _ = run(c, 2, start=[True, True])
    assert values == pytest.approx([2, 4])


def test_no_retrigger_while_condition_stays_true_after_finishing() -> None:
    c = curve(start_when=CurveCondition(sensor_id="trig", operator="above", threshold=1.0))
    values, st = run(c, 9, start=[True] * 9)
    assert values[-1] == 10.0 and st.phase == "finished"


def test_new_start_edge_restarts_from_start_value() -> None:
    c = curve(start_when=CurveCondition(sensor_id="trig", operator="above", threshold=1.0))
    start = [True, True, True, True, True, True, False, True, True]
    values, _ = run(c, 9, start=start)
    assert values[5] == 10.0  # terminó
    assert values[7] == pytest.approx(2.0)  # reinicio desde el inicio


def test_stop_edge_holds_value() -> None:
    c = curve(stop_when=CurveCondition(sensor_id="x", operator="below", threshold=0.0))
    stop = [False, False, True, True, True]
    values, st = run(c, 5, stop=stop)
    assert values == pytest.approx([2, 4, 4, 4, 4])
    assert st.phase == "stopped"


def test_stop_reset_returns_to_start_value() -> None:
    c = curve(
        on_stop="reset", stop_when=CurveCondition(sensor_id="x", operator="below", threshold=0.0)
    )
    values, st = run(c, 4, stop=[False, False, True, True])
    assert values == pytest.approx([2, 4, 0, 0])
    assert st.phase == "stopped"


def test_stop_has_priority_over_start_in_same_step() -> None:
    c = curve(
        start_when=CurveCondition(sensor_id="a", operator="above", threshold=0.0),
        stop_when=CurveCondition(sensor_id="b", operator="above", threshold=0.0),
    )
    _, st = run(c, 3, start=[True, False, False], stop=[False, False, False])
    values, st2 = run(c, 1, start=[True], stop=[True], state=st)
    assert st2.phase == "stopped"
    assert values[0] == pytest.approx(run(c, 3, start=[True, False, False])[0][-1])


def test_start_edge_while_running_is_ignored() -> None:
    c = curve(start_when=CurveCondition(sensor_id="a", operator="above", threshold=0.0))
    values, _ = run(c, 5, start=[True, False, True, True, True])
    assert values == pytest.approx([2, 4, 6, 8, 10])


@pytest.mark.parametrize("dt", [0.0, -1.0, math.nan, math.inf])
def test_bad_dt(dt: float) -> None:
    with pytest.raises(ValueError):
        step_curve(curve(), dt, CurveState(), False, False)


def test_deterministic() -> None:
    a = run(curve(on_end="bounce"), 30, dt=0.3)
    b = run(curve(on_end="bounce"), 30, dt=0.3)
    assert a == b
