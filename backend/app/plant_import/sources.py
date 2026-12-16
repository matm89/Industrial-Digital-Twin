"""Extracción de tags de equipo de los ficheros que elige el usuario.

- **Listado de equipos / lista exportada de una herramienta P&ID** (AVEVA, SmartPlant, AutoCAD
  Plant 3D…) en ``.xlsx`` o ``.csv``/``.txt``: se busca la columna del tag por su cabecera (Tag,
  Tag No., Equipo, Item…) y, si la hay, la de descripción (Descripción, Servicio…). Sin cabecera
  reconocible se usa la columna con más valores con forma de tag.
- **Plano DXF** (ASCII) exportado del P&ID: textos (TEXT/MTEXT) y atributos de bloque (ATTRIB). Si
  un bloque guarda las letras y el número del tag en atributos distintos (``XV`` + ``101``), se
  unen en ``XV-101``.
- **PDF vectorial** del P&ID: texto con coordenadas (``pdf_reader``), con burbujas ISA unidas.
- **Texto pegado** (por ejemplo, copiado de un PDF con Ctrl+A/Ctrl+C): se buscan palabras con forma
  de tag.

Cada tag lleva una **confianza** de extracción (0-1) según su forma: un tag ISA claro
(``03-XV-101``) es más fiable que una palabra cualquiera con letras y números (número de línea,
de plano…). DWG e imágenes no se leen aquí; las imágenes y los PDF escaneados se leen con el
lector opcional con IA (``vision``).
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from app.tabular import TableFormatError, decode_text, text_rows, xlsx_sheets

MAX_TAGS = 5000
IMAGE_EXTENSIONS = ("png", "jpg", "jpeg", "webp", "gif", "tif", "tiff", "bmp")


class NoTextError(TableFormatError):
    """El documento no tiene texto legible (PDF escaneado, imagen): solo lo lee la IA."""


# palabra con letras y números, con segmentos unidos por «-» o «_» (03-XV-101, U1-XV-102, HPS01)
_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*(?![A-Za-z0-9_-])")


def is_tag(word: str) -> bool:
    """Forma de tag: letras y números, sin minúsculas (en P&ID y listados van en mayúsculas)."""
    w = word.strip()
    return (
        2 <= len(w) <= 40
        and _TOKEN_RE.fullmatch(w) is not None
        and any(c.isalpha() for c in w)
        and any(c.isdigit() for c in w)
        and w == w.upper()
    )


_TAG_HEADERS = (
    "tag", "tag no", "tag no.", "tag nº", "tag n°", "tag number", "tagname", "tag name",
    "equipment tag", "equipment no", "equipment number", "item", "item no", "item tag",
    "equipo", "nº equipo", "n° equipo", "no equipo", "código", "codigo", "código equipo",
    "codigo equipo", "identificador", "kks",
)  # fmt: skip
_DESC_HEADERS = (
    "description", "descripción", "descripcion", "service", "servicio", "denominación",
    "denominacion", "nombre", "name", "equipment description", "desc",
)  # fmt: skip


# tag ISA: área opcional, letras de función y número de lazo (03-XV-101, FT101, U1-PIC-201A)
_ISA_RE = re.compile(r"^(?:[A-Z0-9]{1,6}[-_])?[A-Z]{1,5}[-_]?[0-9]{1,6}[A-Z]?$")


def shape_confidence(tag: str) -> float:
    """Confianza de que una palabra con forma de tag sea un equipo o instrumento.

    0,95 si sigue el patrón ISA; 0,4 si parece un número de línea o de plano (4 o más segmentos,
    o un segmento largo solo de cifras); 0,6 en el resto.
    """
    t = tag.strip().upper()
    if _ISA_RE.fullmatch(t):
        return 0.95
    parts = re.split(r"[-_]", t)
    if len(parts) >= 4 or any(len(p) >= 7 and p.isdigit() for p in parts):
        return 0.4
    return 0.6


@dataclass(frozen=True)
class RawTag:
    tag: str
    description: str = ""
    row: int | None = None  # fila del fichero (1 = primera), si es una tabla
    page: int | None = None  # página del PDF o plano (1 = primera)
    confidence: float = 1.0  # confianza de la extracción (0-1)
    hint: str = ""  # pista del lector (símbolo que ve la IA, burbuja ISA unida…)


@dataclass
class Extracted:
    tags: list[RawTag]
    kind: Literal["table", "text"] = "table"
    detail: str = ""  # hoja y columnas usadas, para mostrarlo en la vista previa
    warnings: list[str] = field(default_factory=list)


def _norm(cell: str) -> str:
    return re.sub(r"\s+", " ", cell.strip().lower().replace("_", " ")).rstrip(":")


def _looks_like_tag(cell: str) -> bool:
    return is_tag(cell)


def _find_header(rows: list[list[str]]) -> tuple[int, int, int | None] | None:
    """(fila de cabecera, columna del tag, columna de descripción) en las 30 primeras filas."""
    for i, row in enumerate(rows[:30]):
        names = [_norm(c) for c in row]
        tag_col = next((names.index(h) for h in _TAG_HEADERS if h in names), None)
        if tag_col is None:
            continue
        desc_col = next(
            (names.index(h) for h in _DESC_HEADERS if h in names and names.index(h) != tag_col),
            None,
        )
        return i, tag_col, desc_col
    return None


def _best_column(rows: list[list[str]]) -> tuple[int, int] | None:
    """(columna, nº de celdas con forma de tag) de la columna con más tags."""
    counts: dict[int, int] = {}
    for row in rows:
        for j, cell in enumerate(row):
            if _looks_like_tag(cell):
                counts[j] = counts.get(j, 0) + 1
    if not counts:
        return None
    col = max(counts, key=lambda j: (counts[j], -j))
    return col, counts[col]


def _cell(row: list[str], j: int | None) -> str:
    return row[j].strip() if j is not None and j < len(row) else ""


def _from_rows(rows: list[list[str]], where: str) -> Extracted | None:
    header = _find_header(rows)
    if header is not None:
        h, tag_col, desc_col = header
        tags = [
            RawTag(_cell(r, tag_col), _cell(r, desc_col), h + 2 + k, confidence=1.0)
            for k, r in enumerate(rows[h + 1 :])
            if _cell(r, tag_col)
        ]
        cols = f"columna «{rows[h][tag_col].strip()}»"
        if desc_col is not None:
            cols += f", descripción «{rows[h][desc_col].strip()}»"
        return Extracted(tags, "table", f"{where}{cols}")
    best = _best_column(rows)
    if best is None:
        return None
    col = best[0]
    tags = [
        RawTag(_cell(r, col), "", k + 1, confidence=min(0.8, shape_confidence(_cell(r, col))))
        for k, r in enumerate(rows)
        if _looks_like_tag(_cell(r, col))
    ]
    return Extracted(tags, "table", f"{where}columna {col + 1} (sin cabecera reconocida)")


def from_table_file(name: str, data: bytes) -> Extracted:
    if data.startswith(b"PK\x03\x04"):
        found: list[tuple[int, Extracted]] = []
        for sheet, rows in xlsx_sheets(data, name):
            ex = _from_rows(rows, f"hoja «{sheet}», ")
            if ex is not None and ex.tags:
                headed = "sin cabecera" not in ex.detail
                found.append((int(headed) * 1_000_000 + len(ex.tags), ex))
        if not found:
            raise TableFormatError(f"{name}: ninguna hoja tiene una columna de tags")
        return max(found, key=lambda f: f[0])[1]
    ex = _from_rows(text_rows(decode_text(data)), "")
    if ex is None or not ex.tags:
        raise TableFormatError(f"{name}: no se encuentra ninguna columna de tags")
    return ex


# ===================================================================================== DXF ASCII
_MTEXT_CODES = re.compile(r"\\[ACcFfHQTWpL][^;\\]*;|\\[LlOoKk]|[{}]")


def _clean_mtext(text: str) -> str:
    return _MTEXT_CODES.sub("", text.replace("\\P", " ").replace("\\~", " ")).strip()


def from_dxf(name: str, data: bytes) -> Extracted:
    if data.startswith(b"AutoCAD Binary DXF"):
        raise TableFormatError(f"{name}: DXF binario; guárdalo como DXF ASCII (texto)")
    lines = decode_text(data).splitlines()
    if len(lines) < 2:
        raise TableFormatError(f"{name}: no es un DXF")
    texts: list[str] = []
    entity = ""
    attribs: list[str] = []
    mtext: list[str] = []

    def flush_insert() -> None:
        texts.extend(attribs)
        letters = [a for a in attribs if re.fullmatch(r"[A-Za-z]{1,6}", a)]
        numbers = [a for a in attribs if re.fullmatch(r"[0-9]{1,6}[A-Za-z]?", a)]
        if len(letters) == 1 and len(numbers) == 1:
            texts.append(f"{letters[0]}-{numbers[0]}")
        attribs.clear()

    for i in range(0, len(lines) - 1, 2):
        code, value = lines[i].strip(), lines[i + 1].strip()
        if code == "0":
            if entity == "MTEXT" and mtext:
                texts.append(_clean_mtext("".join(mtext)))
                mtext.clear()
            if value in ("INSERT", "SEQEND", "ENDSEC") or (value != "ATTRIB" and attribs):
                flush_insert()
            entity = value
        elif entity in ("TEXT", "ATTRIB") and code == "1":
            if entity == "ATTRIB":
                attribs.append(value)
            else:
                texts.append(value)
        elif entity == "MTEXT" and code in ("1", "3"):
            mtext.append(value)
    flush_insert()
    if not texts and not any(v.strip() == "SECTION" for v in lines[:4]):
        raise TableFormatError(f"{name}: no es un DXF ASCII")
    tags = _tags_in(" \n".join(texts))
    return Extracted(tags, "text", f"textos y atributos del plano ({len(texts)} textos)")


# ===================================================================================== texto libre
def _tags_in(text: str) -> list[RawTag]:
    seen: set[str] = set()
    out: list[RawTag] = []
    for m in _TOKEN_RE.finditer(text):
        tag = m.group(0)
        if not is_tag(tag):
            continue
        key = tag.upper()
        if key not in seen:
            seen.add(key)
            out.append(RawTag(tag, confidence=shape_confidence(tag)))
    return out


def from_text(text: str) -> Extracted:
    return Extracted(_tags_in(text), "text", "palabras con forma de tag en el texto pegado")


def extract(name: str, data: bytes) -> Extracted:
    """Tags de un fichero según su tipo (por extensión y contenido)."""
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if ext == "pdf" or data.startswith(b"%PDF"):
        from app.plant_import.pdf_reader import from_pdf

        return from_pdf(name, data)
    if ext == "dwg" or data.startswith(b"AC10"):
        raise TableFormatError(f"{name}: DWG no se lee; expórtalo a DXF desde AutoCAD")
    if ext in IMAGE_EXTENSIONS:
        raise NoTextError(
            f"{name}: una imagen no tiene texto que leer; usa «Leer con IA» (si está activada) "
            "o la lista de equipos"
        )
    if ext == "dxf":
        return from_dxf(name, data)
    return from_table_file(name, data)


__all__ = [
    "IMAGE_EXTENSIONS",
    "MAX_TAGS",
    "Extracted",
    "NoTextError",
    "RawTag",
    "extract",
    "from_text",
    "is_tag",
    "shape_confidence",
]
