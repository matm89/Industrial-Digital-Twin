"""Transporte ``plcsim`` de punta a punta: mapping, puente, API de conexión y sonda."""

import sys
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.plant import plant_signals
from app.mapping.models import MappingSet, SignalMapping
from app.mapping.validate import validate_mapping
from app.plc import probe
from app.plc.bridge import MappingBridge
from app.plc.memory import InMemoryNodes
from app.plc.plcsim_adapter import PlcSimTags
from tests.test_bridge_transports import plant
from tests.test_engine_machines import motor_plant
from tests.test_plc_api import manager, wait_cycles
from tests.test_plcsim_adapter import FakeInstance, Runtime

P = "/api/v1/plc"
RUN = "DB_PLCToTwin.M1.Run"
RUN_FB = "DB_TwinToPLC.M1.RunFb"


def tag(signal_id: str, plc_type: str, symbol: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "signal_id": signal_id,
        "transport": "plcsim",
        "direction": "twin_to_plc",
        "plc_type": plc_type,
        "symbol": symbol,
    }
    return {**base, **over}


# --- mapping ---------------------------------------------------------------------------------
def test_plcsim_requires_a_symbol_and_no_other_address() -> None:
    SignalMapping.model_validate(tag("lt_1", "REAL", "DB_TwinToPLC.Tank01.Level"))
    with pytest.raises(ValidationError, match="plcsim exige symbol"):
        SignalMapping.model_validate(tag("lt_1", "REAL", "x") | {"symbol": None})
    for extra in ({"node_id": "ns=2;s=X"}, {"area": "DB"}, {"byte_offset": 0}):
        with pytest.raises(ValidationError, match="plcsim no usa"):
            SignalMapping.model_validate(tag("lt_1", "REAL", "x") | extra)
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(tag("lt_1", "REAL", "con\nsalto"))


def test_other_transports_reject_a_symbol() -> None:
    with pytest.raises(ValidationError, match="opcua no usa"):
        SignalMapping.model_validate(
            tag("lt_1", "REAL", "x") | {"transport": "opcua", "node_id": "ns=2;s=X"}
        )
    with pytest.raises(ValidationError, match="s7 no usa"):
        SignalMapping.model_validate(
            tag("lt_1", "REAL", "x") | {"transport": "s7", "area": "M", "byte_offset": 0}
        )


def test_duplicate_symbol_is_an_error() -> None:
    mapping = MappingSet(
        mappings=[
            SignalMapping.model_validate(tag("lt_1", "REAL", "DB.Level")),
            SignalMapping.model_validate(
                tag("v1.open_cmd", "BOOL", "DB.Level", direction="plc_to_twin")
            ),
        ]
    )
    report = validate_mapping(mapping, plant_signals(plant()))
    assert "duplicate_symbol" in {i.code for i in report.issues}


