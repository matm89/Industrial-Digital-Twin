"""Pestañas del navegador abiertas contra el backend.

El ejecutable (``app.desktop``) no tiene ventana propia: usa el navegador del sistema. Para que
cerrar la pestaña cierre también la aplicación, cada pestaña del frontend se anuncia al cargar y se
despide al cerrarse (``navigator.sendBeacon``). Cuando no queda ninguna durante ``grace_s``
segundos se llama a ``on_idle`` (el lanzador detiene el servidor). El margen cubre las recargas de
página: la pestaña se despide y vuelve a anunciarse enseguida.

Mientras no se haya anunciado ninguna pestaña no se apaga nada (arranque con ``--no-browser``).
Sin ``on_idle`` (desarrollo, tests, servidor normal) solo se lleva la cuenta.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

log = logging.getLogger(__name__)


class ClientPresence:
    def __init__(self, grace_s: float = 10.0, on_idle: Callable[[], None] | None = None) -> None:
        if grace_s <= 0:
            raise ValueError("grace_s debe ser positivo")
        self.grace_s = grace_s
        self.on_idle = on_idle
        self._clients: set[str] = set()
        self._timer: asyncio.TimerHandle | None = None

    @property
    def clients(self) -> int:
        return len(self._clients)

    @property
    def closing(self) -> bool:
        """Hay un apagado programado (sin pestañas y dentro del margen)."""
        return self._timer is not None

    def open(self, client_id: str) -> None:
        """Una pestaña se ha cargado (o ha vuelto de la caché del navegador)."""
        self._clients.add(client_id)
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
            log.info("pestaña reabierta: se cancela el cierre")

    def close(self, client_id: str) -> None:
        """Una pestaña se ha cerrado o recargado. Debe llamarse desde el bucle de asyncio."""
        self._clients.discard(client_id)
        if self._clients or self.on_idle is None or self._timer is not None:
            return
        log.info("no quedan pestañas abiertas: cierre en %.0f s si no se reabre", self.grace_s)
        self._timer = asyncio.get_running_loop().call_later(self.grace_s, self._fire)

    def _fire(self) -> None:
        self._timer = None
        if self._clients or self.on_idle is None:
            return
        log.info("navegador cerrado: se detiene Industrial Twin")
        self.on_idle()
