"""Vista SCADA (sinóptico): fondo del P&ID sin texto, equipos sobre sus tags, IA opcional."""

import base64
import json
import struct
import zlib
from collections.abc import Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.plant_import.vision import VisionSettings
from app.synoptic import drawing, locate
from app.synoptic.store import SynopticStore
from tests.conftest import local_client, sensor, valve, water_tank
from tests.pdf_helpers import make_pdf
from tests.test_pid_reader import FakeMessages, fake_factory

# ------------------------------------------------------------------------------ utilidades


def raw_pdf(content: str, *, rotate: int = 0, form: str | None = None) -> bytes:
    """PDF de una página A4 apaisada con ``content`` (operadores PDF) y, si se da, un bloque
    (Form XObject /Fm1) con su propio contenido, como los bloques de AutoCAD."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    xobj = " /XObject << /Fm1 6 0 R >>" if form is not None else ""
    rot = f" /Rotate {rotate}" if rotate else ""
    objects.append(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595]{rot} "
        f"/Resources << /Font << /F1 3 0 R >>{xobj} >> /Contents 5 0 R >>".encode()
    )
    stream = content.encode("latin-1")
    objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    if form is not None:
        fs = form.encode("latin-1")
        objects.append(
            b"<< /Type /XObject /Subtype /Form /BBox [0 0 842 595] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Length %d >>\nstream\n"
            % len(fs)
            + fs
            + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for k, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{k} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def text(x: float, y: float, s: float, t: str) -> str:
    return f"BT /F1 {s} Tf {x} {y} Td ({t}) Tj ET"


def gray(png: bytes) -> tuple[int, int, list[bytes]]:
    """Decodifica los PNG en gris (filtro 0) que genera la app."""
    assert png.startswith(b"\x89PNG")
    width, height = struct.unpack(">II", png[16:24])
    pos, idat = 8, b""
    while pos < len(png):
        (length,) = struct.unpack(">I", png[pos : pos + 4])
        kind = png[pos + 4 : pos + 8]
        if kind == b"IDAT":
            idat += png[pos + 8 : pos + 8 + length]
        pos += 12 + length
    raw = zlib.decompress(idat)
    rows = [raw[y * (width + 1) + 1 : (y + 1) * (width + 1)] for y in range(height)]
    return width, height, rows


def dark(png: bytes, x: float, y: float, r: float = 0.02) -> int:
    """Píxeles oscuros alrededor del punto (x, y) en fracciones de la imagen."""
    width, height, rows = gray(png)
    x0, x1 = int((x - r) * width), int((x + r) * width)
    y0, y1 = int((y - r) * height), int((y + r) * height)
    return sum(
        1
        for yy in range(max(y0, 0), min(y1, height))
        for xx in range(max(x0, 0), min(x1, width))
        if rows[yy][xx] < 128
    )


def by_tag(anchors: Sequence[Any]) -> dict[str, Any]:
    return {a.tag: a for a in anchors}


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


# ------------------------------------------------------------------------------ dibujo

LINE = "2 w 50 300 m 800 300 l S"  # línea de proceso horizontal a media altura


def test_vector_pdf_removes_text_and_keeps_lines() -> None:
    pdf = raw_pdf(f"{LINE}\n{text(100, 500, 14, 'XV-101 Entrada')}\n{text(600, 100, 14, 'P-201')}")
    d = drawing.from_pdf("pid.pdf", pdf)
    assert d.kind == "pdf_vector" and d.background_text is not None
    assert (d.width_px, d.height_px) == (2400, 1696)
    a = by_tag(d.anchors)
    assert set(a) == {"XV-101", "P-201"}
    xv = a["XV-101"]
    # el tag es la primera palabra del texto: su centro queda en la parte izquierda del trozo
    assert 0.12 < xv.x < 0.16 and 0.14 < xv.y < 0.17 and xv.source == "text"
    assert dark(d.background_text, xv.x, xv.y) > 20
    assert dark(d.background, xv.x, xv.y) == 0  # texto borrado
    assert dark(d.background, 0.5, 1 - 300 / 595, 0.01) > 20  # la línea sigue


def test_text_inside_blocks_is_removed_too() -> None:
    pdf = raw_pdf("q /Fm1 Do Q", form=text(400, 300, 20, "TK-01"))
    d = drawing.from_pdf("pid.pdf", pdf)
    tk = by_tag(d.anchors)["TK-01"]
    assert dark(d.background_text or b"", tk.x, tk.y) > 20
    assert dark(d.background, tk.x, tk.y) == 0


def test_isa_bubble_is_one_anchor_between_letters_and_number() -> None:
    pdf = make_pdf([[(400, 100, 10, "FT"), (402, 88, 10, "101")]])
    a = by_tag(drawing.from_pdf("pid.pdf", pdf).anchors)["FT-101"]
    assert a.confidence == 0.8
    assert 1 - 101 / 595 < a.y < 1 - 88 / 595


def test_rotated_page_positions_follow_the_view() -> None:
    pdf = raw_pdf(text(100, 500, 14, "XV-101"), rotate=90)
    d = drawing.from_pdf("pid.pdf", pdf)
    assert d.height_px > d.width_px  # apaisada girada: vertical
    xv = by_tag(d.anchors)["XV-101"]
    assert dark(d.background_text or b"", xv.x, xv.y) > 10


def test_repeated_tag_keeps_the_most_reliable() -> None:
    pdf = make_pdf([[(100, 500, 20, "XV-101"), (700, 40, 6, "DRAWING XV-101")]])
    xv = by_tag(drawing.from_pdf("pid.pdf", pdf).anchors)["XV-101"]
    assert xv.x < 0.3 and xv.confidence == 0.95


def test_scanned_pdf_image_and_errors() -> None:
    scanned = drawing.from_file("scan.pdf", raw_pdf(LINE))
    assert scanned.kind == "pdf_raster" and scanned.anchors == []
    assert scanned.background_text is None
    img = drawing.from_file("pid.PNG", b"\x89PNG fake")
    assert (
        img.kind == "image" and img.media_type == "image/png" and img.background == b"\x89PNG fake"
    )
    with pytest.raises(Exception, match="no existe la 3"):
        drawing.from_file("pid.pdf", raw_pdf(LINE), page_no=3)
    with pytest.raises(Exception, match="PDF o como imagen"):
        drawing.from_file("pid.dxf", b"0\nSECTION")


def test_store_persists_layout_and_files(tmp_path: Any) -> None:
    store = SynopticStore(tmp_path)
    layout = store.get()
    layout.source_name, layout.kind = "pid.pdf", "pdf_vector"
    store.replace(layout)
    store.put_blob("background", "image/png", b"png")
    store.put_blob("source", "application/pdf", b"%PDF")
    again = SynopticStore(tmp_path)
    assert again.get().source_name == "pid.pdf"
    assert again.get_blob("background") == ("image/png", b"png")
    assert again.get_blob("source") == ("application/pdf", b"%PDF")
    assert again.get_blob("background_text") is None
    cleared = again.clear()
    assert cleared.kind == "none" and cleared.revision == 1
    assert again.get_blob("background") is None


# ------------------------------------------------------------------------------ API


def plant(c: TestClient) -> None:
    for comp in (
        water_tank("TK-01"),
        valve("XV-101", "water", actuation="on_off", initial_position=0.0),
        valve("XV102", "water"),
    ):
        assert c.post("/api/v1/plant/components", json=comp).status_code == 201
    assert (
        c.post(
            "/api/v1/plant/sensors", json=sensor("LT-01", "LT", "TK-01", range_max=2.0)
        ).status_code
        == 201
    )


PID = raw_pdf(
    "\n".join(
        [
            LINE,
            text(100, 500, 14, "TK-01"),
            text(300, 500, 14, "XV-102"),  # en la planta es XV102: se acepta sin guion
            text(500, 500, 14, "P-999"),  # no es de la planta
        ]
    )
)


def load(c: TestClient, data: bytes = PID, name: str = "pid.pdf", page: int = 1) -> Any:
    return c.post(
        "/api/v1/synoptic/drawing",
        json={"file": {"name": name, "content_base64": b64(data)}, "page": page},
    )


def test_empty_view(client: TestClient) -> None:
    plant(client)
    v = client.get("/api/v1/synoptic").json()
    assert v["layout"]["kind"] == "none" and v["items"] == []
    assert {t["target"] for t in v["unplaced"]} == {"TK-01", "XV-101", "XV102", "LT-01"}
    assert client.get("/api/v1/synoptic/background").status_code == 404


def test_load_drawing_places_equipment_on_its_tags(client: TestClient) -> None:
    plant(client)
    r = load(client)
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["layout"]["kind"] == "pdf_vector" and v["layout"]["text_removed"]
    assert v["layout"]["revision"] == 1
    items = {i["target"]: i for i in v["items"]}
    assert set(items) == {"TK-01", "XV102"}
    assert items["TK-01"]["kind"] == "water_tank" and items["TK-01"]["source"] == "text"
    assert items["XV102"]["subkind"] == "proportional"
    assert {t["target"] for t in v["unplaced"]} == {"XV-101", "LT-01"}
    assert v["unknown_tags"] == ["P-999"]
    (free,) = v["free_tags"]  # para colocar a mano desde el buscador
    assert free["tag"] == "P-999" and 0.55 < free["x"] < 0.65
    clean = client.get("/api/v1/synoptic/background")
    with_text = client.get("/api/v1/synoptic/background?text=true")
    assert clean.headers["content-type"] == "image/png"
    tk = items["TK-01"]
    assert dark(clean.content, tk["x"], tk["y"]) == 0
    assert dark(with_text.content, tk["x"], tk["y"]) > 20


def test_manual_placement_hide_and_reset(client: TestClient) -> None:
    plant(client)
    load(client)
    r = client.put("/api/v1/synoptic/placements/XV-101", json={"x": 0.5, "y": 0.25, "scale": 2})
    assert r.status_code == 200
    item = {i["target"]: i for i in r.json()["items"]}["XV-101"]
    assert (item["x"], item["y"], item["scale"], item["source"]) == (0.5, 0.25, 2, "manual")
    # mover uno colocado automáticamente y luego devolverlo a su tag
    tk = {i["target"]: i for i in client.get("/api/v1/synoptic").json()["items"]}["TK-01"]
    client.put("/api/v1/synoptic/placements/TK-01", json={"x": 0.9, "y": 0.9, "hidden": True})
    moved = {i["target"]: i for i in client.get("/api/v1/synoptic").json()["items"]}["TK-01"]
    assert moved["hidden"] and moved["x"] == 0.9
    back = client.delete("/api/v1/synoptic/placements/TK-01").json()
    again = {i["target"]: i for i in back["items"]}["TK-01"]
    assert (again["x"], again["y"], again["source"]) == (tk["x"], tk["y"], "text")
    assert client.put("/api/v1/synoptic/placements/NOPE", json={"x": 0, "y": 0}).status_code == 404
    assert (
        client.put("/api/v1/synoptic/placements/XV-101", json={"x": 2, "y": 0}).status_code == 422
    )
    # un plano nuevo descarta lo arrastrado
    v = load(client).json()
    assert "XV-101" in {t["target"] for t in v["unplaced"]} and v["layout"]["revision"] == 2


def test_settings_clear_and_bad_files(client: TestClient) -> None:
    plant(client)
    load(client)
    assert (
        client.put("/api/v1/synoptic/settings", json={"symbol_scale": 1.5}).json()["layout"][
            "symbol_scale"
        ]
        == 1.5
    )
    assert client.put("/api/v1/synoptic/settings", json={"symbol_scale": 9}).status_code == 422
    v = client.delete("/api/v1/synoptic").json()
    assert v["layout"]["kind"] == "none" and v["items"] == []
    assert client.get("/api/v1/synoptic/background").status_code == 404
    bad = load(client, b"hola", "pid.dxf")
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "synoptic_invalid"
    assert load(client, PID, page=4).status_code == 422
    img = load(client, b"\x89PNG fake", "foto.png").json()
    assert img["layout"]["kind"] == "image" and img["items"] == []
    assert client.get("/api/v1/synoptic/background?text=true").content == b"\x89PNG fake"


def test_changes_need_the_csrf_header() -> None:
    with TestClient(create_app(), base_url="http://127.0.0.1") as c:
        assert c.put("/api/v1/synoptic/settings", json={"symbol_scale": 1}).status_code == 403


def test_layout_survives_restart(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ITWIN_DATA_DIR", str(tmp_path))
    with local_client(create_app()) as c:
        plant(c)
        load(c)
    with local_client(create_app()) as c:
        v = c.get("/api/v1/synoptic").json()
        assert v["layout"]["source_name"] == "pid.pdf" and len(v["items"]) == 2
        assert c.get("/api/v1/synoptic/background").status_code == 200


# ------------------------------------------------------------------------------ IA opcional

SCAN = raw_pdf(LINE)


def enable_ai(c: TestClient, replies: list[dict[str, Any]]) -> FakeMessages:
    messages = FakeMessages(replies)
    c.app.state.vision_client_factory = fake_factory(messages, [])  # type: ignore[attr-defined]
    c.put("/api/v1/plant/import/vision", json={"enabled": True, "grid": 2})
    c.put("/api/v1/plant/import/vision/api-key", json={"api_key": "sk-ant-test-0123456789"})
    return messages


def test_locate_needs_ai_enabled_key_and_drawing(client: TestClient) -> None:
    plant(client)
    r = client.post("/api/v1/synoptic/locate")
    assert r.status_code == 409 and r.json()["error"]["code"] == "vision_disabled"
    client.put("/api/v1/plant/import/vision", json={"enabled": True})
    assert client.post("/api/v1/synoptic/locate").json()["error"]["code"] == "vision_no_key"
    enable_ai(client, [{"found": []}])
    assert client.post("/api/v1/synoptic/locate").json()["error"]["code"] == "synoptic_no_drawing"


def test_locate_places_missing_tags_from_zones(client: TestClient) -> None:
    plant(client)
    load(client, SCAN, "scan.pdf")
    # cada zona 2×2 contesta lo mismo: en la zona de arriba a la izquierda (0,0) el centro de la
    # zona; el resto, con menos confianza → gana la primera
    replies = [
        {"found": [{"tag": "tk01", "x": 0.5, "y": 0.5, "confidence": 1.0}]},
        {"found": [{"tag": "TK-01", "x": 0.5, "y": 0.5, "confidence": 0.2}]},
        {"found": [{"tag": "XX-1", "x": 0.5, "y": 0.5, "confidence": 1}, {"tag": "LT-01", "x": 3}]},
        {"found": []},
    ]
    messages = enable_ai(client, replies)
    r = client.post("/api/v1/synoptic/locate")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["asked"] == 4 and body["found"] == 1 and "4 zonas" in body["detail"]
    prompt = messages.calls[0]["messages"][0]["content"][1]["text"]
    assert "- TK-01" in prompt and "- LT-01" in prompt
    tk = {i["target"]: i for i in body["view"]["items"]}["TK-01"]
    assert tk["source"] == "vision"
    assert 0.2 < tk["x"] < 0.3 and 0.2 < tk["y"] < 0.3  # centro de la zona de arriba a la izq.
    # ya colocados no se vuelven a pedir
    again = client.post("/api/v1/synoptic/locate").json()
    assert again["asked"] == 3


def test_locate_sends_images_whole() -> None:
    messages = FakeMessages([{"found": [{"tag": "XV-101", "x": 0.1, "y": 0.9, "confidence": 1}]}])
    res = locate.locate(
        "foto.jpg",
        b"\xff\xd8 jpeg",
        "image/jpeg",
        1,
        ["XV-101"],
        VisionSettings(enabled=True),
        "k",
        fake_factory(messages, []),
    )
    assert len(messages.calls) == 1 and res.zones == 1
    assert messages.calls[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"
    (a,) = res.anchors
    assert (a.x, a.y, a.confidence) == (0.1, 0.9, 0.9)
    assert json.loads(json.dumps(locate.SCHEMA))["required"] == ["found"]


def test_change_page_of_the_same_pdf(client: TestClient) -> None:
    plant(client)
    assert client.post("/api/v1/synoptic/page", json={"page": 1}).status_code == 409
    two = make_pdf([[(100, 500, 14, "P-1")], [(100, 500, 14, "TK-01")]])
    v = load(client, two, "dos.pdf").json()
    assert (v["layout"]["page"], v["layout"]["page_count"], v["items"]) == (1, 2, [])
    v = client.post("/api/v1/synoptic/page", json={"page": 2}).json()
    assert v["layout"]["page"] == 2 and [i["target"] for i in v["items"]] == ["TK-01"]
    assert client.post("/api/v1/synoptic/page", json={"page": 3}).status_code == 422
