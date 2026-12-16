"""Persistencia del sinóptico en ``<data_dir>/synoptic/``.

- ``layout.json``: ``SynopticLayout`` (versionado).
- ``background.<ext>``: fondo (sin texto si se pudo borrar).
- ``background_text.png``: fondo con texto (solo PDF vectorial).
- ``source.<ext>``: el plano original, para volver a leerlo (otra página, ubicar con IA).

Sin ``data_dir`` (tests) todo vive en memoria.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from pydantic import ValidationError

from app.persistence import PersistenceError, read_json, write_bytes_atomic, write_json_atomic
from app.synoptic.models import SynopticLayout

SYNOPTIC_DIR = "synoptic"
_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
    "application/pdf": "pdf",
}
BLOBS = ("background", "background_text", "source")


class SynopticStore:
    def __init__(self, data_dir: Path | None = None) -> None:
        self._dir = None if data_dir is None else data_dir / SYNOPTIC_DIR
        self._layout = SynopticLayout()
        self._blobs: dict[str, tuple[str, bytes]] = {}  # solo en memoria
        if self._dir is not None and (raw := read_json(self._dir / "layout.json")) is not None:
            try:
                self._layout = SynopticLayout.model_validate(raw)
            except ValidationError as exc:
                raise PersistenceError(f"{self._dir / 'layout.json'} no es válido: {exc}") from exc

    def get(self) -> SynopticLayout:
        return self._layout.model_copy(deep=True)

    def replace(self, layout: SynopticLayout) -> SynopticLayout:
        self._layout = layout.model_copy(deep=True)
        if self._dir is not None:
            write_json_atomic(self._dir / "layout.json", self._layout.model_dump(mode="json"))
        return self.get()

    # ------------------------------------------------------------------ ficheros
    def put_blob(self, name: str, media_type: str, data: bytes | None) -> None:
        assert name in BLOBS
        if self._dir is None:
            if data is None:
                self._blobs.pop(name, None)
            else:
                self._blobs[name] = (media_type, data)
            return
        for old in self._dir.glob(f"{name}.*"):
            old.unlink(missing_ok=True)
        if data is not None:
            write_bytes_atomic(self._dir / f"{name}.{_EXT.get(media_type, 'bin')}", data)

    def get_blob(self, name: str) -> tuple[str, bytes] | None:
        assert name in BLOBS
        if self._dir is None:
            return self._blobs.get(name)
        for path in self._dir.glob(f"{name}.*"):
            ext = path.suffix.lstrip(".")
            media = next((m for m, e in _EXT.items() if e == ext), "application/octet-stream")
            try:
                return media, path.read_bytes()
            except OSError as exc:
                raise PersistenceError(f"No se puede leer {path}: {exc}") from exc
        return None

    def clear(self) -> SynopticLayout:
        self._blobs.clear()
        if self._dir is not None and self._dir.exists():
            shutil.rmtree(self._dir)
        revision = self._layout.revision + 1
        return self.replace(SynopticLayout(revision=revision))


__all__ = ["SynopticStore"]
