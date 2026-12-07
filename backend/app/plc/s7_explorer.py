"""Explorador S7: variables importadas de TIA Portal y comprobación del mapping S7. Solo lectura.

S7comm no permite navegar los símbolos del PLC, así que el árbol sale de lo importado
(``app.mapping.s7_import``). «Comprobar mapping» cruza cada señal S7 del mapping con esas
variables (¿existe algo en esa dirección?, ¿encaja el tipo?, ¿la DB es optimizada?) y, si hay
conexión S7 configurada, lee la dirección del PLC (¿existe y es accesible con ese tamaño?).

La lectura usa su propia conexión (independiente del enlace del gemelo), así funciona antes de
conectar. Nunca escribe: el adaptador se crea con ``allow_writes=False`` y aquí solo se llama a
``read``.
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, cast

from pydantic import BaseModel

from app.mapping.codec import CodecError, decode, get_bit
from app.mapping.models import PLC_TYPES, MappingSet, SignalMapping
from app.mapping.s7_import import ImportFile, import_files
from app.mapping.s7_symbols import (
    MAPPABLE_AREAS,
    S7Block,
    S7Symbol,
    S7SymbolTable,
    compatible_plc_types,
    display_name,
    format_address,
)
from app.plc.adapter_base import ReconnectingAdapter
from app.plc.config import PlcConfig, S7Settings
from app.plc.memory import PlcCommError, PlcMemory, PlcMemoryError
from app.store import PlcConfigStore, S7SymbolStore

S7CheckStatus = Literal["ok", "not_in_import", "type_mismatch", "optimized_db", "read_error"]
PlcReadState = Literal["read", "not_configured", "unreachable", "unavailable"]


class S7ExplorerError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# --- vista de lo importado ---------------------------------------------------------------------
class S7SymbolView(BaseModel):
    path: list[str]
    name: str
    data_type: str
    area: str | None
    block: str | None
    db_number: int | None
    byte_offset: int | None
    bit_offset: int | None
    address: str
    comment: str | None
    source: str
    plc_types: list[str]
    linkable: bool
    reason: str | None


class S7BlockView(S7Block):
    symbols: int


class S7SymbolsView(BaseModel):
    blocks: list[S7BlockView]
    symbols: list[S7SymbolView]
    warnings: list[str]
    sources: list[str]


def _symbol_size(plc_types: tuple[str, ...]) -> int | None:
    return PLC_TYPES[plc_types[0]][0] if plc_types else None


def _view(table: S7SymbolTable) -> S7SymbolsView:
    blocks = {b.name: b for b in table.blocks}
    counts: dict[str, int] = {}
    out: list[S7SymbolView] = []
    for s in table.symbols:
        block = blocks.get(s.block) if s.block is not None else None
        number = block.number if block is not None else None
        types = compatible_plc_types(s.data_type)
        reason: str | None = None
        if s.area not in MAPPABLE_AREAS:
            reason = (
                "El mapping S7 usa marcas (M) y DB: las entradas y salidas (%I/%Q) no se enlazan "
                "(usa una marca o una DB de intercambio)"
            )
        elif block is not None and block.optimized:
            reason = "DB con acceso optimizado: no tiene dirección absoluta para S7comm"
        elif s.byte_offset is None:
            reason = "Sin dirección absoluta"
        elif s.area == "DB" and number is None:
            reason = "Falta el número de la DB: indícalo en la lista de bloques"
        elif not types:
            reason = f"El tipo {s.data_type} no tiene equivalente en el mapping"
        if s.block is not None:
            counts[s.block] = counts.get(s.block, 0) + 1
        out.append(
            S7SymbolView(
                path=s.path,
                name=display_name(s),
                data_type=s.data_type,
                area=s.area,
                block=s.block,
                db_number=number,
                byte_offset=s.byte_offset,
                bit_offset=s.bit_offset,
                address=format_address(
                    s.area or "", number, s.byte_offset, s.bit_offset, _symbol_size(types)
                )
                if s.area
                else "",
                comment=s.comment,
                source=s.source,
                plc_types=list(types),
                linkable=reason is None,
                reason=reason,
            )  # fmt: skip
        )
    sources = sorted({b.source for b in table.blocks} | {s.source for s in table.symbols})
    return S7SymbolsView(
        blocks=[S7BlockView(**b.model_dump(), symbols=counts.get(b.name, 0)) for b in table.blocks],
        symbols=out,
        warnings=table.warnings,
        sources=sources,
    )


# --- comprobación ------------------------------------------------------------------------------
@dataclass(frozen=True)
class S7Check:
    signal_id: str
    address: str
    plc_type: str
    enabled: bool
    status: S7CheckStatus
    message: str
    symbol: str | None = None
    symbol_type: str | None = None
    read: bool = False
    value: float | bool | None = None


class S7CheckReport(BaseModel):
    plc: PlcReadState
    plc_message: str | None
    items: list[S7Check]


def read_hint(message: str) -> str:
    """Explicación de un error de lectura S7 en términos de TIA Portal (códigos de retorno de
    S7comm: 0x05 dirección fuera de rango, 0x0A objeto inexistente, 0x03 acceso denegado)."""
    low = message.lower()
    if "out of range" in low or "outofrange" in low or "(0x05)" in low:
        return (
            "la dirección queda fuera del área: DB más corta, número de DB equivocado o DB con "
            "acceso optimizado"
        )
    if "function not available" in low or "funnotavailable" in low:
        return (
            "el PLC no permite la lectura: activa «Permitir acceso vía comunicación PUT/GET» "
            "en la CPU"
        )
    if "does not exist" in low or "not available" in low or "(0x0a)" in low:
        return "la DB no existe en el PLC (o no está cargada) o tiene acceso optimizado"
    if any(w in low for w in ("refused", "denied", "password", "access", "(0x03)")):
        return (
            "el PLC rechaza la lectura: activa «Permitir acceso vía comunicación PUT/GET» en la "
            "CPU y revisa el nivel de protección de acceso"
        )
    return "revisa la dirección y la configuración de la CPU"


def _check_one(
    m: SignalMapping,
    index: dict[tuple[str, int | None, int, int | None], S7Symbol],
    optimized: set[int],
) -> tuple[S7CheckStatus, str, S7Symbol | None]:
    assert m.area is not None and m.byte_offset is not None
    bit = m.bit_offset if m.plc_type == "BOOL" else None
    if m.area == "DB" and m.db_number in optimized:
        return (
            "optimized_db",
            f"La DB {m.db_number} tiene acceso optimizado: S7comm no la puede leer por "
            "dirección. Desactiva «Acceso optimizado al bloque» en TIA Portal",
            None,
        )
    sym = index.get((m.area, m.db_number, m.byte_offset, bit))
    if sym is None:
        return "not_in_import", "No hay ninguna variable importada en esa dirección", None
    types = compatible_plc_types(sym.data_type)
    if m.plc_type not in types:
        fits = ", ".join(types) or "ningún tipo del mapping"
        return (
            "type_mismatch",
            f"{display_name(sym)} es {sym.data_type}: encaja con {fits}, no con {m.plc_type}",
            sym,
        )
    return "ok", "Correcto", sym


class S7Explorer:
    def __init__(
        self,
        configs: PlcConfigStore,
        symbols: S7SymbolStore,
        factory: Callable[[S7Settings, PlcConfig], ReconnectingAdapter],
    ) -> None:
        self._configs, self._symbols, self._factory = configs, symbols, factory
        self._lock = threading.Lock()
        self._session: ReconnectingAdapter | None = None
        self._key: str | None = None

    # ------------------------------------------------------------------ variables importadas
    def view(self) -> S7SymbolsView:
        return _view(self._symbols.get())

    def import_files(self, files: list[ImportFile]) -> S7SymbolsView:
        new = import_files(files)
        merged = self._symbols.get().merge(new, [f.name for f in files])
        return _view(self._symbols.replace(merged))

    def set_block_number(self, name: str, number: int | None) -> S7SymbolsView:
        table = self._symbols.get()
        block = table.block(name)
        if block is None:
            raise S7ExplorerError(404, "s7_block_not_found", f"No hay ninguna DB importada {name}")
        if number is not None:
            other = next((b for b in table.blocks if b.number == number and b.name != name), None)
            if other is not None:
                raise S7ExplorerError(
                    409, "s7_block_number_in_use", f"El número {number} ya es de la DB {other.name}"
                )
        block.number = number
        return _view(self._symbols.replace(table))

    def clear(self, source: str | None = None) -> S7SymbolsView:
        table = self._symbols.get()
        if source is None:
            table = S7SymbolTable()
        else:
            table = S7SymbolTable(
                blocks=[b for b in table.blocks if b.source != source],
                symbols=[s for s in table.symbols if s.source != source],
            )
        return _view(self._symbols.replace(table))

    # ------------------------------------------------------------------ comprobación
    def check(self, mapping: MappingSet) -> S7CheckReport:
        items = [m for m in mapping.mappings if m.transport == "s7"]
        table = self._symbols.get()
        number_of = {b.name: b.number for b in table.blocks}
        optimized = {b.number for b in table.blocks if b.optimized and b.number is not None}
        index: dict[tuple[str, int | None, int, int | None], S7Symbol] = {}
        for s in table.symbols:
            if s.area in MAPPABLE_AREAS and s.byte_offset is not None:
                db = number_of.get(s.block) if s.block is not None else None
                if s.area == "DB" and db is None:
                    continue
                index.setdefault((s.area, db, s.byte_offset, s.bit_offset), s)

        plc_state: PlcReadState
        plc_message: str | None = None
        reader: ReconnectingAdapter | None = None
        cfg = self._configs.get()
        if not items:
            plc_state = "not_configured" if cfg.s7 is None else "read"
        elif cfg.s7 is None:
            plc_state = "not_configured"
            plc_message = "Sin conexión S7 configurada: solo se compara con lo importado"
        else:
            try:
                reader = self._reader(cfg)
                if not reader.connected:
                    reader.connect()
                plc_state = "read"
            except PlcCommError as exc:
                plc_state, reader = "unreachable", None
                plc_message = f"Sin conexión con el PLC: {exc}"
            except Exception as exc:  # noqa: BLE001 - p. ej. falta python-snap7
                plc_state, plc_message, reader = "unavailable", str(exc), None

        out: list[S7Check] = []
        for m in items:
            assert m.area is not None and m.byte_offset is not None
            address = format_address(m.area, m.db_number, m.byte_offset, m.bit_offset, m.size)
            status, message, sym = _check_one(m, index, optimized)
            read = False
            value: float | bool | None = None
            if reader is not None:
                try:
                    data = cast(PlcMemory, reader).read(m.area, m.db_number, m.byte_offset, m.size)
                    if m.plc_type == "BOOL":
                        value = get_bit(data[0], m.bit_offset or 0)
                    else:
                        value = decode(m.plc_type, data)
                    read = True
                except PlcCommError as exc:
                    reader, plc_state = None, "unreachable"
                    plc_message = f"Se perdió la conexión con el PLC: {exc}"
                except CodecError as exc:
                    read = True
                    if status == "ok":
                        message = f"Leído, pero el valor no es válido: {exc}"
                except PlcMemoryError as exc:
                    status = "read_error"
                    message = f"El PLC no deja leer {address}: {read_hint(str(exc))} ({exc})"
            out.append(
                S7Check(
                    signal_id=m.signal_id,
                    address=address,
                    plc_type=m.plc_type,
                    enabled=m.enabled,
                    status=status,
                    message=message,
                    symbol=display_name(sym) if sym else None,
                    symbol_type=sym.data_type if sym else None,
                    read=read,
                    value=value,
                )  # fmt: skip
            )
        return S7CheckReport(plc=plc_state, plc_message=plc_message, items=out)

    # ------------------------------------------------------------------ sesión
    def close(self) -> None:
        with self._lock:
            session, self._session, self._key = self._session, None, None
        if session is not None:
            session.close()

    def _reader(self, cfg: PlcConfig) -> ReconnectingAdapter:
        assert cfg.s7 is not None
        key = f"{cfg.s7.model_dump_json()}|{cfg.timeout_s}"
        old: ReconnectingAdapter | None = None
        with self._lock:
            if self._session is None or self._key != key:
                old, self._session = self._session, self._factory(cfg.s7, cfg)
                self._key = key
            session = self._session
        if old is not None:
            old.close()
        return session
