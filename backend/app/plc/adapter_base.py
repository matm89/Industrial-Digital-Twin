"""Base de los adaptadores reales: conexión perezosa, reconexión con espera y escritura vetada.

- La conexión se abre al primer acceso y, tras un fallo, no se reintenta hasta pasado
  ``reconnect_s``: con el PLC caído cada pasada falla al instante en vez de esperar un timeout.
- ``allow_writes`` es falso por defecto (CLAUDE.md: sin escrituras al PLC por defecto). Es una
  segunda barrera además del permiso del puente y del mapping.
- Los accesos se serializan con un cerrojo: los clientes de las librerías no son reentrantes.
"""

import threading
import time
from collections.abc import Callable

from app.plc.memory import PlcCommError, PlcMemoryError

Clock = Callable[[], float]


class AdapterUnavailable(RuntimeError):
    """Falta la librería opcional del adaptador (se instala como extra del backend)."""


class ReconnectingAdapter:
    def __init__(self, *, reconnect_s: float = 2.0, clock: Clock = time.monotonic) -> None:
        if reconnect_s < 0:
            raise ValueError("reconnect_s debe ser >= 0")
        self.reconnect_s = reconnect_s
        self.allow_writes = False
        self._clock = clock
        self._lock = threading.RLock()
        self._last_attempt: float | None = None
        self.last_error: str | None = None

    # --- a implementar por cada protocolo --------------------------------------------------
    def _open(self) -> None:
        raise NotImplementedError

    def _close(self) -> None:
        raise NotImplementedError

    def _is_open(self) -> bool:
        raise NotImplementedError

    # --- ciclo de vida ---------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        with self._lock:
            return self._is_open()

    def connect(self) -> None:
        """Conecta ya (ignora la espera de reconexión). Lanza ``PlcCommError`` si falla."""
        with self._lock:
            self._last_attempt = None
            self._ensure()

    def close(self) -> None:
        with self._lock:
            self._drop()
            self._last_attempt = None

    def _ensure(self) -> None:
        if self._is_open():
            return
        now = self._clock()
        if self._last_attempt is not None and now - self._last_attempt < self.reconnect_s:
            raise PlcCommError(f"sin conexión; reintento en {self.reconnect_s:g} s")
        try:
            self._open()
        except AdapterUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - cualquier fallo de red/librería es de enlace
            self._drop()
            self._last_attempt = now  # la espera solo se aplica tras un fallo
            self.last_error = str(exc) or type(exc).__name__
            raise PlcCommError(f"no se pudo conectar: {self.last_error}") from exc
        self._last_attempt = None
        self.last_error = None

    def _drop(self) -> None:
        try:
            self._close()
        except Exception:  # noqa: BLE001 - cerrar un enlace roto no debe fallar
            pass

    def _comm_failure(self, exc: Exception) -> PlcCommError:
        """Cierra el enlace y registra el fallo; la siguiente conexión respeta la espera."""
        self._drop()
        self._last_attempt = self._clock()
        self.last_error = str(exc) or type(exc).__name__
        return PlcCommError(self.last_error)

    def _require_writes(self) -> None:
        if not self.allow_writes:
            raise PlcMemoryError("escritura no autorizada en el adaptador")
