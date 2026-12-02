import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.catalog import COMPONENT_CLASSES, component_types, union_kinds
from app.domain.components import GasTank, Valve
from app.domain.templates import BUILTIN_TEMPLATES, ComponentTemplate, instantiate
from tests.conftest import gas_tank, sensor, valve, water_tank

C = "/api/v1/catalog"
P = "/api/v1/plant"


# --- registro -------------------------------------------------------------------------------
def test_registry_matches_component_union() -> None:
    assert set(COMPONENT_CLASSES) == union_kinds()


def test_component_types_have_schema_and_ports() -> None:
    types = {t.kind: t for t in component_types()}
    assert set(types) == union_kinds()
    for t in types.values():
        assert (
            t.label and t.summary and t.ports == (["inlet", "outlet"] if t.kind != "motor" else [])
        )
        assert "properties" in t.json_schema


# --- señales declaradas ---------------------------------------------------------------------
def signals_of(component: dict) -> dict[str, tuple[str, str]]:  # type: ignore[type-arg]
    from app.domain.catalog import COMPONENT_ADAPTER

    c = COMPONENT_ADAPTER.validate_python(component)
    return {s.id: (s.direction, s.data_type) for s in c.signals()}


def test_water_tank_signals() -> None:
    assert signals_of(water_tank("t1")) == {
        f"t1.{n}": ("feedback", "bool") for n in ("lsll", "lsl", "lsh", "lshh")
    }


def test_gas_tank_signals() -> None:
    assert signals_of(gas_tank("g1")) == {
        "g1.psl": ("feedback", "bool"),
        "g1.psh": ("feedback", "bool"),
    }


def test_valve_signals_depend_on_actuation() -> None:
    on_off = signals_of(valve("v1", "water", actuation="on_off", initial_position=0.0))
    assert on_off["v1.open_cmd"] == ("command", "bool")
    assert "v1.position_sp" not in on_off
    mod = signals_of(valve("v2", "water", actuation="proportional"))
    assert mod["v2.position_sp"] == ("command", "real")
    assert mod["v2.zso"] == ("feedback", "bool") and mod["v2.zsc"] == ("feedback", "bool")


def test_legacy_modulating_actuation_is_normalised() -> None:
    legacy = valve("v3", "water", actuation="proportional")
    legacy["actuation"] = "modulating"
    assert Valve.model_validate(legacy).actuation == "proportional"
    legacy["actuation"] = "nonsense"
    with pytest.raises(ValidationError):
        Valve.model_validate(legacy)


# --- plantillas -----------------------------------------------------------------------------
@pytest.mark.parametrize("template", BUILTIN_TEMPLATES, ids=lambda t: t.id)
def test_builtin_templates_instantiate(template: ComponentTemplate) -> None:
    component = instantiate(template, "inst_01")
    assert component.id == "inst_01" and component.kind == template.kind
    assert component.name == template.name


def test_builtin_ids_unique() -> None:
    ids = [t.id for t in BUILTIN_TEMPLATES]
    assert len(ids) == len(set(ids))


def test_overrides_and_name() -> None:
    template = next(t for t in BUILTIN_TEMPLATES if t.id == "gas_tank")
    c = instantiate(template, "h2_a", "Mi depósito", {"volume_m3": 0.2, "gas": "h2"})
    assert isinstance(c, GasTank)
    assert c.name == "Mi depósito" and c.volume_m3 == 0.2 and c.gas == "h2"


def test_invalid_override_raises_validation_error() -> None:
    template = next(t for t in BUILTIN_TEMPLATES if t.id == "gas_tank")
    with pytest.raises(ValidationError):
        instantiate(template, "h2_a", None, {"burst_pa": 1.0})


@pytest.mark.parametrize("key", ["kind", "id"])
def test_reserved_overrides_rejected(key: str) -> None:
    template = BUILTIN_TEMPLATES[0]
    with pytest.raises(ValueError, match="sobrescribir"):
        instantiate(template, "x", None, {key: "otro"})


def test_template_with_invalid_params_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ComponentTemplate(id="malo", kind="valve", name="Malo", params={"kv_max_m3h": -1})
    with pytest.raises(ValidationError):
        ComponentTemplate(id="malo", kind="motor", name="Malo")


# --- API ------------------------------------------------------------------------------------
def test_api_component_types(client: TestClient) -> None:
    kinds = {t["kind"] for t in client.get(f"{C}/component-types").json()}
    assert kinds == {"water_tank", "gas_tank", "valve", "motor", "compressor"}


