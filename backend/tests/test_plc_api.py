"""API de conexión con el PLC y gestor de ciclo de vida (con adaptadores simulados)."""

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.plc.adapter_base import ReconnectingAdapter
from app.plc.config import OpcUaSettings, PlcConfig
from app.plc.manager import PlcManager
from app.plc.memory import InMemoryNodes
from tests.conftest import local_client
from tests.test_bridge_transports import command, node
from tests.test_engine_machines import motor_plant

P = "/api/v1/plc"
RUN = "ns=2;s=Pump.Run"
RUN_FB = "ns=2;s=Pump.RunFb"


class NodesAdapter(ReconnectingAdapter):
    """Adaptador de nodos simulado: se puede hacer fallar la conexión."""

    def __init__(self, nodes: InMemoryNodes, *, fail: bool = False) -> None:
        super().__init__(reconnect_s=0.0)
        self.nodes, self.fail, self.up = nodes, fail, False

    def _open(self) -> None:
        if self.fail:
            raise RuntimeError("servidor inalcanzable")
        self.up = True

    def _close(self) -> None:
        self.up = False

    def _is_open(self) -> bool:
        return self.up

    def read(self, node_id: str) -> bool | int | float:
        with self._lock:
            self._ensure()
            return self.nodes.read(node_id)

    def write(self, node_id: str, plc_type: str, value: bool | int | float) -> None:
        self._require_writes()
        with self._lock:
            self._ensure()
            self.nodes.write(node_id, plc_type, value)


def manager(client: TestClient) -> PlcManager:
    m: PlcManager = client.app.state.plc  # type: ignore[attr-defined]
    return m


def setup_plant_and_mapping(
    client: TestClient, *, items: list[dict[str, Any]] | None = None
) -> None:
    plant = motor_plant(accel_time_s=1.0)
    assert client.put("/api/v1/plant", json={"components": plant["components"]}).status_code == 200
    mapped = items or [
        command("m1.run_cmd", "BOOL", RUN),
        node("m1.run_fb", "BOOL", RUN_FB, access="write_allowed"),
    ]
    assert client.put("/api/v1/mapping", json={"mappings": mapped}).status_code == 200
    assert client.post("/api/v1/simulation/load").json()["status"] == "idle"


def use_fake(client: TestClient, adapter: NodesAdapter) -> None:
    m = manager(client)
    m._check_libraries = False  # noqa: SLF001
    m._opcua_factory = lambda cfg, plc: adapter  # noqa: SLF001
    config = {"opcua": {"url": "opc.tcp://localhost:4840"}}
    assert client.put(f"{P}/config", json=config).status_code == 200


def wait_cycles(client: TestClient, n: int = 2) -> None:
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        link = client.get(P).json()["link"]
        if link and link["cycles"] >= n:
            return
        time.sleep(0.01)
    raise AssertionError("el enlace no completó pasadas")


# --- configuración ---------------------------------------------------------------------------
def test_config_defaults_roundtrip_and_validation(client: TestClient) -> None:
    default = client.get(f"{P}/config").json()
    assert default["s7"] is None and default["opcua"] is None and default["on_comm_loss"] == "hold"
    body = {
        "s7": {"host": "192.168.0.10", "rack": 0, "slot": 1},
        "opcua": {
            "url": "opc.tcp://192.168.0.10:4840",
            "username": "twin",
            "password_env": "ITWIN_OPCUA_PW",
        },
        "poll_s": 0.1,
        "stale_after_s": 2.0,
        "on_comm_loss": "safe_state",
    }
    saved = client.put(f"{P}/config", json=body)
    assert saved.status_code == 200 and saved.json()["s7"]["port"] == 102
    assert client.get(f"{P}/config").json()["on_comm_loss"] == "safe_state"
    for bad in (
        {"opcua": {"url": "http://x"}},
        {"opcua": {"url": "opc.tcp://x", "password_env": "PW"}},  # contraseña sin usuario
        {"poll_s": 0.5, "stale_after_s": 0.5},
        {"s7": {"host": ""}},
        {"s7": {"host": "h", "slot": 99}},
        {"on_comm_loss": "ignorar"},
        {"desconocido": 1},
    ):
        r = client.put(f"{P}/config", json=bad)
        assert r.status_code == 422, bad


