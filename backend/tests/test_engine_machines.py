import math
from typing import Any

import pytest

from app.domain.plant import Plant
from app.sim.engine import SimulationEngine, SimulationError, StepResult
from app.sim.topology import ModelError
from tests.conftest import gas_tank, sensor, valve
from tests.test_engine import DT, big_valve, conn, engine, run, total_h2_kg
from tests.test_machines import comp_data, motor_data


def comp_plant(
    comp: dict[str, Any] | None = None,
    discharge_volume: float = 0.05,
    discharge_p: float = 200_000.0,
    vent: bool = False,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    components = [
        gas_tank("g_in", "h2", volume_m3=1.0, initial_pressure_pa=300_000.0),
        comp or comp_data("c1"),
        gas_tank("g_out", "h2", volume_m3=discharge_volume, initial_pressure_pa=discharge_p),
    ]
    connections = [conn("k1", "g_in", "c1"), conn("k2", "c1", "g_out")]
    if vent:
        components.append(big_valve("v_vent", "h2", 4.0))
        connections.append(conn("k3", "g_out", "v_vent"))
    plant: dict[str, Any] = {"components": components, "connections": connections}
    plant.update(extra or {})
    return plant


# --- motor ------------------------------------------------------------------------------
def motor_plant(**over: Any) -> dict[str, Any]:
    return {"components": [motor_data("m1", **over)]}


def test_motor_ramps_up_and_down_with_feedback() -> None:
    eng = engine(motor_plant(accel_time_s=2.0, decel_time_s=4.0))
    r = eng.step(DT)
    assert r.signals["m1.run_fb"] is False and r.signals["m1.fault"] is False
    r = run(eng, 1.0, {"m1.run_cmd": True})
    assert eng.get_state().speed["m1"] == pytest.approx(0.5)
    assert r.signals["m1.run_fb"] is True
    run(eng, 3.0)
    assert eng.get_state().speed["m1"] == 1.0
    run(eng, 2.0, {"m1.run_cmd": False})
    assert eng.get_state().speed["m1"] == pytest.approx(0.5)
    r = run(eng, 4.0)
    assert eng.get_state().speed["m1"] == 0.0 and r.signals["m1.run_fb"] is False


def test_variable_speed_motor_follows_setpoint_and_speed_sensor() -> None:
    plant = motor_plant(
        variable_speed=True, min_speed_fraction=0.2, accel_time_s=1.0, decel_time_s=1.0
    )
    plant["sensors"] = [sensor("st1", "ST", "m1", range_min=0.0, range_max=1.0)]
    eng = engine(plant)
    r = run(eng, 3.0, {"m1.run_cmd": True, "m1.speed_sp": 0.6})
    assert r.process["m1"]["speed_fraction"] == pytest.approx(0.6)
    assert r.analog["st1"].value == pytest.approx(0.6)
    r = run(eng, 3.0, {"m1.speed_sp": 0.0})
    assert r.process["m1"]["speed_fraction"] == pytest.approx(0.2)  # mínimo con marcha


def test_fixed_speed_motor_has_no_speed_setpoint_input() -> None:
    with pytest.raises(SimulationError):
        engine(motor_plant()).step(DT, {"m1.speed_sp": 0.5})
    with pytest.raises(SimulationError):
        engine(motor_plant()).step(DT, {"m1.run_cmd": 1.0})


def test_motor_commands_persist_and_reset_stops_it() -> None:
    eng = engine(motor_plant(accel_time_s=1.0))
    run(eng, 2.0, {"m1.run_cmd": True})
    run(eng, 2.0)
    assert eng.get_state().speed["m1"] == 1.0
    eng.reset()
    assert eng.get_state().speed["m1"] == 0.0 and eng.get_state().commands["m1.run_cmd"] is False


# --- compresor: llenado ----------------------------------------------------------------------
def test_compressor_does_nothing_without_run_command() -> None:
    eng = engine(comp_plant())
    r = run(eng, 5.0)
    assert r.process["k1"]["mass_flow"] == 0.0 and r.process["g_out"]["pressure"] == 200_000.0
    assert r.signals["c1.run_fb"] is False and r.signals["c1.fault"] is False


def test_compressor_fills_the_tank_and_conserves_mass() -> None:
    eng = engine(comp_plant())
    start = total_h2_kg(eng)
    pressures, suction = [], []
    for i in range(300):
        r = eng.step(DT, {"c1.run_cmd": True} if i == 0 else None)
        pressures.append(r.process["g_out"]["pressure"])
        suction.append(r.process["g_in"]["pressure"])
    assert all(a <= b for a, b in zip(pressures, pressures[1:], strict=False))
    assert pressures[-1] > 250_000.0 and suction[-1] < suction[0]
    assert r.process["k1"]["mass_flow"] > 0 and r.process["k2"]["mass_flow"] > 0
    assert r.signals["c1.run_fb"] is True
    assert total_h2_kg(eng) == pytest.approx(start, rel=1e-12)


def test_compressor_mass_flow_matches_curve_at_full_speed() -> None:
    eng = engine(comp_plant())
    r = run(eng, 20.0, {"c1.run_cmd": True})
    ratio = r.process["g_out"]["pressure"] / r.process["g_in"]["pressure"]
    expected = 0.001 * (1 - (ratio - 1) / (10.0 - 1))  # caudal nominal de comp_data
    assert r.process["k1"]["mass_flow"] == pytest.approx(expected, rel=0.02)


def test_speed_sensor_and_flow_sensor_on_compressor() -> None:
    plant = comp_plant(
        extra={
            "sensors": [
                sensor("st1", "ST", "c1", range_min=0.0, range_max=1.0),
                sensor("mft1", "MFT", "k1", range_min=0.0, range_max=0.001),
            ]
        }
    )
    r = run(engine(plant), 10.0, {"c1.run_cmd": True})
    assert r.analog["st1"].value == pytest.approx(1.0)
    assert r.analog["mft1"].value == pytest.approx(r.process["k1"]["mass_flow"])


def test_plc_stops_the_compressor_at_the_pressure_switch() -> None:
    """Escenario hito 2: el PLC (simulado) para el compresor cuando salta el presostato alto."""
    eng = engine(comp_plant())
    run_cmd = True
    peak = 0.0
    for i in range(3000):
        r = eng.step(DT, {"c1.run_cmd": run_cmd} if i == 0 or not run_cmd else None)
        peak = max(peak, r.process["g_out"]["pressure"])
        if r.signals["g_out.psh"] is True and run_cmd:
            run_cmd = False  # lógica de parada en el PLC
    assert run_cmd is False
    state = eng.get_state()
    assert state.speed["c1"] == 0.0 and state.trip_reason["c1"] is None  # sin disparo de seguridad
    assert 800_000.0 <= peak < 850_000.0  # sobrepasa el presostato solo por la rampa de parada
    assert r.signals["g_out.psh"] is True and r.signals["c1.fault"] is False
    assert state.vented_kg["g_out"] == 0.0  # el alivio no llegó a abrir


# --- compresor: disparo autónomo, rearme y reset ----------------------------------------------
def tripped_engine(**comp_over: Any) -> tuple[SimulationEngine, list[Any]]:
    """Compresor que bombea sin parar hasta el disparo por descarga alta (1 MPa)."""
    eng = engine(comp_plant(comp_data("c1", **comp_over), vent=True))
    events: list[Any] = []
    for i in range(3000):
        r = eng.step(DT, {"c1.run_cmd": True} if i == 0 else None)
        events += r.events
        if r.signals["c1.fault"]:
            break
    assert r.signals["c1.fault"] is True
    run(eng, 5.0)  # deja que termine la rampa de parada (decel 4 s)
    return eng, events


def test_autonomous_trip_on_high_discharge_stops_the_machine() -> None:
    eng, events = tripped_engine()
    assert [e.code for e in events if e.code == "compressor_trip"] == ["compressor_trip"]
    state = eng.get_state()
    assert state.trip_reason["c1"] == "high_discharge"
    r = run(eng, 10.0)  # run_cmd sigue a 1, pero está disparado
    assert r.signals["c1.run_fb"] is False and eng.get_state().speed["c1"] == 0.0
    assert r.signals["c1.fault"] is True
    assert eng.get_state().vented_kg["g_out"] == 0.0  # no llegó al alivio (1,1 MPa)
    assert r.process["g_out"]["pressure"] < 1_100_000.0


def vent_below_trip(eng: SimulationEngine) -> StepResult:
    """El PLC abre el venteo hasta que la descarga baja de 900 kPa y lo cierra."""
    r = run(eng, 0.1, {"v_vent.open_cmd": True})
    for _ in range(3000):
        r = eng.step(DT)
        if r.process["g_out"]["pressure"] < 900_000.0:
            break
    return run(eng, 0.1, {"v_vent.open_cmd": False})


def test_trip_is_latched_and_run_or_reset_do_not_rearm() -> None:
    eng, _ = tripped_engine()
    r = vent_below_trip(eng)
    assert r.process["g_out"]["pressure"] < 1_000_000.0
    assert r.signals["c1.fault"] is True  # sigue enclavado
    r = run(eng, 1.0, {"c1.reset_cmd": True})
    assert r.signals["c1.fault"] is True  # el reset no rearma
    r = run(eng, 1.0, {"c1.run_cmd": False, "c1.reset_cmd": False})
    r = run(eng, 1.0, {"c1.run_cmd": True})
    assert r.signals["c1.fault"] is True and r.signals["c1.run_fb"] is False


def test_rearm_then_new_run_command_restarts() -> None:
    eng, _ = tripped_engine()
    vent_below_trip(eng)
    first = eng.step(DT, {"c1.rearm_cmd": True})
    assert first.signals["c1.fault"] is False
    assert [e.code for e in first.events] == ["compressor_rearmed"]
    r = run(eng, 3.0, {"c1.rearm_cmd": False})
    assert r.signals["c1.run_fb"] is False  # run_cmd sigue a 1: bloqueado hasta soltarlo
    run(eng, 1.0, {"c1.run_cmd": False})
    r = run(eng, 3.0, {"c1.run_cmd": True})
    assert r.signals["c1.run_fb"] is True and r.signals["c1.fault"] is False


def test_rearm_is_refused_while_the_condition_persists() -> None:
    eng, _ = tripped_engine()
    r = run(eng, 1.0, {"c1.rearm_cmd": True})  # sigue a ≥ 1 MPa
    assert r.signals["c1.fault"] is True


def test_compressor_without_rearm_uses_reset() -> None:
    eng, _ = tripped_engine(has_rearm=False)
    with pytest.raises(SimulationError):
        eng.step(DT, {"c1.rearm_cmd": True})  # la señal no existe
    vent_below_trip(eng)
    r = run(eng, 1.0, {"c1.reset_cmd": True})
    assert r.signals["c1.fault"] is False


def test_minor_alarm_does_not_stop_and_is_cleared_by_reset() -> None:
    eng = engine(comp_plant(comp_data("c1", max_discharge_alarm_pa=700_000.0), vent=True))
    alarm_seen = False
    for i in range(3000):
        r = eng.step(DT, {"c1.run_cmd": True} if i == 0 else None)
        if r.signals["c1.alarm"]:
            alarm_seen = True
            assert r.signals["c1.run_fb"] is True and r.signals["c1.fault"] is False
            assert any(e.code == "compressor_alarm" for e in r.events)
            break
    assert alarm_seen
    assert eng.get_state().alarms["c1"] == ["discharge_high"]
    run(eng, 5.0, {"c1.run_cmd": False})
    vent_below = run(eng, 0.1, {"v_vent.open_cmd": True})
    for _ in range(3000):
        vent_below = eng.step(DT)
        if vent_below.process["g_out"]["pressure"] < 700_000.0:
            break
    r = run(eng, 0.5, {"c1.reset_cmd": True})
    assert r.signals["c1.alarm"] is False and eng.get_state().alarms["c1"] == []


def test_low_suction_trip_and_availability_limit() -> None:
    plant = comp_plant(comp_data("c1"))
    plant["components"][0] = gas_tank("g_in", "h2", volume_m3=0.01, initial_pressure_pa=105_000.0)
    eng = engine(plant)
    start = total_h2_kg(eng)
    for i in range(400):
        r = eng.step(DT, {"c1.run_cmd": True} if i == 0 else None)
        assert eng.get_state().gas_moles["g_in"] >= 0.0
    assert eng.get_state().trip_reason["c1"] == "low_suction"
    assert r.signals["c1.fault"] is True
    assert total_h2_kg(eng) == pytest.approx(start, rel=1e-12)


def test_safety_state_in_snapshot_and_reset() -> None:
    eng, _ = tripped_engine()
    snap = eng.get_state()
    assert snap.trip_reason == {"c1": "high_discharge"} and snap.speed["c1"] == 0.0
    eng.reset()
    after = eng.get_state()
    assert after.trip_reason == {"c1": None} and after.speed == {"c1": 0.0}
    assert after.commands["c1.run_cmd"] is False


def test_compressor_runs_are_reproducible() -> None:
    def trace() -> list[float]:
        eng = engine(
            comp_plant(extra={"sensors": [sensor("pt", "PT", "g_out", noise_std=500.0)]}), seed=9
        )
        return [
            eng.step(DT, {"c1.run_cmd": True} if i == 0 else None).analog["pt"].value or math.nan
            for i in range(200)
        ]

    assert trace() == trace()


# --- topología ---------------------------------------------------------------------------------
def load(plant: dict[str, Any]) -> None:
    SimulationEngine().load_model(Plant.model_validate(plant))


def test_compressor_topology_errors() -> None:
    no_discharge = {
        "components": [gas_tank("g_in", "h2"), comp_data("c1")],
        "connections": [conn("k1", "g_in", "c1")],
    }
    with pytest.raises(ModelError) as exc:
        load(no_discharge)
    assert exc.value.code == "compressor_without_discharge"

    no_suction = {
        "components": [comp_data("c1"), gas_tank("g_out", "h2")],
        "connections": [conn("k2", "c1", "g_out")],
    }
    with pytest.raises(ModelError) as exc:
        load(no_suction)
    assert exc.value.code == "compressor_without_suction"

    chained = {
        "components": [gas_tank("g_in", "h2"), comp_data("c1"), valve("v1", "h2")],
        "connections": [conn("k1", "g_in", "c1"), conn("k2", "c1", "v1")],
    }
    with pytest.raises(ModelError) as exc:
        load(chained)
    assert exc.value.code == "element_chain_not_supported"


def test_compressor_between_water_tanks_is_rejected_by_validation() -> None:
    from tests.conftest import water_tank

    bad = {
        "components": [water_tank("a"), comp_data("c1"), water_tank("b")],
        "connections": [conn("k1", "a", "c1"), conn("k2", "c1", "b")],
    }
    with pytest.raises(ModelError) as exc:
        load(bad)
    assert exc.value.code == "plant_invalid"