# --- puente ----------------------------------------------------------------------------------
def test_bridge_reads_and_writes_by_symbol() -> None:
    items = [
        tag("v1.open_cmd", "BOOL", "DB_PLCToTwin.V1.Open", direction="plc_to_twin"),
        tag("lt_1", "INT", "DB_TwinToPLC.LT1", access="write_allowed",
            scaling={"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 27648}),
    ]  # fmt: skip
    mapping = MappingSet(mappings=[SignalMapping.model_validate(i) for i in items])
    tags = InMemoryNodes({"DB_PLCToTwin.V1.Open": True, "DB_TwinToPLC.LT1": 0})
    bridge = MappingBridge(mapping, plant_signals(plant()), tags=tags, write_enabled=True)
    assert bridge.read_commands().values == {"v1.open_cmd": True}
    assert bridge.write_feedback({"lt_1": 1.0}).written == ["lt_1"]
    assert tags.values["DB_TwinToPLC.LT1"] == 13824


def test_bridge_without_plcsim_adapter_reports_the_transport() -> None:
    mapping = MappingSet(
        mappings=[
            SignalMapping.model_validate(tag("v1.open_cmd", "BOOL", "X", direction="plc_to_twin"))
        ]
    )
    bridge = MappingBridge(mapping, plant_signals(plant()), nodes=InMemoryNodes({"X": True}))
    result = bridge.read_commands()
    assert [i.code for i in result.issues] == ["transport_unavailable"]


# --- API de conexión -------------------------------------------------------------------------
def setup(client: TestClient) -> None:
    plant_data = motor_plant(accel_time_s=1.0)
    assert (
        client.put("/api/v1/plant", json={"components": plant_data["components"]}).status_code
        == 200
    )
    items = [
        tag("m1.run_cmd", "BOOL", RUN, direction="plc_to_twin"),
        tag("m1.run_fb", "BOOL", RUN_FB, access="write_allowed"),
    ]
    assert client.put("/api/v1/mapping", json={"mappings": items}).status_code == 200
    assert client.post("/api/v1/simulation/load").json()["status"] == "idle"


def test_config_accepts_a_plcsim_instance(client: TestClient) -> None:
    r = client.put(f"{P}/config", json={"plcsim": {"instance": "Twin"}})
    assert r.status_code == 200 and r.json()["plcsim"] == {"instance": "Twin", "api_dll": None}
    assert client.put(f"{P}/config", json={"plcsim": {"instance": ""}}).status_code == 422


def test_connect_requires_the_plcsim_configuration(client: TestClient) -> None:
    setup(client)
    m = manager(client)
    m._check_libraries = False  # noqa: SLF001
    r = client.post(f"{P}/connect")
    assert r.status_code == 422 and r.json()["error"]["code"] == "transport_not_configured"


def test_connect_reads_commands_and_writes_feedback_through_plcsim(client: TestClient) -> None:
    setup(client)
    inst = FakeInstance(tags={RUN: True, RUN_FB: False})
    m = manager(client)
    m._check_libraries = False  # noqa: SLF001
    m._plcsim_factory = lambda cfg, plc: PlcSimTags(  # noqa: SLF001
        cfg.instance, connector=Runtime(Twin=inst), reconnect_s=0.0
    )
    assert client.put(f"{P}/config", json={"plcsim": {"instance": "Twin"}}).status_code == 200
    r = client.post(f"{P}/connect")
    assert r.status_code == 200 and r.json()["first_connection_errors"] == {}
    wait_cycles(client)
    assert client.get(P).json()["link"]["transports"]["plcsim"]["connected"] is True
    assert inst.writes == []  # escritura vetada hasta habilitarla
    assert client.put(f"{P}/write-enabled", json={"enabled": True}).status_code == 200
    client.post("/api/v1/simulation/start")
    try:
        deadline = time.monotonic() + 3.0
        while not inst.writes and time.monotonic() < deadline:
            wait_cycles(client, client.get(P).json()["link"]["cycles"] + 1)
        assert inst.writes and inst.writes[-1][0] == RUN_FB
    finally:
        client.post("/api/v1/simulation/stop")
        client.post(f"{P}/disconnect")
    assert inst.closed


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows depende de la instalación")
def test_missing_api_is_reported_without_attaching(client: TestClient) -> None:
    setup(client)
    m = manager(client)
    m._check_libraries = False  # noqa: SLF001
    client.put(f"{P}/config", json={"plcsim": {"instance": "Twin"}})
    r = client.post(f"{P}/connect")
    assert r.status_code == 422 and r.json()["error"]["code"] == "adapter_unavailable"
    assert "Windows" in r.json()["error"]["message"]
    assert client.get(P).json()["connected"] is False


@pytest.mark.skipif(sys.platform == "win32", reason="mensaje propio de Linux/macOS")
def test_library_check_explains_that_plcsim_is_windows_only(client: TestClient) -> None:
    setup(client)
    client.put(f"{P}/config", json={"plcsim": {"instance": "Twin"}})
    assert client.get(P).json()["libraries"]["plcsim"] is False
    r = client.post(f"{P}/connect")
    assert r.status_code == 422 and "solo funciona en Windows" in r.json()["error"]["message"]


# --- sonda -----------------------------------------------------------------------------------
def test_probe_plcsim_requires_a_tag(capsys: pytest.CaptureFixture[str]) -> None:
    assert probe.main(["plcsim", "--instance", "Twin"]) == 2
    assert "--tag" in capsys.readouterr().out


def test_probe_plcsim_reads(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    inst = FakeInstance(tags={RUN: True})
    import app.plc.plcsim_adapter as module

    monkeypatch.setattr(module, "_dotnet_connector", lambda api_dll: Runtime(Twin=inst))
    assert probe.main(["plcsim", "--instance", "Twin", "--tag", RUN, "--tag", "No.Existe"]) == 1
    out = capsys.readouterr().out
    assert "Conectado a PLCSIM Advanced 'Twin' (Run)" in out and inst.writes == []
