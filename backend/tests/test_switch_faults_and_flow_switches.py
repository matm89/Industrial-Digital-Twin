"""v0.13.0: flujostatos (FSH/FSL), presostatos en depósitos de agua y avería de bloqueo."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.digital import DigitalSensor, DigitalState, step_digital
from app.domain.digital_bank import DigitalBank
from app.domain.plant import Plant, validate_plant
from app.sim.engine import EngineConfig, SimulationEngine
from tests.conftest import gas_tank, valve, water_tank


def fs(sid: str = "fsl_1", kind: str = "FSL", target: str = "v1", /, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": sid,
        "name": "Flujostato",
        "kind": kind,
        "target": target,
        "setpoint": 0.001,
        "hysteresis": 0.0002,
    }
    return {**base, **over}


def psh(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "psh_1",
        "name": "Presostato",
        "kind": "PSH",
        "target": "h2",
        "setpoint": 800_000.0,
    }
    return {**base, **over}


def make(data: dict[str, Any]) -> DigitalSensor:
    return DigitalSensor.model_validate(data)


def codes(plant: dict[str, Any]) -> set[str]:
    return {i.code for i in validate_plant(Plant.model_validate(plant)).issues}


# --- avería de bloqueo ------------------------------------------------------------------
@pytest.mark.parametrize("contact", ["NO", "NC"])
def test_stuck_inactive_ignores_the_condition(contact: str) -> None:
    s = make(psh(contact=contact, fault="stuck_inactive"))
    r, _ = step_digital(s, 900_000.0, False, DigitalState())
    assert r.process_condition is True  # el proceso sí ha llegado al umbral
    assert r.condition is False and r.diagnostic == "stuck_inactive"
    assert r.value is (contact == "NC")  # en reposo: NA abierto, NC cerrado


@pytest.mark.parametrize("contact", ["NO", "NC"])
def test_stuck_active_stays_tripped(contact: str) -> None:
    s = make(psh(contact=contact, fault="stuck_active"))
    r, _ = step_digital(s, 100_000.0, False, DigitalState())
    assert r.process_condition is False and r.condition is True
    assert r.value is (contact == "NO") and r.diagnostic == "stuck_active"


def test_hysteresis_keeps_tracking_the_process_while_stuck() -> None:
    s = make(psh(hysteresis=50_000.0, fault="stuck_inactive"))
    _, st = step_digital(s, 900_000.0, False, DigitalState())
    r, _ = step_digital(s.model_copy(update={"fault": "none"}), 780_000.0, False, st)
    assert r.condition is True  # al reparar, sigue en la banda de histéresis: disparado


def test_forcing_wins_over_the_fault_and_line_fault_wins_over_both() -> None:
    s = make(psh(fault="stuck_inactive", mode="forced", forced_value=True))
    r, _ = step_digital(s, 100_000.0, False, DigitalState())
    assert r.condition is True and r.value is True and r.diagnostic == "forced"
    broken = s.model_copy(update={"line_fault": "open_circuit"})
    r, _ = step_digital(broken, 100_000.0, False, DigitalState())
    assert r.value is False and r.diagnostic == "line_open" and r.fault == "stuck_inactive"


def test_operator_element_can_be_stuck() -> None:
    pb = make({"id": "pb_1", "name": "Marcha", "kind": "PB", "fault": "stuck_inactive"})
    r, _ = step_digital(pb, None, True, DigitalState())
    assert r.value is False and r.process_condition is True


def test_invalid_fault_is_refused() -> None:
    with pytest.raises(ValidationError):
        make(psh(fault="delayed"))


def test_bank_fault_runtime_and_restore() -> None:
    original = make(psh())
    bank = DigitalBank([original])
    pv = {"h2": {"pressure": 900_000.0}}
    assert bank.step(pv)["psh_1"].value is True
    bank.set_fault("psh_1", "stuck_inactive")
    assert bank.step(pv)["psh_1"].value is False
    assert bank.active_forcings()["faults"] == {"psh_1": "stuck_inactive"}
    assert bank.overrides()["psh_1"] == (None, "stuck_inactive", "none")
    bank.restore(original)
    assert bank.step(pv)["psh_1"].value is True
    with pytest.raises(ValueError):
        bank.set_fault("nada", "stuck_active")


def test_saved_fault_is_loaded_and_warned() -> None:
    plant = {"components": [gas_tank("h2")], "digital_sensors": [psh(fault="stuck_active")]}
    assert "digital_fault_active" in codes(plant)
    bank = DigitalBank([make(psh(fault="stuck_active"))])
    assert bank.step({"h2": {"pressure": 100_000.0}})["psh_1"].value is True


# --- flujostatos ------------------------------------------------------------------------
def test_flow_switch_kinds_and_setpoint() -> None:
    assert make(fs()).info.high is False and make(fs("fsh_1", "FSH")).info.high is True
    with pytest.raises(ValidationError, match="setpoint"):
        make(fs(setpoint=0.0))
    assert make(fs()).process_key("water") == "flow"
    assert make(fs()).process_key("h2") == "mass_flow"


def test_flow_switch_reads_volumetric_or_mass_flow() -> None:
    bank = DigitalBank([make(fs()), make(fs("fsh_1", "FSH", "k1", setpoint=0.01))])
    low_water = bank.step({"v1": {"flow": 0.0005}, "k1": {"flow": 0.02}})
    assert low_water["fsl_1"].value is True and low_water["fsh_1"].value is True
    gas = bank.step({"v1": {"mass_flow": 0.002}, "k1": {"mass_flow": 0.001}})
    assert gas["fsl_1"].value is False and gas["fsh_1"].value is False


def water_line(*switches: dict[str, Any]) -> dict[str, Any]:
    return {
        "components": [
            water_tank("ta", initial_level_m=1.5, height_m=2.0),
            valve("v1", "water", actuation="on_off", kv_max_m3h=4.0, stroke_time_s=0.5),
            water_tank("tb", initial_level_m=0.0, height_m=2.0),
        ],
        "connections": [
            {"id": "k1", "source": "ta.outlet", "target": "v1.inlet"},
            {"id": "k2", "source": "v1.outlet", "target": "tb.inlet"},
        ],
        "digital_sensors": list(switches),
    }


def test_flow_switch_on_valve_and_connection_is_valid() -> None:
    plant = water_line(fs(), fs("fsh_1", "FSH", "k2"))
    assert not codes(plant) & {"unknown_target", "unsupported_variable"}
    bad = water_line(fs(target="ta"))
    assert "unsupported_variable" in codes(bad)


def test_pressure_switch_on_water_tank_is_valid() -> None:
    plant = water_line(psh(target="ta", setpoint=5_000.0))
    assert not codes(plant) & {"unknown_target", "unsupported_variable", "invalid_port"}


def test_flow_switch_in_the_engine_detects_flow_through_the_valve() -> None:
    eng = SimulationEngine(EngineConfig())
    switches = (fs(setpoint=0.0002, hysteresis=0.0), fs("fsh_k2", "FSH", "k2", setpoint=0.0002))
    eng.load_model(Plant.model_validate(water_line(*switches)))
    eng.start()
    r = eng.step(0.1)
    assert r.digital["fsl_1"].value is True and r.digital["fsh_k2"].value is False
    for i in range(20):
        r = eng.step(0.1, {"v1.open_cmd": True} if i == 0 else None)
    assert r.digital["fsl_1"].value is False and r.digital["fsh_k2"].value is True


# --- API --------------------------------------------------------------------------------
P = "/api/v1"


def test_api_forcings_digital_fault(client: TestClient) -> None:
    plant = water_line(psh(target="ta", setpoint=5_000.0))
    assert client.put(f"{P}/plant", json=plant).status_code == 200
    assert client.post(f"{P}/simulation/load").status_code == 200
    r = client.put(f"{P}/simulation/forcings/digital/psh_1", json={"fault": "stuck_active"})
    assert r.status_code == 200, r.text
    view = r.json()["digital"][0]
    assert view["fault"] == "stuck_active" and view["altered"] is True
    bad = client.put(f"{P}/simulation/forcings/digital/psh_1", json={"fault": "x"})
    assert bad.status_code == 422
    cleared = client.post(f"{P}/simulation/forcings/clear").json()
    assert cleared["digital"][0]["fault"] == "none" and cleared["altered"] == 0


def test_api_connection_with_flow_switch_cannot_be_deleted(client: TestClient) -> None:
    for c in water_line()["components"]:
        client.post(f"{P}/plant/components", json=c)
    for k in water_line()["connections"]:
        client.post(f"{P}/plant/connections", json=k)
    assert (
        client.post(f"{P}/plant/digital-sensors", json=fs("fsh_1", "FSH", "k2")).status_code == 201
    )
    r = client.delete(f"{P}/plant/connections/k2")
    assert r.status_code == 409 and r.json()["error"]["details"]["sensors"] == ["fsh_1"]
