"""Parada de golpe o con rampa, compresor de aire con aspiración atmosférica y PT/PS en puertos."""

from typing import Any

import pytest

from app.domain.plant import Plant, validate_plant
from app.sim.engine import SimulationEngine
from tests.conftest import gas_tank, sensor
from tests.test_engine import DT, conn, engine, run
from tests.test_engine_machines import comp_plant, motor_plant
from tests.test_machines import comp_data

RUN = {"c1.run_cmd": True}


def ps(sid: str, kind: str, target: str, port: str, setpoint: float, **over: Any) -> dict[str, Any]:
    return {
        "id": sid,
        "name": "Presostato",
        "kind": kind,
        "target": target,
        "port": port,
        "setpoint": setpoint,
        **over,
    }


def air_plant(**over: Any) -> dict[str, Any]:
    return {
        "components": [
            comp_data("c1", gas="air", **over),
            gas_tank("a_out", "air", volume_m3=0.05, initial_pressure_pa=200_000.0),
        ],
        "connections": [conn("k2", "c1", "a_out")],
    }


# --- parada de golpe o con rampa ----------------------------------------------------------
def test_motor_stop_mode() -> None:
    for mode, expected in (("ramp", 0.5), ("immediate", 0.0)):
        eng = engine(motor_plant(accel_time_s=1.0, decel_time_s=4.0, stop_mode=mode))
        run(eng, 2.0, {"m1.run_cmd": True})
        assert eng.get_state().speed["m1"] == 1.0
        run(eng, 2.0, {"m1.run_cmd": False})
        assert eng.get_state().speed["m1"] == pytest.approx(expected)


def test_motor_stop_mode_default_is_ramp_and_setpoint_reduction_stays_ramped() -> None:
    plant = motor_plant(variable_speed=True, accel_time_s=1.0, decel_time_s=4.0)
    plant["components"][0]["stop_mode"] = "immediate"
    eng = engine(plant)
    run(eng, 2.0, {"m1.run_cmd": True, "m1.speed_sp": 1.0})
    run(eng, 1.0, {"m1.speed_sp": 0.2})  # bajar la consigna no es parar
    assert eng.get_state().speed["m1"] == pytest.approx(0.75)


def test_compressor_stop_mode_on_command_and_on_trip() -> None:
    for mode, expected in (("ramp", 0.5), ("immediate", 0.0)):
        eng = engine(
            comp_plant(comp_data("c1", accel_time_s=1.0, decel_time_s=4.0, stop_mode=mode))
        )
        run(eng, 2.0, RUN)
        run(eng, 2.0, {"c1.run_cmd": False})
        assert eng.get_state().speed["c1"] == pytest.approx(expected)

    # el disparo de seguridad también respeta el modo
    trip_plant = comp_plant(
        comp_data("c1", accel_time_s=1.0, decel_time_s=100.0, stop_mode="immediate"),
        discharge_p=999_000.0,
        discharge_volume=0.01,
    )
    eng = engine(trip_plant)
    r = run(eng, 6.0, RUN)
    assert r.signals["c1.fault"] is True
    assert eng.get_state().speed["c1"] == 0.0


# --- compresor de aire: aspira de la atmósfera ---------------------------------------------
def test_air_compressor_draws_from_atmosphere_and_conserves_mass() -> None:
    eng = engine(air_plant())
    moles0 = eng.get_state().gas_moles["a_out"]
    delivered_kg = 0.0
    for i in range(round(20.0 / DT)):
        r = eng.step(DT, RUN if i == 0 else None)
        delivered_kg += r.process["k2"]["mass_flow"] * DT
    gained_kg = (eng.get_state().gas_moles["a_out"] - moles0) * 0.028964
    assert delivered_kg > 0.0
    assert gained_kg == pytest.approx(
        delivered_kg, rel=5e-3
    )  # el caudal medido es el del último subpaso


def test_air_compressor_reports_ambient_suction_pressure() -> None:
    eng = engine(air_plant())
    r = run(eng, 1.0)
    assert r.process["c1"]["suction_pressure"] == pytest.approx(eng.config.ambient_pressure_pa)
    assert r.process["c1"]["discharge_pressure"] == pytest.approx(200_000.0)


