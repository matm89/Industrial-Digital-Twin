import math
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.components import Compressor, Motor
from app.domain.machines import (
    RUN_FEEDBACK_THRESHOLD,
    advance_motor,
    advance_speed,
    compressor_mass_flow,
    compressor_trip,
    motor_target_speed,
)
from app.domain.plant import Plant, validate_plant
from tests.conftest import gas_tank, sensor

P = "/api/v1/plant"


def motor_data(cid: str = "m_01", /, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "kind": "motor",
        "id": cid,
        "name": "Motor",
        "rated_power_w": 1500.0,
        "rated_speed_rpm": 1450.0,
        "accel_time_s": 2.0,
        "decel_time_s": 4.0,
    }
    return {**base, **over}


def comp_data(cid: str = "c_01", /, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "kind": "compressor",
        "id": cid,
        "name": "Compresor",
        "gas": "h2",
        "rated_mass_flow_kg_s": 0.001,
        "rated_power_w": 2000.0,
        "max_pressure_ratio": 10.0,
        "min_suction_pressure_pa": 100_000.0,
        "max_discharge_pressure_pa": 1_000_000.0,
        "accel_time_s": 2.0,
        "decel_time_s": 4.0,
    }
    return {**base, **over}


def motor(**over: Any) -> Motor:
    return Motor.model_validate(motor_data(**over))


def compressor(**over: Any) -> Compressor:
    return Compressor.model_validate(comp_data(**over))


# --- modelo ---------------------------------------------------------------------------------
def test_motor_validation() -> None:
    for bad in ({"rated_power_w": 0}, {"accel_time_s": -1}, {"min_speed_fraction": 1.0}):
        with pytest.raises(ValidationError):
            motor(**bad)
    with pytest.raises(ValidationError):
        Motor.model_validate({**motor_data(), "extra": 1})


def test_compressor_validation() -> None:
    with pytest.raises(ValidationError):
        compressor(max_pressure_ratio=1.0)
    with pytest.raises(ValidationError):
        compressor(min_suction_pressure_pa=2e6)


def test_motor_has_no_ports_or_fluid() -> None:
    m = motor()
    assert m.ports == ()
    with pytest.raises(ValueError):
        _ = m.fluid


def test_signals() -> None:
    fixed = {s.suffix: (s.direction, s.data_type) for s in motor().signal_specs()}
    assert fixed == {
        "run_cmd": ("command", "bool"),
        "run_fb": ("feedback", "bool"),
        "fault": ("feedback", "bool"),
    }
    vfd = {s.suffix for s in motor(variable_speed=True).signal_specs()}
    assert vfd == {"run_cmd", "speed_sp", "run_fb", "fault"}
    comp_signals = {s.suffix: s.direction for s in compressor().signal_specs()}
    assert comp_signals == {
        "run_cmd": "command",
        "rearm_cmd": "command",
        "reset_cmd": "command",
        "run_fb": "feedback",
        "fault": "feedback",
        "alarm": "feedback",
    }


# --- motor ----------------------------------------------------------------------------------
def test_target_speed() -> None:
    assert motor_target_speed(motor(), False) == 0.0
    assert motor_target_speed(motor(), True, 0.3) == 1.0  # velocidad fija ignora consigna
    vfd = motor(variable_speed=True, min_speed_fraction=0.2)
    assert motor_target_speed(vfd, True, 0.5) == 0.5
    assert motor_target_speed(vfd, True, 0.0) == 0.2
    assert motor_target_speed(vfd, True, 5.0) == 1.0
    assert motor_target_speed(vfd, True, None) == 1.0
    assert motor_target_speed(vfd, False, 0.5) == 0.0
    with pytest.raises(ValueError):
        motor_target_speed(vfd, True, math.nan)


def test_speed_ramps_up_and_down() -> None:
    m = motor()
    s = 0.0
    for _ in range(3):
        s = advance_motor(m, s, True, None, 0.5).speed
    assert s == pytest.approx(0.75)  # 1/2 por s
    st = advance_motor(m, s, True, None, 10.0)
    assert st.speed == 1.0 and st.run_fb
    down = advance_motor(m, 1.0, False, None, 1.0)
    assert down.speed == pytest.approx(0.75)  # 1/4 por s
    assert advance_motor(m, 0.1, False, None, 100.0) == advance_motor(m, 0.0, False, None, 1.0)


def test_run_feedback_threshold() -> None:
    m = motor(accel_time_s=1.0)
    assert not advance_motor(m, 0.0, True, None, RUN_FEEDBACK_THRESHOLD / 2).run_fb
    assert advance_motor(m, 0.0, True, None, RUN_FEEDBACK_THRESHOLD).run_fb


@pytest.mark.parametrize("dt", [0.0, -1.0, math.nan])
def test_advance_speed_bad_dt(dt: float) -> None:
    with pytest.raises(ValueError):
        advance_speed(1.0, 1.0, 0.0, 1.0, dt)


