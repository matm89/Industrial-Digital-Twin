import math

import pytest

from app.domain.components import GasTank, Valve, WaterTank
from app.domain.fluids import Gas, ideal_gas_moles, ideal_gas_pressure_pa
from app.domain.protections import (
    advance_valve_position,
    evaluate_gas_tank,
    evaluate_water_tank,
    fail_safe_target,
    valve_feedback,
)
from tests.conftest import gas_tank, valve, water_tank

TANK = WaterTank(**water_tank())
GAS = GasTank(**gas_tank())


def test_water_switches_midrange() -> None:
    s = evaluate_water_tank(TANK, 1.0)
    assert not any((s.lsll, s.lsl, s.lsh, s.lshh, s.overflow))


def test_water_switches_low_and_high() -> None:
    low = evaluate_water_tank(TANK, 0.1)
    assert low.lsll and low.lsl and not low.lsh
    high = evaluate_water_tank(TANK, 2.0)
    assert high.lsh and high.lshh and high.overflow and not high.lsl


def test_water_switch_exact_threshold() -> None:
    assert evaluate_water_tank(TANK, 1.6).lsh
    assert not evaluate_water_tank(TANK, 1.5999).lsh


def test_gas_protections_levels() -> None:
    assert not any(vars(evaluate_gas_tank(GAS, 300_000.0)).values())
    assert evaluate_gas_tank(GAS, 100_000.0).psl
    p = evaluate_gas_tank(GAS, 850_000.0)
    assert p.psh and not p.relief_open
    r = evaluate_gas_tank(GAS, 1_100_000.0)
    assert r.relief_open and not r.burst
    assert evaluate_gas_tank(GAS, 2_000_000.0).burst


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_non_finite_rejected(bad: float) -> None:
    with pytest.raises(ValueError):
        evaluate_water_tank(TANK, bad)
    with pytest.raises(ValueError):
        evaluate_gas_tank(GAS, bad)
    with pytest.raises(ValueError):
        valve_feedback(bad)


def test_valve_feedback() -> None:
    assert valve_feedback(0.0).zsc and not valve_feedback(0.0).zso
    assert valve_feedback(1.0).zso and not valve_feedback(1.0).zsc
    f = valve_feedback(0.5)
    assert not f.zsc and not f.zso


def test_fail_safe_targets() -> None:
    assert fail_safe_target(Valve(**valve(fail_position="closed"))) == 0.0
    assert fail_safe_target(Valve(**valve(fail_position="open"))) == 1.0
    assert fail_safe_target(Valve(**valve(fail_position="last"))) is None
    limited = Valve(**valve(fail_position="open", max_position=0.8))
    assert fail_safe_target(limited) == 0.8


def test_valve_rate_limited_and_monotonic() -> None:
    v = Valve(**valve(stroke_time_s=10.0))
    pos, history = 0.0, []
    for _ in range(5):
        pos = advance_valve_position(pos, 1.0, 1.0, v)
        history.append(pos)
    assert history == pytest.approx([0.1, 0.2, 0.3, 0.4, 0.5])
    assert advance_valve_position(0.95, 1.0, 1.0, v) == 1.0  # no sobrepasa


def test_valve_respects_stops() -> None:
    v = Valve(**valve(max_position=0.6))
    assert advance_valve_position(0.55, 1.0, 100.0, v) == 0.6


@pytest.mark.parametrize("dt", [0.0, -1.0, math.nan])
def test_valve_bad_dt(dt: float) -> None:
    with pytest.raises(ValueError):
        advance_valve_position(0.0, 1.0, dt, Valve(**valve()))


def test_ideal_gas_roundtrip() -> None:
    n = ideal_gas_moles(300_000.0, 0.2, 293.15)
    assert ideal_gas_pressure_pa(n, 0.2, 293.15) == pytest.approx(300_000.0)


def test_ideal_gas_known_value() -> None:
    # 1 mol a 273.15 K en 22.414 L ≈ 101325 Pa
    assert ideal_gas_pressure_pa(1.0, 0.022414, 273.15) == pytest.approx(101_325, rel=1e-3)


def test_ideal_gas_invalid() -> None:
    with pytest.raises(ValueError):
        ideal_gas_pressure_pa(-1.0, 1.0, 300.0)
    with pytest.raises(ValueError):
        ideal_gas_moles(1e5, 0.0, 300.0)


def test_molar_masses() -> None:
    assert Gas.H2.molar_mass_kg_per_mol < Gas.AIR.molar_mass_kg_per_mol / 10
