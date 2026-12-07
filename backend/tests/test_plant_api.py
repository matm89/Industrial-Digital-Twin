from fastapi.testclient import TestClient

from tests.conftest import gas_tank, valve, water_tank

P = "/api/v1/plant"


def test_empty_plant(client: TestClient) -> None:
    r = client.get(P)
    assert r.status_code == 200
    assert r.json()["components"] == [] and r.json()["schema_version"] == 1


def test_component_crud(client: TestClient) -> None:
    assert client.post(f"{P}/components", json=water_tank()).status_code == 201
    assert client.post(f"{P}/components", json=water_tank()).json()["error"]["code"] == (
        "component_exists"
    )
    assert client.get(f"{P}/components/tank_01").json()["height_m"] == 2.0
    updated = water_tank(height_m=3.0, lshh_m=2.5)
    assert client.put(f"{P}/components/tank_01", json=updated).json()["height_m"] == 3.0
    assert len(client.get(f"{P}/components").json()) == 1
    assert client.delete(f"{P}/components/tank_01").status_code == 204
    assert client.get(f"{P}/components/tank_01").status_code == 404


def test_invalid_component_gives_field_errors(client: TestClient) -> None:
    r = client.post(f"{P}/components", json=gas_tank(burst_pa=1.0))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def test_valve_serialises_fluid_alias(client: TestClient) -> None:
    r = client.post(f"{P}/components", json=valve(fluid="h2"))
    assert r.status_code == 201
    assert r.json()["fluid"] == "h2"


def test_update_rules(client: TestClient) -> None:
    client.post(f"{P}/components", json=water_tank())
    assert client.put(f"{P}/components/otro", json=water_tank()).json()["error"]["code"] == (
        "id_mismatch"
    )
    assert client.put(f"{P}/components/zzz", json=water_tank("zzz")).status_code == 404
    kind = client.put(f"{P}/components/tank_01", json=valve("tank_01"))
    assert kind.json()["error"]["code"] == "kind_change_not_allowed"


def test_connections_and_in_use_delete(client: TestClient) -> None:
    client.post(f"{P}/components", json=water_tank("tank_a"))
    client.post(f"{P}/components", json=valve("v_01"))
    ok = client.post(
        f"{P}/connections", json={"id": "c1", "source": "tank_a.outlet", "target": "v_01.inlet"}
    )
    assert ok.status_code == 201
    in_use = client.delete(f"{P}/components/tank_a")
    assert in_use.status_code == 409 and in_use.json()["error"]["code"] == "component_in_use"
    assert client.delete(f"{P}/connections/c1").status_code == 204
    assert client.delete(f"{P}/components/tank_a").status_code == 204


def test_connection_rejects_mixing(client: TestClient) -> None:
    client.post(f"{P}/components", json=gas_tank("h2_a"))
    client.post(f"{P}/components", json=gas_tank("air_a", "air"))
    r = client.post(
        f"{P}/connections", json={"id": "c1", "source": "h2_a.outlet", "target": "air_a.inlet"}
    )
    assert r.status_code == 422
    assert r.json()["error"]["details"][0]["code"] == "fluid_mismatch"
    assert client.get(f"{P}/connections").json() == []


def test_put_plant_and_validation(client: TestClient) -> None:
    body = {"name": "Banco", "components": [water_tank("t1")], "connections": []}
    assert client.put(P, json=body).status_code == 200  # equipo suelto: se simula aislado
    rep = client.get(f"{P}/validation").json()
    assert rep["valid"] is True
    assert rep["issues"][0]["code"] == "orphan_component"
    assert rep["issues"][0]["severity"] == "warning"
    bad = {"components": [water_tank("t1"), water_tank("t1")], "connections": []}
    r = client.put(P, json=bad)
    assert r.status_code == 422 and r.json()["error"]["code"] == "plant_invalid"
    assert len(client.get(P).json()["components"]) == 1  # no se sobrescribió


def test_validate_body_does_not_store(client: TestClient) -> None:
    body = {
        "components": [gas_tank("h2_a"), gas_tank("air_a", "air")],
        "connections": [{"id": "c1", "source": "h2_a.outlet", "target": "air_a.inlet"}],
    }
    rep = client.post(f"{P}/validate", json=body).json()
    assert rep["valid"] is False
    assert client.get(P).json()["components"] == []


def test_process_variables(client: TestClient) -> None:
    data = client.get(f"{P}/process-variables").json()
    assert data["compressor"] == ["discharge_pressure", "speed_fraction", "suction_pressure"]
    assert data["water_tank"] == ["level", "pressure"]
    assert set(data) == {"water_tank", "gas_tank", "valve", "motor", "compressor", "connection"}


def test_sensor_crud_and_kinds(client: TestClient) -> None:
    from tests.conftest import sensor

    kinds = client.get(f"{P}/sensor-kinds").json()
    assert set(kinds) == {"LT", "PT", "TT", "FT", "MFT", "ZT", "PDT", "ST", "UT", "AI"}
    assert kinds["FT"]["targets"] == ["connection", "valve"]

    client.post(f"{P}/components", json=gas_tank("h2_01"))
    assert client.post(f"{P}/sensors", json=sensor()).status_code == 201
    dup = client.post(f"{P}/sensors", json=sensor())
    assert dup.json()["error"]["code"] == "sensor_exists"
    assert client.get(f"{P}/sensors/pt_101").json()["kind"] == "PT"
    upd = client.put(f"{P}/sensors/pt_101", json=sensor(noise_std=50.0))
    assert upd.json()["noise_std"] == 50.0
    assert client.put(f"{P}/sensors/otro", json=sensor()).json()["error"]["code"] == "id_mismatch"
    assert client.delete(f"{P}/sensors/pt_101").status_code == 204
    assert client.get(f"{P}/sensors/pt_101").status_code == 404