def test_vfd_follows_setpoint_changes() -> None:
    m = motor(variable_speed=True, accel_time_s=1.0, decel_time_s=1.0)
    speed = 0.0
    for sp in (0.6, 0.6, 0.6, 0.2, 0.2, 0.2):
        speed = advance_motor(m, speed, True, sp, 0.5).speed
    assert speed == pytest.approx(0.2)


# --- compresor ------------------------------------------------------------------------------
def test_mass_flow_curve() -> None:
    c = compressor()
    assert compressor_mass_flow(c, 1.0, 200_000, 200_000) == pytest.approx(0.001)
    assert compressor_mass_flow(c, 1.0, 200_000, 100_000) == pytest.approx(0.001)  # r<1 → r=1
    assert compressor_mass_flow(c, 0.5, 200_000, 200_000) == pytest.approx(0.0005)
    # r = 5.5 → derate = 1 - 4.5/9 = 0.5
    assert compressor_mass_flow(c, 1.0, 100_000, 550_000) == pytest.approx(0.0005)
    assert compressor_mass_flow(c, 1.0, 100_000, 1_000_000) == 0.0  # r = r_max
    assert compressor_mass_flow(c, 1.0, 100_000, 5_000_000) == 0.0
    assert compressor_mass_flow(c, 0.0, 200_000, 300_000) == 0.0
    assert compressor_mass_flow(c, 1.0, 0.0, 300_000) == 0.0


def test_mass_flow_monotonic_in_discharge() -> None:
    c = compressor()
    flows = [compressor_mass_flow(c, 1.0, 100_000, p) for p in range(100_000, 1_100_000, 50_000)]
    assert all(a >= b for a, b in zip(flows, flows[1:], strict=False))


def test_trip_reasons() -> None:
    c = compressor()
    assert compressor_trip(c, 200_000, 500_000) is None
    assert compressor_trip(c, 200_000, 1_000_000) == "high_discharge"
    assert compressor_trip(c, 99_999, 500_000) == "low_suction"
    assert compressor_trip(c, 99_999, 2_000_000) == "high_discharge"  # prioridad
    with pytest.raises(ValueError):
        compressor_trip(c, math.inf, 1.0)


# --- planta ---------------------------------------------------------------------------------
def codes(plant: dict[str, Any]) -> set[str]:
    return {i.code for i in validate_plant(Plant.model_validate(plant)).issues}


def test_motor_alone_is_not_orphan_but_compressor_is() -> None:
    assert "orphan_component" not in codes({"components": [motor_data()]})
    assert "orphan_component" in codes({"components": [comp_data()]})


def test_compressor_connects_gas_tanks_and_checks_fluid() -> None:
    plant: dict[str, Any] = {
        "components": [gas_tank("suc"), comp_data("c1"), gas_tank("dis")],
        "connections": [
            {"id": "k1", "source": "suc.outlet", "target": "c1.inlet"},
            {"id": "k2", "source": "c1.outlet", "target": "dis.inlet"},
        ],
    }
    assert not {c for c in codes(plant) if c != "id_conflict"} & {
        "fluid_mismatch",
        "orphan_component",
        "unknown_port",
    }
    plant["components"][1] = comp_data("c1", gas="air")
    assert "fluid_mismatch" in codes(plant)


def test_connecting_a_motor_is_unknown_port() -> None:
    plant = {
        "components": [motor_data("m1"), gas_tank("g1")],
        "connections": [{"id": "k1", "source": "g1.outlet", "target": "m1.inlet"}],
    }
    assert "unknown_port" in codes(plant)


def test_speed_sensor_targets_and_scale() -> None:
    ok = {
        "components": [motor_data("m1")],
        "sensors": [sensor("st1", "ST", "m1", range_min=0.0, range_max=1.0)],
    }
    assert not {c for c in codes(ok)} & {"unsupported_variable", "unknown_target"}
    bad = {
        "components": [gas_tank("g1")],
        "sensors": [sensor("st1", "ST", "g1", range_min=0.0, range_max=1.0)],
    }
    assert "unsupported_variable" in codes(bad)
    with pytest.raises(ValidationError):
        Plant.model_validate(
            {
                "components": [motor_data("m1")],
                "sensors": [sensor("st1", "ST", "m1", range_min=0.0, range_max=3000.0)],
            }
        )


def test_motor_and_compressor_from_template_via_api(client: TestClient) -> None:
    for tid, cid, over in (
        ("motor", "m_pump", {"variable_speed": True}),
        ("compressor", "c_h2", {"gas": "h2"}),
    ):
        body = {"template_id": tid, "id": cid, "overrides": over}
        r = client.post(f"{P}/components/from-template", json=body)
        assert r.status_code == 201, r.text
    ids = {s["id"] for s in client.get(f"{P}/signals").json()}
    assert {"m_pump.speed_sp", "m_pump.run_cmd", "c_h2.run_fb", "c_h2.fault"} <= ids
    assert {"c_h2.rearm_cmd", "c_h2.reset_cmd", "c_h2.alarm"} <= ids
