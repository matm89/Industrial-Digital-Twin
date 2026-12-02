"""Adaptador S7comm contra el servidor S7 de software de python-snap7 (sin PLC real)."""

import socket
import time
from collections.abc import Iterator
from typing import Any

import pytest

from app.plc.adapter_base import AdapterUnavailable, ReconnectingAdapter
from app.plc.memory import PlcCommError, PlcMemoryError

snap7 = pytest.importorskip("snap7")

from app.plc.s7_adapter import S7Memory  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class FakeServer:
    """Servidor S7 de software con 256 bytes de marcas y los DB 1 y 2."""

    def __init__(self, port: int | None = None) -> None:
        self.port = port or free_port()
        self.mk = bytearray(256)
        self.db1 = bytearray(64)
        self.db2 = bytearray(64)
        self.server = snap7.Server()
        self.server.register_area(snap7.SrvArea.MK, 0, self.mk)
        self.server.register_area(snap7.SrvArea.DB, 1, self.db1)
        self.server.register_area(snap7.SrvArea.DB, 2, self.db2)

    def start(self) -> None:
        self.server.start_to("127.0.0.1", self.port)
        time.sleep(0.3)

    def stop(self) -> None:
        self.server.stop()
        self.server.destroy()


@pytest.fixture
def server() -> Iterator[FakeServer]:
    srv = FakeServer()
    srv.start()
    yield srv
    srv.stop()


def adapter(srv: FakeServer, **kw: Any) -> S7Memory:
    return S7Memory("127.0.0.1", port=srv.port, timeout_s=1.0, **kw)


def test_read_marks_and_db(server: FakeServer) -> None:
    server.mk[10:14] = b"\x01\x02\x03\x04"
    server.db2[2:4] = b"\x09\x08"
    plc = adapter(server)
    try:
        assert plc.read("M", None, 10, 4) == b"\x01\x02\x03\x04"
        assert plc.read("DB", 2, 2, 2) == b"\x09\x08"
        assert plc.connected
    finally:
        plc.close()
    assert not plc.connected


def test_writes_are_refused_by_default_and_work_when_allowed(server: FakeServer) -> None:
    plc = adapter(server)
    try:
        with pytest.raises(PlcMemoryError, match="no autorizada"):
            plc.write("M", None, 0, b"\xff")
        assert server.mk[0] == 0
        plc.allow_writes = True
        plc.write("M", None, 0, b"\xaa\xbb")
        plc.write("DB", 1, 4, b"\x01")
        assert bytes(server.mk[0:2]) == b"\xaa\xbb" and server.db1[4] == 1
    finally:
        plc.close()


def test_address_errors_do_not_break_the_link(server: FakeServer) -> None:
    plc = adapter(server)
    try:
        with pytest.raises(PlcMemoryError) as info:
            plc.read("M", None, 1000, 4)  # fuera del área registrada
        assert not isinstance(info.value, PlcCommError)
        with pytest.raises(PlcMemoryError):
            plc.read("DB", 77, 0, 2)  # DB inexistente
        assert plc.connected and plc.read("M", None, 0, 1) == b"\x00"
        with pytest.raises(PlcMemoryError, match="no soportada"):
            plc.read("Q", None, 0, 1)
    finally:
        plc.close()


def test_connection_refused_is_a_comm_error_with_backoff() -> None:
    now = [0.0]
    plc = S7Memory(
        "127.0.0.1", port=free_port(), timeout_s=0.5, reconnect_s=5.0, clock=lambda: now[0]
    )
    with pytest.raises(PlcCommError, match="no se pudo conectar"):
        plc.read("M", None, 0, 1)
    assert plc.last_error
    with pytest.raises(PlcCommError, match="reintento"):  # sin tocar la red
        plc.read("M", None, 0, 1)
    now[0] = 6.0  # pasada la espera vuelve a intentarlo
    with pytest.raises(PlcCommError, match="no se pudo conectar"):
        plc.read("M", None, 0, 1)


def test_dropped_session_is_reopened_straight_away(server: FakeServer) -> None:
    server.mk[0] = 7
    plc = adapter(server, reconnect_s=60.0)
    try:
        assert plc.read("M", None, 0, 1) == b"\x07"
        plc._client.connection.socket.close()  # equivale a tirar del cable un instante
        assert not plc.connected
        assert plc.read("M", None, 0, 1) == b"\x07"  # primer reintento inmediato: sin espera
        assert plc.last_error is None
    finally:
        plc.close()


