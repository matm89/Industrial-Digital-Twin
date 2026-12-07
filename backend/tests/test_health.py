from datetime import datetime
from pathlib import Path

import pytest

from app import __version__
from app.main import create_app
from tests.conftest import local_client

client = local_client(create_app())


def test_health_ok() -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["version"] == __version__
    assert datetime.fromisoformat(body["timestamp"]).tzinfo is not None


def test_unknown_route_uses_error_format() -> None:
    r = client.get("/api/v1/nope")
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["code"] == "not_found"
    assert set(err) == {"code", "message", "details"}


def test_method_not_allowed_uses_error_format() -> None:
    r = client.post("/api/v1/health")
    assert r.status_code == 405
    assert r.json()["error"]["code"] == "http_error"


def test_openapi_documents_health() -> None:
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "/api/v1/health" in r.json()["paths"]


def test_cors_allows_dev_frontend() -> None:
    r = client.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_serves_the_built_frontend_without_hiding_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "index.html").write_text("<html><body>twin ui</body></html>", encoding="utf-8")
    monkeypatch.setenv("ITWIN_STATIC_DIR", str(tmp_path))
    from app.main import create_app

    with local_client(create_app()) as c:
        assert "twin ui" in c.get("/").text
        assert c.get("/api/v1/health").json()["status"] == "ok"
        missing = c.get("/api/v1/no_existe")
        assert missing.status_code == 404 and "error" in missing.json()


def test_no_frontend_mounted_when_directory_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ITWIN_STATIC_DIR", str(tmp_path / "nada"))
    from app.main import create_app

    with local_client(create_app()) as c:
        assert c.get("/").status_code == 404
