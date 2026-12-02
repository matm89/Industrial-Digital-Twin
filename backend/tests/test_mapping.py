"""Mapping: modelo, codec (casos límite), validación, almacén y API."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.domain.plant import Plant, plant_signals
from app.mapping.codec import (
    CodecError,
    decode,
    encode,
    get_bit,
    raw_to_si,
    set_bit,
    si_to_raw,
)
from app.mapping.models import MappingSet, Scaling, SignalMapping
from app.mapping.validate import validate_mapping
from app.store import MappingStore
from tests.conftest import sensor, valve, water_tank


def s7(signal_id: str, plc_type: str = "REAL", **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "signal_id": signal_id,
        "transport": "s7",
        "direction": "twin_to_plc",
        "plc_type": plc_type,
        "area": "M",
        "byte_offset": 0,
    }
    if plc_type == "BOOL":
        base["bit_offset"] = 0
    return {**base, **over}


def plant() -> Plant:
    return Plant.model_validate(
        {
            "components": [water_tank("t1"), valve("v1", "water", actuation="on_off")],
            "connections": [{"id": "k1", "source": "t1.outlet", "target": "v1.inlet"}],
            "sensors": [sensor("lt_1", "LT", "t1", range_max=2.0)],
        }
    )


def codes(*items: dict[str, Any]) -> set[str]:
    report = validate_mapping(
        MappingSet(mappings=[SignalMapping.model_validate(i) for i in items]),
        plant_signals(plant()),
    )
    return {i.code for i in report.issues if i.severity == "error"}


# --- modelo -------------------------------------------------------------------------------
def test_model_requires_consistent_address_fields() -> None:
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(s7("a", area=None))
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(s7("a", area="DB"))  # falta db_number
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(s7("a", db_number=3))  # marcas sin db
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(s7("a", "BOOL", bit_offset=None))
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(s7("a", bit_offset=2))  # bit en un REAL
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(s7("a", node_id="ns=3;s=x"))
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(
            {"signal_id": "a", "transport": "opcua", "direction": "twin_to_plc", "plc_type": "REAL"}
        )
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(s7("a", "BOOL", bit_offset=8))


def test_model_scaling_rules() -> None:
    ok = SignalMapping.model_validate(
        s7("a", "INT", scaling={"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 27648})
    )
    assert ok.size == 2
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(
            s7("a", "INT", scaling={"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 40000})
        )
    with pytest.raises(ValidationError):
        Scaling(si_min=1, si_max=1, raw_min=0, raw_max=10)
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(
            s7("a", "BOOL", scaling={"si_min": 0, "si_max": 1, "raw_min": 0, "raw_max": 1})
        )
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(s7("a", "REAL", invert=True))
    with pytest.raises(ValidationError):
        SignalMapping.model_validate(s7("a", "INT", bad_raw=70000))


# --- codec ---------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("plc_type", "value", "expected"),
    [
        ("INT", 1, b"\x00\x01"),
        ("INT", -1, b"\xff\xff"),
        ("INT", 27648, b"\x6c\x00"),
        ("UINT", 65535, b"\xff\xff"),
        ("WORD", 0x1234, b"\x12\x34"),
        ("DINT", -2, b"\xff\xff\xff\xfe"),
        ("BYTE", 255, b"\xff"),
        ("REAL", 1.0, b"\x3f\x80\x00\x00"),
    ],
)
def test_encode_is_big_endian(plc_type: str, value: float, expected: bytes) -> None:
    assert encode(plc_type, value) == expected
    assert decode(plc_type, expected) == pytest.approx(value)


def test_encode_rounds_and_rejects_out_of_range_or_non_finite() -> None:
    assert encode("INT", 2.6) == encode("INT", 3)
    for plc_type, bad in (("INT", 32768), ("INT", -32769), ("UINT", -1), ("BYTE", 256)):
        with pytest.raises(CodecError):
            encode(plc_type, bad)
    for bad_value in (float("nan"), float("inf")):
        with pytest.raises(CodecError):
            encode("REAL", bad_value)
    with pytest.raises(CodecError):
        encode("REAL", 1e300)
    with pytest.raises(CodecError):
        encode("BOOL", 1)


def test_decode_rejects_wrong_size_and_non_finite_real() -> None:
    with pytest.raises(CodecError):
        decode("INT", b"\x00")
    with pytest.raises(CodecError):
        decode("REAL", b"\x7f\xc0\x00\x00")  # NaN
    with pytest.raises(CodecError):
        decode("BOOL", b"\x01")


def test_bits() -> None:
    assert set_bit(0, 3, True) == 0b1000
    assert set_bit(0xFF, 0, False) == 0xFE
    assert get_bit(0b1000, 3) and not get_bit(0b1000, 2)
    assert set_bit(set_bit(0, 7, True), 7, False) == 0


def test_scaling_both_ways_with_clamp() -> None:
    sc = Scaling(si_min=0, si_max=2.0, raw_min=0, raw_max=27648)
    assert si_to_raw(sc, 1.0) == (13824.0, False)
    assert si_to_raw(sc, 3.0) == (27648.0, True)
    assert si_to_raw(sc, -1.0) == (0.0, True)
    assert raw_to_si(sc, 27648) == (2.0, False)
    assert raw_to_si(sc, 30000) == (2.0, True)
    free = Scaling(si_min=0, si_max=2.0, raw_min=0, raw_max=27648, clamp=False)
    assert si_to_raw(free, 3.0) == (41472.0, False)


def test_scaling_inverted_range_and_identity() -> None:
    inv = Scaling(si_min=0, si_max=10, raw_min=100, raw_max=0)  # 10 → 0, 0 → 100
    assert si_to_raw(inv, 10) == (0.0, False)
    assert si_to_raw(inv, 2.5) == (75.0, False)
    assert raw_to_si(inv, 75) == (2.5, False)
    assert si_to_raw(None, 4.2) == (4.2, False)
    with pytest.raises(CodecError):
        si_to_raw(inv, float("nan"))
    with pytest.raises(CodecError):
        raw_to_si(None, float("inf"))


def test_roundtrip_si_raw() -> None:
    sc = Scaling(si_min=-1e5, si_max=1e6, raw_min=0, raw_max=27648)
    for si in (-1e5, 0.0, 123456.7, 1e6):
        raw, _ = si_to_raw(sc, si)
        assert raw_to_si(sc, round(raw))[0] == pytest.approx(si, abs=1e6 / 27648)


# --- validación ----------------------------------------------------------------------------
def test_valid_mapping_and_unmapped_warning() -> None:
    items = [
        s7("lt_1", byte_offset=10),
        s7("v1.open_cmd", "BOOL", direction="plc_to_twin", byte_offset=0),
    ]
    report = validate_mapping(
        MappingSet(mappings=[SignalMapping.model_validate(i) for i in items]),
        plant_signals(plant()),
    )
    assert report.valid
    unmapped = {i.path for i in report.issues if i.code == "unmapped_signal"}
    assert "signals.v1.zso" in unmapped and "signals.lt_1" not in unmapped


def test_unknown_signal_direction_and_type_errors() -> None:
    assert "unknown_signal" in codes(s7("no_existe"))
    assert "direction_mismatch" in codes(s7("v1.open_cmd", "BOOL", direction="twin_to_plc"))
    assert "direction_mismatch" in codes(s7("lt_1", direction="plc_to_twin"))
    assert "type_mismatch" in codes(s7("lt_1", "BOOL"))
    assert "type_mismatch" in codes(
        s7("v1.open_cmd", "REAL", direction="plc_to_twin", byte_offset=4)
    )


def test_integer_type_needs_scaling() -> None:
    assert "missing_scaling" in codes(s7("lt_1", "INT"))
    ok = s7("lt_1", "INT", scaling={"si_min": 0, "si_max": 2, "raw_min": 0, "raw_max": 27648})
    assert codes(ok) == set()


def test_duplicate_mapping_and_node_ids() -> None:
    assert "duplicate_signal_mapping" in codes(s7("lt_1"), s7("lt_1", byte_offset=8))
    node = {"transport": "opcua", "direction": "twin_to_plc", "plc_type": "REAL"}
    a = {"signal_id": "lt_1", "node_id": "ns=3;s=A", **node}
    b = {"signal_id": "v1.zso", "node_id": "ns=3;s=A", **{**node, "plc_type": "BOOL"}}
    assert "duplicate_node_id" in codes(a, b)


def test_address_overlap_rules() -> None:
    assert "address_overlap" in codes(
        s7("lt_1", byte_offset=10), s7("v1.zso", "BOOL", byte_offset=12)
    )
    assert codes(s7("lt_1", byte_offset=10), s7("v1.zso", "BOOL", byte_offset=14)) == set()
    # dos BOOL del mismo byte y sentido: bits distintos, sin conflicto
    two = codes(
        s7("v1.zso", "BOOL", byte_offset=0, bit_offset=0),
        s7("v1.zsc", "BOOL", byte_offset=0, bit_offset=1),
    )
    assert two == set()
    # el mismo bit dos veces sí choca
    same = codes(
        s7("v1.zso", "BOOL", byte_offset=0, bit_offset=2),
        s7("v1.zsc", "BOOL", byte_offset=0, bit_offset=2),
    )
    assert "address_overlap" in same
    # M y DB distintos no chocan
    assert codes(s7("lt_1"), s7("v1.zso", "BOOL", area="DB", db_number=1)) == set()
    # DB distintos no chocan
    both_db = codes(
        s7("lt_1", area="DB", db_number=1), s7("v1.zso", "BOOL", area="DB", db_number=2)
    )
    assert both_db == set()


def test_byte_cannot_be_shared_between_directions() -> None:
    mixed = codes(
        s7("v1.zso", "BOOL", byte_offset=0, bit_offset=0),
        s7("v1.open_cmd", "BOOL", byte_offset=0, bit_offset=1, direction="plc_to_twin"),
    )
    assert "byte_shared_between_directions" in mixed


def test_disabled_mappings_do_not_collide() -> None:
    assert codes(s7("lt_1"), s7("v1.zso", "BOOL", byte_offset=1, enabled=False)) == set()


# --- almacén -------------------------------------------------------------------------------
def test_store_revision_digest_and_persistence(tmp_path: Path) -> None:
    store = MappingStore(tmp_path)
    assert store.revision == 0
    empty_digest = store.digest
    store.replace(MappingSet(mappings=[SignalMapping.model_validate(s7("lt_1"))]))
    assert store.revision == 1 and store.digest != empty_digest
    reloaded = MappingStore(tmp_path)
    assert (reloaded.revision, reloaded.digest) == (1, store.digest)
    assert reloaded.get() == store.get()
    store.replace(store.get())  # mismo contenido: misma huella, otra revisión
    assert store.digest == reloaded.digest and store.revision == 2


# --- API -----------------------------------------------------------------------------------
def build_plant(client: TestClient) -> None:
    body = plant().model_dump(mode="json")
    assert client.put("/api/v1/plant", json=body).status_code == 200


def test_api_mapping_flow(client: TestClient) -> None:
    build_plant(client)
    view = client.get("/api/v1/mapping").json()
    assert view["revision"] == 0 and view["mapping"]["mappings"] == []

    r = client.put("/api/v1/mapping/signals/lt_1", json=s7("lt_1", byte_offset=10))
    assert r.status_code == 200, r.text
    assert r.json()["revision"] == 1
    r = client.put(
        "/api/v1/mapping/signals/v1.open_cmd",
        json=s7("v1.open_cmd", "BOOL", direction="plc_to_twin"),
    )
    assert r.status_code == 200 and r.json()["revision"] == 2

    assert client.get("/api/v1/mapping/validate").json()["valid"] is True
    unmapped = {s["id"] for s in client.get("/api/v1/mapping/unmapped").json()}
    assert "v1.zso" in unmapped and "lt_1" not in unmapped
    assert client.get("/api/v1/mapping/plc-types").json()["INT"]["bytes"] == 2

    assert client.delete("/api/v1/mapping/signals/lt_1").status_code == 204
    assert client.delete("/api/v1/mapping/signals/lt_1").status_code == 404


def test_api_rejects_invalid_mappings(client: TestClient) -> None:
    build_plant(client)
    r = client.put("/api/v1/mapping/signals/no_existe", json=s7("no_existe"))
    assert r.status_code == 422 and r.json()["error"]["code"] == "mapping_invalid"
    r = client.put("/api/v1/mapping/signals/lt_1", json=s7("otra"))
    assert r.json()["error"]["code"] == "id_mismatch"
    r = client.put("/api/v1/mapping/signals/lt_1", json=s7("lt_1", area=None))
    assert r.status_code == 422
    r = client.put(
        "/api/v1/mapping",
        json={"mappings": [s7("lt_1"), s7("v1.zso", "BOOL", byte_offset=2)]},
    )
    assert r.json()["error"]["code"] == "mapping_invalid"
    assert client.get("/api/v1/mapping").json()["revision"] == 0  # no se guardó nada
