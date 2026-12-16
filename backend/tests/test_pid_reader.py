"""Lector de P&ID: PDF vectorial (texto con coordenadas, burbujas ISA, confianza) y lector
opcional con IA (con un cliente falso: sin red ni API key real)."""

import base64
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.plant_import.pdf_reader import from_pdf, render_tiles
from app.plant_import.sources import NoTextError, shape_confidence
from app.plant_import.vision import VisionReader, VisionSettings
from tests.conftest import local_client
from tests.pdf_helpers import make_pdf

PID = make_pdf(
    [
        [
            (100, 500, 10, "FT"),  # burbuja: letras encima…
            (102, 488, 10, "101"),  # …y número debajo
            (300, 500, 10, "03-XV-101   P-201A"),
            (300, 300, 8, '2"-W-1001-A1A'),  # número de línea: no es un equipo
            (500, 100, 8, "DRAWING No. 1234-PID-0001 REV 2"),  # cajetín
        ],
        [(50, 50, 12, "HPS-01 XV-101 03-XV-101")],
    ]
)
BLANK = make_pdf([[]])


def by_tag(items: list[Any]) -> dict[str, Any]:
    return {i["tag"] if isinstance(i, dict) else i.tag: i for i in items}


# --- forma y confianza --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tag", "conf"),
    [
        ("03-XV-101", 0.95),
        ("FT101", 0.95),
        ("U1-PIC-201A", 0.95),
        ("HPS-01", 0.95),
        ("W-1001-A1A", 0.6),
        ("100-PW-1001-CS1", 0.4),
        ("REV-20261208", 0.4),
    ],
)
def test_shape_confidence(tag: str, conf: float) -> None:
    assert shape_confidence(tag) == conf


# --- PDF vectorial ------------------------------------------------------------------------------
def test_pdf_text_tags_bubbles_and_title_block() -> None:
    ex = from_pdf("pid.pdf", PID)
    tags = by_tag(ex.tags)
    assert set(tags) == {"03-XV-101", "P-201A", "FT-101", "1234-PID-0001", "HPS-01", "XV-101"}
    assert tags["FT-101"].hint == "burbuja ISA unida" and tags["FT-101"].confidence == 0.8
    assert tags["03-XV-101"].page == 1 and tags["03-XV-101"].confidence == 0.95
    assert tags["HPS-01"].page == 2
    assert tags["1234-PID-0001"].confidence < 0.5 and "cajetín" in tags["1234-PID-0001"].hint
    assert "2 pág." in ex.detail


def test_pdf_page_limit_warns() -> None:
    ex = from_pdf("pid.pdf", PID, max_pages=1)
    assert "HPS-01" not in by_tag(ex.tags)
    assert ex.warnings and "1 de 2" in ex.warnings[0]


def test_pdf_without_text_asks_for_ai() -> None:
    with pytest.raises(NoTextError, match="Leer con IA"):
        from_pdf("escaneado.pdf", BLANK)


def test_render_tiles_grid_and_png() -> None:
    tiles, pages = render_tiles("pid.pdf", PID, max_pages=1, grid=2, tile_px=400)
    assert pages == 2 and len(tiles) == 4
    assert all(t.png.startswith(b"\x89PNG\r\n\x1a\n") and t.page == 1 for t in tiles)
    assert tiles[3].label == "página 1, zona 2-2 de 2x2"
    one, _ = render_tiles("pid.pdf", PID, max_pages=2, grid=1, tile_px=300)
    assert [t.label for t in one] == ["página 1", "página 2"]


# --- API: PDF vectorial -------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("ITWIN_DATA_DIR", str(tmp_path))
    with local_client(create_app()) as c:
        yield c


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def preview(client: TestClient, name: str, data: bytes, reader: str = "text") -> Any:
    return client.post(
        "/api/v1/plant/import/preview",
        json={"file": {"name": name, "content_base64": b64(data)}, "reader": reader},
    )


def test_api_pdf_preview_with_confidence(client: TestClient) -> None:
    r = preview(client, "pid.pdf", PID)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reader"] == "text"
    items = by_tag(body["items"])
    xv = items["03-XV-101"]
    assert xv["template_id"] == "valve_on_off" and xv["confidence"] == 0.95 and xv["selected"]
    assert xv["page"] == 1
    # FT sin regla: confianza baja, no se marca
    assert items["FT-101"]["status"] == "unknown" and items["FT-101"]["confidence"] == 0.4
    assert body["low_confidence"] >= 2


