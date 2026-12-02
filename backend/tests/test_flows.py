import math

import pytest

from app.domain.flows import (
    ATMOSPHERIC_PRESSURE_PA,
    gas_valve_mass_flow_kg_s,
    linear_characteristic,
    water_bottom_pressure_pa,
    water_valve_flow_m3_s,
)
from app.domain.fluids import Gas, normal_density_kg_per_m3


def test_linear_characteristic_clamps() -> None:
    assert [linear_characteristic(x) for x in (-1.0, 0.0, 0.4, 1.0, 2.0)] == [0, 0, 0.4, 1, 1]


def test_water_bottom_pressure() -> None:
    assert water_bottom_pressure_pa(0.0) == ATMOSPHERIC_PRESSURE_PA
    assert water_bottom_pressure_pa(1.0) == pytest.approx(101_325 + 9806.65)
    with pytest.raises(ValueError):
        water_bottom_pressure_pa(-0.1)


def test_water_flow_matches_kv_definition() -> None:
    # Kv = 36 m³/h con ΔP = 1 bar → 36 m³/h = 0,01 m³/s
    assert water_valve_flow_m3_s(36.0, 1.0, 1e5) == pytest.approx(0.01)
    assert water_valve_flow_m3_s(36.0, 0.5, 1e5) == pytest.approx(0.005)
    assert water_valve_flow_m3_s(36.0, 1.0, 4e5) == pytest.approx(0.02)  # raíz cuadrada


def test_water_flow_is_signed_and_zero_when_closed_or_no_dp() -> None:
    assert water_valve_flow_m3_s(4.0, 1.0, -1e4) == -water_valve_flow_m3_s(4.0, 1.0, 1e4)
    assert water_valve_flow_m3_s(4.0, 0.0, 1e5) == 0.0
    assert water_valve_flow_m3_s(4.0, 1.0, 0.0) == 0.0


def test_water_flow_monotonic_in_opening() -> None:
    flows = [water_valve_flow_m3_s(4.0, o / 10, 5e4) for o in range(11)]
    assert all(a < b for a, b in zip(flows, flows[1:], strict=False))


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_water_flow_rejects_non_finite(bad: float) -> None:
    with pytest.raises(ValueError):
        water_valve_flow_m3_s(4.0, 1.0, bad)
    with pytest.raises(ValueError):
        water_valve_flow_m3_s(bad, 1.0, 1e5)


def test_gas_flow_subcritical_formula() -> None:
    # p1 = 2 bar, p2 = 1.5 bar, Kv = 4, aire, T = 293.15 K
    q_nm3_h = 514 * 4 * math.sqrt((2 - 1.5) * 1.5 / (1.0 * 293.15))
    expected = q_nm3_h / 3600 * normal_density_kg_per_m3(Gas.AIR)
    assert gas_valve_mass_flow_kg_s(Gas.AIR, 4.0, 1.0, 2e5, 1.5e5, 293.15) == pytest.approx(
        expected
    )


def test_gas_flow_choked_is_independent_of_downstream() -> None:
    a = gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, 8e5, 1e5, 293.15)
    b = gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, 8e5, 2e5, 293.15)
    assert a == pytest.approx(b)
    assert a > 0


def test_gas_flow_continuous_at_critical_ratio() -> None:
    p1 = 6e5
    below = gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, p1, p1 / 2 + 1.0, 293.15)
    above = gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, p1, p1 / 2 - 1.0, 293.15)
    assert below == pytest.approx(above, rel=1e-4)


def test_gas_flow_zero_cases_and_monotonic_in_opening() -> None:
    assert gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 0.0, 8e5, 1e5, 293.15) == 0.0
    assert gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, 3e5, 3e5, 293.15) == 0.0
    flows = [gas_valve_mass_flow_kg_s(Gas.H2, 4.0, o / 10, 8e5, 1e5, 293.15) for o in range(11)]
    assert all(a < b for a, b in zip(flows, flows[1:], strict=False))


def test_gas_flow_is_monotonic_in_pressure_drop() -> None:
    flows = [
        gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, 8e5, p, 293.15)
        for p in range(800_000, 0, -50_000)
    ]
    assert all(a <= b for a, b in zip(flows, flows[1:], strict=False))


def test_h2_flows_less_mass_than_air_same_conditions() -> None:
    h2 = gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, 3e5, 1e5, 293.15)
    air = gas_valve_mass_flow_kg_s(Gas.AIR, 4.0, 1.0, 3e5, 1e5, 293.15)
    assert 0 < h2 < air


def test_gas_flow_validates_inputs() -> None:
    with pytest.raises(ValueError):
        gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, 1e5, 2e5, 293.15)  # alta < baja
    with pytest.raises(ValueError):
        gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.5, 2e5, 1e5, 293.15)
    with pytest.raises(ValueError):
        gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, 2e5, 1e5, 0.0)
    with pytest.raises(ValueError):
        gas_valve_mass_flow_kg_s(Gas.H2, 4.0, 1.0, math.nan, 1e5, 293.15)
