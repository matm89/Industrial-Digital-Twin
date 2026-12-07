"""Actualización desde Releases de GitHub: sin red, con un cliente HTTP falso."""

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from app import __version__
from app.main import create_app
from app.update import (
    APP_NAME,
    Release,
    UpdateChecker,
    UpdateError,
    asset_name,
    cleanup_previous,
    download_verified,
    fetch_latest_release,
    install,
    is_newer,
    parse_version,
    update_executable,
)
from tests.conftest import local_client

REPO = "matm89/Industrial-Digital-Twin"
ROOT = Path(__file__).resolve().parents[2]


class FakeHttp:
    def __init__(self, tag: str = "v9.0.0", payload: bytes = b"nuevo binario", **over: Any) -> None:
        self.payload = payload
        self.sha = over.pop("sha", hashlib.sha256(payload).hexdigest())
        self.calls: list[str] = []
        names = [asset_name("Windows", "AMD64"), asset_name("Linux", "x86_64")]
        assets = []
        for name in names:
            assets += [
                {"name": name, "browser_download_url": f"https://dl/{name}"},
                {"name": f"{name}.sha256", "browser_download_url": f"https://dl/{name}.sha256"},
            ]
        self.release: dict[str, Any] = {
            "tag_name": tag,
            "html_url": f"https://github.com/{REPO}/releases/tag/{tag}",
            "assets": assets,
            **over,
        }
        self.fail: Exception | None = None

    def get_json(self, url: str) -> Any:
        self.calls.append(url)
        if self.fail is not None:
            raise self.fail
        return self.release

    def get_text(self, url: str) -> str:
        self.calls.append(url)
        return f"{self.sha}  fichero\n"

    def download(self, url: str, dest: Path) -> str:
        self.calls.append(url)
        dest.write_bytes(self.payload)
        return hashlib.sha256(self.payload).hexdigest()


# --- versiones -------------------------------------------------------------------------------


def test_parse_and_compare_versions() -> None:
    assert parse_version("v0.12.0") == (0, 12, 0)
    assert parse_version("1.2.3") == (1, 2, 3)
    assert is_newer("v0.12.1", "0.12.0")
    assert is_newer("0.13.0", "0.12.9")
    assert not is_newer("v0.12.0", "0.12.0")
    assert not is_newer("0.9.10", "0.12.0")  # numérico, no alfabético
    for bad in ["", "v1.2", "1.2.3-rc1", "latest"]:
        with pytest.raises(ValueError):
            parse_version(bad)


