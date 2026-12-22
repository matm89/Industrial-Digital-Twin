import math
from collections.abc import Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.digital import DigitalSensor, DigitalState, step_digital
from app.domain.digital_bank import DigitalBank
from app.domain.plant import Plant, validate_plant
from tests.conftest import gas_tank, valve

P = "/api/v1/plant"


def dsensor(sid: str = "psh_01", /, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": sid,
        "name": "Presostato",
        "kind": "PSH",
        "target": "h2_01",
        "setpoint": 800_000.0,
        "hysteresis": 50_000.0,
    }
    return {**base, **over}


def make(sid: str = "psh_01", /, **over: Any) -> DigitalSensor:
    return DigitalSensor.model_validate(dsensor(sid, **over))


def run(s: DigitalSensor, values: Sequence[float | None]) -> list[bool]:
    st, out = DigitalState(), []
    for v in values:
        r, st = step_digital(s, v, False, st)
        out.append(r.value)
    return out


# --- configuración ----------------------------------------------------------------------
def test_process_kinds_need_target_and_setpoint() -> None:
    with pytest.raises(ValidationError):
        DigitalSensor.model_validate({"id": "x", "name": "x", "kind": "PSH"})
    with pytest.raises(ValidationError):
        make(setpoint=None)
    with pytest.raises(ValidationError):
        make(setpoint=-1.0)  # Pa absolutos
    with pytest.raises(ValidationError):
        make(hysteresis=-1.0)
    with pytest.raises(ValidationError):
        make(initial_state=True)


def test_operator_kinds_reject_process_fields() -> None:
    for bad in ({"target": "t"}, {"setpoint": 1.0}, {"hysteresis": 1.0}):
        with pytest.raises(ValidationError):
            DigitalSensor.model_validate({"id": "pb", "name": "PB", "kind": "PB", **bad})
    assert DigitalSensor.model_validate({"id": "pb", "name": "PB", "kind": "PB"}).is_operator


def test_forced_requires_value_and_default_contacts() -> None:
    with pytest.raises(ValidationError):
        make(mode="forced")
    es = DigitalSensor.model_validate({"id": "es", "name": "Seta", "kind": "ES"})
    assert es.contact_type == "NC"
    assert make().contact_type == "NO"
    assert make(contact="NC").contact_type == "NC"


# --- histéresis -------------------------------------------------------------------------
def test_high_switch_trips_and_resets_with_hysteresis() -> None:
    vals = [700e3, 800e3, 780e3, 760e3, 749e3, 760e3, 800e3]
    assert run(make(), vals) == [False, True, True, True, False, False, True]


def test_low_switch_trips_and_resets_with_hysteresis() -> None:
    s = make(kind="PSL", setpoint=150_000.0, hysteresis=20_000.0)
    vals = [200e3, 150e3, 160e3, 169e3, 171e3, 100e3]
    assert run(s, vals) == [False, True, True, True, False, True]


def test_zero_hysteresis_switches_exactly_at_setpoint() -> None:
    s = make(hysteresis=0.0)
    assert run(s, [799_999.0, 800_000.0, 799_999.0]) == [False, True, False]


def test_level_and_temperature_switches() -> None:
    lsl = make("lsl1", kind="LSL", target="t1", setpoint=0.2, hysteresis=0.0)
    assert run(lsl, [0.5, 0.2, 0.1]) == [False, True, True]
    tsh = make("tsh1", kind="TSH", setpoint=330.0, hysteresis=0.0)
    assert run(tsh, [293.15, 330.0]) == [False, True]


def test_missing_or_invalid_process_value_holds_state() -> None:
    s = make()
    st = DigitalState()
    r, st = step_digital(s, 900e3, False, st)
    assert r.value
    r, st = step_digital(s, None, False, st)
    assert r.value and r.diagnostic == "no_process_value"
    r, st = step_digital(s, math.nan, False, st)
    assert r.value and r.diagnostic == "invalid_process_value"
    r, _ = step_digital(s, math.inf, False, DigitalState())
    assert not r.value and r.diagnostic == "invalid_process_value"


# --- contacto y fallo de línea ----------------------------------------------------------
def test_nc_contact_inverts_bit() -> None:
    s = make(contact="NC")
    assert run(s, [700e3, 900e3]) == [True, False]


