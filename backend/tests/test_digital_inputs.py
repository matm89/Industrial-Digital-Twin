"""Entrada digital de planta: componente con su propio estado, sin medir ningún equipo."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.digital import DigitalSensor, digital_plant_input
from app.domain.plant import Plant, plant_signals, validate_plant
from app.plant_import.rules import ImportRule
from app.plc.bridge import MappingBridge
from app.plc.memory import InMemoryPlc
from app.sim.engine import EngineConfig, SimulationEngine
from tests.test_analog_inputs import mapping_with, plant
from tests.test_mapping import s7

P = "/api/v1"


def di(**over: Any) -> dict[str, Any]:
    return {"id": "03-DI-1", "name": "Puerta cerrada", "kind": "DI", **over}


def test_generic_input_has_its_own_state_and_no_target() -> None:
    s = DigitalSensor.model_validate(di(initial_state=True))
    assert s.target is None and s.contact_type == "NO"
    for bad in ({"target": "t1"}, {"setpoint": 1.0}, {"port": "suction"}, {"hysteresis": 0.1}):
        with pytest.raises(ValidationError, match="DI"):
            DigitalSensor.model_validate(di(**bad))


@pytest.mark.parametrize("kind", ["DI", "PB", "SS", "ES"])
def test_new_plant_input_starts_at_rest_with_its_id_as_name(kind: str) -> None:
    s = digital_plant_input("03-X-1", kind)
    assert (s.name, s.kind, s.initial_state, s.mode) == ("03-X-1", kind, False, "process")


def test_process_switches_cannot_be_plant_inputs() -> None:
    with pytest.raises(ValueError, match="necesita medir un equipo"):
        digital_plant_input("03-PSH-1", "PSH")


@pytest.mark.parametrize(
    ("state", "contact", "bit"),
    [(True, "NO", True), (False, "NO", False), (True, "NC", False), (False, "NC", True)],
)
def test_state_and_contact_reach_the_plc_bit(state: bool, contact: str, bit: bool) -> None:
    item = di(initial_state=state, contact=contact)
    p = Plant.model_validate({**plant().model_dump(), "digital_sensors": [item]})
    assert not [i for i in validate_plant(p).issues if "03-DI-1" in i.path]
    sig = {s.id: s for s in plant_signals(p)}["03-DI-1"]
    assert (sig.owner_id, sig.direction, sig.data_type) == ("03-DI-1", "feedback", "bool")
    eng = SimulationEngine(EngineConfig())
    eng.load_model(p)
    eng.start()
    r = eng.step(0.1)
    assert r.signals["03-DI-1"] is bit
    mem = InMemoryPlc()
    m = s7("03-DI-1", "BOOL", byte_offset=10, bit_offset=3, access="write_allowed")
    b = MappingBridge(mapping_with(m), plant_signals(p), mem, write_enabled=True)
    b.write_feedback(r.signals)
    assert bool(mem.read("M", None, 10, 1)[0] & 0b1000) is bit


def test_api_create_digital_input(client: TestClient) -> None:
    assert client.put(f"{P}/plant", json=plant().model_dump()).status_code == 200
    kinds = client.get(f"{P}/plant/digital-sensor-kinds").json()
    assert {k for k, v in kinds.items() if v["plant_input"]} == {"DI", "PB", "SS", "ES"}
    url = f"{P}/plant/digital-inputs"
    r = client.post(url, json={"id": "03-DI-1", "kind": "DI", "name": "Puerta"})
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "Puerta" and r.json()["target"] is None
    assert "03-DI-1" in {s["id"] for s in client.get(f"{P}/plant/signals").json()}

    def error(**body: str) -> tuple[int, str]:
        r = client.post(url, json=body)
        return r.status_code, r.json()["error"]["code"]

    assert error(id="03-DI-1", kind="DI") == (409, "sensor_exists")
    assert error(id="t1", kind="DI") == (409, "component_exists")
    assert error(id="03-PSH-1", kind="PSH") == (422, "not_a_plant_input")
    assert error(id="03-X-1", kind="XX") == (422, "unknown_kind")


def test_forcing_changes_the_live_state(client: TestClient) -> None:
    body = {**plant().model_dump(), "digital_sensors": [di()]}
    assert client.put(f"{P}/plant", json=body).status_code == 200
    assert client.post(f"{P}/simulation/load").status_code == 200
    r = client.put(f"{P}/simulation/forcings/digital/03-DI-1", json={"forced": True})
    assert r.status_code == 200 and r.json()["digital"][0]["forced"] is True


def test_import_rule_needs_a_plant_input_kind() -> None:
    with pytest.raises(ValidationError, match="no es un tipo de entrada digital"):
        ImportRule(code="PSH", action="digital_input", digital_kind="PSH")
    rule = ImportRule(code="zs", action="digital_input", digital_kind="DI", template_id="x")
    assert (rule.template_id, rule.analog_kind, rule.digital_kind) == (None, None, "DI")


def test_import_creates_digital_inputs(client: TestClient) -> None:
    rule = {"code": "ZS", "action": "digital_input", "digital_kind": "DI"}
    url = f"{P}/plant/import"
    assert client.put(f"{url}/rules", json={"rules": [rule]}).status_code == 200
    row = client.post(f"{url}/preview", json={"text": "03-ZS-101"}).json()["items"][0]
    assert (row["status"], row["action"], row["digital_kind"]) == ("new", "digital_input", "DI")
    item = {k: row[k] for k in ("id", "name", "action", "digital_kind")}
    bad = client.post(f"{url}/apply", json={"items": [{**item, "digital_kind": "PSH"}]})
    assert bad.status_code == 422
    r = client.post(f"{url}/apply", json={"items": [item]})
    assert r.status_code == 201, r.text
    assert (r.json()["digital_inputs"], r.json()["analog_inputs"]) == (1, 0)
    sensors = client.get(f"{P}/plant").json()["digital_sensors"]
    assert [(s["id"], s["kind"]) for s in sensors] == [("03-ZS-101", "DI")]
