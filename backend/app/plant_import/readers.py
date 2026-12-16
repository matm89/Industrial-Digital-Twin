"""Lectores de documentos intercambiables: todos devuelven ``Extracted`` (tags con confianza).

- ``FileReader`` (``text``): listados .xlsx/.csv, DXF y PDF vectorial, sin red (``sources``,
  ``pdf_reader``).
- ``VisionReader`` (``vision``, en ``vision.py``): IA opcional para PDF escaneados e imágenes.

La vista previa, las reglas y el alta no saben qué lector se usó: para añadir otro (DEXPI, OCR
local…) basta con implementar ``TagReader``.
"""

from typing import Protocol

from app.plant_import import sources
from app.plant_import.sources import Extracted


class TagReader(Protocol):
    id: str

    def read(self, name: str, data: bytes) -> Extracted: ...


class FileReader:
    id = "text"

    def read(self, name: str, data: bytes) -> Extracted:
        return sources.extract(name, data)


__all__ = ["FileReader", "TagReader"]
