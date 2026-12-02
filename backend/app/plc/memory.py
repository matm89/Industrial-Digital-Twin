"""Acceso a la memoria del PLC (marcas y DB) por bytes. Contrato para los adaptadores reales.

Un adaptador S7comm (p. ej. python-snap7) implementa ``PlcMemory``; ``InMemoryPlc`` es la
versión simulada para pruebas y para desarrollar sin PLC.
"""

from typing import Protocol


class PlcMemoryError(Exception):
    """Acceso fuera de rango, dirección o nodo inexistente: falla esa señal, no el enlace."""


class PlcCommError(PlcMemoryError):
    """Se perdió la comunicación con el PLC o el servidor (todo el transporte, no una señal)."""


class PlcMemory(Protocol):
    def read(self, area: str, db: int | None, start: int, size: int) -> bytes: ...

    def write(self, area: str, db: int | None, start: int, data: bytes) -> None: ...


class NodeAccess(Protocol):
    """Acceso por nodos (OPC UA). El valor llega ya tipado (bool, entero o real)."""

    def read(self, node_id: str) -> bool | int | float: ...

    def write(self, node_id: str, plc_type: str, value: bool | int | float) -> None: ...


class InMemoryNodes:
    """Nodos simulados para pruebas y desarrollo sin servidor OPC UA."""

    def __init__(self, initial: dict[str, bool | int | float] | None = None) -> None:
        self.values: dict[str, bool | int | float] = dict(initial or {})

    def read(self, node_id: str) -> bool | int | float:
        if node_id not in self.values:
            raise PlcMemoryError(f"nodo inexistente: {node_id}")
        return self.values[node_id]

    def write(self, node_id: str, plc_type: str, value: bool | int | float) -> None:
        if node_id not in self.values:
            raise PlcMemoryError(f"nodo inexistente: {node_id}")
        self.values[node_id] = value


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