def test_config_model_rules() -> None:
    with pytest.raises(ValidationError):
        OpcUaSettings(url="opc.tcp://x", password_env="PW")
    with pytest.raises(ValidationError):
        PlcConfig(poll_s=1.0, stale_after_s=0.5)


def test_config_is_persisted(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app

    monkeypatch.setenv("ITWIN_DATA_DIR", str(tmp_path))
    with local_client(create_app()) as c:
        c.put(f"{P}/config", json={"s7": {"host": "10.0.0.5"}, "poll_s": 0.2})
    assert (tmp_path / "plc.json").is_file()
    with local_client(create_app()) as c2:
        cfg = c2.get(f"{P}/config").json()
        assert cfg["s7"]["host"] == "10.0.0.5" and cfg["poll_s"] == 0.2
        assert "write" not in str(cfg).lower()  # el permiso de escritura nunca se guarda


# --- errores de conexión ----------------------------------------------------------------------
def test_connect_configuration_errors(client: TestClient) -> None:
    def code() -> str:
        r = client.post(f"{P}/connect")
        assert r.status_code == 422, r.text
        return str(r.json()["error"]["code"])

    assert code() == "no_mapping"
    setup_plant_and_mapping(client)
    assert code() == "transport_not_configured"
    client.put(f"{P}/config", json={"opcua": {"url": "opc.tcp://localhost:4840"}})
    assert client.get(P).json()["connected"] is False


def test_invalid_mapping_blocks_the_connection(client: TestClient) -> None:
    setup_plant_and_mapping(client)
    bad = [command("no.existe", "BOOL", RUN)]
    store = client.app.state.mapping_store  # type: ignore[attr-defined]
    from app.mapping.models import MappingSet, SignalMapping

    store.replace(MappingSet(mappings=[SignalMapping.model_validate(i) for i in bad]))
    client.put(f"{P}/config", json={"opcua": {"url": "opc.tcp://localhost:4840"}})
    r = client.post(f"{P}/connect")
    assert r.status_code == 422 and r.json()["error"]["code"] == "mapping_invalid"


def test_missing_library_is_reported_with_the_install_hint(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_plant_and_mapping(client)
    client.put(f"{P}/config", json={"opcua": {"url": "opc.tcp://localhost:4840"}})
    import app.plc.manager as module

    monkeypatch.setattr(module, "libraries_available", lambda: {"s7": True, "opcua": False})
    r = client.post(f"{P}/connect")
    assert r.status_code == 422 and r.json()["error"]["code"] == "adapter_unavailable"
    assert "industrial-twin-backend[opcua]" in r.json()["error"]["message"]


def test_missing_password_variable_is_reported(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup_plant_and_mapping(client)
    m = manager(client)
    m._check_libraries = False  # noqa: SLF001
    monkeypatch.delenv("ITWIN_OPCUA_TEST_PW", raising=False)
    cfg = {
        "opcua": {"url": "opc.tcp://x:4840", "username": "u", "password_env": "ITWIN_OPCUA_TEST_PW"}
    }
    assert client.put(f"{P}/config", json=cfg).status_code == 200
    r = client.post(f"{P}/connect")
    assert r.status_code == 422 and r.json()["error"]["code"] == "missing_credentials"
    assert "ITWIN_OPCUA_TEST_PW" in r.json()["error"]["message"]


# --- ciclo de vida -----------------------------------------------------------------------------
def test_connect_read_write_policy_and_disconnect(client: TestClient) -> None:
    setup_plant_and_mapping(client)
    nodes = InMemoryNodes({RUN: True, RUN_FB: False})
    adapter = NodesAdapter(nodes)
    use_fake(client, adapter)

    r = client.post(f"{P}/connect")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["first_connection_errors"] == {}
    assert body["status"]["connected"] and body["status"]["write_enabled"] is False
    assert body["status"]["link"]["transports"]["opcua"]["connected"] is True
    assert client.post(f"{P}/connect").json()["error"]["code"] == "plc_already_connected"
    assert client.put(f"{P}/config", json={}).json()["error"]["code"] == "plc_connected"

    wait_cycles(client)
    client.post("/api/v1/simulation/step", json={"dt_s": 1.0})
    assert client.get("/api/v1/simulation/snapshot").json()["speed"]["m1"] == 1.0  # lo manda el PLC
    stats = client.get("/api/v1/simulation").json()["stats"]
    assert stats["plc_commands"] == {"m1.run_cmd": True}  # la pestaña Simulación lo muestra
    wait_cycles(client, client.get(P).json()["link"]["cycles"] + 2)
    assert nodes.values[RUN_FB] is False  # escritura vetada por defecto
    client.post("/api/v1/simulation/step", json={"dt_s": 1.0})
    writes = client.get("/api/v1/simulation").json()["stats"]["plc_writes"]
    assert writes["m1.run_fb"]["status"] == "writes_disabled"  # Simulación dice por qué

    on = client.put(f"{P}/write-enabled", json={"enabled": True}).json()
    assert on["write_enabled"] is True and adapter.allow_writes is True
    cycles = client.get(P).json()["link"]["cycles"]
    client.post("/api/v1/simulation/step", json={"dt_s": 1.0})
    wait_cycles(client, cycles + 3)
    assert nodes.values[RUN_FB] is True  # el twin escribió su realimentación
    client.post("/api/v1/simulation/step", json={"dt_s": 1.0})
    writes = client.get("/api/v1/simulation").json()["stats"]["plc_writes"]
    assert writes["m1.run_fb"]["status"] == "written"
    events = [e["code"] for e in client.get("/api/v1/simulation/events").json()]
    assert "plc_write_enabled" in events

    off = client.post(f"{P}/disconnect").json()
    assert off["connected"] is False and off["write_enabled"] is False
    assert adapter.allow_writes is False and not adapter.connected
    assert manager(client)._runner.bridge is None  # noqa: SLF001
    assert client.put(f"{P}/write-enabled", json={"enabled": True}).status_code == 409


def test_first_connection_failure_does_not_abort_and_keeps_retrying(client: TestClient) -> None:
    setup_plant_and_mapping(client)
    adapter = NodesAdapter(InMemoryNodes({RUN: True, RUN_FB: False}), fail=True)
    use_fake(client, adapter)
    body = client.post(f"{P}/connect").json()
    assert "servidor inalcanzable" in body["first_connection_errors"]["opcua"]
    assert body["status"]["connected"] is True
    wait_cycles(client)
    link = client.get(P).json()["link"]
    assert link["comm_lost"] == ["opcua"] and link["transports"]["opcua"]["connected"] is False
    adapter.fail = False  # el servidor vuelve
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and client.get(P).json()["link"]["comm_lost"]:
        time.sleep(0.02)
    assert client.get(P).json()["link"]["comm_lost"] == []


def test_mapping_change_while_connected_is_flagged(client: TestClient) -> None:
    setup_plant_and_mapping(client)
    use_fake(client, NodesAdapter(InMemoryNodes({RUN: True, RUN_FB: False})))
    client.post(f"{P}/connect")
    assert client.get(P).json()["mapping_changed"] is False
    item = command("m1.run_cmd", "BOOL", RUN, invert=True)
    assert client.put("/api/v1/mapping/signals/m1.run_cmd", json=item).status_code == 200
    assert client.get(P).json()["mapping_changed"] is True  # hay que reconectar para aplicarlo
    client.post(f"{P}/disconnect")
    assert client.get(P).json()["mapping_changed"] is False


def test_simulation_state_reports_comm_loss(client: TestClient) -> None:
    setup_plant_and_mapping(client)
    use_fake(client, NodesAdapter(InMemoryNodes({RUN: True, RUN_FB: False}), fail=True))
    client.post(f"{P}/connect")
    wait_cycles(client)
    client.post("/api/v1/simulation/step", json={"dt_s": 0.5})
    state = client.get("/api/v1/simulation").json()
    assert state["stats"]["plc_comm_lost"] == ["opcua"]
    events = [e["code"] for e in client.get("/api/v1/simulation/events").json()]
    assert "plc_comm_lost" in events
