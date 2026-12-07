"""Importación de variables de TIA Portal: tablas de variables y fuentes de DB/UDT.

Formatos:

- **Tabla de variables PLC** exportada a Excel (``.xlsx``, botón «Exportar» de la tabla) o a texto
  separado por comas/punto y coma/tabuladores (``.csv``/``.txt``). Columnas reconocidas (en inglés,
  como exporta TIA, o en español/alemán): Name, Path, Data Type, Logical Address, Comment.
  La dirección también puede ser de DB (``%DB5.DBW2``), así sirve para listas hechas a mano.
- **Fuente de bloques** (``.db``, ``.udt``, ``.scl``; «Generar fuente a partir de bloques»):
  ``TYPE … END_TYPE`` y ``DATA_BLOCK … END_DATA_BLOCK``. Las direcciones se calculan con las reglas
  de **acceso estándar** (no optimizado) del S7-1500: BOOL por bits; BYTE/CHAR/USINT/SINT en el
  byte siguiente; los demás tipos, STRUCT, ARRAY, STRING y UDT empiezan en byte par y las
  estructuras/arrays ocupan un número par de bytes. Una DB con ``S7_Optimized_Access := 'TRUE'``
  se importa sin direcciones (S7comm no puede leerla por dirección).

Solo interpreta texto: no hay red ni PLC. Los ficheros los elige el usuario, así que se limitan
tamaños (descompresión del .xlsx, elementos de arrays y número de variables).
"""

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree

from app.mapping.s7_symbols import S7Block, S7Symbol, S7SymbolTable, parse_address

MAX_SYMBOLS = 20_000
MAX_XLSX_MEMBER = 30 * 1024 * 1024  # bytes descomprimidos por parte del .xlsx


class ImportFormatError(ValueError):
    """El fichero no se puede interpretar (formato no reconocido o mal formado)."""


# =============================================================================== tabla de variables
_HEADERS = {
    "name": ("name", "nombre"),
    "path": ("path", "ruta", "pfad", "tabla de variables", "tag table"),
    "type": ("data type", "datatype", "tipo de datos", "tipo de dato", "datentyp", "type", "tipo"),
    "address": (
        "logical address",
        "dirección lógica",
        "direccion logica",
        "logische adresse",
        "address",
        "dirección",
        "direccion",
        "adresse",
    ),  # fmt: skip
    "comment": ("comment", "comentario", "kommentar"),
}


def _header_index(row: list[str]) -> dict[str, int] | None:
    found: dict[str, int] = {}
    for i, cell in enumerate(row):
        key = cell.strip().lower()
        for field_name, names in _HEADERS.items():
            if key in names and field_name not in found:
                found[field_name] = i
    return found if {"name", "type", "address"} <= found.keys() else None


def _rows_to_symbols(
    rows: list[list[str]], source: str, default_table: str, warnings: list[str]
) -> list[S7Symbol]:
    header: dict[str, int] | None = None
    out: list[S7Symbol] = []
    bad = 0
    for row in rows:
        if header is None:
            header = _header_index(row)
            continue

        def cell(name: str, row: list[str] = row, cols: dict[str, int] = header) -> str:
            i = cols.get(name)
            return row[i].strip() if i is not None and i < len(row) else ""

        name, data_type, address = cell("name"), cell("type"), cell("address")
        if not name:
            continue
        addr = parse_address(address) if address else None
        if addr is None:
            bad += 1
            continue
        table = cell("path") or default_table
        if addr.area == "DB":
            # dirección de DB en una lista: se agrupa bajo «DB<n>» con el número ya conocido
            block = f"DB{addr.db}"
            path = [block, name]
        else:
            block, path = None, [table, name]
        out.append(
            S7Symbol(
                path=path,
                data_type=data_type or "?",
                area=addr.area,
                block=block,
                byte_offset=addr.byte,
                bit_offset=addr.bit,
                comment=cell("comment") or None,
                source=source,
            )  # fmt: skip
        )
    if header is None:
        raise ImportFormatError(
            f"{source}: no se encuentran las columnas Name, Data Type y Logical Address "
            "(exporta la tabla de variables desde TIA Portal)"
        )
    if bad:
        warnings.append(f"{source}: {bad} filas sin dirección absoluta reconocible se omitieron")
    return out