@pytest.mark.parametrize(
    ("contact", "fault", "expected"),
    [
        ("NO", "open_circuit", False),
        ("NC", "open_circuit", False),
        ("NO", "short_circuit", True),
        ("NC", "short_circuit", True),
    ],
)
def test_line_fault_is_independent_of_contact(contact: str, fault: str, expected: bool) -> None:
    s = make(contact=contact, line_fault=fault)
    for v in (700e3, 900e3):
        r, _ = step_digital(s, v, False, DigitalState())
        assert r.value is expected and r.line_state == fault


def test_open_wire_is_failsafe_only_for_nc() -> None:
    """NA con el cable roto lee 0 aunque haya disparo (peligroso); NC lee 0 = disparo."""
    tripped = 900e3
    no, _ = step_digital(make(line_fault="open_circuit"), tripped, False, DigitalState())
    nc, _ = step_digital(
        make(contact="NC", line_fault="open_circuit"), tripped, False, DigitalState()
    )
    assert no.condition and not no.value  # condición real: disparo; el PLC no lo ve
    assert nc.condition and not nc.value  # NC: 0 = disparo, igual que sin cable
    ok_nc, _ = step_digital(make(contact="NC"), 700e3, False, DigitalState())
    assert ok_nc.value  # NC sano sin disparo = 1


def test_forced_overrides_process_but_state_keeps_tracking() -> None:
    forced = make(mode="forced", forced_value=False)
    r, st = step_digital(forced, 900e3, False, DigitalState())
    assert r.condition is False and r.forced and r.diagnostic == "forced"
    assert st.active  # el proceso real sigue evaluándose


def test_operator_input() -> None:
    pb = DigitalSensor.model_validate({"id": "pb", "name": "PB", "kind": "PB"})
    r, _ = step_digital(pb, None, True, DigitalState())
    assert r.value and r.diagnostic is None
    es = DigitalSensor.model_validate({"id": "es", "name": "Seta", "kind": "ES"})
    assert step_digital(es, None, False, DigitalState())[0].value  # NC reposo = 1
    assert not step_digital(es, None, True, DigitalState())[0].value  # pulsada = 0


# --- banco ------------------------------------------------------------------------------
def test_bank_process_and_runtime_forcing() -> None:
    bank = DigitalBank([make()])
    pv = {"h2_01": {"pressure": 900e3}}
    assert bank.step(pv)["psh_01"].value
    bank.set_forced("psh_01", False)
    assert not bank.step(pv)["psh_01"].value
    assert bank.active_forcings()["forced"] == {"psh_01": False}
    bank.set_forced("psh_01", None)
    assert bank.step(pv)["psh_01"].value
    assert bank.active_forcings() == {"forced": {}, "faults": {}, "line_faults": {}}


def test_bank_line_fault_and_recovery() -> None:
    bank = DigitalBank([make()])
    pv = {"h2_01": {"pressure": 900e3}}
    bank.set_line_fault("psh_01", "open_circuit")
    r = bank.step(pv)["psh_01"]
    assert not r.value and r.diagnostic == "line_open"
    bank.set_line_fault("psh_01", "none")
    assert bank.step(pv)["psh_01"].value


def test_bank_operator_commands_and_reset() -> None:
    pb = DigitalSensor.model_validate({"id": "pb", "name": "PB", "kind": "PB"})
    bank = DigitalBank([pb, make()])
    assert not bank.step({})["pb"].value
    bank.set_input("pb", True)
    assert bank.step({})["pb"].value
    bank.reset()
    assert not bank.step({})["pb"].value
    with pytest.raises(ValueError):
        bank.set_input("psh_01", True)
    with pytest.raises(ValueError):
        bank.set_forced("nada", True)


def test_bank_missing_process_value_reports_diagnostic() -> None:
    r = DigitalBank([make()]).step({})["psh_01"]
    assert not r.value and r.diagnostic == "no_process_value"


def test_bank_duplicate_ids_rejected() -> None:
    with pytest.raises(ValueError):
        DigitalBank([make(), make()])


def test_bank_initial_state_and_initial_forcing() -> None:
    pb = DigitalSensor.model_validate(
        {"id": "ss", "name": "SS", "kind": "SS", "initial_state": True}
    )
    forced = make("f1", mode="forced", forced_value=True)
    r = DigitalBank([pb, forced]).step({})
    assert r["ss"].value and r["f1"].value


