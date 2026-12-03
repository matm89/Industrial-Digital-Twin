# Backend — Industrial Twin

Requisitos: Python >= 3.10.

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"            # [dev] incluye los extras [s7] y [opcua]
uvicorn app.main:app --reload      # http://127.0.0.1:8000/docs
ruff check . ; ruff format --check . ; mypy app ; pytest
```

Extras opcionales: `[s7]` (python-snap7), `[opcua]` (asyncua) y `[plcsim]` (pythonnet, solo Windows con S7-PLCSIM Advanced). Sin ellos el backend arranca y la
conexión con el PLC informa del transporte no disponible.

Ejecutable: `python -m app.desktop --no-update` arranca como lo hace el .exe; el extra `[desktop]`
trae PyInstaller para compilarlo (`docs/23-empaquetado-y-actualizacion.md`).

Sondeo de solo lectura de un PLC (nunca escribe): `python -m app.plc.probe --help`.

## Endpoints (`/api/v1`)
Lista completa en `docs/07-api-design.md` (o en `/docs` con el servidor en marcha): planta,
componentes, conexiones, sensores analógicos y digitales, catálogo, mapping, simulación, forzados y
fallos de sensores, y conexión PLC.

Errores: `{"error": {"code", "message", "details"}}`. La configuración se guarda en JSON en
`ITWIN_DATA_DIR` (`plant.json`, `mapping.json`, `plc.json`, sin secretos). Los ids de equipos y
sensores admiten tags como `03-XV-101`.