def _xlsx_rows(data: bytes, source: str) -> list[list[str]]:
    """Filas de la primera hoja con cabecera de tabla de variables («PLC Tags» si existe)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ImportFormatError(f"{source}: no es un .xlsx válido") from exc

    def read(name: str) -> bytes:
        info = zf.getinfo(name)
        if info.file_size > MAX_XLSX_MEMBER:
            raise ImportFormatError(f"{source}: {name} es demasiado grande")
        return zf.read(name)

    ns = {
        "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "p": "http://schemas.openxmlformats.org/package/2006/relationships",
    }
    names = set(zf.namelist())
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        root = ElementTree.fromstring(read("xl/sharedStrings.xml"))
        for si in root.findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
    try:
        wb = ElementTree.fromstring(read("xl/workbook.xml"))
        rels = ElementTree.fromstring(read("xl/_rels/workbook.xml.rels"))
    except KeyError as exc:
        raise ImportFormatError(f"{source}: no es un .xlsx válido") from exc
    targets = {r.get("Id"): r.get("Target", "") for r in rels.findall("p:Relationship", ns)}
    sheets: list[tuple[str, str]] = []
    for sh in wb.iter(f"{{{ns['m']}}}sheet"):
        target = targets.get(sh.get(f"{{{ns['r']}}}id"), "")
        target = target.lstrip("/")
        path = target if target.startswith("xl/") else f"xl/{target}"
        sheets.append((sh.get("name", ""), path))
    sheets.sort(key=lambda s: s[0].strip().lower() not in ("plc tags", "variables plc"))

    def col(ref: str) -> int:
        n = 0
        for ch in ref:
            if not ch.isalpha():
                break
            n = n * 26 + ord(ch.upper()) - 64
        return n - 1

    for _, path in sheets:
        if path not in names:
            continue
        root = ElementTree.fromstring(read(path))
        rows: list[list[str]] = []
        for r in root.iter(f"{{{ns['m']}}}row"):
            values: dict[int, str] = {}
            for i, c in enumerate(r.findall("m:c", ns)):
                kind = c.get("t")
                v = c.find("m:v", ns)
                if kind == "s" and v is not None and v.text is not None:
                    text = shared[int(v.text)] if int(v.text) < len(shared) else ""
                elif kind == "inlineStr":
                    text = "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t"))
                else:
                    text = v.text or "" if v is not None else ""
                values[col(c.get("r", "")) if c.get("r") else i] = text
            if values:
                rows.append([values.get(i, "") for i in range(max(values) + 1)])
        if any(_header_index(row) for row in rows[:20]):
            return rows
    raise ImportFormatError(
        f"{source}: ninguna hoja tiene las columnas Name, Data Type y Logical Address"
    )


def _text_rows(text: str) -> list[list[str]]:
    sample = "\n".join(text.splitlines()[:20])
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel_tab if "\t" in sample else csv.excel
    return [row for row in csv.reader(io.StringIO(text), dialect)]


# ================================================================================= fuente DB/UDT
_HEADER_LINE = re.compile(
    r"^\s*(TITLE\s*=.*|(AUTHOR|FAMILY|NAME|VERSION|CODE_VERSION1)\s*:.*|"
    r"(NON_RETAIN|RETAIN|KNOW_HOW_PROTECT|READ_ONLY|UNLINKED)\s*;?)\s*$",
    re.IGNORECASE,
)
_BLOCK_START = re.compile(
    r"^\s*(DATA_BLOCK|TYPE|FUNCTION_BLOCK|FUNCTION|ORGANIZATION_BLOCK)\b", re.IGNORECASE
)


def _strip_headers(text: str) -> str:
    """Quita las líneas de cabecera (TITLE, VERSION, NON_RETAIN…) entre el nombre del bloque y su
    STRUCT: solo ahí, para no confundirlas con un miembro llamado p. ej. ``Name``."""
    out: list[str] = []
    header = False
    for line in text.splitlines():
        if _BLOCK_START.match(line):
            header = True
        elif header and line.strip().upper().startswith(("STRUCT", '"', "VAR", "BEGIN")):
            header = False
        elif header and _HEADER_LINE.match(line):
            continue
        out.append(line)
    return "\n".join(out)


_TOKEN = re.compile(
    r'"(?:[^"]|"")*"|\'(?:[^\']|\'\')*\'|#?[A-Za-z_][A-Za-z0-9_]*|'
    r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|:=|\.\.|[{}:;\[\],.=()+\-*/<>#]"
)
_ELEMENTARY: dict[str, int] = {  # tamaño en bytes (BOOL aparte, por bits)
    "byte": 1, "char": 1, "usint": 1, "sint": 1,
    "word": 2, "int": 2, "uint": 2, "date": 2, "s5time": 2, "wchar": 2,
    "dword": 4, "dint": 4, "udint": 4, "real": 4, "time": 4, "time_of_day": 4, "tod": 4,
    "lreal": 8, "lint": 8, "ulint": 8, "lword": 8, "ltime": 8, "date_and_time": 8, "dt": 8,
    "ldt": 8, "ltod": 8, "ltime_of_day": 8,
    "dtl": 12,
}  # fmt: skip
MAX_ARRAY_ELEMENTS = 100_000


@dataclass
class _Type:
    kind: str  # "bool" | "elem" | "string" | "struct" | "array" | "ref"
    name: str = ""  # nombre TIA (elementales/strings) o del UDT referenciado
    size: int = 0  # bytes (elem, string)
    members: list[tuple[str, "_Type", str | None]] = field(default_factory=list)
    dims: list[tuple[int, int]] = field(default_factory=list)
    elem: "_Type | None" = None


# tipos definidos (TYPE) y DB: (nombre, cuerpo, optimizada, tipo del que es instancia)
_Db = tuple[str, _Type | None, bool, str | None]
_Parsed = tuple[dict[str, _Type], list[_Db]]


class _Parser:
    def __init__(self, text: str, source: str) -> None:
        self.source = source
        self.tokens = _TOKEN.findall(text)
        self.i = 0

    # --- utilidades
    def peek(self, k: int = 0) -> str:
        j = self.i + k
        return self.tokens[j] if j < len(self.tokens) else ""

    def next(self) -> str:
        tok = self.peek()
        if not tok:
            raise ImportFormatError(f"{self.source}: el fichero termina antes de tiempo")
        self.i += 1
        return tok

    def expect(self, *values: str) -> str:
        tok = self.next()
        if tok.upper() not in values:
            raise ImportFormatError(
                f"{self.source}: se esperaba {' o '.join(values)} y aparece «{tok}»"
            )
        return tok

    def at(self, *values: str) -> bool:
        return self.peek().upper() in values

    @staticmethod
    def name(tok: str) -> str:
        return tok[1:-1].replace('""', '"') if tok.startswith('"') else tok

    def skip_to(self, *ends: str) -> None:
        while self.peek() and not self.at(*ends):
            self.i += 1

    # --- tipos
    def parse_type(self) -> _Type:
        tok = self.next()
        up = tok.upper()
        if up == "STRUCT":
            t = _Type("struct")
            while not self.at("END_STRUCT"):
                if not self.peek():
                    raise ImportFormatError(f"{self.source}: falta END_STRUCT")
                t.members.append(self.parse_member())
            self.next()
            return t
        if up == "ARRAY":
            self.expect("[")
            dims: list[tuple[int, int]] = []
            while True:
                low = self.bound()
                self.expect("..")
                high = self.bound()
                if high < low:
                    raise ImportFormatError(f"{self.source}: array con límites {low}..{high}")
                dims.append((low, high))
                if self.at("]"):
                    break
                self.expect(",")
            self.next()
            self.expect("OF")
            return _Type("array", dims=dims, elem=self.parse_type())
        if up in ("STRING", "WSTRING"):
            length = 254
            if self.at("["):
                self.next()
                length = self.bound()
                self.expect("]")
            size = length + 2 if up == "STRING" else 2 * length + 4
            return _Type("string", name=f"{tok}[{length}]", size=size)
        if up == "BOOL":
            return _Type("bool", name="Bool")
        if up.lower() in _ELEMENTARY:
            return _Type("elem", name=tok, size=_ELEMENTARY[up.lower()])
        if tok.startswith('"'):
            return _Type("ref", name=self.name(tok))
        raise ImportFormatError(f"{self.source}: tipo no soportado «{tok}»")

    def bound(self) -> int:
        tok = self.next()
        sign = 1
        if tok == "-":
            sign, tok = -1, self.next()
        if not tok.isdigit():
            raise ImportFormatError(
                f"{self.source}: límite de array «{tok}» no numérico (las constantes no se "
                "resuelven: escribe el número)"
            )
        return sign * int(tok)

    def parse_member(self) -> tuple[str, _Type, str | None]:
        name = self.name(self.next())
        if self.at("{"):  # atributos del miembro: { S7_SetPoint := 'True'}
            self.skip_to("}")
            self.next()
        self.expect(":")
        t = self.parse_type()
        comment = None
        if self.at(":="):  # valor inicial: se ignora
            self.skip_to(";")
        self.expect(";")
        return name, t, comment

    # --- bloques
    def parse(self) -> "_Parsed":
        types: dict[str, _Type] = {}
        dbs: list[_Db] = []
        while self.peek():
            up = self.peek().upper()
            if up == "TYPE":
                self.next()
                name = self.name(self.next())
                if self.at(":"):
                    self.next()
                types[name] = self.parse_type()
                if self.at(";"):
                    self.next()
                self.skip_to("END_TYPE")
                self.next()
            elif up == "DATA_BLOCK":
                self.next()
                name = self.name(self.next())
                optimized = False
                if name.upper() == "DB" and self.peek().isdigit():  # DATA_BLOCK DB 10
                    name = f"DB{self.next()}"
                while self.at("{"):
                    self.next()
                    attrs: list[str] = []
                    while self.peek() and not self.at("}"):
                        attrs.append(self.next())
                    self.next()
                    for k, tok in enumerate(attrs):
                        if tok.upper() == "S7_OPTIMIZED_ACCESS" and k + 2 < len(attrs):
                            optimized = attrs[k + 2].strip("'").upper() == "TRUE"
                body: _Type | None
                instance_of: str | None = None
                if self.at("STRUCT"):
                    body = self.parse_type()
                    if self.at(";"):
                        self.next()
                elif self.peek().startswith('"'):
                    instance_of = self.name(self.next())
                    body = _Type("ref", name=instance_of)
                else:
                    raise ImportFormatError(
                        f"{self.source}: la DB {name} no empieza por STRUCT ni por un tipo"
                    )
                self.skip_to("END_DATA_BLOCK")
                self.next()
                dbs.append((name, body, optimized, instance_of))
            elif up in ("FUNCTION_BLOCK", "FUNCTION", "ORGANIZATION_BLOCK"):
                end = {
                    "FUNCTION_BLOCK": "END_FUNCTION_BLOCK",
                    "FUNCTION": "END_FUNCTION",
                    "ORGANIZATION_BLOCK": "END_ORGANIZATION_BLOCK",
                }[up]
                self.skip_to(end)
                self.next()
            else:
                self.next()
        return types, dbs


def _strip_comments(text: str) -> str:
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "\"'":
            j = i + 1
            while j < n and text[j] != ch:
                j += 1
            out.append(text[i : j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("(*", i):
            j = text.find("*)", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


class _Layout:
    """Calcula direcciones (acceso estándar) y genera una variable por hoja."""

    def __init__(
        self, types: dict[str, _Type], source: str, block: str, address: bool, out: list[S7Symbol]
    ) -> None:
        self.types, self.source, self.block = types, source, block
        self.address, self.out = address, out
        self.stack: list[str] = []

    @staticmethod
    def even(pos: int) -> int:
        return (pos + 15) // 16 * 16

    @staticmethod
    def byte(pos: int) -> int:
        return (pos + 7) // 8 * 8

    def emit(self, path: list[str], data_type: str, pos: int, bit: bool) -> None:
        if len(self.out) >= MAX_SYMBOLS:
            return
        self.out.append(
            S7Symbol(
                path=[self.block, *path],
                data_type=data_type,
                area="DB",
                block=self.block,
                byte_offset=pos // 8 if self.address else None,
                bit_offset=(pos % 8 if bit else None) if self.address else None,
                source=self.source,
            )  # fmt: skip
        )

    def place(self, t: _Type, path: list[str], pos: int) -> int:
        if t.kind == "bool":
            self.emit(path, "Bool", pos, True)
            return pos + 1
        if t.kind == "elem":
            pos = self.byte(pos) if t.size == 1 else self.even(pos)
            self.emit(path, t.name, pos, False)
            return pos + 8 * t.size
        if t.kind == "string":
            pos = self.even(pos)
            self.emit(path, t.name, pos, False)
            return pos + 8 * t.size
        if t.kind == "ref":
            ref = self.types.get(t.name)
            if ref is None:
                raise ImportFormatError(
                    f'Falta el tipo "{t.name}": impórtalo a la vez (fuente .udt o «Generar fuente» '
                    "con los bloques dependientes)"
                )
            if t.name in self.stack:
                raise ImportFormatError(f'El tipo "{t.name}" se contiene a sí mismo')
            self.stack.append(t.name)
            try:
                return self.place(ref, path, pos)
            finally:
                self.stack.pop()
        if t.kind == "struct":
            pos = self.even(pos)
            for name, member, _ in t.members:
                pos = self.place(member, [*path, name], pos)
            return self.even(pos)
        if t.kind == "array":
            assert t.elem is not None
            pos = self.even(pos)
            count = 1
            for low, high in t.dims:
                count *= high - low + 1
            if count > MAX_ARRAY_ELEMENTS:
                raise ImportFormatError(f"{'.'.join(path)}: array de más de {MAX_ARRAY_ELEMENTS}")
            for idx in _indices(t.dims):
                label = f"{path[-1]}[{','.join(map(str, idx))}]"
                pos = self.place(t.elem, [*path[:-1], label], pos)
            return self.even(pos)
        raise AssertionError(t.kind)


def _indices(dims: list[tuple[int, int]]) -> list[tuple[int, ...]]:
    out: list[tuple[int, ...]] = [()]
    for low, high in dims:
        out = [(*prefix, k) for prefix in out for k in range(low, high + 1)]
    return out


def _blocks_from(
    parsed: _Parsed,
    source: str,
    extra_types: dict[str, _Type] | None = None,
) -> tuple[list[S7Block], list[S7Symbol], list[str]]:
    types, dbs = parsed
    all_types = {**(extra_types or {}), **types}
    blocks: list[S7Block] = []
    symbols: list[S7Symbol] = []
    warnings: list[str] = []
    for name, body, optimized, instance_of in dbs:
        number = int(name[2:]) if re.fullmatch(r"DB\d+", name) and int(name[2:]) >= 1 else None
        if body is None:
            continue
        if instance_of is not None and instance_of not in all_types:
            warnings.append(
                f'{source}: la DB "{name}" es de "{instance_of}" (DB de instancia de FB o tipo no '
                "importado): impórtalo junto con la DB o usa una DB global"
            )
            continue
        out: list[S7Symbol] = []
        try:
            _Layout(all_types, source, name, not optimized, out).place(body, [], 0)
        except ImportFormatError as exc:
            warnings.append(f'{source}: DB "{name}": {exc}')
            continue
        if optimized:
            warnings.append(
                f'{source}: la DB "{name}" tiene acceso optimizado: S7comm no puede leerla por '
                "dirección. Desactiva «Acceso optimizado al bloque» en sus propiedades (o usa "
                "OPC UA o PLCSIM Advanced)"
            )
        blocks.append(S7Block(name=name, number=number, optimized=optimized, source=source))
        symbols.extend(out)
    return blocks, symbols, warnings


# ================================================================================ entrada común
@dataclass(frozen=True)
class ImportFile:
    name: str
    data: bytes


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16"):
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        if enc == "utf-16" and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
            continue
        return text
    return data.decode("cp1252", errors="replace")


def import_files(files: list[ImportFile]) -> S7SymbolTable:
    """Interpreta varios ficheros a la vez: los tipos de una fuente sirven para las DB de otra."""
    blocks: list[S7Block] = []
    symbols: list[S7Symbol] = []
    warnings: list[str] = []
    sources: list[tuple[str, _Parsed]] = []
    shared_types: dict[str, _Type] = {}
    for f in files:
        ext = f.name.lower().rsplit(".", 1)[-1] if "." in f.name else ""
        stem = f.name.rsplit(".", 1)[0] or f.name
        if ext == "xlsx" or f.data.startswith(b"PK\x03\x04"):
            symbols += _rows_to_symbols(_xlsx_rows(f.data, f.name), f.name, stem, warnings)
            continue
        text = _decode(f.data)
        if ext in ("csv", "txt", "tsv") or not re.search(
            r"\b(DATA_BLOCK|TYPE)\b", text, re.IGNORECASE
        ):
            if ext in ("db", "udt", "scl", "awl"):
                raise ImportFormatError(f"{f.name}: no tiene ningún DATA_BLOCK ni TYPE")
            symbols += _rows_to_symbols(_text_rows(text), f.name, stem, warnings)
            continue
        clean = _strip_headers(_strip_comments(text))
        parsed = _Parser(clean, f.name).parse()
        shared_types.update(parsed[0])
        sources.append((f.name, parsed))
    for name, parsed in sources:
        b, s, w = _blocks_from(parsed, name, shared_types)
        blocks += b
        symbols += s
        warnings += w
    # las direcciones de DB de una tabla (DB5.DBW2) crean su bloque con el número ya conocido
    known = {b.name for b in blocks}
    for sym in symbols:
        if sym.block is not None and sym.block not in known and re.fullmatch(r"DB\d+", sym.block):
            blocks.append(S7Block(name=sym.block, number=int(sym.block[2:]), source=sym.source))
            known.add(sym.block)
    if len(symbols) > MAX_SYMBOLS:
        warnings.append(f"Se importaron solo las primeras {MAX_SYMBOLS} variables")
        symbols = symbols[:MAX_SYMBOLS]
    if not symbols and not blocks:
        warnings.append("No se encontró ninguna variable")
    return S7SymbolTable(blocks=blocks, symbols=symbols, warnings=warnings)


__all__ = ["ImportFile", "ImportFormatError", "import_files"]
