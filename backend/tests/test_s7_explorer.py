"""Explorador S7: importación de TIA Portal (tablas y fuentes de DB), API y comprobación."""

import base64
import io
import socket
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.mapping.models import MappingSet, SignalMapping
from app.mapping.s7_import import ImportFile, ImportFormatError, import_files
from app.mapping.s7_symbols import display_name, format_address, parse_address
from app.plc.s7_explorer import read_hint
from app.store import S7SymbolStore
from tests.conftest import local_client

SOURCE = """
TYPE "UDT_Tank"
VERSION : 0.1
   STRUCT
      Level : Real;   // m
      LSH { S7_SetPoint := 'False'} : Bool;
      LSL : Bool;
      Name : String[10];  // un miembro llamado Name no es la cabecera NAME
      Count : Int := 5;
   END_STRUCT;

END_TYPE

DATA_BLOCK "DB_TwinToPLC"
{ S7_Optimized_Access := 'FALSE' }
AUTHOR : Miguel
VERSION : 0.1
NON_RETAIN
   STRUCT
      Run : Bool;   (* comentario
                       de bloque *)
      Speed : Byte;
      Tank01 : "UDT_Tank";
      Flags : Array[0..9] of Bool;
      W : Word;
      Pairs : Array[1..2] of Struct
         a : Bool;
         b : DInt;
      END_STRUCT;
      Last : Real := 1.5;
   END_STRUCT;
BEGIN
   Tank01.Level := 1.0;
END_DATA_BLOCK

DATA_BLOCK "DB_Opt"
{ S7_Optimized_Access := 'TRUE' }
VERSION : 0.1
   STRUCT
      X : Real;
   END_STRUCT;
BEGIN
END_DATA_BLOCK
"""


def offsets(table: Any, block: str) -> dict[str, tuple[int | None, int | None, str]]:
    return {
        ".".join(s.path[1:]): (s.byte_offset, s.bit_offset, s.data_type)
        for s in table.symbols
        if s.block == block
    }


# --- direcciones ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        ("%M10.3", ("M", None, 10, 3, "X")),
        ("%MW20", ("M", None, 20, None, "W")),
        ("MD4", ("M", None, 4, None, "D")),
        ("%IB3", ("I", None, 3, None, "B")),
        ("%E0.1", ("I", None, 0, 1, "X")),
        ("%A4.0", ("Q", None, 4, 0, "X")),
        ("%DB5.DBX0.1", ("DB", 5, 0, 1, "X")),
        ("DB5.DBW2", ("DB", 5, 2, None, "W")),
        ("%db12.dbd100", ("DB", 12, 100, None, "D")),
    ],
)
def test_parse_address(text: str, expected: tuple[Any, ...]) -> None:
    a = parse_address(text)
    assert a is not None and (a.area, a.db, a.byte, a.bit, a.width) == expected


@pytest.mark.parametrize("text", ["", "%M10", "%M10.8", "%MW2.1", "%DB0.DBW2", "%DB1.DBX2", "Tag"])
def test_parse_address_rejects(text: str) -> None:
    assert parse_address(text) is None


def test_format_address() -> None:
    assert format_address("DB", 5, 0, 1, 1) == "%DB5.DBX0.1"
    assert format_address("DB", None, 4, None, 4) == "%DB?.DBD4"
    assert format_address("M", None, 20, None, 2) == "%MW20"
    assert format_address("M", None, 3, 2, 1) == "%M3.2"


# --- fuentes de DB ----------------------------------------------------------------------------
def test_source_offsets_follow_standard_access_rules() -> None:
    table = import_files([ImportFile("demo.db", SOURCE.encode())])
    got = offsets(table, "DB_TwinToPLC")
    assert got["Run"] == (0, 0, "Bool")
    assert got["Speed"] == (1, None, "Byte")
    assert got["Tank01.Level"] == (2, None, "Real")  # UDT en byte par
    assert got["Tank01.LSH"] == (6, 0, "Bool")
    assert got["Tank01.LSL"] == (6, 1, "Bool")
    assert got["Tank01.Name"] == (8, None, "String[10]")  # 12 bytes
    assert got["Tank01.Count"] == (20, None, "Int")
    assert got["Flags[0]"] == (22, 0, "Bool")
    assert got["Flags[9]"] == (23, 1, "Bool")
    assert got["W"] == (24, None, "Word")
    assert got["Pairs[1].a"] == (26, 0, "Bool")
    assert got["Pairs[1].b"] == (28, None, "DInt")
    assert got["Pairs[2].a"] == (32, 0, "Bool")
    assert got["Last"] == (38, None, "Real")
    db = next(b for b in table.blocks if b.name == "DB_TwinToPLC")
    assert db.number is None and not db.optimized