def test_versions_are_the_same_in_backend_frontend_and_pyproject() -> None:
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    pyproject = (ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    assert package["version"] == __version__
    assert 'version = { attr = "app.__version__" }' in pyproject  # una sola fuente


def test_asset_name_per_platform() -> None:
    assert asset_name("Windows", "AMD64") == f"{APP_NAME}-windows-x64.exe"
    assert asset_name("Linux", "x86_64") == f"{APP_NAME}-linux-x64"
    assert asset_name("Darwin", "x86_64") is None
    assert asset_name("Linux", "aarch64") is None


# --- Releases ----------------------------------------------------------------------------------


def test_fetch_latest_release() -> None:
    http = FakeHttp("v0.13.0")
    release = fetch_latest_release(REPO, http)
    assert release.version == "0.13.0" and release.tag == "v0.13.0"
    assert http.calls == [f"https://api.github.com/repos/{REPO}/releases/latest"]
    assert f"{APP_NAME}-linux-x64.sha256" in release.assets


@pytest.mark.parametrize("repo", ["", "sin-barra", "a/b/c", "a/b?x=1"])
def test_invalid_repo_is_rejected_without_network(repo: str) -> None:
    http = FakeHttp()
    with pytest.raises(UpdateError):
        fetch_latest_release(repo, http)
    assert http.calls == []


def test_release_with_invalid_tag_or_body_is_an_error() -> None:
    with pytest.raises(UpdateError, match="versión no válida"):
        fetch_latest_release(REPO, FakeHttp("nightly"))
    http = FakeHttp()
    http.release = {"message": "Not Found"}
    with pytest.raises(UpdateError, match="inesperada"):
        fetch_latest_release(REPO, http)


def test_download_verified_checks_sha256(tmp_path: Path) -> None:
    name = f"{APP_NAME}-linux-x64"
    release = fetch_latest_release(REPO, FakeHttp())
    dest = download_verified(release, name, tmp_path / "bin", FakeHttp())
    assert dest.read_bytes() == b"nuevo binario"

    bad = FakeHttp(sha="0" * 64)
    with pytest.raises(UpdateError, match="no coincide"):
        download_verified(release, name, tmp_path / "bin2", bad)
    assert not (tmp_path / "bin2").exists()

    with pytest.raises(UpdateError, match="SHA-256 válido"):
        download_verified(release, name, tmp_path / "bin3", FakeHttp(sha="no-es-un-hash"))


def test_download_requires_binary_and_checksum(tmp_path: Path) -> None:
    release = Release("9.0.0", "v9.0.0", "https://x", {f"{APP_NAME}-linux-x64": "https://dl/x"})
    with pytest.raises(UpdateError, match="no publica"):
        download_verified(release, f"{APP_NAME}-linux-x64", tmp_path / "bin", FakeHttp())


# --- instalación -------------------------------------------------------------------------------


def test_install_replaces_the_executable_and_cleanup_removes_leftovers(tmp_path: Path) -> None:
    exe = tmp_path / "IndustrialTwin"
    exe.write_bytes(b"viejo")
    new = tmp_path / "IndustrialTwin.download"
    new.write_bytes(b"nuevo")
    install(new, exe)
    assert exe.read_bytes() == b"nuevo" and not new.exists()
    if os.name != "nt":
        assert os.access(exe, os.X_OK)
    (tmp_path / "IndustrialTwin.old").write_bytes(b"viejo")
    cleanup_previous(exe)
    assert not (tmp_path / "IndustrialTwin.old").exists() and exe.exists()


def test_update_executable_installs_only_newer_releases(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.update.asset_name", lambda: f"{APP_NAME}-linux-x64")
    exe = tmp_path / "IndustrialTwin"
    exe.write_bytes(b"viejo")

    assert update_executable(exe, "9.0.0", REPO, FakeHttp("v9.0.0")) is None
    assert exe.read_bytes() == b"viejo"

    release = update_executable(exe, "0.12.0", REPO, FakeHttp("v9.0.0"))
    assert release is not None and release.version == "9.0.0"
    assert exe.read_bytes() == b"nuevo binario"


def test_update_executable_keeps_the_old_binary_if_checksum_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.update.asset_name", lambda: f"{APP_NAME}-linux-x64")
    exe = tmp_path / "IndustrialTwin"
    exe.write_bytes(b"viejo")
    with pytest.raises(UpdateError):
        update_executable(exe, "0.12.0", REPO, FakeHttp("v9.0.0", sha="1" * 64))
    assert exe.read_bytes() == b"viejo"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["IndustrialTwin"]


# --- consulta para la API ----------------------------------------------------------------------


def test_checker_reports_available_up_to_date_and_errors() -> None:
    assert UpdateChecker("0.12.0", REPO, http=FakeHttp("v0.13.0")).check().state == (
        "update_available"
    )
    status = UpdateChecker("0.12.0", REPO, http=FakeHttp("v0.12.0")).check()
    assert status.state == "up_to_date" and status.latest == "0.12.0"
    http = FakeHttp()
    http.fail = UpdateError("sin red")
    status = UpdateChecker("0.12.0", REPO, http=http).check()
    assert status.state == "error" and status.message == "sin red" and status.latest is None


def test_disabled_checker_never_calls_github() -> None:
    http = FakeHttp()
    checker = UpdateChecker("0.12.0", REPO, enabled=False, http=http)
    assert checker.status().state == "disabled"
    assert http.calls == []


def test_status_checks_in_background_and_caches() -> None:
    http = FakeHttp("v0.13.0")
    checker = UpdateChecker("0.12.0", REPO, http=http)
    first = checker.status()
    assert first.state in {"checking", "update_available"}
    thread = checker._thread
    if thread is not None:
        thread.join(timeout=5)
    assert checker.status().state == "update_available"
    assert len(http.calls) == 1  # dentro del TTL no se repite la consulta


def test_version_endpoint_reports_backend_and_latest_release() -> None:
    with local_client(create_app()) as c:
        c.app.state.update_checker = UpdateChecker(  # type: ignore[attr-defined]
            __version__, REPO, http=FakeHttp("v99.0.0")
        )
        c.app.state.update_checker.check()  # type: ignore[attr-defined]
        body = c.get("/api/v1/version").json()
    assert body["backend"] == __version__
    assert body["packaged"] is False and body["auto_update"] is False
    assert body["update"]["latest"] == "99.0.0"
    assert body["update"]["state"] == "update_available"
    assert body["update"]["release_url"].endswith("/v99.0.0")


def test_version_endpoint_without_update_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ITWIN_UPDATE_CHECK", "false")
    with local_client(create_app()) as c:
        body = c.get("/api/v1/version").json()
    assert body["update"] == {
        "current": __version__,
        "latest": None,
        "state": "disabled",
        "release_url": None,
        "checked_at": None,
        "message": None,
    }
