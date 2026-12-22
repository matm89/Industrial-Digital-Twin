"""Duplicar equipos y entradas de planta: qué se copia y qué no."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.conftest import sensor, valve, water_tank

P = "/api/v1"
URL = f"{P}/plant/duplicate"


def digital(sid: str, **over: Any) -> dict[str, Any]:
    return {"id": sid, "name": "Interruptor", "kind": "DI", **over}


def make_plant() -> dict[str, Any]:
    curve_when = {"sensor_id": "LT-101", "operator": "above", "threshold": 1.0}
    return {
        "components": [
            water_tank("TK-101", name="Depósito TK-101", height_m=3.0),
            valve("XV-101"),
        ],
        "connections": [{"id": "k1", "source": "TK-101.outlet", "target": "XV-101.inlet"}],
        "sensors": [
            sensor(
                "LT-101",
                "LT",
                "TK-101",
                name="Nivel LT-101 de TK-101",
                range_max=3.0,
                signal="0-10V",
                mode="simulated",
                simulated_value=1.5,
                fault="frozen",
                line_fault="open_circuit",
            ),
            sensor(
                "PT-101",
                "PT",
                "TK-101",
                mode="curve",
                curve={
                    "start_value": 0.0,
                    "end_value": 1000.0,
                    "rate_per_s": 5.0,
                    "start_when": curve_when,
                },
            ),
            sensor(
                "AI-1", "TT", range_min=273.15, range_max=373.15, mode="simulated",
                simulated_value=300.0, line_fault="open_circuit", target=None,
            ),
        ],
        "digital_sensors": [
            digital(
                "LSH-101", kind="LSH", target="TK-101", setpoint=2.5, hysteresis=0.1, tag="LSH101",
                contact="NC", mode="forced", forced_value=True, fault="stuck_active",
            ),
            digital("DI-1", contact="NC", initial_state=True, mode="forced", forced_value=False),
        ],
    }  # fmt: skip


@pytest.fixture
def plant(client: TestClient) -> dict[str, Any]:
    r = client.put(f"{P}/plant", json=make_plant())
    assert r.status_code == 200, r.text
    stored: dict[str, Any] = client.get(f"{P}/plant").json()
    return stored


def by_id(items: list[dict[str, Any]], item_id: str) -> dict[str, Any]:
    return next(x for x in items if x["id"] == item_id)


def test_component_copies_parameters_but_not_connections(
    client: TestClient, plant: dict[str, Any]
) -> None:
    r = client.post(URL, json={"source_id": "TK-101", "id": "TK-102"})
    assert r.status_code == 201, r.text
    after = client.get(f"{P}/plant").json()
    assert after == r.json()
    source = by_id(plant["components"], "TK-101")
    assert by_id(after["components"], "TK-102") == {
        **source,
        "id": "TK-102",
        "name": "Depósito TK-102",
    }
    assert after["components"][:-1] == plant["components"]
    for untouched in ("connections", "sensors", "digital_sensors"):
        assert after[untouched] == plant[untouched]


def test_sensors_are_copied_onto_the_new_component_without_faults(
    client: TestClient, plant: dict[str, Any]
) -> None:
    copies = [("LT-101", "LT-102"), ("PT-101", "PT-102"), ("LSH-101", "LSH-102")]
    body = {
        "source_id": "TK-101",
        "id": "TK-102",
        "name": "Reserva",
        "sensors": [{"source_id": a, "id": b} for a, b in copies],
    }
    r = client.post(URL, json=body)
    assert r.status_code == 201, r.text
    after = r.json()
    assert by_id(after["components"], "TK-102")["name"] == "Reserva"
    assert by_id(after["sensors"], "LT-102") == {
        **by_id(plant["sensors"], "LT-101"),
        "id": "LT-102",
        "name": "Nivel LT-102 de TK-102",
        "target": "TK-102",
        "mode": "process",
        "simulated_value": None,
        "fault": "none",
        "line_fault": "none",
    }
    pt = by_id(after["sensors"], "PT-102")
    assert pt["mode"] == "curve"
    assert pt["curve"]["start_when"]["sensor_id"] == "LT-102"
    assert by_id(after["digital_sensors"], "LSH-102") == {
        **by_id(plant["digital_sensors"], "LSH-101"),
        "id": "LSH-102",
        "target": "TK-102",
        "tag": None,
        "mode": "process",
        "forced_value": None,
        "fault": "none",
    }
    assert after["sensors"][: len(plant["sensors"])] == plant["sensors"]


def test_curve_keeps_its_trigger_if_that_sensor_is_not_copied(
    client: TestClient, plant: dict[str, Any]
) -> None:
    sensors = [{"source_id": "PT-101", "id": "PT-102"}]
    r = client.post(URL, json={"source_id": "TK-101", "id": "TK-102", "sensors": sensors})
    assert by_id(r.json()["sensors"], "PT-102")["curve"]["start_when"]["sensor_id"] == "LT-101"


def test_plant_inputs_keep_their_own_value_but_not_the_faults(
    client: TestClient, plant: dict[str, Any]
) -> None:
    assert client.post(URL, json={"source_id": "AI-1", "id": "AI-2"}).status_code == 201
    r = client.post(URL, json={"source_id": "DI-1", "id": "DI-2", "name": "Puerta 2"})
    assert r.status_code == 201, r.text
    ai = by_id(r.json()["sensors"], "AI-2")
    assert (ai["mode"], ai["simulated_value"], ai["line_fault"]) == ("simulated", 300.0, "none")
    di = by_id(r.json()["digital_sensors"], "DI-2")
    assert (di["name"], di["contact"], di["initial_state"]) == ("Puerta 2", "NC", True)
    assert (di["mode"], di["forced_value"]) == ("process", None)
    assert len(r.json()["components"]) == len(plant["components"])


def test_plc_mapping_is_not_copied(client: TestClient, plant: dict[str, Any]) -> None:
    m = {
        "signal_id": "DI-1", "transport": "s7", "direction": "twin_to_plc", "plc_type": "BOOL",
        "area": "M", "byte_offset": 0, "bit_offset": 0,
    }  # fmt: skip
    assert client.put(f"{P}/mapping/signals/DI-1", json=m).status_code == 200
    before = client.get(f"{P}/mapping").json()
    assert client.post(URL, json={"source_id": "DI-1", "id": "DI-2"}).status_code == 201
    after = client.get(f"{P}/mapping").json()
    assert after["mapping"] == before["mapping"]
    assert "DI-2" in {s["id"] for s in client.get(f"{P}/plant/signals").json()}


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"source_id": "nope", "id": "X"}, 404, "source_not_found"),
        ({"source_id": "LT-101", "id": "X"}, 404, "source_not_found"),  # sensor de un equipo
        ({"source_id": "TK-101", "id": "TK-101"}, 409, "id_exists"),
        ({"source_id": "TK-101", "id": "LT-101"}, 409, "id_exists"),
        ({"source_id": "TK-101", "id": "k1"}, 409, "id_exists"),
        ({"source_id": "DI-1", "id": "AI-1"}, 409, "id_exists"),
        (
            {"source_id": "TK-101", "id": "N", "sensors": [{"source_id": "LT-101", "id": "N"}]},
            409,
            "id_exists",
        ),
        (
            {"source_id": "TK-101", "id": "N", "sensors": [{"source_id": "AI-1", "id": "A"}]},
            422,
            "sensor_not_in_source",
        ),
        (
            {"source_id": "AI-1", "id": "N", "sensors": [{"source_id": "AI-1", "id": "A"}]},
            422,
            "sensor_not_in_source",
        ),
        (
            {
                "source_id": "TK-101",
                "id": "N",
                "sensors": [{"source_id": "LT-101", "id": i} for i in ("A", "B")],
            },
            422,
            "duplicate_sensor",
        ),
    ],
)
def test_rejected_duplicates_change_nothing(
    client: TestClient, plant: dict[str, Any], body: dict[str, Any], status: int, code: str
) -> None:
    r = client.post(URL, json=body)
    assert (r.status_code, r.json()["error"]["code"]) == (status, code)
    assert client.get(f"{P}/plant").json() == plant


@pytest.mark.parametrize("bad", ["", "con espacio", "a.b", "x" * 65])
def test_new_id_must_be_valid(client: TestClient, plant: dict[str, Any], bad: str) -> None:
    assert client.post(URL, json={"source_id": "TK-101", "id": bad}).status_code == 422