class ScriptedClient:
    """Cliente simulado: la conexión falla `fail_connects` veces y los accesos pueden fallar."""

    def __init__(self, script: dict[str, Any]) -> None:
        self.script = script
        self.up = False

    def connect(self, host: str, rack: int, slot: int, port: int) -> None:
        self.script["connects"] += 1
        if self.script["fail_connects"] > 0:
            self.script["fail_connects"] -= 1
            raise snap7.error.S7ConnectionError("rechazada")
        self.up = True

    def disconnect(self) -> None:
        self.up = False

    def get_connected(self) -> bool:
        return self.up

    def read_area(self, area: Any, db: int, start: int, size: int) -> bytearray:
        if self.script["read_error"] is not None:
            raise self.script["read_error"]
        return bytearray(b"\x2a" * size)


def test_failures_back_off_and_the_adapter_recovers() -> None:
    script: dict[str, Any] = {"connects": 0, "fail_connects": 2, "read_error": None}
    now = [0.0]
    plc = S7Memory(
        "h", reconnect_s=5.0, client_factory=lambda: ScriptedClient(script), clock=lambda: now[0]
    )
    with pytest.raises(PlcCommError, match="no se pudo conectar"):
        plc.read("M", None, 0, 1)
    with pytest.raises(PlcCommError, match="reintento"):  # dentro de la espera: no toca la red
        plc.read("M", None, 0, 1)
    assert script["connects"] == 1
    now[0] = 6.0
    with pytest.raises(PlcCommError, match="no se pudo conectar"):  # segundo fallo
        plc.read("M", None, 0, 1)
    now[0] = 12.0
    assert plc.read("M", None, 0, 1) == b"\x2a"  # recupera
    assert plc.last_error is None and script["connects"] == 3


def test_link_error_during_a_read_drops_the_session_and_waits() -> None:
    script: dict[str, Any] = {"connects": 0, "fail_connects": 0, "read_error": None}
    now = [0.0]
    plc = S7Memory(
        "h", reconnect_s=5.0, client_factory=lambda: ScriptedClient(script), clock=lambda: now[0]
    )
    assert plc.read("M", None, 0, 1) == b"\x2a"
    script["read_error"] = snap7.error.S7TimeoutError("sin respuesta")
    with pytest.raises(PlcCommError, match="sin respuesta"):
        plc.read("M", None, 0, 1)
    assert not plc.connected and plc.last_error == "sin respuesta"
    script["read_error"] = None
    with pytest.raises(PlcCommError, match="reintento"):
        plc.read("M", None, 0, 1)
    now[0] = 6.0
    assert plc.read("M", None, 0, 1) == b"\x2a" and script["connects"] == 2


def test_connect_ignores_backoff_and_reports_failure() -> None:
    plc = S7Memory("127.0.0.1", port=free_port(), timeout_s=0.5, reconnect_s=60.0)
    with pytest.raises(PlcCommError):
        plc.read("M", None, 0, 1)
    with pytest.raises(PlcCommError, match="no se pudo conectar"):
        plc.connect()  # una orden explícita reintenta aunque falte espera


def test_validation_and_missing_dependency(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError):
        S7Memory("h", timeout_s=0)
    with pytest.raises(ValueError):
        ReconnectingAdapter(reconnect_s=-1)
    import app.plc.s7_adapter as module

    def missing() -> Any:
        raise AdapterUnavailable("falta")

    monkeypatch.setattr(module, "_import_snap7", missing)
    with pytest.raises(AdapterUnavailable):
        S7Memory("127.0.0.1").read("M", None, 0, 1)


def test_end_to_end_with_the_mapping_bridge(server: FakeServer) -> None:
    from app.domain.plant import plant_signals
    from app.mapping.models import MappingSet, SignalMapping
    from app.plc.bridge import MappingBridge
    from tests.test_bridge_transports import plant, s7

    items = [
        s7("v1.open_cmd", "BOOL", direction="plc_to_twin", byte_offset=5, bit_offset=2),
        s7(
            "lt_1",
            "INT",
            byte_offset=20,
            access="write_allowed",
            scaling={"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 27648},
        ),
    ]
    mapping = MappingSet(mappings=[SignalMapping.model_validate(i) for i in items])
    plc = adapter(server)
    try:
        bridge = MappingBridge(mapping, plant_signals(plant()), plc, write_enabled=True)
        server.mk[5] = 0b100
        assert bridge.read_commands().values == {"v1.open_cmd": True}
        assert bridge.write_feedback({"lt_1": 1.0}).issues  # el adaptador aún veta escribir
        assert server.mk[20:22] == b"\x00\x00"
        plc.allow_writes = True
        assert bridge.write_feedback({"lt_1": 1.0}).written == ["lt_1"]
        assert int.from_bytes(server.mk[20:22], "big") == 13824
    finally:
        plc.close()
