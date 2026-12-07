"""Protección de la API local: host, origen, cabecera anti-CSRF, cabeceras y rutas peligrosas."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, effective_allowed_hosts
from app.main import create_app
from app.plc.plcsim_adapter import DLL_NAME, check_api_dll
from app.security import _host_name

H = {"X-Industrial-Twin": "1"}


@pytest.fixture
def raw() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1")


def test_foreign_host_is_rejected_dns_rebinding(raw: TestClient) -> None:
    r = raw.get("/api/v1/health", headers={"Host": "attacker.example:8000"})
    assert r.status_code == 421 and r.json()["error"]["code"] == "host_not_allowed"
    for host in ("127.0.0.1:8000", "localhost:5173", "[::1]:8000"):
        assert raw.get("/api/v1/health", headers={"Host": host}).status_code == 200


def test_state_changes_need_the_header(raw: TestClient) -> None:
    r = raw.post("/api/v1/simulation/reset")  # lo que enviaría un formulario de otra web
    assert r.status_code == 403 and r.json()["error"]["code"] == "missing_csrf_header"
    assert raw.post("/api/v1/plc/disconnect").status_code == 403
    assert raw.post("/api/v1/plc/disconnect", headers=H).status_code == 200
    assert raw.get("/api/v1/plc").status_code == 200  # leer no lo necesita


def test_foreign_origin_is_rejected(raw: TestClient) -> None:
    bad = {**H, "Origin": "https://evil.example"}
    r = raw.post("/api/v1/plc/disconnect", headers=bad)
    assert r.status_code == 403 and r.json()["error"]["code"] == "origin_not_allowed"
    assert raw.post("/api/v1/plc/disconnect", headers={**H, "Origin": "null"}).status_code == 403
    for ok in ("http://127.0.0.1", "http://localhost:5173"):
        assert raw.post("/api/v1/plc/disconnect", headers={**H, "Origin": ok}).status_code == 200


def test_cors_preflight_does_not_allow_foreign_origins(raw: TestClient) -> None:
    r = raw.options(
        "/api/v1/plc/write-enabled",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "x-industrial-twin,content-type",
        },
    )
    assert "access-control-allow-origin" not in r.headers


def test_beacon_routes_work_without_header(raw: TestClient) -> None:
    assert raw.post("/api/v1/session/clients/tab-1").status_code == 204
    assert raw.post("/api/v1/session/clients/tab-1/close").status_code == 204


def test_security_headers(raw: TestClient) -> None:
    r = raw.get("/api/v1/health")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    docs = raw.get("/docs")
    assert docs.status_code == 200
    assert docs.headers["content-security-policy"] == "frame-ancestors 'none'"


def test_host_name_parsing() -> None:
    assert _host_name("127.0.0.1:8000") == "127.0.0.1"
    assert _host_name("LocalHost") == "localhost"
    assert _host_name("[::1]:8000") == "::1"


def test_network_listen_accepts_any_host_unless_restricted() -> None:
    assert effective_allowed_hosts(Settings(_env_file=None)) == ["127.0.0.1", "localhost", "::1"]
    assert effective_allowed_hosts(Settings(_env_file=None, host="0.0.0.0")) == ["*"]
    own = Settings(_env_file=None, host="0.0.0.0", allowed_hosts=["twin.lab"])
    assert effective_allowed_hosts(own) == ["twin.lab"]


def test_frozen_executable_ignores_dotenv_in_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys

    from app.config import get_settings

    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("ITWIN_UPDATE_REPO=attacker/repo\n")
    monkeypatch.delenv("ITWIN_UPDATE_REPO", raising=False)
    assert get_settings().update_repo == "attacker/repo"  # en desarrollo sí se lee
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert get_settings().update_repo == "matm89/Industrial-Digital-Twin"


# --- DLL de PLCSIM -----------------------------------------------------------------------------
GOOD = rf"C:\Program Files (x86)\Common Files\Siemens\PLCSIMADV\API\6.0\{DLL_NAME}"


@pytest.mark.parametrize(
    "path",
    [
        rf"\\attacker\share\{DLL_NAME}",
        rf"//attacker/share/{DLL_NAME}",
        rf"\\?\UNC\attacker\share\{DLL_NAME}",
        DLL_NAME,  # relativa
        r"C:\temp\evil.dll",
    ],
)
def test_dangerous_api_dll_is_rejected(path: str) -> None:
    with pytest.raises(ValueError):
        check_api_dll(path)


def test_siemens_api_dll_is_accepted() -> None:
    check_api_dll(None)
    check_api_dll(GOOD)
    check_api_dll(rf"D:\Siemens\API\{DLL_NAME.lower()}")


def test_api_rejects_unc_api_dll(client: TestClient) -> None:
    cfg = {"plcsim": {"instance": "PLC_1", "api_dll": rf"\\attacker\share\{DLL_NAME}"}}
    r = client.put("/api/v1/plc/config", json=cfg)
    assert r.status_code == 422 and r.json()["error"]["code"] == "api_dll_not_allowed"
    assert (
        client.put(
            "/api/v1/plc/config", json={"plcsim": {"instance": "PLC_1", "api_dll": GOOD}}
        ).status_code
        == 200
    )