# --- planta -----------------------------------------------------------------------------
def codes(plant: dict[str, Any]) -> set[str]:
    return {i.code for i in validate_plant(Plant.model_validate(plant)).issues}


def test_plant_validation_of_digital_sensors() -> None:
    ok = {"components": [gas_tank("h2_01")], "digital_sensors": [dsensor()]}
    assert not codes(ok) & {"unknown_target", "unsupported_variable", "id_conflict"}
    assert "unknown_target" in codes({"digital_sensors": [dsensor()]})
    wrong = {"components": [valve("h2_01")], "digital_sensors": [dsensor()]}
    assert "unsupported_variable" in codes(wrong)
    dup = {"components": [gas_tank("h2_01")], "digital_sensors": [dsensor(), dsensor()]}
    assert "duplicate_sensor_id" in codes(dup)
    clash = {"components": [gas_tank("psh_01")], "digital_sensors": [dsensor(target="psh_01")]}
    assert "id_conflict" in codes(clash)


def test_plant_warns_when_forced_or_faulty() -> None:
    plant = {
        "components": [gas_tank("h2_01")],
        "digital_sensors": [
            dsensor("a", mode="forced", forced_value=True),
            dsensor("b", line_fault="open_circuit"),
        ],
    }
    assert {"digital_forced", "digital_line_fault_active"} <= codes(plant)


# --- API --------------------------------------------------------------------------------
def test_api_kinds(client: TestClient) -> None:
    kinds = client.get(f"{P}/digital-sensor-kinds").json()
    process = {"PSH", "PSL", "FSH", "FSL", "LSH", "LSL", "TSH", "TSL"}
    assert set(kinds) == process | {"PB", "SS", "ES", "DI"}
    assert kinds["FSH"]["unit"] == "m3/s" and kinds["FSH"]["gas_unit"] == "kg/s"
    assert kinds["PSL"]["trips_when"] == "below" and kinds["PSH"]["trips_when"] == "above"
    assert kinds["ES"]["default_contact"] == "NC" and kinds["PB"]["operator"] is True


def test_api_digital_sensor_crud(client: TestClient) -> None:
    client.post(f"{P}/components", json=gas_tank("h2_01"))
    assert client.post(f"{P}/digital-sensors", json=dsensor()).status_code == 201
    dup = client.post(f"{P}/digital-sensors", json=dsensor())
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "sensor_exists"
    assert client.get(f"{P}/digital-sensors/psh_01").json()["setpoint"] == 800_000.0
    upd = client.put(f"{P}/digital-sensors/psh_01", json=dsensor(setpoint=700_000.0))
    assert upd.json()["setpoint"] == 700_000.0
    assert len(client.get(f"{P}/digital-sensors").json()) == 1
    assert client.put(f"{P}/digital-sensors/otro", json=dsensor()).status_code == 422
    assert client.delete(f"{P}/digital-sensors/psh_01").status_code == 204
    assert client.get(f"{P}/digital-sensors/psh_01").status_code == 404


def test_api_rejects_bad_digital_sensors(client: TestClient) -> None:
    assert client.post(f"{P}/digital-sensors", json=dsensor(setpoint=None)).status_code == 422
    r = client.post(f"{P}/digital-sensors", json=dsensor())  # objetivo inexistente
    assert r.status_code == 422 and r.json()["error"]["code"] == "digital_sensor_invalid"


def test_api_component_in_use_by_digital_sensor(client: TestClient) -> None:
    client.post(f"{P}/components", json=gas_tank("h2_01"))
    client.post(f"{P}/digital-sensors", json=dsensor())
    r = client.delete(f"{P}/components/h2_01")
    assert r.status_code == 409 and r.json()["error"]["details"]["sensors"] == ["psh_01"]


def test_api_operator_sensor_and_signals(client: TestClient) -> None:
    client.post(f"{P}/components", json=gas_tank("h2_01"))
    client.post(f"{P}/digital-sensors", json=dsensor())
    pb = {"id": "pb_start", "name": "Marcha", "kind": "PB"}
    assert client.post(f"{P}/digital-sensors", json=pb).status_code == 201
    sig = {s["id"]: s for s in client.get(f"{P}/signals").json()}
    assert sig["psh_01"]["data_type"] == "bool" and sig["psh_01"]["owner_id"] == "h2_01"
    assert sig["pb_start"]["direction"] == "feedback" and sig["pb_start"]["owner_id"] == "pb_start"
