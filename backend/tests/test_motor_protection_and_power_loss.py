"""Protección por sobrepresión del motor (umbral del usuario) y pérdida de alimentación."""

from typing import Any

import pytest

from app.domain.components import Motor
from app.domain.plant import Plant, validate_plant
from tests.conftest import gas_tank
from tests.test_engine import DT, big_valve, conn, engine, run
from tests.test_engine_machines import comp_plant, motor_plant
from tests.test_machines import comp_data, motor_data


def protected_plant(trip_pa: float = 250_000.0, **over: Any) -> dict[str, Any]:
    """g_src → compresor → g1 (vigilado por m1) → válvula de venteo a la atmósfera."""
    return {
        "components": [
            gas_tank("g_src", "h2", volume_m3=5.0, initial_pressure_pa=400_000.0),
            comp_data("c1", rated_mass_flow_kg_s=0.001),
            gas_tank("g1", "h2", volume_m3=0.5, initial_pressure_pa=200_000.0),
            big_valve("v_vent", "h2", 4.0),
            motor_data(
                "m1",
                accel_time_s=1.0,
                decel_time_s=4.0,
                overpressure_protection={"watch": "g1", "trip_pressure_pa": trip_pa},
                **over,
            ),
        ],
        "connections": [
            conn("k1", "g_src", "c1"),
            conn("k2", "c1", "g1"),
            conn("k3", "g1", "v_vent"),
        ],
    }


def collect(eng: Any, seconds: float, inputs: dict[str, Any] | None = None) -> list[Any]:
    events: list[Any] = []
    for i in range(round(seconds / DT)):
        events += eng.step(DT, inputs if i == 0 else None).events
    return events


def test_reset_signal_only_with_protection() -> None:
    plain = Motor.model_validate(motor_data("m1"))
    assert "reset_cmd" not in {s.suffix for s in plain.signal_specs()}
    prot = Motor.model_validate(
        motor_data("m1", overpressure_protection={"watch": "g1", "trip_pressure_pa": 1e5})
    )
    assert "reset_cmd" in {s.suffix for s in prot.signal_specs()}


def test_motor_trips_on_overpressure_and_stops_with_event() -> None:
    eng = engine(protected_plant())
    r = run(eng, 2.0, {"m1.run_cmd": True, "c1.run_cmd": True})
    assert r.signals["m1.run_fb"] is True and r.signals["m1.fault"] is False
    events = collect(eng, 200.0)
    assert [e.code for e in events].count("motor_trip") == 1
    assert eng.get_state().trip_reason["m1"] == "overpressure"
    run(eng, 6.0)
    assert eng.get_state().speed["m1"] == 0.0


def test_motor_cannot_start_while_pressure_is_above_threshold() -> None:
    eng = engine(protected_plant(trip_pa=150_000.0))  # g1 ya está a 200 kPa
    r = run(eng, 2.0, {"m1.run_cmd": True})
    assert r.signals["m1.fault"] is True
    assert eng.get_state().speed["m1"] == 0.0


def test_motor_reset_needs_low_pressure_and_a_new_run_command() -> None:
    eng = engine(protected_plant())
    run(eng, 2.0, {"m1.run_cmd": True, "c1.run_cmd": True})
    run(eng, 200.0)
    assert eng.get_state().trip_reason["m1"] == "overpressure"
    # con la presión aún alta, el reset no rearma
    run(eng, 1.0, {"c1.run_cmd": False, "m1.reset_cmd": True})
    assert eng.get_state().trip_reason["m1"] == "overpressure"
    run(eng, 1.0, {"m1.reset_cmd": False})
    # se ventea g1 por debajo del umbral y se da un nuevo flanco de reset
    run(eng, 60.0, {"v_vent.open_cmd": True})
    r = run(eng, 1.0, {"m1.reset_cmd": True})
    assert r.signals["m1.fault"] is False
    # run_cmd seguía a 1: hay que soltarlo y volver a darlo
    run(eng, 3.0)
    assert eng.get_state().speed["m1"] == 0.0
    run(eng, 1.0, {"m1.run_cmd": False})
    run(eng, 3.0, {"m1.run_cmd": True})
    assert eng.get_state().speed["m1"] == pytest.approx(1.0)


