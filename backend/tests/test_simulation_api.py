"""API de control de la simulación."""

import time
from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import valve, water_tank
from tests.test_engine_machines import motor_plant


def load_plant(client: TestClient, plant: dict[str, Any]) -> None:
    body = {"components": plant["components"], "connections": plant.get("connections", [])}
    assert client.put("/api/v1/plant", json=body).status_code == 200


def test_initial_state_and_errors_without_model(client: TestClient) -> None:
    state = client.get("/api/v1/simulation").json()
    assert state["status"] == "unloaded" and state["looping"] is False
    assert client.post("/api/v1/simulation/start").json()["error"]["code"] == "simulation_state"
    assert client.get("/api/v1/simulation/signals").json()["error"]["code"] == "no_data"
    assert client.get("/api/v1/simulation/snapshot").status_code == 409
    r = client.put("/api/v1/simulation/inputs", json={"inputs": {"m1.run_cmd": True}})
    assert r.status_code == 409


def test_load_errors_use_model_codes(client: TestClient) -> None:
    load_plant(
        client,
        {
            "components": [water_tank("t1"), water_tank("t2")],
            "connections": [{"id": "k1", "source": "t1.outlet", "target": "t2.inlet"}],
        },
    )
    r = client.post("/api/v1/simulation/load")
    assert r.status_code == 422
    assert r.json()["error"]["code"] in ("plant_invalid", "direct_tank_connection")


def test_manual_stepping_flow(client: TestClient) -> None:
    load_plant(client, motor_plant(accel_time_s=1.0))
    assert client.post("/api/v1/simulation/load").json()["status"] == "idle"

    r = client.put("/api/v1/simulation/inputs", json={"inputs": {"m1.run_cmd": True}})
    assert r.status_code == 200
    r = client.post("/api/v1/simulation/step", json={"dt_s": 1.0})
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["status"] == "paused" and state["time_s"] == 1.0 and state["stats"]["steps"] == 1

    sig = client.get("/api/v1/simulation/signals").json()
    assert sig["signals"]["m1.run_fb"] is True
    assert client.get("/api/v1/simulation/snapshot").json()["speed"]["m1"] == 1.0

    assert client.post("/api/v1/simulation/reset").json()["status"] == "idle"
    assert client.get("/api/v1/simulation/signals").status_code == 409


def test_input_validation(client: TestClient) -> None:
    load_plant(client, motor_plant())
    client.post("/api/v1/simulation/load")
    for inputs in ({"m1.run_cmd": 1.0}, {"nada.run_cmd": True}):
        r = client.put("/api/v1/simulation/inputs", json={"inputs": inputs})
        assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_input"
    assert client.put("/api/v1/simulation/inputs", json={"mal": 1}).status_code == 422


def test_config_validation(client: TestClient) -> None:
    ok = client.put("/api/v1/simulation/config", json={"tick_s": 0.05, "speed": 4.0})
    assert ok.json()["config"] == {"tick_s": 0.05, "speed": 4.0}
    bad = client.put("/api/v1/simulation/config", json={"tick_s": 0.0, "speed": 1.0})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_config"


def test_real_time_loop_start_pause(client: TestClient) -> None:
    load_plant(client, motor_plant(accel_time_s=1.0))
    client.post("/api/v1/simulation/load")
    client.put("/api/v1/simulation/config", json={"tick_s": 0.01, "speed": 10.0})
    client.put("/api/v1/simulation/inputs", json={"inputs": {"m1.run_cmd": True}})
    state = client.post("/api/v1/simulation/start").json()
    assert state["status"] == "running" and state["looping"] is True
    deadline = time.monotonic() + 5.0
    steps = 0
    while steps < 5 and time.monotonic() < deadline:
        steps = client.get("/api/v1/simulation").json()["stats"]["steps"]
        time.sleep(0.02)
    assert steps >= 5
    # no se puede avanzar a mano ni recargar con el bucle en marcha
    assert client.post("/api/v1/simulation/step", json={}).status_code == 409
    assert client.post("/api/v1/simulation/load").status_code == 409
    paused = client.post("/api/v1/simulation/pause").json()
    assert paused["status"] == "paused" and paused["looping"] is False
    frozen = client.get("/api/v1/simulation").json()["stats"]["steps"]
    time.sleep(0.1)
    assert client.get("/api/v1/simulation").json()["stats"]["steps"] == frozen
    assert client.post("/api/v1/simulation/resume").json()["looping"] is True
    client.post("/api/v1/simulation/pause")
    assert client.get("/api/v1/simulation/events").status_code == 200


def test_events_endpoint_starts_empty(client: TestClient) -> None:
    load_plant(
        client,
        {
            "components": [water_tank("t1"), valve("v1", "water")],
            "connections": [{"id": "k1", "source": "t1.outlet", "target": "v1.inlet"}],
        },
    )
    client.post("/api/v1/simulation/load")
    client.post("/api/v1/simulation/step", json={"dt_s": 0.5})
    assert client.get("/api/v1/simulation/events").json() == []