def test_optimized_db_has_no_addresses_and_warns() -> None:
    table = import_files([ImportFile("demo.db", SOURCE.encode())])
    opt = next(b for b in table.blocks if b.name == "DB_Opt")
    assert opt.optimized
    assert offsets(table, "DB_Opt") == {"X": (None, None, "Real")}
    assert any("optimizado" in w for w in table.warnings)


def test_missing_udt_warns_and_separate_file_resolves_it() -> None:
    db = SOURCE[SOURCE.index('DATA_BLOCK "DB_TwinToPLC"') :]
    udt = SOURCE[: SOURCE.index('DATA_BLOCK "DB_TwinToPLC"')]
    alone = import_files([ImportFile("db.db", db.encode())])
    assert any('Falta el tipo "UDT_Tank"' in w for w in alone.warnings)
    assert "DB_TwinToPLC" not in {b.name for b in alone.blocks}
    both = import_files([ImportFile("db.db", db.encode()), ImportFile("t.udt", udt.encode())])
    assert offsets(both, "DB_TwinToPLC")["Last"] == (38, None, "Real")


def test_numbered_db_db_of_udt_and_fb_instance() -> None:
    text = """
TYPE "T"
   STRUCT
      A : Int;
      B : Bool;
   END_STRUCT;
END_TYPE
DATA_BLOCK DB 10
   STRUCT
      Version : Int;
      X : Real;
   END_STRUCT;
BEGIN
END_DATA_BLOCK
DATA_BLOCK "DB_T"
{ S7_Optimized_Access := 'FALSE' }
VERSION : 0.1
NON_RETAIN
"T"
BEGIN
END_DATA_BLOCK
DATA_BLOCK "IDB_Motor"
{ S7_Optimized_Access := 'FALSE' }
"FB_Motor"
BEGIN
END_DATA_BLOCK
"""
    table = import_files([ImportFile("x.scl", text.encode("utf-16"))])
    db10 = next(b for b in table.blocks if b.name == "DB10")
    assert db10.number == 10
    assert offsets(table, "DB10") == {"Version": (0, None, "Int"), "X": (2, None, "Real")}
    assert offsets(table, "DB_T") == {"A": (0, None, "Int"), "B": (2, 0, "Bool")}
    assert any("FB_Motor" in w for w in table.warnings)


def test_source_errors_are_clear() -> None:
    with pytest.raises(ImportFormatError, match="no tiene ningún DATA_BLOCK"):
        import_files([ImportFile("x.db", b"hola")])
    bad = 'DATA_BLOCK "D"\n STRUCT\n  A : Array[0.."N"] of Int;\n END_STRUCT;\nEND_DATA_BLOCK'
    with pytest.raises(ImportFormatError, match="no numérico"):
        import_files([ImportFile("x.db", bad.encode())])


# --- tablas de variables ----------------------------------------------------------------------
def make_xlsx(rows: list[list[str]], sheet: str = "PLC Tags") -> bytes:
    shared: list[str] = []

    def idx(text: str) -> int:
        if text not in shared:
            shared.append(text)
        return shared.index(text)

    cells = []
    for r, row in enumerate(rows, start=1):
        cs = "".join(
            f'<c r="{chr(65 + c)}{r}" t="s"><v>{idx(v)}</v></c>' for c, v in enumerate(row) if v
        )
        cells.append(f'<row r="{r}">{cs}</row>')
    m = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{m}" xmlns:r="{rel}"><sheets>'
            f'<sheet name="{sheet}" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml" Type="x"/></Relationships>',
        )
        z.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="{m}">' + "".join(f"<si><t>{s}</t></si>" for s in shared) + "</sst>",
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{m}"><sheetData>{"".join(cells)}</sheetData></worksheet>',
        )
    return buf.getvalue()


def test_xlsx_tag_table() -> None:
    data = make_xlsx(
        [
            ["Name", "Path", "Data Type", "Logical Address", "Comment"],
            ["Motor_On", "Tabla_Twin", "Bool", "%M10.0", "Marcha"],
            ["Level", "Tabla_Twin", "Real", "%MD20", ""],
            ["DI_Start", "Tabla_IO", "Bool", "%I0.0", ""],
            ["Raro", "Tabla_IO", "Bool", "", ""],
        ]
    )
    table = import_files([ImportFile("PLCTags.xlsx", data)])
    by_name = {s.path[-1]: s for s in table.symbols}
    assert by_name["Motor_On"].path == ["Tabla_Twin", "Motor_On"]
    assert (by_name["Motor_On"].area, by_name["Motor_On"].byte_offset) == ("M", 10)
    assert by_name["Motor_On"].comment == "Marcha"
    assert by_name["Level"].bit_offset is None and by_name["DI_Start"].area == "I"
    assert "Raro" not in by_name and any("1 filas" in w for w in table.warnings)
    assert display_name(by_name["Level"]) == '"Level"'


