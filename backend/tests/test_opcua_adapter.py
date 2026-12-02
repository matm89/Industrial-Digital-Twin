"""Adaptador OPC UA contra un servidor OPC UA local de asyncua (sin PLC real)."""

import socket
import time
from collections.abc import Iterator
from typing import Any

import pytest

from app.plc.adapter_base import AdapterUnavailable
from app.plc.memory import PlcCommError, PlcMemoryError

pytest.importorskip("asyncua")

from asyncua import ua  # noqa: E402
from asyncua.sync import Server  # noqa: E402

from app.plc.opcua_adapter import OpcUaNodes  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class LocalServer:
    def __init__(self) -> None:
        self.port = free_port()
        self.url = f"opc.tcp://127.0.0.1:{self.port}/itwin"
        self.server = Server()
        self.server.set_endpoint(self.url)
        self.idx = self.server.register_namespace("urn:industrial-twin:test")
        obj = self.server.nodes.objects.add_object(self.idx, "Plant")
        self.nodes: dict[str, Any] = {}
        specs: dict[str, tuple[Any, ua.VariantType, bool]] = {
            "Pump.Start": (False, ua.VariantType.Boolean, True),
            "Valve.Position": (0, ua.VariantType.Int16, True),
            "Tank.Level": (1.5, ua.VariantType.Float, True),
            "Pipe.Flow": (2.5, ua.VariantType.Double, True),
            "Plc.Heartbeat": (7, ua.VariantType.UInt32, False),  # solo lectura
            "Plant.Name": ("banco", ua.VariantType.String, True),
        }
        for name, (value, vtype, writable) in specs.items():
            node = obj.add_variable(
                ua.NodeId(name, self.idx), name, ua.Variant(value, vtype), datatype=None
            )
            if writable:
                node.set_writable()
            self.nodes[name] = node

    def nid(self, name: str) -> str:
        return f"ns={self.idx};s={name}"

    def value(self, name: str) -> Any:
        return self.nodes[name].read_value()

    def start(self) -> None:
        self.server.start()

    def stop(self) -> None:
        self.server.stop()


@pytest.fixture
def server() -> Iterator[LocalServer]:
    srv = LocalServer()
    srv.start()
    yield srv
    srv.stop()


def adapter(srv: LocalServer, **kw: Any) -> OpcUaNodes:
    return OpcUaNodes(srv.url, timeout_s=2.0, **kw)


def test_reads_typed_values(server: LocalServer) -> None:
    plc = adapter(server)
    try:
        assert plc.read(server.nid("Pump.Start")) is False
        assert plc.read(server.nid("Valve.Position")) == 0
        assert plc.read(server.nid("Tank.Level")) == pytest.approx(1.5)
        assert plc.read(server.nid("Pipe.Flow")) == pytest.approx(2.5)
        assert plc.read(server.nid("Plc.Heartbeat")) == 7
        assert plc.connected
    finally:
        plc.close()
    assert not plc.connected


def test_node_errors_do_not_break_the_link(server: LocalServer) -> None:
    plc = adapter(server)
    try:
        with pytest.raises(PlcMemoryError) as missing:
            plc.read(server.nid("No.Existe"))
        assert not isinstance(missing.value, PlcCommError)
        with pytest.raises(PlcMemoryError, match="no soportado"):
            plc.read(server.nid("Plant.Name"))
        assert plc.connected and plc.read(server.nid("Valve.Position")) == 0
    finally:
        plc.close()


def test_writes_are_refused_by_default(server: LocalServer) -> None:
    plc = adapter(server)
    try:
        with pytest.raises(PlcMemoryError, match="no autorizada"):
            plc.write(server.nid("Pump.Start"), "BOOL", True)
        assert server.value("Pump.Start") is False
    finally:
        plc.close()


def test_nsu_nodeids_resolve_by_namespace_uri(server: LocalServer) -> None:
    uri = "urn:industrial-twin:test"
    plc = adapter(server)
    plc.allow_writes = True
    try:
        assert plc.read(f"nsu={uri};s=Valve.Position") == 0
        plc.write(f"nsu={uri};s=Valve.Position", "INT", 42)
        assert server.value("Valve.Position") == 42
        # equivale al NodeId con índice
        assert plc.read(server.nid("Valve.Position")) == 42
    finally:
        plc.close()


def test_nsu_errors_are_per_node_not_comm(server: LocalServer) -> None:
    plc = adapter(server)
    try:
        for bad in ("nsu=urn:no:existe;s=Pump.Start", "nsu=;s=x", "nsu=urn:x", "nsu=urn:x;"):
            with pytest.raises(PlcMemoryError) as err:
                plc.read(bad)
            assert not isinstance(err.value, PlcCommError)
        # el enlace sigue sano
        assert plc.read("nsu=urn:industrial-twin:test;s=Tank.Level") == pytest.approx(1.5)
    finally:
        plc.close()


