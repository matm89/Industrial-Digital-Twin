"""Formato de NodeId, NodeId mal escrito en el enlace y explorador OPC UA (servidor local)."""

from collections.abc import Iterator

import pytest

from app.domain.signals import Signal
from app.mapping.models import MappingSet
from app.mapping.nodeid import compatible_plc_types, nodeid_problem
from app.mapping.validate import validate_mapping
from app.plc.memory import PlcCommError, PlcMemoryError
from tests.conftest import local_client

# --- formato (sin servidor) -------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "ns=3;s=03_XV_101_open",
        'ns=3;s="DB_Twin"."Level"',
        "ns=2;s=a;b=c",  # el texto de s= puede llevar ; y =
        "i=85",
        "ns=4;i=1001",
        "nsu=urn:industrial-twin:test;s=Tank.Level",
        "ns=1;g=09087e75-8e5e-499b-954f-f2a9603db28a",
        "ns=1;b=M/RbKBsRVkePCePcx24oRA==",
        "s=SinEspacio",
    ],
)
def test_valid_node_ids(text: str) -> None:
    assert nodeid_problem(text) is None


def test_bare_name_explains_how_to_fix() -> None:
    problem = nodeid_problem("03_XV_101_open")
    assert problem is not None
    assert "ns=3;s=03_XV_101_open" in problem
    assert "UaExpert" in problem


@pytest.mark.parametrize(
    "text",
    ["", "ns=3;03_XV_101_open", "ns=x;s=A", "ns=3", "i=abc", "ns=1;g=nope", "q=1", "ns=1;ns=2;i=1"],
)
def test_invalid_node_ids(text: str) -> None:
    assert nodeid_problem(text) is not None


def test_missing_identifier_hint_uses_the_name() -> None:
    problem = nodeid_problem("ns=3;03_XV_101_open")
    assert problem is not None and "ns=3;s=03_XV_101_open" in problem


def test_compatible_plc_types() -> None:
    assert compatible_plc_types("Boolean") == ("BOOL",)
    assert "WORD" in compatible_plc_types("UInt16")
    assert compatible_plc_types("Double") == ("REAL",)
    assert compatible_plc_types("String") == ()
    assert compatible_plc_types(None) == ()


def test_validate_mapping_reports_bad_node_id() -> None:
    sig = Signal(
        id="xv_101.open_cmd",
        source="component",
        owner_id="xv_101",
        direction="command",
        data_type="bool",
        description="abrir",
    )
    mapping = MappingSet.model_validate(
        {
            "mappings": [
                {
                    "signal_id": sig.id,
                    "transport": "opcua",
                    "direction": "plc_to_twin",
                    "plc_type": "BOOL",
                    "node_id": "03_XV_101_open",
                }  # fmt: skip
            ]
        }
    )
    report = validate_mapping(mapping, [sig])
    assert not report.valid
    issue = next(i for i in report.issues if i.code == "invalid_node_id")
    assert "xv_101.open_cmd" in issue.message and "ns=3;s=03_XV_101_open" in issue.message


# --- con servidor OPC UA local ----------------------------------------------------------------

pytest.importorskip("asyncua")

from asyncua import ua  # noqa: E402

from app.plc.opcua_adapter import OpcUaNodes  # noqa: E402
from tests.test_opcua_adapter import LocalServer  # noqa: E402


@pytest.fixture
def server() -> Iterator[LocalServer]:
    srv = LocalServer()
    # un nodo con hijos, como un struct de un DB del S7-1500
    plant = srv.server.nodes.objects.get_child([f"{srv.idx}:Plant"])
    motor = plant.add_object(ua.NodeId(ua.String("Motor"), srv.idx), "Motor")
    run = ua.NodeId(ua.String("Motor.Run"), srv.idx)
    motor.add_variable(run, "Run", ua.Variant(True, ua.VariantType.Boolean))
    srv.start()
    yield srv
    srv.stop()


