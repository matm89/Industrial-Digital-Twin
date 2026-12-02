"""Forzados y fallos en caliente por API: no tocan la planta y se descartan al reiniciar."""

from typing import Any

from fastapi.testclient import TestClient

from tests.test_engine import sensored_water

F = "/api/v1/simulation/forcings"
S = "/api/v1/simulation"


def load(client: TestClient) -> None:
    plant = sensored_water()
    body = {
        "components": plant["components"],
        "connections": plant["connections"],
        "sensors": plant["sensors"],
        "digital_sensors": plant["digital_sensors"],
    }
    assert client.put("/api/v1/plant", json=body).status_code == 200
    assert client.post(f"{S}/load").status_code == 200


def analog(view: dict[str, Any], sid: str) -> dict[str, Any]:
    return next(a for a in view["analog"] if a["id"] == sid)


def digital(view: dict[str, Any], sid: str) -> dict[str, Any]:
    return next(d for d in view["digital"] if d["id"] == sid)


def test_requires_a_loaded_model(client: TestClient) -> None:
    r = client.get(F)
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_model"


def test_lists_sensors_without_alterations(client: TestClient) -> None:
    load(client)
    view = client.get(F).json()
    assert view["altered"] == 0
    assert {a["id"] for a in view["analog"]} >= {"lt_a", "ft_1"}
    assert {d["id"] for d in view["digital"]} == {"lsh_b", "pb_open"}
    assert digital(view, "pb_open")["is_operator"] is True


def test_force_analog_changes_the_reading_and_not_the_saved_plant(client: TestClient) -> None:
    load(client)
    r = client.put(f"{F}/analog/lt_a", json={"simulated_value": 0.75})
    assert r.status_code == 200
    a = analog(r.json(), "lt_a")
    assert a["mode"] == "simulated" and a["simulated_value"] == 0.75 and a["altered"] is True
    assert r.json()["altered"] == 1

    client.post(f"{S}/step", json={"dt_s": 0.1})
    sig = client.get(f"{S}/signals").json()
    assert sig["analog"]["lt_a"]["value"] == 0.75

    saved = client.get("/api/v1/plant/sensors/lt_a").json()
    assert saved["mode"] == "process" and saved["simulated_value"] is None

    r = client.put(f"{F}/analog/lt_a", json={"simulated_value": None})
    assert analog(r.json(), "lt_a")["mode"] == "process" and r.json()["altered"] == 0


def test_line_fault_and_transmitter_fault(client: TestClient) -> None:
    load(client)
    r = client.put(f"{F}/analog/ft_1", json={"line_fault": "open_circuit", "fault": "frozen"})
    a = analog(r.json(), "ft_1")
    assert (a["line_fault"], a["fault"], a["altered"]) == ("open_circuit", "frozen", True)
    client.post(f"{S}/step", json={"dt_s": 0.1})
    reading = client.get(f"{S}/signals").json()["analog"]["ft_1"]
    assert reading["line_state"] == "open_circuit"
    r = client.put(f"{F}/analog/ft_1", json={"line_fault": "none", "fault": "none"})
    assert r.json()["altered"] == 0


def test_digital_force_and_line_fault(client: TestClient) -> None:
    load(client)
    r = client.put(f"{F}/digital/lsh_b", json={"forced": True})
    d = digital(r.json(), "lsh_b")
    assert d["forced"] is True and d["altered"] is True
    client.post(f"{S}/step", json={"dt_s": 0.1})
    assert client.get(f"{S}/signals").json()["digital"]["lsh_b"]["condition"] is True
    r = client.put(f"{F}/digital/lsh_b", json={"forced": None, "line_fault": "open_circuit"})
    d = digital(r.json(), "lsh_b")
    assert d["forced"] is None and d["line_fault"] == "open_circuit" and d["altered"] is True


def test_validation_and_unknown_sensors(client: TestClient) -> None:
    load(client)
    assert client.put(f"{F}/analog/lt_a", json={}).json()["error"]["code"] == "empty_body"
    assert client.put(f"{F}/digital/pb_open", json={}).status_code == 422
    assert client.put(f"{F}/analog/nada", json={"fault": "frozen"}).status_code == 404
    assert client.put(f"{F}/digital/nada", json={"forced": True}).status_code == 404
    assert client.put(f"{F}/analog/lt_a", json={"fault": "roto"}).status_code == 422
    assert client.put(f"{F}/analog/lt_a", json={"otra": 1}).status_code == 422
    assert client.put(f"{F}/analog/lt_a", json={"simulated_value": "NaN"}).status_code == 422


def test_clear_and_reset_drop_everything(client: TestClient) -> None:
    load(client)
    client.put(f"{F}/analog/lt_a", json={"simulated_value": 1.0, "line_fault": "short_circuit"})
    client.put(f"{F}/digital/lsh_b", json={"forced": True})
    assert client.get(F).json()["altered"] == 2
    cleared = client.post(f"{F}/clear").json()
    assert cleared["altered"] == 0 and analog(cleared, "lt_a")["mode"] == "process"

    client.put(f"{F}/analog/lt_a", json={"fault": "frozen"})
    assert client.post(f"{S}/reset").status_code == 200
    assert client.get(F).json()["altered"] == 0


def test_saved_forcings_in_the_plant_are_not_reported_as_alterations(client: TestClient) -> None:
    plant = sensored_water()
    plant["sensors"][0]["mode"] = "simulated"
    plant["sensors"][0]["simulated_value"] = 0.5
    body = {k: plant[k] for k in ("components", "connections", "sensors", "digital_sensors")}
    assert client.put("/api/v1/plant", json=body).status_code == 200
    client.post(f"{S}/load")
    view = client.get(F).json()
    assert analog(view, "lt_a")["mode"] == "simulated" and view["altered"] == 0
    client.put(f"{F}/analog/lt_a", json={"simulated_value": None})
    assert client.get(F).json()["altered"] == 1
    assert client.post(f"{F}/clear").json()["altered"] == 0
