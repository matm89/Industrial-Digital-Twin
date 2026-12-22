"""Importación de equipos desde listados y P&ID: reglas, extracción, vista previa y alta."""

import base64
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.plant_import.rules import DEFAULT_RULES, ImportRule, classify, tag_codes, tag_to_id
from app.plant_import.sources import extract, from_text
from app.store import ImportRuleStore
from app.tabular import TableFormatError
from tests.conftest import local_client, valve
from tests.test_s7_explorer import make_xlsx


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def preview_file(client: TestClient, name: str, data: bytes) -> dict[str, Any]:
    r = client.post(
        "/api/v1/plant/import/preview", json={"file": {"name": name, "content_base64": b64(data)}}
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def by_tag(preview: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for i in preview["items"]:
        out.setdefault(i["tag"], i)  # el primero de cada tag
    return out


# --- reglas ------------------------------------------------------------------------------------
def test_codes_and_ids() -> None:
    assert tag_codes("U100-XV-101A") == ["U", "XV", "A"]
    assert tag_to_id("03-XV-101") == "03-XV-101"
    assert tag_to_id(" 03 XV/101 ") == "03-XV-101"
    assert tag_to_id("---") is None


def test_classify_exact_before_prefix_and_longest_prefix() -> None:
    rules = [
        ImportRule(code="HP", template_id="gas_tank"),
        ImportRule(code="HPS", template_id="water_tank"),
        ImportRule(code="F", match="prefix", template_id="valve_on_off"),
        ImportRule(code="FC", match="prefix", template_id="valve_proportional"),
    ]
    assert classify("HPS-01", rules)[1] == rules[1]
    assert classify("HP-01", rules)[1] == rules[0]
    assert classify("FCV-3", rules)[1] == rules[3]
    assert classify("FV-3", rules)[1] == rules[2]
    # el primer grupo (área U) no tiene regla: se prueba el siguiente
    code, rule = classify("U100-HP-2", rules)
    assert (code, rule) == ("HP", rules[0])
    assert classify("ZZ-1", rules) == ("ZZ", None)


def test_classify_contains_after_exact_and_prefix() -> None:
    rules = [
        ImportRule(code="XV", template_id="valve_on_off"),
        ImportRule(code="H2", match="contains", template_id="gas_tank"),
        ImportRule(code="-H2-T", match="contains", template_id="water_tank"),
    ]
    # un grupo con regla exacta manda sobre «contiene»
    assert classify("H2-XV-1", rules)[1] == rules[0]
    # sin regla por grupos, gana el «contiene» más largo
    assert classify("03-H2-T01", rules)[1] == rules[2]
    assert classify("ALM-H2-01", rules) == ("ALM", rules[1])
    assert classify("N2-01", rules)[1] is None
    assert ImportRule(code="-h2-", match="contains", template_id="x").code == "-H2-"
    with pytest.raises(ValueError, match="solo letras"):
        ImportRule(code="H2", template_id="gas_tank")


def test_rule_validation() -> None:
    with pytest.raises(ValueError, match="falta la plantilla"):
        ImportRule(code="XV")
    with pytest.raises(ValueError, match="entrada analógica"):
        ImportRule(code="LS", action="analog_input", analog_kind="LSH")
    rule = ImportRule(code="pt", action="analog_input", analog_kind="PT", template_id="x")
    assert (rule.code, rule.template_id) == ("PT", None)
    with pytest.raises(ValueError, match="repetida"):
        from app.plant_import.rules import ImportRules

        ImportRules(rules=[ImportRule(code="XV", template_id="a")] * 2)


def test_rule_store_persists(tmp_path: Path) -> None:
    store = ImportRuleStore(tmp_path)
    assert store.get() == DEFAULT_RULES
    rules = store.get()
    rules.rules = [ImportRule(code="QV", template_id="valve_on_off")]
    store.replace(rules)
    assert ImportRuleStore(tmp_path).get().rules[0].code == "QV"


# --- extracción --------------------------------------------------------------------------------
def test_csv_with_header_and_description() -> None:
    data = "Nº;Tag No.;Servicio\n1;03-XV-101;Entrada H2\n2;HPS-01;Almacén\n3;;vacía\n".encode()
    ex = extract("lista.csv", data)
    assert [(t.tag, t.description, t.row) for t in ex.tags] == [
        ("03-XV-101", "Entrada H2", 2),
        ("HPS-01", "Almacén", 3),
    ]
    assert "Tag No." in ex.detail and "Servicio" in ex.detail


def test_xlsx_without_header_uses_tag_column() -> None:
    data = make_xlsx([["Lista de equipos", ""], ["1", "XV-101"], ["2", "SV-7"]], sheet="Hoja1")
    ex = extract("equipos.xlsx", data)
    assert [t.tag for t in ex.tags] == ["XV-101", "SV-7"]
    assert "sin cabecera" in ex.detail


def test_dxf_texts_and_split_attributes() -> None:
    dxf = "\n".join(
        [
            "0", "SECTION", "2", "ENTITIES",
            "0", "TEXT", "8", "0", "1", "03-XV-101",
            "0", "MTEXT", "1", "{\\fArial|b0;HPS-01}\\PDepósito",
            "0", "INSERT", "2", "BUBBLE",
            "0", "ATTRIB", "1", "PT",
            "0", "ATTRIB", "1", "205",
            "0", "SEQEND",
            "0", "ENDSEC", "0", "EOF",
        ]
    )  # fmt: skip
    tags = [t.tag for t in extract("pid.dxf", dxf.encode()).tags]
    assert tags == ["03-XV-101", "HPS-01", "PT-205"]


def test_free_text_dedupes() -> None:
    ex = from_text("Línea 1: XV-101 abre a HPS-01. Ver XV-101, U1-XV-102 y PSV-12, DN 50 v2.")
    assert [t.tag for t in ex.tags] == ["XV-101", "HPS-01", "U1-XV-102", "PSV-12"]


@pytest.mark.parametrize(
    ("name", "data", "match"),
    [
        ("plano.pdf", b"%PDF-1.7", "no se puede abrir el PDF"),
        ("plano.dwg", b"AC1032", "DXF"),
        ("plano.png", b"\x89PNG", "Leer con IA"),
        ("vacio.csv", b"a;b\n1;2\n", "columna de tags"),
    ],
)
def test_unsupported_sources(name: str, data: bytes, match: str) -> None:
    with pytest.raises(TableFormatError, match=match):
        extract(name, data)


# --- API ---------------------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("ITWIN_DATA_DIR", str(tmp_path))
    with local_client(create_app()) as c:
        yield c


def test_rules_api_roundtrip_and_validation(client: TestClient, tmp_path: Path) -> None:
    rules = client.get("/api/v1/plant/import/rules").json()
    assert {r["code"] for r in rules["rules"]} >= {"XV", "SV", "HPS", "HP"}
    rules["rules"].append(
        {"code": "QV", "template_id": "valve_on_off", "overrides": {"fluid": "h2"}}
    )
    r = client.put("/api/v1/plant/import/rules", json=rules)
    assert r.status_code == 200, r.text
    assert (tmp_path / "import_rules.json").is_file()

    bad: dict[str, Any] = {"rules": [{"code": "QV", "template_id": "no_existe"}]}
    r = client.put("/api/v1/plant/import/rules", json=bad)
    assert r.status_code == 422 and r.json()["error"]["code"] == "import_rules_invalid"
    bad = {"rules": [{"code": "QV", "template_id": "valve_on_off", "overrides": {"fluid": "x"}}]}
    assert client.put("/api/v1/plant/import/rules", json=bad).status_code == 422

    r = client.post("/api/v1/plant/import/rules/reset")
    assert {x["code"] for x in r.json()["rules"]} == {x.code for x in DEFAULT_RULES.rules}


def test_preview_classifies_and_flags(client: TestClient) -> None:
    client.post("/api/v1/plant/components", json=valve("03-XV-100"))
    csv = "Tag;Descripción\n03-XV-100;ya está\n03-XV-101;Entrada\nHPS-01;Almacén\n"
    csv += "03-XV-101;otra vez\nZZ-9;raro\nZZ-10;raro\n03 SV 5;solenoide\n"
    p = preview_file(client, "lista.csv", csv.encode())
    items = by_tag(p)
    assert items["03-XV-100"]["status"] == "exists" and not items["03-XV-100"]["selected"]
    new = items["03-XV-101"]
    assert new["status"] == "new" and new["template_id"] == "valve_on_off" and new["selected"]
    assert new["name"] == "Entrada"
    assert items["HPS-01"]["template_id"] == "gas_tank"
    assert [i["status"] for i in p["items"] if i["tag"] == "03-XV-101"] == ["new", "duplicate"]
    assert items["ZZ-9"]["status"] == "unknown"
    assert p["unknown_codes"] == {"ZZ": 2}
    assert items["03 SV 5"]["id"] == "03-SV-5" and "ajustado" in items["03 SV 5"]["message"]
    assert p["counts"]["new"] == 3


def test_preview_text_and_errors(client: TestClient) -> None:
    r = client.post("/api/v1/plant/import/preview", json={"text": "XV-1 y XV-2"})
    assert [i["tag"] for i in r.json()["items"]] == ["XV-1", "XV-2"]
    r = client.post("/api/v1/plant/import/preview", json={})
    assert r.status_code == 422
    r = client.post(
        "/api/v1/plant/import/preview",
        json={"file": {"name": "p.pdf", "content_base64": b64(b"%PDF-1.4")}},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "import_invalid"


def test_apply_creates_all_or_nothing(client: TestClient) -> None:
    items = [
        {"id": "03-XV-101", "name": "Entrada", "action": "template",
         "template_id": "valve_on_off", "overrides": {"fluid": "h2"}},
        {"id": "HPS-01", "name": "Almacén", "action": "template", "template_id": "gas_tank",
         "overrides": {"gas": "h2"}},
        {"id": "PT-1", "name": "Presión", "action": "analog_input", "analog_kind": "PT"},
    ]  # fmt: skip
    bad = [*items, {"id": "X-1", "name": "x", "action": "template", "template_id": "nada"}]
    r = client.post("/api/v1/plant/import/apply", json={"items": bad})
    assert r.status_code == 422
    assert r.json()["error"]["details"] == [{"id": "X-1", "message": "No existe la plantilla nada"}]
    assert client.get("/api/v1/plant").json()["components"] == []

    r = client.post("/api/v1/plant/import/apply", json={"items": items})
    assert r.status_code == 201, r.text
    assert r.json() == {
        "created": ["03-XV-101", "HPS-01", "PT-1"],
        "components": 2,
        "analog_inputs": 1,
        "digital_inputs": 0,
    }
    plant = client.get("/api/v1/plant").json()
    xv = next(c for c in plant["components"] if c["id"] == "03-XV-101")
    assert xv["fluid"] == "h2" and xv["actuation"] == "on_off"
    assert [s["id"] for s in plant["sensors"]] == ["PT-1"]
    # sueltos: avisos, no errores
    report = client.get("/api/v1/plant/validation").json()
    assert all(i["severity"] == "warning" for i in report["issues"])

    # repetir no duplica ni toca lo existente
    r = client.post("/api/v1/plant/import/apply", json={"items": items[:1]})
    assert r.status_code == 422
    assert "Ya existe" in r.json()["error"]["details"][0]["message"]
