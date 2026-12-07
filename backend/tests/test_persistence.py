"""Persistencia JSON de la planta y de las plantillas propias."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.plant import Plant
from app.persistence import PersistenceError, write_json_atomic
from app.store import PlantStore, TemplateStore
from tests.conftest import local_client, sensor, valve, water_tank


def make_client(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("ITWIN_DATA_DIR", str(data_dir))
    from app.main import create_app

    return local_client(create_app())


def test_settings_default_is_memory_only() -> None:
    assert Settings().data_dir is None


def test_plant_survives_restart(tmp_path: Path) -> None:
    store = PlantStore(tmp_path)
    store.replace(
        Plant.model_validate(
            {
                "components": [water_tank("t1"), valve("v1", "water")],
                "connections": [{"id": "k1", "source": "t1.outlet", "target": "v1.inlet"}],
                "sensors": [sensor("lt_1", "LT", "t1", range_max=2.0)],
            }
        )
    )
    reloaded = PlantStore(tmp_path).get()
    assert [c.id for c in reloaded.components] == ["t1", "v1"]
    assert [s.id for s in reloaded.sensors] == ["lt_1"]
    assert reloaded == store.get()


def test_every_mutation_is_saved(tmp_path: Path) -> None:
    store = PlantStore(tmp_path)
    plant = Plant.model_validate({"components": [water_tank("t1")]})
    store.add_component(plant.components[0])
    assert len(PlantStore(tmp_path).get().components) == 1
    store.remove_component("t1")
    assert PlantStore(tmp_path).get().components == []


def test_api_changes_persist_and_templates_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make_client(tmp_path, monkeypatch)
    r = client.post("/api/v1/plant/components", json=water_tank("t1"))
    assert r.status_code == 201, r.text
    r = client.post(
        "/api/v1/catalog/templates",
        json={
            "id": "mi_deposito",
            "kind": "water_tank",
            "name": "Mi depósito",
            "params": {k: v for k, v in water_tank("x").items() if k not in ("kind", "id", "name")},
        },
    )
    assert r.status_code == 201, r.text

    again = make_client(tmp_path, monkeypatch)  # "reinicio"
    assert [c["id"] for c in again.get("/api/v1/plant").json()["components"]] == ["t1"]
    ids = {t["id"] for t in again.get("/api/v1/catalog/templates").json()}
    assert "mi_deposito" in ids and "valve_on_off" in ids
    assert again.delete("/api/v1/catalog/templates/mi_deposito").status_code == 204
    assert "mi_deposito" not in {
        t["id"] for t in make_client(tmp_path, monkeypatch).get("/api/v1/catalog/templates").json()
    }


def test_builtin_templates_are_not_written(tmp_path: Path) -> None:
    store = TemplateStore(tmp_path)
    assert not (tmp_path / "templates.json").exists()
    template = store.get("valve_on_off")
    assert template is not None
    store.add(template.model_copy(update={"id": "copia", "builtin": False}))
    saved = json.loads((tmp_path / "templates.json").read_text(encoding="utf-8"))
    assert [t["id"] for t in saved["templates"]] == ["copia"]


def test_corrupt_files_are_reported_not_overwritten(tmp_path: Path) -> None:
    (tmp_path / "plant.json").write_text("{ no es json", encoding="utf-8")
    with pytest.raises(PersistenceError):
        PlantStore(tmp_path)
    assert (tmp_path / "plant.json").read_text(encoding="utf-8") == "{ no es json"

    (tmp_path / "plant.json").write_text('{"components": [{"kind": "nada"}]}', encoding="utf-8")
    with pytest.raises(PersistenceError):
        PlantStore(tmp_path)

    (tmp_path / "templates.json").write_text('{"templates": [{"id": 3}]}', encoding="utf-8")
    with pytest.raises(PersistenceError):
        TemplateStore(tmp_path)


def test_atomic_write_keeps_previous_file_on_failure(tmp_path: Path) -> None:
    target = tmp_path / "x.json"
    write_json_atomic(target, {"a": 1})
    with pytest.raises(TypeError):
        write_json_atomic(target, {"a": object()})
    assert json.loads(target.read_text(encoding="utf-8")) == {"a": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["x.json"]  # sin temporales huérfanos


def test_creates_missing_data_directory(tmp_path: Path) -> None:
    nested = tmp_path / "a" / "b"
    PlantStore(nested).replace(Plant())
    assert (nested / "plant.json").exists()
