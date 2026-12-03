"""Lanzador del ejecutable (.exe en Windows, binario en Linux).

1. Si hay una Release más nueva en GitHub, la descarga, verifica su SHA-256, sustituye el
   ejecutable y lo vuelve a lanzar (``--no-update`` o ``ITWIN_AUTO_UPDATE=false`` lo desactivan).
2. Arranca el backend con el frontend compilado incluido y abre el navegador.

La actualización solo ocurre al arrancar, nunca con una simulación o un enlace PLC en marcha.
Uso en desarrollo: ``python -m app.desktop --no-update``.
"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from app import __version__

log = logging.getLogger("industrial_twin")


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def default_data_dir() -> Path:
    """Carpeta de datos del usuario: la planta y el mapping sobreviven a las actualizaciones."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "IndustrialTwin" / "data"
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "industrial-twin"


def configure_environment(no_update: bool) -> None:
    """Valores por defecto del ejecutable; las variables ``ITWIN_*`` ya definidas mandan."""
    if is_frozen():
        bundle = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        os.environ.setdefault("ITWIN_STATIC_DIR", str(bundle / "frontend"))
    os.environ.setdefault("ITWIN_DATA_DIR", str(default_data_dir()))
    if no_update:
        os.environ["ITWIN_AUTO_UPDATE"] = "false"


def try_self_update() -> bool:
    """Actualiza el ejecutable si procede. Devuelve True si hay que relanzarlo."""
    from app.config import get_settings
    from app.update import UpdateError, UrllibHttp, cleanup_previous, update_executable

    exe = Path(sys.executable).resolve()
    cleanup_previous(exe)
    settings = get_settings()
    if not settings.auto_update:
        log.info("Autoactualización desactivada")
        return False
    log.info("Buscando actualizaciones en github.com/%s …", settings.update_repo)
    try:
        release = update_executable(exe, __version__, settings.update_repo, UrllibHttp(10.0))
    except UpdateError as exc:
        log.warning("No se pudo actualizar (se continúa con la v%s): %s", __version__, exc)
        return False
    if release is None:
        log.info("Versión al día (v%s)", __version__)
        return False
    log.info("Actualizado de v%s a v%s; reiniciando…", __version__, release.version)
    return True


def relaunch() -> None:
    # PyInstaller (onefile): el proceso nuevo debe extraer su propio paquete, no heredar el actual.
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen([sys.executable, *sys.argv[1:]], env=env)  # noqa: S603


def open_browser_when_ready(url: str, host: str, port: int, timeout_s: float = 30.0) -> None:
    def wait_and_open() -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                with socket.create_connection((host, port), timeout=0.5):
                    webbrowser.open(url)
                    return
            except OSError:
                time.sleep(0.25)

    threading.Thread(target=wait_and_open, name="open-browser", daemon=True).start()


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="IndustrialTwin", description="Gemelo digital industrial")
    parser.add_argument("--host", help="interfaz de escucha (por defecto 127.0.0.1)")
    parser.add_argument("--port", type=int, help="puerto (por defecto 8000)")
    parser.add_argument("--no-browser", action="store_true", help="no abrir el navegador")
    parser.add_argument("--no-update", action="store_true", help="no buscar actualizaciones")
    parser.add_argument("--version", action="version", version=f"Industrial Twin {__version__}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    configure_environment(args.no_update)
    if is_frozen() and try_self_update():
        relaunch()
        return 0

    import uvicorn

    from app.config import get_settings
    from app.main import create_app

    settings = get_settings()
    host = args.host or settings.host
    port = args.port or settings.port
    url = f"http://{'127.0.0.1' if host in {'0.0.0.0', '::'} else host}:{port}/"
    log.info("Industrial Twin v%s en %s (datos en %s)", __version__, url, settings.data_dir)
    if not args.no_browser:
        open_browser_when_ready(url, "127.0.0.1" if host in {"0.0.0.0", "::"} else host, port)
    uvicorn.run(create_app(), host=host, port=port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(main())
