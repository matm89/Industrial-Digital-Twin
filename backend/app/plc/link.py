"""Enlace con el PLC en su propio hilo: el simulador nunca espera a la red.

El runner solo toca memoria local:
- ``read_commands()`` devuelve la última lectura completa del hilo (si no está caducada);
- ``write_feedback()`` deja las medidas en un buzón (gana la última) que el hilo vuelca al PLC.

El hilo sondea con ``poll_s`` y llama al ``MappingBridge`` (síncrono y probado aparte). Una lectura
más antigua que ``stale_after_s`` se trata como pérdida de comunicación: nunca se sirven órdenes
viejas como si fueran actuales.
"""

import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from app.plc.adapter_base import ReconnectingAdapter
from app.plc.bridge import BridgeIssue, MappingBridge, ReadResult, Value, WriteResult

Clock = Callable[[], float]


class PlcPort(Protocol):
    """Lo que el runner necesita del PLC: lo cumplen ``MappingBridge`` y ``PlcLink``."""

    def read_commands(self) -> ReadResult: ...

    def write_feedback(
        self,
        values: Mapping[str, Value | None],
        line_faults: Mapping[str, str] | None = None,
    ) -> WriteResult: ...


@dataclass
class TransportStatus:
    connected: bool
    last_error: str | None


@dataclass
class LinkStatus:
    running: bool
    write_enabled: bool
    cycles: int
    cycle_ms: float | None
    last_read_age_s: float | None
    comm_lost: list[str]
    transports: dict[str, TransportStatus]
    fatal: str | None = None


@dataclass
class _Shared:
    snapshot: ReadResult | None = None
    snapshot_at: float = 0.0
    pending: dict[str, Value | None] | None = None
    pending_faults: dict[str, str] = field(default_factory=dict)
    last_write: WriteResult = field(default_factory=WriteResult)
    cycles: int = 0
    cycle_ms: float | None = None
    fatal: str | None = None


class PlcLink:
    def __init__(
        self,
        bridge: MappingBridge,
        adapters: Mapping[str, ReconnectingAdapter],
        *,
        poll_s: float = 0.05,
        stale_after_s: float = 1.0,
        clock: Clock = time.monotonic,
    ) -> None:
        if poll_s <= 0 or stale_after_s <= 0:
            raise ValueError("poll_s y stale_after_s deben ser > 0")
        self._bridge = bridge
        self._adapters = dict(adapters)
        self.poll_s = poll_s
        self.stale_after_s = stale_after_s
        self._clock = clock
        self._lock = threading.Lock()
        self._shared = _Shared()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ lado del runner
    def read_commands(self) -> ReadResult:
        with self._lock:
            snap, at = self._shared.snapshot, self._shared.snapshot_at
        if snap is None:
            return ReadResult(issues=[BridgeIssue("link", "no_data", "aún sin lecturas del PLC")])
        age = self._clock() - at
        if age > self.stale_after_s:
            message = f"sin lecturas del PLC desde hace {age:.1f} s"
            return ReadResult(
                issues=[BridgeIssue("link", "stale", message)],
                comm_lost=set(self._bridge.transports),
            )
        return ReadResult(
            values=dict(snap.values), issues=list(snap.issues), comm_lost=set(snap.comm_lost)
        )

    def write_feedback(
        self,
        values: Mapping[str, Value | None],
        line_faults: Mapping[str, str] | None = None,
    ) -> WriteResult:
        """Deja las medidas en el buzón; devuelve el resultado de la última pasada del hilo."""
        with self._lock:
            self._shared.pending = dict(values)
            self._shared.pending_faults = dict(line_faults or {})
            last = self._shared.last_write
        return WriteResult(
            written=list(last.written),
            skipped=list(last.skipped),
            issues=list(last.issues),
            comm_lost=set(last.comm_lost),
        )

    # ------------------------------------------------------------------ hilo
    def step_once(self) -> None:
        """Una pasada: lee las órdenes y vuelca el último buzón de medidas."""
        started = self._clock()
        read = self._bridge.read_commands()
        with self._lock:
            self._shared.snapshot = read
            self._shared.snapshot_at = self._clock()
            pending, self._shared.pending = self._shared.pending, None
            faults = self._shared.pending_faults
        write = self._bridge.write_feedback(pending, faults) if pending is not None else None
        with self._lock:
            if write is not None:
                self._shared.last_write = write
            self._shared.cycles += 1
            self._shared.cycle_ms = (self._clock() - started) * 1000.0

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.step_once()
            except Exception as exc:  # noqa: BLE001 - el hilo no debe morir en silencio
                with self._lock:
                    self._shared.fatal = f"{type(exc).__name__}: {exc}"
            self._stop.wait(self.poll_s)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="plc-link", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Para el hilo, cierra los adaptadores y vuelve a vetar las escrituras."""
        self.set_write_enabled(False)
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)
            self._thread = None
        for adapter in self._adapters.values():
            adapter.close()

    # ------------------------------------------------------------------ control y estado
    @property
    def write_enabled(self) -> bool:
        return self._bridge.write_enabled

    def set_write_enabled(self, enabled: bool) -> None:
        self._bridge.write_enabled = enabled
        for adapter in self._adapters.values():
            adapter.allow_writes = enabled

    def status(self) -> LinkStatus:
        with self._lock:
            sh = self._shared
            age = None if sh.snapshot is None else self._clock() - sh.snapshot_at
            lost = sorted(sh.snapshot.comm_lost) if sh.snapshot is not None else []
            cycles, cycle_ms, fatal = sh.cycles, sh.cycle_ms, sh.fatal
        return LinkStatus(
            running=self.running,
            write_enabled=self.write_enabled,
            cycles=cycles,
            cycle_ms=cycle_ms,
            last_read_age_s=age,
            comm_lost=lost,
            transports={
                name: TransportStatus(a.connected, a.last_error)
                for name, a in self._adapters.items()
            },
            fatal=fatal,
        )