@pytest.fixture
def nodes(server: LocalServer) -> Iterator[OpcUaNodes]:
    plc = OpcUaNodes(server.url, timeout_s=2.0)
    plc.connect()
    yield plc
    plc.close()


def test_malformed_node_id_fails_only_that_signal(nodes: OpcUaNodes, server: LocalServer) -> None:
    with pytest.raises(PlcMemoryError) as info:
        nodes.read("03_XV_101_open")
    assert not isinstance(info.value, PlcCommError)
    assert "ns=3;s=03_XV_101_open" in str(info.value)
    assert nodes.connected  # el enlace sigue sano
    assert nodes.read(server.nid("Pump.Start")) is False


def test_browse_root_and_children(nodes: OpcUaNodes, server: LocalServer) -> None:
    root = {i.browse_name: i for i in nodes.browse()}
    plant = root["Plant"]
    assert plant.node_class == "Object" and plant.has_children
    children = {i.browse_name: i for i in nodes.browse(plant.node_id)}
    level = children["Tank.Level"]
    assert level.node_class == "Variable"
    assert level.data_type == "Float" and level.value == pytest.approx(1.5)
    assert level.node_id == server.nid("Tank.Level")
    assert level.stable_id == "nsu=urn:industrial-twin:test;s=Tank.Level"
    assert not level.has_children
    assert children["Plant.Name"].data_type == "String"
    assert children["Motor"].has_children
    motor = {i.browse_name: i for i in nodes.browse(children["Motor"].node_id)}
    assert motor["Run"].value is True


def test_browse_accepts_stable_ids(nodes: OpcUaNodes) -> None:
    items = nodes.browse("nsu=urn:industrial-twin:test;s=Motor")
    assert [i.browse_name for i in items] == ["Run"]


def test_browse_unknown_node_is_node_error(nodes: OpcUaNodes) -> None:
    with pytest.raises(PlcMemoryError) as info:
        nodes.browse("ns=2;s=NoExiste")
    assert not isinstance(info.value, PlcCommError)
    assert nodes.connected


def test_inspect_mixes_good_bad_and_missing(nodes: OpcUaNodes, server: LocalServer) -> None:
    infos = nodes.inspect([server.nid("Valve.Position"), "03_XV_101_open", server.nid("Nope")])
    good, bad, missing = infos
    assert good.exists and good.node_class == "Variable" and good.data_type == "Int16"
    assert good.value == 0
    assert not bad.exists and bad.error and "ns=3;s=03_XV_101_open" in bad.error
    assert not missing.exists and missing.error == "BadNodeIdUnknown"


# --- API ----------------------------------------------------------------------------------------


def _signal_api_setup(client: object, server: LocalServer, node_ids: dict[str, str]) -> None:
    from tests.test_bridge_transports import command, node
    from tests.test_plc_api import setup_plant_and_mapping

    setup_plant_and_mapping(
        client,  # type: ignore[arg-type]
        items=[
            command("m1.run_cmd", "BOOL", node_ids["cmd"]),
            node("m1.run_fb", "BOOL", node_ids["fb"]),
        ],
    )


def test_api_browse_and_check(server: LocalServer) -> None:
    from app.main import create_app

    with local_client(create_app()) as client:
        r = client.get("/api/v1/plc/opcua/browse")
        assert r.status_code == 422 and r.json()["error"]["code"] == "opcua_not_configured"
        cfg = {"opcua": {"url": server.url}}
        assert client.put("/api/v1/plc/config", json=cfg).status_code == 200
        _signal_api_setup(
            client, server, {"cmd": server.nid("Pump.Start"), "fb": server.nid("Tank.Level")}
        )

        root = client.get("/api/v1/plc/opcua/browse").json()
        plant = next(i for i in root if i["browse_name"] == "Plant")
        kids = client.get("/api/v1/plc/opcua/browse", params={"node_id": plant["node_id"]}).json()
        assert any(i["browse_name"] == "Pump.Start" and i["data_type"] == "Boolean" for i in kids)

        checks = {c["signal_id"]: c for c in client.get("/api/v1/plc/opcua/check").json()}
        assert checks["m1.run_cmd"]["status"] == "ok"
        fb = checks["m1.run_fb"]
        assert fb["status"] == "type_mismatch" and fb["data_type"] == "Float"
        assert fb["compatible_plc_types"] == ["REAL"]

        bad = client.get("/api/v1/plc/opcua/browse", params={"node_id": "03_XV_101_open"})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "opcua_node_error"


