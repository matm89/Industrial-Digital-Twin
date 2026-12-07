"""Lectura de tablas sin dependencias externas: hojas de ``.xlsx`` y texto ``.csv``/``.txt``.

Lo comparten el explorador S7 (tablas de variables de TIA Portal) y el importador de equipos
(listados de equipos y listas exportadas de herramientas P&ID). Los ficheros los elige el
usuario, así que se limita el tamaño descomprimido de cada parte del ``.xlsx``.
"""

import csv
import io
import zipfile
from xml.etree import ElementTree

MAX_XLSX_MEMBER = 30 * 1024 * 1024  # bytes descomprimidos por parte del .xlsx

_NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "p": "http://schemas.openxmlformats.org/package/2006/relationships",
}


class TableFormatError(ValueError):
    """El fichero no se puede interpretar (formato no reconocido o mal formado)."""


def _col(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def xlsx_sheets(data: bytes, source: str) -> list[tuple[str, list[list[str]]]]:
    """Hojas del libro en su orden, cada una como ``(nombre, filas de texto)``."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise TableFormatError(f"{source}: no es un .xlsx válido") from exc

    def read(name: str) -> bytes:
        info = zf.getinfo(name)
        if info.file_size > MAX_XLSX_MEMBER:
            raise TableFormatError(f"{source}: {name} es demasiado grande")
        return zf.read(name)

    m = f"{{{_NS['m']}}}"
    names = set(zf.namelist())
    shared: list[str] = []
    try:
        if "xl/sharedStrings.xml" in names:
            root = ElementTree.fromstring(read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{m}t")))
        wb = ElementTree.fromstring(read("xl/workbook.xml"))
        rels = ElementTree.fromstring(read("xl/_rels/workbook.xml.rels"))
    except KeyError as exc:
        raise TableFormatError(f"{source}: no es un .xlsx válido") from exc
    except ElementTree.ParseError as exc:
        raise TableFormatError(f"{source}: el .xlsx está dañado ({exc})") from exc
    targets = {r.get("Id"): r.get("Target", "") for r in rels.findall("p:Relationship", _NS)}
    out: list[tuple[str, list[list[str]]]] = []
    for sh in wb.iter(f"{m}sheet"):
        target = targets.get(sh.get(f"{{{_NS['r']}}}id"), "").lstrip("/")
        path = target if target.startswith("xl/") else f"xl/{target}"
        if path not in names:
            continue
        try:
            root = ElementTree.fromstring(read(path))
        except ElementTree.ParseError as exc:
            raise TableFormatError(f"{source}: la hoja {sh.get('name')} está dañada") from exc
        rows: list[list[str]] = []
        for r in root.iter(f"{m}row"):
            values: dict[int, str] = {}
            for i, c in enumerate(r.findall("m:c", _NS)):
                kind = c.get("t")
                v = c.find("m:v", _NS)
                if kind == "s" and v is not None and v.text is not None:
                    idx = int(v.text)
                    text = shared[idx] if idx < len(shared) else ""
                elif kind == "inlineStr":
                    text = "".join(t.text or "" for t in c.iter(f"{m}t"))
                else:
                    text = v.text or "" if v is not None else ""
                values[_col(c.get("r", "")) if c.get("r") else i] = text
            if values:
                rows.append([values.get(i, "") for i in range(max(values) + 1)])
        out.append((sh.get("name", ""), rows))
    return out


def text_rows(text: str) -> list[list[str]]:
    """Filas de un texto separado por comas, punto y coma o tabuladores (lo detecta solo)."""
    sample = "\n".join(text.splitlines()[:20])
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in sample else csv.excel
    return [row for row in csv.reader(io.StringIO(text), dialect)]


def decode_text(data: bytes) -> str:
    """Texto de un fichero: UTF-8 (con o sin BOM), UTF-16 con BOM o, si no, Windows-1252."""
    for enc in ("utf-8-sig", "utf-16"):
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        if enc == "utf-16" and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
            continue
        return text
    return data.decode("cp1252", errors="replace")


__all__ = ["MAX_XLSX_MEMBER", "TableFormatError", "decode_text", "text_rows", "xlsx_sheets"]