def test_sensor_rejects_bad_target_and_variable(client: TestClient) -> None:
    from tests.conftest import sensor

    client.post(f"{P}/components", json=gas_tank("h2_01"))
    r = client.post(f"{P}/sensors", json=sensor(target="nada"))
    assert r.status_code == 422
    assert r.json()["error"]["details"][0]["code"] == "unknown_target"
    r = client.post(f"{P}/sensors", json=sensor("lt_1", "LT", "h2_01", range_max=2.0))
    assert r.json()["error"]["details"][0]["code"] == "unsupported_variable"
    assert client.get(f"{P}/sensors").json() == []


def test_sensor_blocks_target_deletion(client: TestClient) -> None:
    from tests.conftest import sensor

    client.post(f"{P}/components", json=gas_tank("h2_01"))
    client.post(f"{P}/sensors", json=sensor())
    r = client.delete(f"{P}/components/h2_01")
    assert r.status_code == 409 and r.json()["error"]["details"]["sensors"] == ["pt_101"]
    client.delete(f"{P}/sensors/pt_101")
    assert client.delete(f"{P}/components/h2_01").status_code == 204


def test_connection_with_sensor_cannot_be_deleted(client: TestClient) -> None:
    from tests.conftest import sensor

    client.post(f"{P}/components", json=water_tank("ta"))
    client.post(f"{P}/components", json=valve("v1"))
    client.post(f"{P}/connections", json={"id": "c1", "source": "ta.outlet", "target": "v1.inlet"})
    client.post(f"{P}/sensors", json=sensor("ft_1", "FT", "c1", range_min=0.0, range_max=0.01))
    r = client.delete(f"{P}/connections/c1")
    assert r.status_code == 409 and r.json()["error"]["code"] == "connection_in_use"


def test_validation_report_valid_with_warnings(client: TestClient) -> None:
    from tests.conftest import sensor

    body = {
        "components": [gas_tank("h2_01"), valve("v_h2", "h2"), gas_tank("h2_02")],
        "connections": [
            {"id": "c1", "source": "h2_01.outlet", "target": "v_h2.inlet"},
            {"id": "c2", "source": "v_h2.outlet", "target": "h2_02.inlet"},
        ],
        "sensors": [sensor(range_max=500_000.0)],
    }
    rep = client.post(f"{P}/validate", json=body).json()
    assert rep["valid"] is True
    assert [i["severity"] for i in rep["issues"]] == ["warning"]


def test_sensor_simulated_and_line_fault_via_api(client: TestClient) -> None:
    from tests.conftest import sensor

    client.post(f"{P}/components", json=gas_tank("h2_01"))
    client.post(f"{P}/sensors", json=sensor())
    forced = sensor(mode="simulated", simulated_value=650_000.0, line_fault="intermittent")
    r = client.put(f"{P}/sensors/pt_101", json=forced)
    assert r.status_code == 200
    assert r.json()["simulated_value"] == 650_000.0 and r.json()["line_fault"] == "intermittent"
    out_of_range = sensor(mode="simulated", simulated_value=9e9)
    assert client.put(f"{P}/sensors/pt_101", json=out_of_range).status_code == 422
    assert client.put(f"{P}/sensors/pt_101", json=sensor(mode="simulated")).status_code == 422
    rep = client.get(f"{P}/validation").json()
    warn = {i["code"] for i in rep["issues"] if i["severity"] == "warning"}
    assert {"sensor_simulated", "sensor_line_fault_active"} <= warn


def test_sensor_curve_via_api(client: TestClient) -> None:
    from tests.conftest import sensor

    client.post(f"{P}/components", json=gas_tank("h2_01"))
    client.post(f"{P}/sensors", json=sensor("trig"))
    ramp = sensor(
        "ramp",
        mode="curve",
        curve={
            "start_value": 100_000.0,
            "end_value": 500_000.0,
            "rate_per_s": 50_000.0,
            "on_end": "bounce",
            "start_when": {"sensor_id": "trig", "operator": "above", "threshold": 400_000.0},
        },
    )
    r = client.post(f"{P}/sensors", json=ramp)
    assert r.status_code == 201
    assert r.json()["curve"]["on_end"] == "bounce"
    bad = sensor(
        "ramp2", mode="curve", curve={"start_value": 1.0, "end_value": 1.0, "rate_per_s": 1.0}
    )
    assert client.post(f"{P}/sensors", json=bad).status_code == 422
    ghost = sensor(
        "ramp3",
        mode="curve",
        curve={
            "start_value": 0.0,
            "end_value": 10.0,
            "rate_per_s": 1.0,
            "start_when": {"sensor_id": "nada", "operator": "above", "threshold": 1.0},
        },
    )
    err = client.post(f"{P}/sensors", json=ghost)
    assert err.status_code == 422
    assert err.json()["error"]["details"][0]["code"] == "unknown_trigger_sensor"