def test_csv_spanish_headers_and_db_addresses() -> None:
    text = "Nombre;Tipo de datos;Dirección\nNivel;Real;%DB5.DBD4\nMarcha;Bool;DB5.DBX0.0\n"
    table = import_files([ImportFile("lista.csv", text.encode("cp1252"))])
    assert {(b.name, b.number) for b in table.blocks} == {("DB5", 5)}
    assert offsets(table, "DB5") == {"Nivel": (4, None, "Real"), "Marcha": (0, 0, "Bool")}


def test_table_without_headers_is_rejected() -> None:
    with pytest.raises(ImportFormatError, match="Logical Address"):
        import_files([ImportFile("x.csv", b"a,b,c\n1,2,3\n")])
    with pytest.raises(ImportFormatError, match="xlsx"):
        import_files([ImportFile("x.xlsx", b"PK\x03\x04roto")])


def test_merge_replaces_same_file_and_keeps_db_number(tmp_path: Path) -> None:
    store = S7SymbolStore(tmp_path)
    first = import_files([ImportFile("demo.db", SOURCE.encode())])
    table = store.get().merge(first, ["demo.db"])
    db = table.block("DB_TwinToPLC")
    assert db is not None
    db.number = 7
    store.replace(table)
    again = import_files([ImportFile("demo.db", SOURCE.encode())])
    merged = S7SymbolStore(tmp_path).get().merge(again, ["demo.db"])  # recargado de disco
    assert merged.block("DB_TwinToPLC").number == 7  # type: ignore[union-attr]
    assert len(merged.symbols) == len(first.symbols)


def test_read_hints() -> None:
    assert "PUT/GET" in read_hint("CPU : Function not available")
    assert "optimizado" in read_hint("errCliAddressOutOfRange")
    assert "no existe" in read_hint("CPU : Item not available")
    assert "no existe" in read_hint("Read operation failed: Object does not exist (0x0a)")
    assert "PUT/GET" in read_hint("Read operation failed: access denied (0x03)")


# --- API --------------------------------------------------------------------------------------
def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def s7(signal: str, plc_type: str, area: str, byte: int, **kw: Any) -> SignalMapping:
    return SignalMapping(
        signal_id=signal, transport="s7", direction="twin_to_plc", plc_type=plc_type,  # type: ignore[arg-type]
        area=area, byte_offset=byte, **kw,  # type: ignore[arg-type]
    )  # fmt: skip


def test_api_import_view_number_and_clear() -> None:
    from app.main import create_app

    tags = make_xlsx([["Name", "Data Type", "Logical Address"], ["DI", "Bool", "%I0.0"]])
    with local_client(create_app()) as client:
        r = client.post(
            "/api/v1/plc/s7/symbols/import",
            json={
                "files": [
                    {"name": "demo.db", "content_base64": b64(SOURCE.encode())},
                    {"name": "tags.xlsx", "content_base64": b64(tags)},
                ]
            },
        )
        assert r.status_code == 200, r.text
        view = r.json()
        assert view["sources"] == ["demo.db", "tags.xlsx"]
        syms = {s["name"]: s for s in view["symbols"]}
        level = syms['"DB_TwinToPLC".Tank01.Level']
        assert level["address"] == "%DB?.DBD2" and not level["linkable"]
        assert "número" in level["reason"]
        assert "%I" in syms['"DI"']["reason"]
        assert "optimizado" in syms['"DB_Opt".X']["reason"]
        assert syms['"DB_TwinToPLC".Tank01.Name']["plc_types"] == []

        r = client.put(
            "/api/v1/plc/s7/symbols/block-number", json={"name": "DB_TwinToPLC", "number": 5}
        )
        syms = {s["name"]: s for s in r.json()["symbols"]}
        level = syms['"DB_TwinToPLC".Tank01.Level']
        assert level["address"] == "%DB5.DBD2" and level["linkable"]
        assert level["plc_types"] == ["REAL"]
        assert syms['"DB_TwinToPLC".W']["plc_types"] == ["WORD", "UINT"]
        assert syms['"DB_TwinToPLC".Run']["address"] == "%DB5.DBX0.0"

        r = client.put("/api/v1/plc/s7/symbols/block-number", json={"name": "DB_Opt", "number": 5})
        assert r.status_code == 409
        r = client.put("/api/v1/plc/s7/symbols/block-number", json={"name": "Nada", "number": 1})
        assert r.status_code == 404

        r = client.delete("/api/v1/plc/s7/symbols", params={"source": "tags.xlsx"})
        assert r.json()["sources"] == ["demo.db"]
        assert client.get("/api/v1/plc/s7/symbols").json()["sources"] == ["demo.db"]
        assert client.delete("/api/v1/plc/s7/symbols").json()["symbols"] == []