def test_protection_validation() -> None:
    def codes(plant: dict[str, Any]) -> set[str]:
        report = validate_plant(Plant.model_validate(plant))
        return {i.code for i in report.issues if i.severity == "error"}

    ok = protected_plant()
    assert codes(ok) == set()

    unknown = protected_plant()
    unknown["components"][4]["overpressure_protection"]["watch"] = "nada"
    assert "unknown_target" in codes(unknown)

    wrong = protected_plant()
    wrong["components"][4]["overpressure_protection"]["watch"] = "m1"
    assert "unsupported_variable" in codes(wrong)

    needs_port = protected_plant()
    needs_port["components"][4]["overpressure_protection"]["watch"] = "c1"
    assert "invalid_port" in codes(needs_port)
    needs_port["components"][4]["overpressure_protection"]["port"] = "discharge"
    assert codes(needs_port) == set()

    tank_with_port = protected_plant()
    tank_with_port["components"][4]["overpressure_protection"]["port"] = "suction"
    assert "invalid_port" in codes(tank_with_port)


def test_motor_can_watch_a_compressor_port() -> None:
    plant = protected_plant(trip_pa=250_000.0)
    plant["components"][4]["overpressure_protection"] = {
        "watch": "c1",
        "port": "discharge",
        "trip_pressure_pa": 250_000.0,
    }
    eng = engine(plant)
    run(eng, 2.0, {"m1.run_cmd": True, "c1.run_cmd": True})
    r = run(eng, 200.0)
    assert r.signals["m1.fault"] is True


# --- pérdida de alimentación -----------------------------------------------------------------
def test_power_loss_stops_motor_without_ramp_even_in_ramp_mode() -> None:
    eng = engine(motor_plant(accel_time_s=1.0, decel_time_s=100.0, stop_mode="ramp"))
    run(eng, 2.0, {"m1.run_cmd": True})
    assert eng.get_state().speed["m1"] == 1.0
    eng.set_actuator_supply(False)
    r = eng.step(DT)
    assert eng.get_state().speed["m1"] == 0.0
    assert r.signals["m1.run_fb"] is False
    assert any(e.code == "supply_lost" and e.component_id == "m1" for e in r.events)


def test_machines_do_not_restart_by_themselves_after_power_returns() -> None:
    eng = engine(motor_plant(accel_time_s=1.0))
    run(eng, 2.0, {"m1.run_cmd": True})
    eng.set_actuator_supply(False)
    eng.step(DT)
    eng.set_actuator_supply(True)
    run(eng, 3.0)  # run_cmd sigue a 1, pero no rearranca
    assert eng.get_state().speed["m1"] == 0.0
    run(eng, 1.0, {"m1.run_cmd": False})
    run(eng, 3.0, {"m1.run_cmd": True})
    assert eng.get_state().speed["m1"] == pytest.approx(1.0)


def test_power_loss_stops_compressor_at_once_and_blocks_restart() -> None:
    eng = engine(comp_plant(comp_data("c1", accel_time_s=1.0, decel_time_s=100.0)))
    run(eng, 3.0, {"c1.run_cmd": True})
    assert eng.get_state().speed["c1"] == 1.0
    eng.set_actuator_supply(False)
    eng.step(DT)
    assert eng.get_state().speed["c1"] == 0.0
    eng.set_actuator_supply(True)
    run(eng, 3.0)
    assert eng.get_state().speed["c1"] == 0.0
    run(eng, 1.0, {"c1.run_cmd": False})
    run(eng, 3.0, {"c1.run_cmd": True})
    assert eng.get_state().speed["c1"] == 1.0
