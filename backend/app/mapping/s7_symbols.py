"""Variables del PLC importadas de TIA Portal para el explorador S7 (sin red, sin PLC).

S7comm (PUT/GET) no permite leer los nombres de las variables del PLC, así que el explorador S7
trabaja con la definición exportada de TIA Portal: tablas de variables (.xlsx/.csv) y fuentes de
bloques de datos y tipos (.db/.udt/.scl). Aquí están los modelos persistidos, la interpretación de
direcciones absolutas (``%MW20``, ``%DB5.DBX0.1``…) y la equivalencia de tipos TIA → mapping.

Las direcciones de una DB se guardan relativas al bloque (byte/bit) y el número de DB va aparte,
en el bloque: la fuente que genera TIA no lo incluye y el usuario lo indica una vez.
"""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SymbolArea = Literal["I", "Q", "M", "DB"]

# tipo TIA (en minúsculas) → tipos del mapping con los que se puede leer, el preferido primero
TIA_PLC_TYPES: dict[str, tuple[str, ...]] = {
    "bool": ("BOOL",),
    "byte": ("BYTE",),
    "usint": ("BYTE",),
    "word": ("WORD", "UINT"),
    "uint": ("UINT", "WORD"),
    "int": ("INT",),
    "dword": ("DWORD", "UDINT"),
    "udint": ("UDINT", "DWORD"),
    "dint": ("DINT",),
    "real": ("REAL",),
}

# áreas que admite el mapping S7 (``app.mapping.models.S7Area``)
MAPPABLE_AREAS = ("M", "DB")


def compatible_plc_types(data_type: str | None) -> tuple[str, ...]:
    if not data_type:
        return ()
    return TIA_PLC_TYPES.get(data_type.strip().lower(), ())


class S7Block(BaseModel):
    """Bloque de datos importado. ``number`` None = falta indicarlo (la fuente no lo trae)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=128)
    number: int | None = Field(default=None, ge=1, le=65_535)
    optimized: bool = Field(
        default=False, description="Acceso optimizado: sin direcciones absolutas, S7 no lo lee"
    )
    source: str = Field(max_length=260, description="Fichero del que se importó")


class S7Symbol(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: list[str] = Field(min_length=1, description="Ruta en el árbol: tabla/DB, miembros…")
    data_type: str = Field(max_length=80, description="Tipo tal como lo escribe TIA Portal")
    area: SymbolArea | None = None
    block: str | None = Field(default=None, description="DB a la que pertenece (área DB)")
    byte_offset: int | None = Field(default=None, ge=0)
    bit_offset: int | None = Field(default=None, ge=0, le=7)
    comment: str | None = Field(default=None, max_length=500)
    source: str = Field(max_length=260)


class S7SymbolTable(BaseModel):
    """Todo lo importado (``s7_symbols.json``)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    blocks: list[S7Block] = Field(default_factory=list)
    symbols: list[S7Symbol] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def block(self, name: str) -> S7Block | None:
        return next((b for b in self.blocks if b.name == name), None)

    def merge(self, new: "S7SymbolTable", sources: list[str]) -> "S7SymbolTable":
        """Reimportar un fichero sustituye lo que vino de él; una DB con el mismo nombre que otra
        ya importada la sustituye (conservando el número de DB si la nueva no lo trae)."""
        replaced = {b.name for b in new.blocks}
        old_numbers = {b.name: b.number for b in self.blocks}
        blocks = [b for b in self.blocks if b.source not in sources and b.name not in replaced]
        symbols = [
            s
            for s in self.symbols
            if s.source not in sources and (s.block is None or s.block not in replaced)
        ]
        for b in new.blocks:
            if b.number is None and old_numbers.get(b.name) is not None:
                b = b.model_copy(update={"number": old_numbers[b.name]})
            blocks.append(b)
        return S7SymbolTable(
            blocks=blocks, symbols=symbols + new.symbols, warnings=list(new.warnings)
        )


# --- direcciones absolutas ---------------------------------------------------------------------
@dataclass(frozen=True)
class Address:
    area: SymbolArea
    db: int | None
    byte: int
    bit: int | None
    width: Literal["X", "B", "W", "D"]


_AREA_ALIASES = {"I": "I", "E": "I", "Q": "Q", "A": "Q", "M": "M"}
_SIMPLE = re.compile(r"^%?([IEQAM])([BWD]?)(\d+)(?:\.(\d+))?$", re.IGNORECASE)
_DB = re.compile(r"^%?DB(\d+)\.DB([XBWD])(\d+)(?:\.(\d+))?$", re.IGNORECASE)


def parse_address(text: str) -> Address | None:
    """``%M10.0``, ``%MW20``, ``%IB3``, ``%QD8``, ``%DB5.DBX0.1``, ``DB5.DBW2`` (con o sin %;
    nemónicos alemanes E/A también). None si no es una dirección absoluta de las anteriores."""
    t = text.strip().replace(" ", "")
    if (m := _DB.match(t)) is not None:
        db, width, byte, bit = int(m[1]), m[2].upper(), int(m[3]), m[4]
        if width == "X":
            if bit is None or int(bit) > 7:
                return None
            return Address("DB", db, byte, int(bit), "X")
        if bit is not None or db < 1:
            return None
        return Address("DB", db, byte, None, width)  # type: ignore[arg-type]
    if (m := _SIMPLE.match(t)) is not None:
        area = _AREA_ALIASES[m[1].upper()]
        width = m[2].upper() or "X"
        byte, bit = int(m[3]), m[4]
        if width == "X":
            if bit is None or int(bit) > 7:
                return None
            return Address(area, None, byte, int(bit), "X")  # type: ignore[arg-type]
        if bit is not None:
            return None
        return Address(area, None, byte, None, width)  # type: ignore[arg-type]
    return None


def format_address(
    area: str, db: int | None, byte: int | None, bit: int | None, size: int | None
) -> str:
    """Dirección absoluta al estilo TIA (``size`` en bytes; bit = BOOL). Sin número de DB:
    ``%DB?.DBX0.1``."""
    if byte is None:
        return ""
    width = "X" if bit is not None else {1: "B", 2: "W", 4: "D"}.get(size or 1, "B")
    tail = f"{byte}.{bit}" if width == "X" else str(byte)
    if area == "DB":
        return f"%DB{db if db is not None else '?'}.DB{width}{tail}"
    return f"%{area}{tail}" if width == "X" else f"%{area}{width}{tail}"


def display_name(symbol: S7Symbol) -> str:
    """Nombre completo al estilo TIA: ``"DB_Twin".Tank01.Level`` o ``"Motor_On"``."""
    if symbol.block is None:
        return f'"{symbol.path[-1]}"'
    return f'"{symbol.path[0]}"' + "".join(f".{p}" for p in symbol.path[1:])
