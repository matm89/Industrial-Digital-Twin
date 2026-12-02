import pytest
from pydantic import ValidationError

from app.domain.components import GasTank, Valve, WaterTank
from app.domain.fluids import Fluid
from tests.conftest import gas_tank, valve, water_tank


def test_water_tank_valid() -> None:
    t = WaterTank(**water_tank())
    assert t.fluid is Fluid.WATER


@pytest.mark.parametrize(
    "over",
    [
        {"lsl_m": 0.05},  # lsl <= lsll
        {"lshh_m": 2.5},  # por encima de la altura
        {"initial_level_m": 3.0},
        {"cross_section_area_m2": 0},
        {"height_m": -1},
    ],
)
def test_water_tank_invalid(over: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        WaterTank(**water_tank(**over))


def test_gas_tank_h2_and_air_fluids() -> None:
    assert GasTank(**gas_tank(gas="h2")).fluid is Fluid.H2
    assert GasTank(**gas_tank("air_01", gas="air")).fluid is Fluid.AIR


@pytest.mark.parametrize(
    "over",
    [
        {"psh_pa": 100_000.0},  # psh <= psl
        {"relief_set_pa": 900_000.0},  # alivio por debajo de la presión de trabajo
        {"burst_pa": 1_100_000.0},  # rotura == alivio
        {"initial_pressure_pa": 1_500_000.0},
        {"gas": "co2"},
        {"temperature_k": 0},
    ],
)
def test_gas_tank_invalid(over: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        GasTank(**gas_tank(**over))


def test_valve_valid_and_alias() -> None:
    v = Valve(**valve(fluid="h2"))
    assert v.fluid is Fluid.H2


@pytest.mark.parametrize(
    "over",
    [
        {"min_position": 0.8, "max_position": 0.5},
        {"initial_position": 0.9, "max_position": 0.8},
        {"actuation": "on_off", "initial_position": 0.5},
        {"actuation": "on_off", "initial_position": 1.0, "max_position": 0.9},
        {"stroke_time_s": 0},
        {"fail_position": "half"},
    ],
)
def test_valve_invalid(over: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Valve(**valve(**over))


def test_extra_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        WaterTank(**water_tank(plc_tag="DB1.DBD0"))
