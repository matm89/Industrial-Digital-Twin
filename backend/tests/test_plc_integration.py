"""De punta a punta con servidores reales: órdenes por S7comm y realimentación por OPC UA."""

import time
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

pytest.importorskip("snap7")
pytest.importorskip("asyncua")

from tests.test_bridge_transports import node  # noqa: E402
from tests.test_engine_machines import motor_plant  # noqa: E402
from tests.test_mapping import s7  # noqa: E402
from tests.test_opcua_adapter import LocalServer  # noqa: E402
from tests.test_plc_api import P, wait_cycles  # noqa: E402
from tests.test_s7_adapter import FakeServer  # noqa: E402


@pytest.fixture
def servers() -> Iterator[tuple[FakeServer, LocalServer]]:
    s7_server, opc_server = FakeServer(), LocalServer()
    s7_server.start()
    opc_server.start()
    yield s7_server, opc_server
    opc_server.stop()
    s7_server.stop()


def wait_for(predicate: object, seconds: float = 3.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():  # type: ignore[operator]
            return True
        time.sleep(0.02)
    return False


def test_s7_commands_in_opcua_feedback_out(
    client: TestClient, servers: tuple[FakeServer, LocalServer]
) -> None:
    s7_server, opc = servers
    plant = motor_plant(accel_time_s=1.0)
    assert client.put("/api/v1/plant", json={"components": plant["components"]}).status_code == 200
    mapping = [
        s7("m1.run_cmd", "BOOL", direction="plc_to_twin", byte_offset=5, bit_offset=2),
        node("m1.run_fb", "BOOL", opc.nid("Pump.Start"), access="write_allowed"),
    ]
    assert client.put("/api/v1/mapping", json={"mappings": mapping}).status_code == 200
    config = {
        "s7": {"host": "127.0.0.1", "port": s7_server.port},
        "opcua": {"url": opc.url},
        "timeout_s": 1.0,
        "poll_s": 0.02,
        "stale_after_s": 1.0,
    }
    assert client.put(f"{P}/config", json=config).status_code == 200
    assert client.post("/api/v1/simulation/load").json()["status"] == "idle"

    connected = client.post(f"{P}/connect")
    assert connected.status_code == 200, connected.text
    assert connected.json()["first_connection_errors"] == {}
    link = connected.json()["status"]["link"]
    assert link["transports"]["s7"]["connected"] and link["transports"]["opcua"]["connected"]

    try:
        wait_cycles(client)
        s7_server.mk[5] = 0b100  # el PLC da marcha (M5.2)
        assert wait_for(
            lambda: (
                client.post("/api/v1/simulation/step", json={"dt_s": 1.0}).status_code == 200
                and client.get("/api/v1/simulation/snapshot").json()["speed"]["m1"] == 1.0
            )
        )
        time.sleep(0.2)
        assert opc.value("Pump.Start") is False  # escritura vetada por defecto

        client.put(f"{P}/write-enabled", json={"enabled": True})
        assert wait_for(
            lambda: (
                client.post("/api/v1/simulation/step", json={"dt_s": 0.1}).status_code == 200
                and opc.value("Pump.Start") is True
            )
        )

        s7_server.mk[5] = 0  # el PLC quita la marcha
        for _ in range(6):
            client.post("/api/v1/simulation/step", json={"dt_s": 1.0})
            time.sleep(0.05)
        assert wait_for(lambda: opc.value("Pump.Start") is False)
        assert client.get(P).json()["link"]["comm_lost"] == []
    finally:
        client.post(f"{P}/disconnect")
    assert client.get(P).json()["connected"] is False
