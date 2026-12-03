"""Lanzador del ejecutable: entorno por defecto y argumentos (sin arrancar el servidor)."""

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from app import __version__
from app.desktop import configure_environment, default_data_dir, parse_args


@pytest.fixture(autouse=True)
def _restore_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # configure_environment escribe en os.environ: monkeypatch lo deja como estaba al terminar
    for name in ("ITWIN_DATA_DIR", "ITWIN_STATIC_DIR", "ITWIN_AUTO_UPDATE"):
        monkeypatch.delenv(name, raising=False)
    yield


def test_default_data_dir_is_outside_the_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", "/tmp/xdg")
    monkeypatch.setenv("LOCALAPPDATA", "C:/Users/u/AppData/Local")
    path = default_data_dir()
    assert path.name in {"industrial-twin", "data"}
    assert "IndustrialTwin" in str(path) or "industrial-twin" in str(path)


def test_configure_environment_respects_existing_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ITWIN_DATA_DIR", "/mis/datos")
    monkeypatch.delenv("ITWIN_AUTO_UPDATE", raising=False)
    configure_environment(no_update=False)
    assert os.environ["ITWIN_DATA_DIR"] == "/mis/datos"
    assert "ITWIN_AUTO_UPDATE" not in os.environ
    configure_environment(no_update=True)
    assert os.environ["ITWIN_AUTO_UPDATE"] == "false"


def test_frozen_executable_serves_the_bundled_frontend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.delenv("ITWIN_STATIC_DIR", raising=False)
    monkeypatch.setenv("ITWIN_DATA_DIR", str(tmp_path / "datos"))
    configure_environment(no_update=False)
    assert Path(os.environ["ITWIN_STATIC_DIR"]) == tmp_path / "frontend"


def test_args_and_version(capsys: pytest.CaptureFixture[str]) -> None:
    args = parse_args(["--port", "8100", "--no-browser", "--no-update"])
    assert args.port == 8100 and args.no_browser and args.no_update and args.host is None
    with pytest.raises(SystemExit):
        parse_args(["--version"])
    assert __version__ in capsys.readouterr().out