def test_air_compressor_may_still_be_connected_to_a_tank() -> None:
    plant = air_plant()
    plant["components"].append(
        gas_tank("a_in", "air", volume_m3=1.0, initial_pressure_pa=300_000.0)
    )
    plant["connections"].append(conn("k1", "a_in", "c1"))
    eng = engine(plant)
    r = run(eng, 1.0)
    assert r.process["c1"]["suction_pressure"] == pytest.approx(300_000.0, rel=1e-3)


def test_air_compressor_low_suction_trip_uses_atmosphere() -> None:
    # disparo por aspiración baja por encima de la atmosférica: nunca arranca
    eng = engine(air_plant(min_suction_pressure_pa=150_000.0, max_discharge_pressure_pa=1e6))
    r = run(eng, 2.0, RUN)
    assert r.signals["c1.fault"] is True


# --- PT/PS en aspiración y descarga ---------------------------------------------------------
def booster_plant() -> dict[str, Any]:
    plant = comp_plant(discharge_p=200_000.0)
    plant["sensors"] = [
        sensor("pt_suc", "PT", "c1", port="suction", range_max=1_200_000.0),
        sensor("pt_dis", "PT", "c1", port="discharge", range_max=1_200_000.0),
    ]
    plant["digital_sensors"] = [
        ps("psl_suc", "PSL", "c1", "suction", 150_000.0),
        ps("psh_dis", "PSH", "c1", "discharge", 250_000.0),
    ]
    return plant


def test_booster_pt_and_ps_on_suction_and_discharge() -> None:
    eng = engine(booster_plant())
    r = run(eng, 1.0)
    assert r.analog["pt_suc"].value == pytest.approx(300_000.0, rel=1e-3)
    assert r.analog["pt_dis"].value == pytest.approx(200_000.0, rel=1e-3)
    assert r.digital["psl_suc"].value is False  # aspiración por encima del umbral de baja
    assert r.digital["psh_dis"].value is False
    r = run(eng, 60.0, RUN)
    pt_dis = r.analog["pt_dis"].value
    assert pt_dis is not None and pt_dis > 250_000.0
    assert r.digital["psh_dis"].value is True


def test_air_compressor_outlet_pt_and_ps() -> None:
    plant = air_plant()
    plant["sensors"] = [sensor("pt_out", "PT", "c1", port="discharge")]
    plant["digital_sensors"] = [ps("psh_out", "PSH", "c1", "discharge", 300_000.0)]
    eng = engine(plant)
    r = run(eng, 1.0)
    assert r.analog["pt_out"].value == pytest.approx(200_000.0, rel=1e-3)
    assert r.digital["psh_out"].value is False


# --- validación del puerto -----------------------------------------------------------------
def codes(plant: dict[str, Any]) -> set[str]:
    report = validate_plant(Plant.model_validate(plant))
    return {i.code for i in report.issues if i.severity == "error"}


def test_port_is_required_on_a_compressor_and_forbidden_elsewhere() -> None:
    plant = booster_plant()
    assert codes(plant) == set()
    plant["sensors"].append(sensor("pt_bad", "PT", "c1"))  # sin port en un compresor
    plant["sensors"].append(sensor("pt_bad2", "PT", "g_in", port="suction"))  # port en un depósito
    plant["digital_sensors"].append(ps("psh_bad", "PSH", "g_in", "suction", 250_000.0))
    assert codes(plant) == {"invalid_port"}
    report = validate_plant(Plant.model_validate(plant))
    bad = {i.path for i in report.issues if i.code == "invalid_port"}
    assert bad == {"sensors.pt_bad", "sensors.pt_bad2", "digital_sensors.psh_bad"}


def test_other_kinds_still_cannot_target_a_compressor() -> None:
    plant = booster_plant()
    plant["sensors"].append(sensor("tt_c", "TT", "c1", port="discharge"))
    assert "unsupported_variable" in codes(plant)


def test_operator_elements_reject_port() -> None:
    with pytest.raises(ValueError):
        Plant.model_validate(
            {
                "components": [],
                "digital_sensors": [
                    {"id": "pb_1", "name": "PB", "kind": "PB", "port": "suction"},
                ],
            }
        )


def test_engine_class_is_importable() -> None:
    assert SimulationEngine is not None and DT > 0
