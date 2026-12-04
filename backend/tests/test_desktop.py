"""Lanzador del ejecutable: entorno por defecto y argumentos (sin arrancar el servidor)."""

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from app import __version__
from app.desktop import (
    configure_environment,
    default_data_dir,
    parse_args,
    relaunch,
    relaunch_environment,
    request_exit,
)


@pytest.fixture(autouse=True)
def _restore_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # configure_environment escribe en os.environ: monkeypatch lo deja como estaba al terminar
    for name in ("ITWIN_DATA_DIR", "ITWIN_STATIC_DIR", "ITWIN_AUTO_UPDATE", "ITWIN_PORT"):
        monkeypatch.setenv(name, "")  # registra la variable para restaurarla al terminar
        monkeypatch.delenv(name)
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


class FakeProc:
    def __init__(self, code: int | None) -> None:
        self.code = code

    def wait(self, timeout: float) -> int:
        if self.code is None:
            raise subprocess.TimeoutExpired("exe", timeout)
        return self.code


def test_relaunch_succeeds_when_new_process_keeps_running() -> None:
    calls: list[dict[str, object]] = []

    def popen(cmd: list[str], **kwargs: object) -> FakeProc:
        calls.append(kwargs)
        return FakeProc(None)

    assert relaunch(popen=popen, sleep=lambda s: None, settle_s=0.01)
    assert len(calls) == 1
    env = calls[0]["env"]
    assert isinstance(env, dict) and env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_relaunch_retries_while_the_exe_is_locked() -> None:
    attempts: list[int] = []
    waits: list[float] = []

    def popen(cmd: list[str], **kwargs: object) -> FakeProc:
        attempts.append(1)
        if len(attempts) == 1:
            raise PermissionError("[WinError 32] archivo en uso")  # antivirus analizando
        if len(attempts) == 2:
            return FakeProc(1)  # muere al arrancar
        return FakeProc(None)

    assert relaunch(popen=popen, sleep=waits.append, settle_s=0.01)
    assert len(attempts) == 3 and waits == [1.0, 2.0]


def test_relaunch_gives_up_after_all_attempts() -> None:
    def popen(cmd: list[str], **kwargs: object) -> FakeProc:
        raise OSError("bloqueado")

    waits: list[float] = []
    assert not relaunch(popen=popen, sleep=waits.append, attempts=3, settle_s=0.01)
    assert waits == [1.0, 2.0]


def test_keep_running_flag() -> None:
    assert parse_args(["--keep-running"]).keep_running
    assert not parse_args([]).keep_running


def test_request_exit_sets_uvicorn_flag() -> None:
    class Server:
        should_exit = False

    server = Server()
    request_exit(server)
    assert server.should_exit


def test_relaunch_does_not_inherit_the_old_bundle_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # El frontend del proceso viejo vive en su carpeta _MEI, que se borra al salir: el proceso
    # nuevo debe calcular la suya (antes heredaba la vieja y GET / daba 404).
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "_MEI_viejo"), raising=False)
    monkeypatch.setenv("ITWIN_PORT", "8100")  # definida por el usuario: se conserva
    monkeypatch.setattr("app.desktop._launcher_vars", set())
    configure_environment(no_update=False)
    env = relaunch_environment()
    assert "ITWIN_STATIC_DIR" not in env and "ITWIN_DATA_DIR" not in env
    assert env["ITWIN_PORT"] == "8100"
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_relaunch_keeps_paths_the_user_defined(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ITWIN_STATIC_DIR", "/mi/frontend")
    monkeypatch.setattr("app.desktop._launcher_vars", set())
    configure_environment(no_update=False)
    assert relaunch_environment()["ITWIN_STATIC_DIR"] == "/mi/frontend"
