"""Adaptador S7comm real (python-snap7) para marcas (M) y bloques de datos (DB).

Implementa ``PlcMemory``. Pensado para un S7-1500 (o S7-1200) con acceso PUT/GET habilitado y
DB sin acceso optimizado; también sirve contra cualquier servidor S7 (p. ej. el servidor de
software de python-snap7 para pruebas). La librería es opcional: ``pip install ".[s7]"``.
"""

import socket
from collections.abc import Callable
from typing import Any

from app.plc.adapter_base import AdapterUnavailable, Clock, ReconnectingAdapter
from app.plc.memory import PlcMemoryError


def _import_snap7() -> Any:
    try:
        import snap7
    except ImportError as exc:
        raise AdapterUnavailable(
            "Falta python-snap7: instala el extra con pip install 'industrial-twin-backend[s7]'"
        ) from exc
    return snap7


class S7Memory(ReconnectingAdapter):
    def __init__(
        self,
        host: str,
        *,
        rack: int = 0,
        slot: int = 1,
        port: int = 102,
        timeout_s: float = 2.0,
        reconnect_s: float = 2.0,
        client_factory: Callable[[], Any] | None = None,
        clock: Clock | None = None,
    ) -> None:
        if timeout_s <= 0:
            raise ValueError("timeout_s debe ser > 0")
        if clock is None:
            super().__init__(reconnect_s=reconnect_s)
        else:
            super().__init__(reconnect_s=reconnect_s, clock=clock)
        self.host, self.rack, self.slot, self.port = host, rack, slot, port
        self.timeout_s = timeout_s
        self._factory = client_factory
        self._client: Any = None

    # ------------------------------------------------------------------ conexión
    def _open(self) -> None:
        snap7 = _import_snap7()
        client = self._factory() if self._factory else snap7.Client()
        if not self._factory:
            ms = int(self.timeout_s * 1000)
            for name in ("RecvTimeout", "SendTimeout", "PingTimeout"):
                client.set_param(getattr(snap7.type.Parameter, name), ms)
        client.connect(self.host, self.rack, self.slot, self.port)
        self._client = client

    def _close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            client.disconnect()

    def _is_open(self) -> bool:
        return self._client is not None and bool(self._client.get_connected())

    # ------------------------------------------------------------------ acceso
    def _area(self, area: str) -> Any:
        snap7 = _import_snap7()
        if area == "M":
            return snap7.Area.MK
        if area == "DB":
            return snap7.Area.DB
        raise PlcMemoryError(f"área S7 no soportada: {area}")

    def read(self, area: str, db: int | None, start: int, size: int) -> bytes:
        with self._lock:
            self._ensure()
            try:
                data = self._client.read_area(self._area(area), db or 0, start, size)
            except PlcMemoryError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise self._translate(exc) from exc
            return bytes(data)

    def write(self, area: str, db: int | None, start: int, data: bytes) -> None:
        self._require_writes()
        with self._lock:
            self._ensure()
            try:
                self._client.write_area(self._area(area), db or 0, start, bytearray(data))
            except PlcMemoryError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise self._translate(exc) from exc

    def _translate(self, exc: Exception) -> PlcMemoryError:
        """Error de dirección/protocolo → de esa señal; error de enlace → de todo el transporte."""
        snap7 = _import_snap7()
        err = snap7.error
        link_errors = (
            err.S7ConnectionError,
            err.S7TimeoutError,
            err.S7PacketLostError,
            err.S7StalePacketError,
            err.S7AuthenticationError,
            err.S7RateLimitError,
            OSError,
            socket.timeout,
        )
        if isinstance(exc, link_errors) or not isinstance(exc, err.S7Error):
            return self._comm_failure(exc)
        if isinstance(exc, err.S7ProtocolError):
            return PlcMemoryError(str(exc))
        return self._comm_failure(exc)  # S7Error genérico: conservador, se reconecta
