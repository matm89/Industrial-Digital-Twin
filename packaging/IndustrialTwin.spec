# -*- mode: python ; coding: utf-8 -*-
# Ejecutable de un solo fichero con backend + frontend compilado.
#   cd frontend && npm ci && npm run build
#   pip install -e "backend[desktop]"
#   pyinstaller --noconfirm --clean packaging/IndustrialTwin.spec
# El nombre de salida sale de ITWIN_ASSET_NAME (lo fija el workflow de Release).
import importlib.util
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

root = Path(SPECPATH).parent
dist = root / "frontend" / "dist"
if not (dist / "index.html").is_file():
    raise SystemExit("Falta frontend/dist: ejecuta 'npm run build' en frontend/ antes de empaquetar")

name = os.environ.get("ITWIN_ASSET_NAME", "IndustrialTwin")
datas = [(str(dist), "frontend")]
binaries = []
hiddenimports = collect_submodules("app") + collect_submodules("uvicorn")
# adaptadores PLC opcionales: se incluyen si están instalados (pythonnet solo en Windows, PLCSIM).
# keyring: sus backends (Administrador de credenciales de Windows) se descubren por entry points.
# pypdfium2: lector de P&ID en PDF (DLL de PDFium). anthropic: lector con IA (opcional).
for package in (
    "snap7", "asyncua", "pythonnet", "clr_loader", "keyring", "pypdfium2", "pypdfium2_raw",
    "anthropic",
):
    try:
        d, b, h = collect_all(package)
    except Exception:  # noqa: BLE001
        continue
    datas += d
    binaries += b
    hiddenimports += h
if importlib.util.find_spec("clr") is not None:
    hiddenimports.append("clr")  # módulo de pythonnet; se importa de forma perezosa

a = Analysis(
    [str(root / "packaging" / "launcher.py")],
    pathex=[str(root / "backend")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "mypy", "ruff", "tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=name,
    console=True,  # la consola muestra el log; cerrarla detiene el gemelo
    upx=False,
    strip=False,
    debug=False,
)
