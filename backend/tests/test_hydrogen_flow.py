from typing import Any

import pytest

from app.domain.fluids import (
    Gas,
    mass_flow_to_normal_flow,
    normal_density_kg_per_m3,
    normal_flow_to_mass_flow,
)
from app.domain.plant import Plant, validate_plant
from tests.conftest import gas_tank, mft, sensor, valve, water_tank


def test_normal_density_hydrogen() -> None:
    assert normal_density_kg_per_m3(Gas.H2) == pytest.approx(0.0899, abs=1e-3)
    assert normal_density_kg_per_m3(Gas.AIR) == pytest.approx(1.292, abs=2e-3)


def test_one_kg_per_hour_is_about_11_nm3_per_hour() -> None:
    nm3_h = mass_flow_to_normal_flow(1 / 3600, Gas.H2) * 3600
    assert nm3_h == pytest.approx(11.12, abs=0.05)


def test_flow_conversion_roundtrip() -> None:
    kg_s = normal_flow_to_mass_flow(mass_flow_to_normal_flow(0.0005, Gas.H2), Gas.H2)
    assert kg_s == pytest.approx(0.0005)


def test_conversion_rejects_non_finite() -> None:
    with pytest.raises(ValueError):
        mass_flow_to_normal_flow(float("nan"), Gas.H2)


def plant(sensors: list[dict[str, Any]]) -> Plant:
    comps = [
        gas_tank("h2_a"),
        valve("v_h2", "h2"),
        gas_tank("h2_b"),
        water_tank("wt"),
        valve("v_w", "water"),
        water_tank("wt2"),
    ]
    conns = [
        {"id": "c_h2_1", "source": "h2_a.outlet", "target": "v_h2.inlet"},
        {"id": "c_h2_2", "source": "v_h2.outlet", "target": "h2_b.inlet"},
        {"id": "c_w_1", "source": "wt.outlet", "target": "v_w.inlet"},
        {"id": "c_w_2", "source": "v_w.outlet", "target": "wt2.inlet"},
    ]
    return Plant.model_validate({"components": comps, "connections": conns, "sensors": sensors})


def codes(p: Plant) -> set[str]:
    return {i.code for i in validate_plant(p).issues}


def test_mass_flow_ok_on_hydrogen_valve_and_connection() -> None:
    p = plant([mft("m1", "v_h2"), mft("m2", "c_h2_1")])
    assert validate_plant(p).valid


def test_mass_flow_rejected_on_water() -> None:
    assert "unsupported_fluid" in codes(plant([mft("m1", "v_w")]))
    assert "unsupported_fluid" in codes(plant([mft("m2", "c_w_1")]))


def test_volumetric_ft_rejected_on_hydrogen_but_ok_on_water() -> None:
    ft_h2 = sensor("ft1", "FT", "v_h2", range_min=0.0, range_max=0.01)
    ft_w = sensor("ft2", "FT", "c_w_1", range_min=0.0, range_max=0.01)
    assert "unsupported_fluid" in codes(plant([ft_h2]))
    assert validate_plant(plant([ft_w])).valid


def test_mft_unit_and_variable() -> None:
    from app.domain.sensors import Sensor

    s = Sensor(**mft())
    assert (s.variable, s.unit) == ("mass_flow", "kg/s")