def test_api_low_confidence_new_item_is_unselected(client: TestClient) -> None:
    # tag con regla pero con forma dudosa (4 segmentos): se propone desmarcado
    r = client.post("/api/v1/plant/import/preview", json={"text": "100-XV-1001-CS1"})
    item = r.json()["items"][0]
    assert item["status"] == "new" and item["confidence"] == 0.4 and not item["selected"]
    assert "Confianza baja" in item["message"]


def test_api_scanned_pdf_reports_no_text(client: TestClient) -> None:
    r = preview(client, "escaneado.pdf", BLANK)
    assert r.status_code == 422 and r.json()["error"]["code"] == "import_no_text"


# --- lector con IA ------------------------------------------------------------------------------
class FakeMessages:
    def __init__(self, replies: list[dict[str, Any]], stop: str = "end_turn") -> None:
        self.replies = replies
        self.stop = stop
        self.calls: list[dict[str, Any]] = []
        self.lock = threading.Lock()

    def create(self, **kwargs: Any) -> Any:
        with self.lock:
            n = len(self.calls)
            self.calls.append(kwargs)
        reply = self.replies[n % len(self.replies)]
        return SimpleNamespace(
            stop_reason=self.stop,
            content=[SimpleNamespace(type="text", text=json.dumps(reply))],
            usage=SimpleNamespace(input_tokens=1000, output_tokens=50),
        )


class FakeClient:
    def __init__(self, messages: FakeMessages) -> None:
        self.beta = SimpleNamespace(messages=messages)


def fake_factory(messages: FakeMessages, keys: list[str]) -> Any:
    def factory(api_key: str) -> FakeClient:
        keys.append(api_key)
        return FakeClient(messages)

    return factory


REPLY_A = {
    "tags": [
        {"tag": "xv-101", "symbol": "válvula de bola", "service": "Entrada", "confidence": 1.0},
        {"tag": "P-201A", "symbol": "bomba centrífuga", "service": "", "confidence": 0.5},
        {"tag": "nota", "symbol": "", "service": "", "confidence": 0.9},
    ]
}
REPLY_B = {"tags": [{"tag": "P-201A", "symbol": "bomba", "service": "Bomba", "confidence": 0.9}]}


def test_vision_reader_merges_tiles() -> None:
    messages = FakeMessages([REPLY_A, REPLY_B])
    keys: list[str] = []
    settings = VisionSettings(enabled=True, max_pages=1, grid=2)
    ex = VisionReader(settings, "sk-test", fake_factory(messages, keys)).read("pid.pdf", PID)
    assert keys == ["sk-test"] and len(messages.calls) == 4  # 1 página × 2×2 zonas
    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_config"]["format"]["type"] == "json_schema"
    assert call["messages"][0]["content"][0]["source"]["media_type"] == "image/png"
    tags = by_tag(ex.tags)
    assert set(tags) == {"XV-101", "P-201A"}
    assert tags["XV-101"].confidence == 0.9  # tope de la IA
    assert tags["XV-101"].hint == "IA: válvula de bola" and tags["XV-101"].description == "Entrada"
    assert tags["P-201A"].confidence == 0.81 and tags["P-201A"].description == "Bomba"
    assert "4 zonas" in ex.detail and "4000 tokens" in ex.detail
    assert any("sin forma de tag" in w for w in ex.warnings)
    assert any("1 de 2" in w for w in ex.warnings)


