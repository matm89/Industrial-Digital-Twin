"""Persistencia en ficheros JSON de la planta y de las plantillas propias.

Escritura atómica (fichero temporal + ``os.replace``): un corte a mitad de escritura deja el
fichero anterior intacto. Un fichero ilegible o inválido **no se sobrescribe** en silencio: se
informa del error para que el usuario decida (restaurar una copia o borrarlo).
"""

import json
import os
import tempfile
from pathlib import Path
from typing import Any

PLANT_FILE = "plant.json"
TEMPLATES_FILE = "templates.json"
MAPPING_FILE = "mapping.json"
PLC_FILE = "plc.json"
S7_SYMBOLS_FILE = "s7_symbols.json"
IMPORT_RULES_FILE = "import_rules.json"
VISION_SETTINGS_FILE = "vision_settings.json"


class PersistenceError(Exception):
    """El fichero de datos existe pero no se puede leer o no es válido."""


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Igual que ``write_json_atomic`` pero con bytes (certificados y claves cifradas)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def read_json(path: Path) -> Any | None:
    """Contenido del fichero, o None si no existe."""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PersistenceError(f"No se puede leer {path}: {exc}") from exc