def test_api_rejects_saving_bare_node_id(server: LocalServer) -> None:
    from app.main import create_app
    from tests.test_bridge_transports import command

    with local_client(create_app()) as client:
        _signal_api_setup(
            client, server, {"cmd": server.nid("Pump.Start"), "fb": server.nid("Pump.Start") + "x"}
        )
        r = client.put(
            "/api/v1/mapping/signals/m1.run_cmd",
            json=command("m1.run_cmd", "BOOL", "03_XV_101_open"),
        )
        assert r.status_code == 422
        details = r.json()["error"]["details"]
        assert any(d["code"] == "invalid_node_id" for d in details)


def test_api_unreachable_server() -> None:
    from app.main import create_app

    with local_client(create_app()) as client:
        cfg = {"opcua": {"url": "opc.tcp://127.0.0.1:1/x"}, "timeout_s": 0.5}
        assert client.put("/api/v1/plc/config", json=cfg).status_code == 200
        r = client.get("/api/v1/plc/opcua/browse")
        assert r.status_code == 502 and r.json()["error"]["code"] == "opcua_unreachable"


def test_link_one_signal_while_others_still_invalid() -> None:
    """Enlazar corrige una señal aunque otra siga con NodeId inválido (guardado en <=0.18)."""
    from app.main import create_app
    from tests.test_bridge_transports import command, node
    from tests.test_engine_machines import motor_plant

    with local_client(create_app()) as client:
        plant = motor_plant(accel_time_s=1.0)
        assert (
            client.put("/api/v1/plant", json={"components": plant["components"]}).status_code == 200
        )
        store = client.app.state.mapping_store  # type: ignore[attr-defined]
        store.replace(
            MappingSet.model_validate(
                {
                    "mappings": [
                        command("m1.run_cmd", "BOOL", "03_XV_101_open"),
                        node("m1.run_fb", "BOOL", "03_XV_101_ZSC"),
                    ]
                }
            )
        )
        fixed = node("m1.run_fb", "BOOL", "ns=2;s=03_XV_101_ZSC", plc_tag="ZSC")
        r = client.put("/api/v1/mapping/signals/m1.run_fb", json=fixed)
        assert r.status_code == 200, r.json()
        saved = {m["signal_id"]: m for m in r.json()["mapping"]["mappings"]}
        assert saved["m1.run_fb"]["node_id"] == "ns=2;s=03_XV_101_ZSC"
        assert saved["m1.run_cmd"]["node_id"] == "03_XV_101_open"  # el resto se conserva
        report = client.get("/api/v1/mapping/validate").json()
        codes = [(i["code"], i["path"]) for i in report["issues"] if i["severity"] == "error"]
        assert codes == [("invalid_node_id", "mappings.m1.run_cmd")]  # sigue marcada

        # la señal que se cambia sí se valida, aunque su error ya existiera
        r = client.put(
            "/api/v1/mapping/signals/m1.run_cmd",
            json=command("m1.run_cmd", "BOOL", "03_XV_101_open"),
        )
        assert r.status_code == 422
        # y un error nuevo en otra parte también se rechaza
        r = client.put(
            "/api/v1/mapping/signals/m1.run_cmd",
            json=command("m1.run_cmd", "BOOL", "ns=2;s=03_XV_101_ZSC"),
        )
        assert r.status_code == 422
        assert any(d["code"] == "duplicate_node_id" for d in r.json()["error"]["details"])
