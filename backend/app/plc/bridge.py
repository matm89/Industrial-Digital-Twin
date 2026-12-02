"""Puente entre el gemelo y la memoria del PLC según el mapping (transporte ``s7``).

- ``read_commands``: lee las órdenes del PLC (``plc_to_twin``) y las convierte a SI para el motor.
- ``write_feedback``: escribe las medidas del gemelo (``twin_to_plc``) en la memoria del PLC.

Política de escritura (CLAUDE.md: sin escrituras al PLC por defecto): escribir exige **dos**
permisos: ``write_enabled`` en el puente (desactivado por defecto) y ``access="write_allowed"``
en el mapping de cada señal. Nunca se reutiliza una medida antigua: una medida mala escribe
``bad_raw`` si el mapping lo define y, si no, no escribe nada.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.domain.signals import Signal
from app.mapping.codec import (
    CodecError,
    decode,
    encode,
    get_bit,
    raw_to_si,
    set_bit,
    si_to_raw,
)
from app.mapping.models import MappingSet, SignalMapping
from app.mapping.validate import validate_mapping
from app.plc.memory import PlcMemory, PlcMemoryError

Value = bool | float


@dataclass(frozen=True)
class BridgeIssue:
    signal_id: str
    code: str
    message: str


@dataclass
class ReadResult:
    values: dict[str, Value] = field(default_factory=dict)
    issues: list[BridgeIssue] = field(default_factory=list)


@dataclass
class WriteResult:
    written: list[str] = field(default_factory=list)
    skipped: list[BridgeIssue] = field(default_factory=list)
    issues: list[BridgeIssue] = field(default_factory=list)


class MappingBridge:
    def __init__(
        self,
        mapping: MappingSet,
        signals: list[Signal],
        memory: PlcMemory,
        *,
        write_enabled: bool = False,
    ) -> None:
        report = validate_mapping(mapping, signals)
        if not report.valid:
            codes = sorted({i.code for i in report.issues if i.severity == "error"})
            raise ValueError(f"El mapping no es válido: {', '.join(codes)}")
        self._memory = memory
        self.write_enabled = write_enabled
        s7 = [m for m in mapping.mappings if m.enabled and m.transport == "s7"]
        self._reads = [m for m in s7 if m.direction == "plc_to_twin"]
        self._writes = [m for m in s7 if m.direction == "twin_to_plc"]

    # ------------------------------------------------------------------ PLC → gemelo
    def read_commands(self) -> ReadResult:
        result = ReadResult()
        for m in self._reads:
            try:
                value, clipped = self._read_one(m)
            except (CodecError, PlcMemoryError) as exc:
                result.issues.append(BridgeIssue(m.signal_id, "read_failed", str(exc)))
                continue
            if clipped:
                result.issues.append(
                    BridgeIssue(m.signal_id, "raw_out_of_range", "valor crudo fuera de escala")
                )
            result.values[m.signal_id] = value
        return result

    def _read_one(self, m: SignalMapping) -> tuple[Value, bool]:
        assert m.byte_offset is not None and m.area is not None
        data = self._memory.read(m.area, m.db_number, m.byte_offset, m.size)
        if m.plc_type == "BOOL":
            assert m.bit_offset is not None
            return get_bit(data[0], m.bit_offset) != m.invert, False
        return raw_to_si(m.scaling, decode(m.plc_type, data))

    # ------------------------------------------------------------------ gemelo → PLC
    def write_feedback(self, values: Mapping[str, Value | None]) -> WriteResult:
        result = WriteResult()
        for m in self._writes:
            if not self.write_enabled:
                result.skipped.append(BridgeIssue(m.signal_id, "writes_disabled", ""))
                continue
            if m.access != "write_allowed":
                result.skipped.append(BridgeIssue(m.signal_id, "not_authorized", ""))
                continue
            if m.signal_id not in values:
                result.skipped.append(BridgeIssue(m.signal_id, "no_value", ""))
                continue
            value = values[m.signal_id]
            try:
                if self._write_one(m, value):
                    result.written.append(m.signal_id)
                else:
                    result.skipped.append(BridgeIssue(m.signal_id, "bad_quality", ""))
            except (CodecError, PlcMemoryError) as exc:
                result.issues.append(BridgeIssue(m.signal_id, "write_failed", str(exc)))
        return result

    def _write_one(self, m: SignalMapping, value: Value | None) -> bool:
        """True si escribió; False si no había nada fiable que escribir."""
        assert m.byte_offset is not None and m.area is not None
        if m.plc_type == "BOOL":
            if value is None:
                return False
            assert m.bit_offset is not None
            current = self._memory.read(m.area, m.db_number, m.byte_offset, 1)[0]
            new = set_bit(current, m.bit_offset, bool(value) != m.invert)
            self._memory.write(m.area, m.db_number, m.byte_offset, bytes([new]))
            return True
        if value is None or (isinstance(value, float) and not math.isfinite(value)):
            if m.bad_raw is None:
                return False
            raw = m.bad_raw
        else:
            raw, _ = si_to_raw(m.scaling, float(value))
        self._memory.write(m.area, m.db_number, m.byte_offset, encode(m.plc_type, raw))
        return True
