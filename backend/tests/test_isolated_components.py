"""Equipos sueltos: un componente sin conexiones se valida con aviso y se simula aislado."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.domain.components import Compressor
from app.domain.machines import CompressorSafetyState, step_compressor_safety
from app.domain.plant import Plant, validate_plant
from app.sim.engine import SimulationEngine
from app.sim.topology import ModelError, build_topology
from tests.conftest import gas_tank, sensor, valve, water_tank
from tests.test_engine import conn, engine, run
from tests.test_machines import comp_data, motor_data

AMBIENT = 101_325.0


def report(data: dict[str, Any]) -> Any:
    return validate_plant(Plant.model_validate(data))


# --- validación ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "component",
    [water_tank("t1"), gas_tank("g1"), valve("v1"), comp_data("c1"), comp_data("c1", gas="air")],
)
def test_lone_component_is_a_warning_not_an_error(component: dict[str, Any]) -> None:
    rep = report({"components": [component]})
    assert rep.valid
    assert [(i.severity, i.code) for i in rep.issues] == [("warning", "orphan_component")]


def test_lone_component_next_to_a_connected_line_is_valid() -> None:
    rep = report(
        {
            "components": [water_tank("a"), valve("v1"), water_tank("b"), valve("v_solo")],
            "connections": [conn("c1", "a", "v1"), conn("c2", "v1", "b")],
        }
    )
    assert rep.valid
    assert [i.path for i in rep.issues] == ["components.v_solo"]


# --- topología -------------------------------------------------------------------------------
def test_topology_marks_lone_valve_and_compressor_as_isolated() -> None:
    plant = Plant.model_validate({"components": [valve("v1"), comp_data("c1")]})
    topo = build_topology(plant)
    assert topo.links["v1"].isolated and topo.compressors["c1"].isolated
    assert topo.connection_element == {}


def test_partially_connected_elements_are_still_rejected() -> None:
    only_out = {
        "components": [valve("v1"), water_tank("a")],
        "connections": [conn("c1", "v1", "a")],
    }
    with pytest.raises(ModelError) as exc:
        SimulationEngine().load_model(Plant.model_validate(only_out))
    assert exc.value.code == "valve_without_supply"

    no_discharge = {
        "components": [gas_tank("g_in"), comp_data("c1")],
        "connections": [conn("k1", "g_in", "c1")],
    }
    with pytest.raises(ModelError) as exc:
        SimulationEngine().load_model(Plant.model_validate(no_discharge))
    assert exc.value.code == "compressor_without_discharge"


# --- motor de simulación ---------------------------------------------------------------------
def test_lone_water_tank_keeps_its_level_and_switches() -> None:
    plant = {
        "components": [water_tank("t1", initial_level_m=1.7)],
        "sensors": [sensor("lt1", "LT", "t1", range_min=0.0, range_max=2.0)],
    }
    r = run(engine(plant), 5.0)
    assert r.process["t1"]["level"] == pytest.approx(1.7)
    assert r.signals["t1.lsh"] is True and r.signals["t1.lshh"] is False
    assert r.analog["lt1"].value == pytest.approx(1.7)


def test_lone_gas_tank_keeps_its_pressure() -> None:
    r = run(engine({"components": [gas_tank("g1", initial_pressure_pa=900_000.0)]}), 5.0)
    assert r.process["g1"]["pressure"] == pytest.approx(900_000.0)
    assert r.signals["g1.psh"] is True


def test_lone_valve_strokes_and_gives_feedback_without_flow() -> None:
    eng = engine({"components": [valve("v1", stroke_time_s=2.0)]})
    r = run(eng, 0.5)
    assert r.signals["v1.zsc"] is True and r.signals["v1.zso"] is False
    r = run(eng, 4.0, {"v1.position_sp": 1.0})
    assert r.process["v1"]["position"] == pytest.approx(1.0)
    assert r.process["v1"]["flow"] == 0.0 and r.process["v1"]["differential_pressure"] == 0.0
    assert r.signals["v1.zso"] is True and r.signals["v1.zsc"] is False


def test_lone_on_off_gas_valve() -> None:
    eng = engine({"components": [valve("v1", "h2", actuation="on_off", stroke_time_s=1.0)]})
    r = run(eng, 2.0, {"v1.open_cmd": True})
    assert r.process["v1"]["position"] == pytest.approx(1.0)
    assert r.process["v1"]["mass_flow"] == 0.0


@pytest.mark.parametrize("gas", ["h2", "air"])
def test_lone_compressor_runs_without_tripping_or_pumping(gas: str) -> None:
    # Con aspiración a la atmósfera, este H2 dispararía por aspiración baja (mín. 200 kPa) si
    # se vigilara la presión; suelto, no hay presiones que vigilar.
    plant = {
        "components": [comp_data("c1", gas=gas, min_suction_pressure_pa=200_000.0)],
        "sensors": [sensor("st1", "ST", "c1", range_min=0.0, range_max=1.0)],
    }
    eng = engine(plant)
    r = run(eng, 5.0, {"c1.run_cmd": True})
    assert r.process["c1"]["speed_fraction"] == pytest.approx(1.0)
    assert r.process["c1"]["discharge_pressure"] == pytest.approx(AMBIENT)
    assert r.signals["c1.run_fb"] is True
    assert r.signals["c1.fault"] is False and r.signals["c1.alarm"] is False
    assert r.analog["st1"].value == pytest.approx(1.0)
    r = run(eng, 6.0, {"c1.run_cmd": False})
    assert r.process["c1"]["speed_fraction"] == 0.0 and r.signals["c1.run_fb"] is False


def test_motor_watching_a_lone_compressor_does_not_trip() -> None:
    plant = {
        "components": [
            comp_data("c1"),
            motor_data(
                "m1",
                overpressure_protection={
                    "watch": "c1",
                    "port": "discharge",
                    "trip_pressure_pa": 50_000.0,  # por debajo de la atmósfera
                },
            ),
        ]
    }
    r = run(engine(plant), 5.0, {"m1.run_cmd": True, "c1.run_cmd": True})
    assert r.signals["m1.fault"] is False and r.signals["m1.run_fb"] is True


def test_compressor_safety_without_pressures_never_trips() -> None:
    comp = Compressor.model_validate(comp_data("c1"))
    safety, state = step_compressor_safety(
        comp,
        CompressorSafetyState(),
        run_cmd=True,
        rearm_cmd=False,
        reset_cmd=False,
        speed=1.0,
        suction_pa=None,
        discharge_pa=None,
    )
    assert safety.run_enabled and not safety.fault and not safety.alarm
    assert state.tripped is None


# --- API -------------------------------------------------------------------------------------
def test_api_runs_a_plant_with_a_single_component(client: TestClient) -> None:
    body = {"name": "Banco", "components": [valve("v1")], "connections": []}
    assert client.put("/api/v1/plant", json=body).status_code == 200
    r = client.post("/api/v1/simulation/load")
    assert r.status_code == 200, r.text
    assert client.post("/api/v1/simulation/step", json={"dt_s": 1.0}).status_code == 200
    process = client.get("/api/v1/simulation/signals").json()["process"]
    assert process["v1"]["position"] == 0.0