def test_api_import_rejects_bad_files() -> None:
    from app.main import create_app

    with local_client(create_app()) as client:
        r = client.post(
            "/api/v1/plc/s7/symbols/import",
            json={"files": [{"name": "x.db", "content_base64": b64(b"hola")}]},
        )
        assert r.status_code == 422 and r.json()["error"]["code"] == "s7_import_invalid"
        r = client.post(
            "/api/v1/plc/s7/symbols/import",
            json={"files": [{"name": "x.db", "content_base64": "%%%"}]},
        )
        assert r.status_code == 422


def _prepare(client: Any) -> None:
    client.post(
        "/api/v1/plc/s7/symbols/import",
        json={"files": [{"name": "demo.db", "content_base64": b64(SOURCE.encode())}]},
    )
    client.put("/api/v1/plc/s7/symbols/block-number", json={"name": "DB_TwinToPLC", "number": 1})
    client.put("/api/v1/plc/s7/symbols/block-number", json={"name": "DB_Opt", "number": 3})
    client.app.state.mapping_store.replace(
        MappingSet(
            mappings=[
                s7("lvl", "REAL", "DB", 2, db_number=1),
                s7("run", "BOOL", "DB", 0, db_number=1, bit_offset=0),
                s7("w", "INT", "DB", 24, db_number=1),
                s7("free", "REAL", "M", 100),
                s7("opt", "REAL", "DB", 0, db_number=3),
                s7("gone", "INT", "DB", 0, db_number=77),
            ]
        )
    )


def test_api_check_without_s7_connection() -> None:
    from app.main import create_app

    with local_client(create_app()) as client:
        _prepare(client)
        report = client.get("/api/v1/plc/s7/check").json()
        assert report["plc"] == "not_configured"
        status = {i["signal_id"]: i["status"] for i in report["items"]}
        assert status == {
            "lvl": "ok",
            "run": "ok",
            "w": "type_mismatch",
            "free": "not_in_import",
            "opt": "optimized_db",
            "gone": "not_in_import",
        }
        items = {i["signal_id"]: i for i in report["items"]}
        assert items["lvl"]["symbol"] == '"DB_TwinToPLC".Tank01.Level'
        assert items["lvl"]["address"] == "%DB1.DBD2" and not items["lvl"]["read"]
        assert "WORD, UINT" in items["w"]["message"]


snap7 = pytest.importorskip("snap7")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture
def s7_server() -> Iterator[tuple[int, bytearray]]:
    port = free_port()
    db1 = bytearray(64)
    mk = bytearray(256)
    server = snap7.Server()
    server.register_area(snap7.SrvArea.DB, 1, db1)
    server.register_area(snap7.SrvArea.MK, 0, mk)
    server.start_to("127.0.0.1", port)
    time.sleep(0.3)
    yield port, db1
    server.stop()
    server.destroy()


def test_api_check_reads_the_plc(s7_server: tuple[int, bytearray]) -> None:
    import struct

    from app.main import create_app

    port, db1 = s7_server
    db1[2:6] = struct.pack(">f", 1.25)
    db1[0] = 0b1
    with local_client(create_app()) as client:
        _prepare(client)
        r = client.put(
            "/api/v1/plc/config", json={"s7": {"host": "127.0.0.1", "port": port}, "timeout_s": 1}
        )
        assert r.status_code == 200, r.text
        report = client.get("/api/v1/plc/s7/check").json()
        assert report["plc"] == "read", report
        items = {i["signal_id"]: i for i in report["items"]}
        assert items["lvl"]["read"] and items["lvl"]["value"] == 1.25
        assert items["run"]["value"] is True and items["run"]["status"] == "ok"
        assert items["free"]["read"] and items["free"]["status"] == "not_in_import"
        assert items["gone"]["status"] == "read_error"
        assert "%DB77.DBW0" in items["gone"]["message"]
        assert "no existe" in items["gone"]["message"]
        assert items["w"]["status"] == "type_mismatch"  # leída, pero el tipo no encaja


def test_api_check_unreachable_plc() -> None:
    from app.main import create_app

    with local_client(create_app()) as client:
        _prepare(client)
        client.put(
            "/api/v1/plc/config",
            json={"s7": {"host": "127.0.0.1", "port": free_port()}, "timeout_s": 0.5},
        )
        report = client.get("/api/v1/plc/s7/check").json()
        assert report["plc"] == "unreachable" and "Sin conexión" in report["plc_message"]
        assert {i["status"] for i in report["items"]} >= {"ok", "optimized_db"}
