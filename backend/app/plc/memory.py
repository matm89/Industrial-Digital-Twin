"""Acceso a la memoria del PLC (marcas y DB) por bytes. Contrato para los adaptadores reales.

Un adaptador S7comm (p. ej. python-snap7) implementa ``PlcMemory``; ``InMemoryPlc`` es la
versión simulada para pruebas y para desarrollar sin PLC.
"""

from typing import Protocol


class PlcMemoryError(Exception):
    """Acceso fuera de rango o fallo de comunicación con la memoria del PLC."""


class PlcMemory(Protocol):
    def read(self, area: str, db: int | None, start: int, size: int) -> bytes: ...

    def write(self, area: str, db: int | None, start: int, data: bytes) -> None: ...


class InMemoryPlc:
    """Memoria de PLC simulada: una zona de marcas y DB creados a demanda, de tamaño fijo."""

    def __init__(self, area_size: int = 1024) -> None:
        if area_size <= 0:
            raise ValueError("area_size debe ser > 0")
        self._size = area_size
        self._areas: dict[tuple[str, int | None], bytearray] = {}

    def _area(self, area: str, db: int | None) -> bytearray:
        return self._areas.setdefault((area, db), bytearray(self._size))

    def _check(self, start: int, size: int) -> None:
        if start < 0 or size <= 0 or start + size > self._size:
            raise PlcMemoryError(f"acceso fuera de rango: {start}..{start + size - 1}")

    def read(self, area: str, db: int | None, start: int, size: int) -> bytes:
        self._check(start, size)
        return bytes(self._area(area, db)[start : start + size])

    def write(self, area: str, db: int | None, start: int, data: bytes) -> None:
        self._check(start, len(data))
        self._area(area, db)[start : start + len(data)] = data