def test_vision_reader_sends_images_whole() -> None:
    messages = FakeMessages([REPLY_B])
    reader = VisionReader(VisionSettings(enabled=True), "k", fake_factory(messages, []))
    ex = reader.read("foto.jpg", b"\xff\xd8\xff fake jpeg")
    assert len(messages.calls) == 1
    assert messages.calls[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"
    assert [t.tag for t in ex.tags] == ["P-201A"]


@pytest.fixture
def ai(client: TestClient) -> tuple[TestClient, FakeMessages, list[str]]:
    messages = FakeMessages([REPLY_A])
    keys: list[str] = []
    client.app.state.vision_client_factory = fake_factory(messages, keys)  # type: ignore[attr-defined]
    return client, messages, keys


def test_vision_is_disabled_by_default_and_needs_key(
    ai: tuple[TestClient, FakeMessages, list[str]], tmp_path: Path
) -> None:
    client, messages, _ = ai
    status = client.get("/api/v1/plant/import/vision").json()
    assert status["settings"]["enabled"] is False and status["has_api_key"] is False
    assert status["pdf_available"] is True
    r = preview(client, "pid.pdf", PID, "vision")
    assert r.status_code == 409 and r.json()["error"]["code"] == "vision_disabled"

    settings = status["settings"] | {"enabled": True}
    assert client.put("/api/v1/plant/import/vision", json=settings).status_code == 200
    assert json.loads((tmp_path / "vision_settings.json").read_text())["enabled"] is True
    r = preview(client, "pid.pdf", PID, "vision")
    assert r.status_code == 409 and r.json()["error"]["code"] == "vision_no_key"
    assert messages.calls == []


def test_vision_api_key_is_never_returned(ai: tuple[TestClient, FakeMessages, list[str]]) -> None:
    client, _, _ = ai
    secret = "sk-ant-api03-" + "x" * 40
    assert (
        client.put("/api/v1/plant/import/vision/api-key", json={"api_key": "corta"}).status_code
        == 422
    )
    r = client.put("/api/v1/plant/import/vision/api-key", json={"api_key": secret})
    assert r.status_code == 200 and r.json()["has_api_key"] is True
    assert secret not in r.text and secret not in client.get("/api/v1/plant/import/vision").text
    r = client.delete("/api/v1/plant/import/vision/api-key")
    assert r.json()["has_api_key"] is False


def test_vision_preview_end_to_end(ai: tuple[TestClient, FakeMessages, list[str]]) -> None:
    client, messages, keys = ai
    settings = client.get("/api/v1/plant/import/vision").json()["settings"]
    client.put("/api/v1/plant/import/vision", json=settings | {"enabled": True, "grid": 1})
    client.put("/api/v1/plant/import/vision/api-key", json={"api_key": "sk-ant-" + "y" * 30})
    r = preview(client, "escaneado.pdf", PID, "vision")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reader"] == "vision" and keys == ["sk-ant-" + "y" * 30]
    assert len(messages.calls) == 2  # 2 páginas × 1 zona
    xv = by_tag(body["items"])["XV-101"]
    assert xv["template_id"] == "valve_on_off" and xv["hint"] == "IA: válvula de bola"
    assert xv["confidence"] == 0.9 and xv["name"] == "Entrada" and xv["selected"]


def test_vision_text_is_rejected(client: TestClient) -> None:
    r = client.post("/api/v1/plant/import/preview", json={"text": "XV-1", "reader": "vision"})
    assert r.status_code == 422


def test_vision_refusal_and_bad_output(ai: tuple[TestClient, FakeMessages, list[str]]) -> None:
    client, messages, _ = ai
    settings = client.get("/api/v1/plant/import/vision").json()["settings"]
    client.put("/api/v1/plant/import/vision", json=settings | {"enabled": True, "grid": 1})
    client.put("/api/v1/plant/import/vision/api-key", json={"api_key": "sk-ant-" + "z" * 30})
    messages.stop = "refusal"
    r = preview(client, "foto.png", b"\x89PNG fake", "vision")
    assert r.status_code == 502 and r.json()["error"]["code"] == "vision_refused"
    messages.stop = "end_turn"
    messages.replies = [{"otra": 1}]
    r = preview(client, "foto.png", b"\x89PNG fake", "vision")
    assert r.json()["error"]["code"] == "vision_bad_output"
    r = preview(client, "foto.bmp", b"BM", "vision")
    assert r.status_code == 422 and "PNG" in r.json()["error"]["message"]


def test_vision_sdk_errors_are_translated(ai: tuple[TestClient, FakeMessages, list[str]]) -> None:
    import anthropic
    import httpx2

    client, _, _ = ai

    def failing(api_key: str) -> Any:
        def create(**kwargs: Any) -> Any:
            raise anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))

        return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))

    client.app.state.vision_client_factory = failing  # type: ignore[attr-defined]
    settings = client.get("/api/v1/plant/import/vision").json()["settings"]
    client.put("/api/v1/plant/import/vision", json=settings | {"enabled": True})
    client.put("/api/v1/plant/import/vision/api-key", json={"api_key": "sk-ant-" + "w" * 30})
    r = preview(client, "foto.png", b"\x89PNG fake", "vision")
    assert r.status_code == 502 and r.json()["error"]["code"] == "vision_offline"


def test_vision_settings_validation(client: TestClient) -> None:
    settings = client.get("/api/v1/plant/import/vision").json()["settings"]
    for bad in ({"model": "gpt-4"}, {"grid": 4}, {"max_pages": 0}, {"effort": "max"}):
        assert client.put("/api/v1/plant/import/vision", json=settings | bad).status_code == 422
