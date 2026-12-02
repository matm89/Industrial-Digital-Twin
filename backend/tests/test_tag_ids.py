"""Los ids admiten tags de planta como ``03-XV-101`` (guion, mayúsculas, dígito inicial)."""

import json
from typing import Annotated, Any

import pytest
from fastapi.testclient import TestClient
from pydantic import Field, TypeAdapter, ValidationError

from app.domain.components import ID_PATTERN
from app.domain.plant import Plant
from tests.test_engine import sensored_water

ID = TypeAdapter(
    Annotated[str, Field(pattern=ID_PATTERN)]
)  # el mismo motor de regex que los modelos

RENAMES = {
    "ta": "03-TK-101",
    "tb": "03-TK-102",
    "v1": "03-XV-101",
    "c1": "03-C-101",
    "c2": "03-C-102",
    "lt_a": "03-LT-101",
    "ft_1": "03-FT-101",
    "zt_1": "03-ZT-101",
    "pdt_1": "03-PDT-101",
    "ft_c1": "03-FT-102",
    "lsh_b": "03-LSH-102",
    "pb_open": "03-PB-101",
}
S = "/api/v1/simulation"


def tagged_plant() -> dict[str, Any]:
    text = json.dumps(sensored_water())
    for old, new in RENAMES.items():
        text = text.replace(f'"{old}"', f'"{new}"').replace(f'"{old}.', f'"{new}.')
    return json.loads(text)  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    "good", ["03-XV-101", "XV-101", "a", "tk_1", "A" + "b" * 63, "03-XV-101_B"]
)
def test_ids_accepted(good: str) -> None:
    assert ID.validate_python(good) == good


@pytest.mark.parametrize(
    "bad", ["", "-xv", "_xv", "03.XV", "03 XV", "03/XV", "x" * 65, "ñ1", "xv\n"]
)
def test_ids_rejected(bad: str) -> None:
    with pytest.raises(ValidationError):
        ID.validate_python(bad)


def test_plant_with_tag_ids_validates() -> None:
    plant = Plant.model_validate(tagged_plant())
    assert {c.id for c in plant.components} >= {"03-TK-101", "03-XV-101"}
    assert any(c.source == "03-TK-101.outlet" for c in plant.connections)


def test_bad_port_ref_is_still_rejected() -> None:
    data = tagged_plant()
    data["connections"][0]["source"] = "03-TK-101.lateral"
    with pytest.raises(ValidationError):
        Plant.model_validate(data)


def test_tag_ids_work_through_api_simulation_and_forcings(client: TestClient) -> None:
    body = tagged_plant()
    assert client.put("/api/v1/plant", json=body).status_code == 200
    assert client.get("/api/v1/plant/components/03-XV-101").status_code == 200
    assert client.get("/api/v1/plant/sensors/03-LT-101").status_code == 200
    assert client.post(f"{S}/load").status_code == 200
    r = client.put(f"{S}/inputs", json={"inputs": {"03-XV-101.open_cmd": True}})
    assert r.status_code == 200
    for _ in range(3):
        client.post(f"{S}/step", json={"dt_s": 0.5})
    sig = client.get(f"{S}/signals").json()
    assert "03-LT-101" in sig["analog"] and "03-LSH-102" in sig["digital"]
    assert "03-XV-101.zso" in sig["signals"]

    f = client.put(f"{S}/forcings/analog/03-LT-101", json={"simulated_value": 0.5})
    assert f.status_code == 200
    assert any(a["id"] == "03-LT-101" and a["altered"] for a in f.json()["analog"])
    f = client.put(f"{S}/forcings/digital/03-LSH-102", json={"forced": True})
    assert f.status_code == 200
