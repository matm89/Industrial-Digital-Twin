# Backend — Industrial Twin

Requisitos: Python >= 3.10.

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"
uvicorn app.main:app --reload      # http://127.0.0.1:8000/docs
ruff check . ; ruff format --check . ; mypy app tests ; pytest
```

## Endpoints (`/api/v1`)
- `GET /health`
- `GET|PUT /plant` · `GET /plant/validation` · `POST /plant/validate`
- `GET|POST /plant/components` · `GET|PUT|DELETE /plant/components/{id}`
- `GET /plant/sensor-kinds` · `GET|POST /plant/sensors` · `GET|PUT|DELETE /plant/sensors/{id}`
- `GET|POST /plant/connections` · `DELETE /plant/connections/{id}`

Errores: `{"error": {"code", "message", "details"}}`. La planta se guarda en memoria
(persistencia JSON versionada: hito posterior).