def test_api_list_templates_and_filter(client: TestClient) -> None:
    all_t = client.get(f"{C}/templates").json()
    assert len(all_t) == len(BUILTIN_TEMPLATES)
    assert all(t["builtin"] for t in all_t)
    valves = client.get(f"{C}/templates", params={"kind": "valve"}).json()
    assert valves and {t["kind"] for t in valves} == {"valve"}
    on_off = next(t for t in valves if t["id"] == "valve_on_off")
    assert {s["suffix"] for s in on_off["signals"]} == {"open_cmd", "zso", "zsc"}


def test_api_custom_template_lifecycle(client: TestClient) -> None:
    body = {
        "id": "mi_valvula",
        "kind": "valve",
        "name": "Mi válvula",
        "params": {
            "fluid": "h2",
            "actuation": "on_off",
            "kv_max_m3h": 2.0,
            "stroke_time_s": 1.5,
            "fail_position": "closed",
            "initial_position": 0.0,
        },
    }
    assert client.post(f"{C}/templates", json=body).status_code == 201
    assert client.post(f"{C}/templates", json=body).json()["error"]["code"] == "template_exists"
    assert client.get(f"{C}/templates/mi_valvula").json()["builtin"] is False
    assert client.delete(f"{C}/templates/mi_valvula").status_code == 204
    assert client.get(f"{C}/templates/mi_valvula").status_code == 404


def test_api_cannot_delete_or_shadow_builtin(client: TestClient) -> None:
    r = client.delete(f"{C}/templates/valve_on_off")
    assert r.status_code == 409 and r.json()["error"]["code"] == "template_builtin"
    assert client.delete(f"{C}/templates/nada").status_code == 404
    shadow = {"id": "valve_on_off", "kind": "valve", "name": "x", "params": {}}
    assert client.post(f"{C}/templates", json=shadow).status_code in (409, 422)


def test_api_invalid_custom_template_is_422(client: TestClient) -> None:
    bad = {"id": "roto", "kind": "valve", "name": "x", "params": {"kv_max_m3h": -3}}
    assert client.post(f"{C}/templates", json=bad).status_code == 422


def test_api_create_from_template(client: TestClient) -> None:
    r = client.post(
        f"{P}/components/from-template",
        json={
            "template_id": "valve_proportional",
            "id": "v_h2_01",
            "overrides": {"kv_max_m3h": 6},
        },
    )
    assert r.status_code == 201
    assert r.json()["id"] == "v_h2_01" and r.json()["kv_max_m3h"] == 6
    assert client.get(f"{P}/components/v_h2_01").status_code == 200


def test_api_from_template_errors(client: TestClient) -> None:
    ok = {"template_id": "water_tank", "id": "t1"}
    assert client.post(f"{P}/components/from-template", json=ok).status_code == 201
    assert client.post(f"{P}/components/from-template", json=ok).json()["error"]["code"] == (
        "component_exists"
    )
    nf = client.post(f"{P}/components/from-template", json={**ok, "template_id": "no", "id": "t2"})
    assert nf.status_code == 404 and nf.json()["error"]["code"] == "template_not_found"
    ov = client.post(
        f"{P}/components/from-template", json={**ok, "id": "t3", "overrides": {"id": "x"}}
    )
    assert ov.status_code == 422 and ov.json()["error"]["code"] == "override_not_allowed"
    inv = client.post(
        f"{P}/components/from-template", json={**ok, "id": "t4", "overrides": {"height_m": -1}}
    )
    assert inv.status_code == 422 and inv.json()["error"]["code"] == "validation_error"
    assert client.get(f"{P}/components/t4").status_code == 404


def test_api_many_instances_from_one_template(client: TestClient) -> None:
    for i in range(1, 4):
        r = client.post(
            f"{P}/components/from-template",
            json={"template_id": "valve_on_off", "id": f"v_w_{i:02d}"},
        )
        assert r.status_code == 201
    ids = {s["id"] for s in client.get(f"{P}/signals").json()}
    assert {f"v_w_{i:02d}.open_cmd" for i in range(1, 4)} <= ids
    assert len(ids) == 9


def test_api_signals_include_components_and_sensors(client: TestClient) -> None:
    client.post(f"{P}/components", json=gas_tank("h2_01"))
    client.post(f"{P}/sensors", json=sensor("pt_h2"))
    signals = {s["id"]: s for s in client.get(f"{P}/signals").json()}
    assert signals["h2_01.psh"]["source"] == "component"
    assert signals["pt_h2"]["source"] == "sensor" and signals["pt_h2"]["unit"] == "Pa"
    assert signals["pt_h2"]["owner_id"] == "h2_01"