def test_nsu_index_is_not_reused_after_reconnect(server: LocalServer) -> None:
    plc = adapter(server)
    try:
        plc.read("nsu=urn:industrial-twin:test;s=Tank.Level")
        assert plc._ns
        plc.close()
        assert not plc._ns
    finally:
        plc.close()


def test_writes_use_the_actual_node_type(server: LocalServer) -> None:
    plc = adapter(server)
    plc.allow_writes = True
    try:
        plc.write(server.nid("Pump.Start"), "BOOL", True)
        plc.write(server.nid("Valve.Position"), "INT", 123)
        plc.write(server.nid("Tank.Level"), "REAL", 2.25)
        # el nodo es Double aunque el mapping diga REAL
        plc.write(server.nid("Pipe.Flow"), "REAL", 3.5)
        assert server.value("Pump.Start") is True
        assert server.value("Valve.Position") == 123
        assert server.value("Tank.Level") == pytest.approx(2.25)
        assert server.value("Pipe.Flow") == pytest.approx(3.5)
        assert plc.read(server.nid("Pipe.Flow")) == pytest.approx(3.5)
    finally:
        plc.close()


def test_write_to_a_read_only_node_fails_that_signal_only(server: LocalServer) -> None:
    plc = adapter(server)
    plc.allow_writes = True
    try:
        with pytest.raises(PlcMemoryError) as info:
            plc.write(server.nid("Plc.Heartbeat"), "UDINT", 9)
        assert not isinstance(info.value, PlcCommError)
        assert server.value("Plc.Heartbeat") == 7
        assert plc.connected
    finally:
        plc.close()


def test_connection_refused_is_a_comm_error_with_backoff() -> None:
    now = [0.0]
    plc = OpcUaNodes(
        f"opc.tcp://127.0.0.1:{free_port()}/x",
        timeout_s=1.0,
        reconnect_s=5.0,
        clock=lambda: now[0],
    )
    with pytest.raises(PlcCommError, match="no se pudo conectar"):
        plc.read("ns=2;s=x")
    with pytest.raises(PlcCommError, match="reintento"):
        plc.read("ns=2;s=x")
    now[0] = 6.0
    with pytest.raises(PlcCommError, match="no se pudo conectar"):
        plc.read("ns=2;s=x")


def test_server_going_away_is_a_comm_error_and_does_not_hang() -> None:
    srv = LocalServer()
    srv.start()
    now = [0.0]
    plc = adapter(srv, reconnect_s=5.0, clock=lambda: now[0])
    try:
        assert plc.read(srv.nid("Valve.Position")) == 0
        srv.stop()
        started = time.monotonic()
        with pytest.raises(PlcCommError):
            plc.read(srv.nid("Valve.Position"))
        assert time.monotonic() - started < 6.0  # acotado por el timeout, no por los 120 s
        assert not plc.connected and plc.last_error
        with pytest.raises(PlcCommError, match="reintento"):
            plc.read(srv.nid("Valve.Position"))
    finally:
        plc.close()


def test_validation_and_missing_dependency(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError):
        OpcUaNodes("opc.tcp://x", timeout_s=0)
    import app.plc.opcua_adapter as module

    def missing() -> Any:
        raise AdapterUnavailable("falta")

    monkeypatch.setattr(module, "_import_asyncua", missing)
    with pytest.raises(AdapterUnavailable):
        OpcUaNodes("opc.tcp://127.0.0.1:1").read("ns=2;s=x")


def test_end_to_end_with_the_mapping_bridge(server: LocalServer) -> None:
    from app.domain.plant import plant_signals
    from app.mapping.models import MappingSet, SignalMapping
    from app.plc.bridge import MappingBridge
    from tests.test_bridge_transports import command, node, plant

    items = [
        command("v1.open_cmd", "BOOL", server.nid("Pump.Start")),
        node(
            "lt_1",
            "INT",
            server.nid("Valve.Position"),
            access="write_allowed",
            scaling={"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 27648},
        ),
    ]
    mapping = MappingSet(mappings=[SignalMapping.model_validate(i) for i in items])
    plc = adapter(server)
    try:
        bridge = MappingBridge(mapping, plant_signals(plant()), nodes=plc, write_enabled=True)
        server.nodes["Pump.Start"].write_value(True)
        assert bridge.read_commands().values == {"v1.open_cmd": True}
        assert bridge.write_feedback({"lt_1": 1.0}).issues  # el adaptador aún veta escribir
        assert server.value("Valve.Position") == 0
        plc.allow_writes = True
        assert bridge.write_feedback({"lt_1": 1.0}).written == ["lt_1"]
        assert server.value("Valve.Position") == 13824
    finally:
        plc.close()
