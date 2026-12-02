"""Enlace con el PLC en hilo: última lectura, buzón de escritura, caducidad y estado."""

import threading
import time
from typing import Any

import pytest

from app.domain.plant import plant_signals
from app.mapping.models import MappingSet, SignalMapping
from app.plc.adapter_base import ReconnectingAdapter
from app.plc.bridge import MappingBridge, ReadResult
from app.plc.link import PlcLink
from app.plc.memory import InMemoryNodes
from tests.test_bridge_transports import FailingNodes, command, node, plant

OPEN = "ns=2;s=Valve.Open"
LEVEL = "ns=2;s=Tank.Level"


class FakeAdapter(ReconnectingAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.up = True
        self.closed = 0

    def _open(self) -> None:
        self.up = True

    def _close(self) -> None:
        self.up = False
        self.closed += 1

    def _is_open(self) -> bool:
        return self.up


def make(
    nodes: Any, *, extra: tuple[dict[str, Any], ...] = (), **kw: Any
) -> tuple[PlcLink, FakeAdapter, MappingBridge]:
    items = [
        command("v1.open_cmd", "BOOL", OPEN),
        node("lt_1", "REAL", LEVEL, access="write_allowed"),
        *extra,
    ]
    mapping = MappingSet(mappings=[SignalMapping.model_validate(i) for i in items])
    bridge = MappingBridge(mapping, plant_signals(plant()), nodes=nodes)
    adapter = FakeAdapter()
    return PlcLink(bridge, {"opcua": adapter}, **kw), adapter, bridge


def test_no_data_before_the_first_cycle_then_serves_the_last_read() -> None:
    nodes = InMemoryNodes({OPEN: True, LEVEL: 0.0})
    link, _, _ = make(nodes)
    first = link.read_commands()
    assert first.values == {} and [i.code for i in first.issues] == ["no_data"]
    link.step_once()
    assert link.read_commands().values == {"v1.open_cmd": True}
    nodes.values[OPEN] = False  # el PLC cambia pero aún no hay una pasada nueva
    assert link.read_commands().values == {"v1.open_cmd": True}
    link.step_once()
    assert link.read_commands().values == {"v1.open_cmd": False}


def test_stale_reads_are_never_served_as_current() -> None:
    now = [0.0]
    nodes = InMemoryNodes({OPEN: True, LEVEL: 0.0})
    link, _, _ = make(nodes, stale_after_s=1.0, clock=lambda: now[0])
    link.step_once()
    now[0] = 0.9
    assert link.read_commands().values == {"v1.open_cmd": True}
    now[0] = 1.5
    stale = link.read_commands()
    assert stale.values == {}
    assert [i.code for i in stale.issues] == ["stale"]
    assert stale.comm_lost == {"opcua"}


def test_comm_loss_of_the_pass_is_propagated() -> None:
    link, _, _ = make(FailingNodes())
    link.step_once()
    read = link.read_commands()
    assert read.values == {} and read.comm_lost == {"opcua"}
    assert [i.code for i in read.issues] == ["comm_lost"]
    assert link.status().comm_lost == ["opcua"]


def test_feedback_mailbox_keeps_only_the_latest_and_respects_write_policy() -> None:
    nodes = InMemoryNodes({OPEN: False, LEVEL: 0.0})
    link, adapter, bridge = make(nodes)
    link.write_feedback({"lt_1": 1.0})
    link.write_feedback({"lt_1": 1.5})  # gana la última
    link.step_once()
    assert nodes.values[LEVEL] == 0.0  # escritura vetada por defecto
    assert not link.write_enabled and not adapter.allow_writes
    link.set_write_enabled(True)
    assert bridge.write_enabled and adapter.allow_writes
    link.write_feedback({"lt_1": 1.5})
    link.step_once()
    assert nodes.values[LEVEL] == 1.5
    returned = link.write_feedback({"lt_1": 1.75})  # devuelve el resultado de la última pasada
    assert returned.written == ["lt_1"]
    link.step_once()
    assert nodes.values[LEVEL] == 1.75
    link.step_once()  # sin buzón nuevo no se vuelve a escribir
    nodes.values[LEVEL] = 9.0
    link.step_once()
    assert nodes.values[LEVEL] == 9.0


def test_thread_polls_and_stop_closes_adapters_and_vetoes_writes() -> None:
    nodes = InMemoryNodes({OPEN: True, LEVEL: 0.0})
    link, adapter, bridge = make(nodes, poll_s=0.01)
    link.set_write_enabled(True)
    link.start()
    link.start()  # idempotente
    try:
        deadline = time.monotonic() + 3.0
        while link.status().cycles < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
        status = link.status()
        assert status.running and status.cycles >= 3 and status.cycle_ms is not None
        assert status.transports["opcua"].connected
        assert link.read_commands().values == {"v1.open_cmd": True}
    finally:
        link.stop()
    assert not link.running and adapter.closed >= 1
    assert not bridge.write_enabled and not adapter.allow_writes
    assert not link.status().transports["opcua"].connected


def test_slow_plc_never_blocks_the_runner_side() -> None:
    gate = threading.Event()

    class SlowNodes(InMemoryNodes):
        def read(self, node_id: str) -> bool | int | float:
            gate.wait(2.0)  # simula una red lentísima
            return super().read(node_id)

    link, _, _ = make(SlowNodes({OPEN: True, LEVEL: 0.0}), poll_s=0.01)
    link.start()
    try:
        started = time.monotonic()
        link.read_commands()
        link.write_feedback({"lt_1": 1.0})
        assert time.monotonic() - started < 0.1
    finally:
        gate.set()
        link.stop()


def test_unexpected_errors_are_reported_and_the_thread_survives() -> None:
    link, _, bridge = make(InMemoryNodes({OPEN: True, LEVEL: 0.0}), poll_s=0.01)

    def broken() -> ReadResult:
        raise RuntimeError("fallo inesperado")

    bridge.read_commands = broken  # type: ignore[method-assign]
    link.start()
    try:
        deadline = time.monotonic() + 3.0
        while link.status().fatal is None and time.monotonic() < deadline:
            time.sleep(0.01)
        assert link.status().fatal == "RuntimeError: fallo inesperado"
        assert link.running
    finally:
        link.stop()


def test_validation() -> None:
    link_args = make(InMemoryNodes({OPEN: True, LEVEL: 0.0}))[2]
    with pytest.raises(ValueError):
        PlcLink(link_args, {}, poll_s=0)
    with pytest.raises(ValueError):
        PlcLink(link_args, {}, stale_after_s=0)
