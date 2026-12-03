"""Puente entre el gemelo y el PLC según el mapping (transportes ``s7``, ``opcua`` y ``plcsim``).

- ``read_commands``: lee las órdenes del PLC (``plc_to_twin``) y las convierte a SI para el motor.
- ``write_feedback``: escribe las medidas del gemelo (``twin_to_plc``) en la memoria del PLC.

Política de escritura (CLAUDE.md: sin escrituras al PLC por defecto): escribir exige **dos**
permisos: ``write_enabled`` en el puente (desactivado por defecto) y ``access="write_allowed"``
en el mapping de cada señal. Nunca se reutiliza una medida antigua: una medida mala escribe
``bad_raw`` si el mapping lo define; si no, con perfil analógico y fallo de línea, el valor de
rotura o cortocircuito del perfil; y si no hay nada de eso, no escribe nada.

Una señal con ``analog_profile`` usa como escalado la escala del sensor (SI) ↔ el crudo del
perfil; así, cambiar de PLC es editar el perfil, no cada señal.

``s7`` accede a marcas/DB por bytes (``PlcMemory``); ``opcua`` (NodeId) y ``plcsim`` (nombre
simbólico en PLCSIM Advanced) acceden a variables tipadas (``NodeAccess``).
Un fallo de comunicación (``PlcCommError``) corta ese transporte durante el resto de la pasada,
para no esperar un timeout por señal; los errores de una señal (dirección, tipo) no afectan a
las demás.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.domain.signals import Signal
from app.mapping.codec import (
    CodecError,
    coerce_raw,
    decode,
    encode,
    get_bit,
    raw_to_si,
    set_bit,
    si_to_raw,
)
from app.mapping.models import AnalogProfile, MappingSet, Scaling, SignalMapping
from app.mapping.validate import validate_mapping
from app.plc.memory import NodeAccess, PlcCommError, PlcMemory, PlcMemoryError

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
    comm_lost: set[str] = field(default_factory=set)  # transportes sin comunicación


@dataclass
class WriteResult:
    written: list[str] = field(default_factory=list)
    skipped: list[BridgeIssue] = field(default_factory=list)
    issues: list[BridgeIssue] = field(default_factory=list)
    comm_lost: set[str] = field(default_factory=set)


class MappingBridge:
    def __init__(
        self,
        mapping: MappingSet,
        signals: list[Signal],
        memory: PlcMemory | None = None,
        *,
        nodes: NodeAccess | None = None,
        tags: NodeAccess | None = None,
        write_enabled: bool = False,
    ) -> None:
        report = validate_mapping(mapping, signals)
        if not report.valid:
            codes = sorted({i.code for i in report.issues if i.severity == "error"})
            raise ValueError(f"El mapping no es válido: {', '.join(codes)}")
        self._memory = memory
        self._symbolic: dict[str, NodeAccess | None] = {"opcua": nodes, "plcsim": tags}
        self.write_enabled = write_enabled
        by_id = {sig.id: sig for sig in signals}
        self._profiles: dict[str, AnalogProfile] = {}
        resolved: list[SignalMapping] = []
        for m in mapping.mappings:
            if m.analog_profile is not None:
                prof = mapping.profile(m.analog_profile)
                sig = by_id[m.signal_id]
                assert prof is not None and sig.range_min is not None
                assert sig.range_max is not None
                self._profiles[m.signal_id] = prof
                m = m.model_copy(
                    update={
                        "scaling": Scaling(
                            si_min=sig.range_min,
                            si_max=sig.range_max,
                            raw_min=prof.raw_min,
                            raw_max=prof.raw_max,
                        )
                    }
                )
            resolved.append(m)
        active = [m for m in resolved if m.enabled]
        self._reads = [m for m in active if m.direction == "plc_to_twin"]
        self._writes = [m for m in active if m.direction == "twin_to_plc"]
        self.transports: frozenset[str] = frozenset(m.transport for m in active)

    def _available(self, transport: str) -> bool:
        if transport == "s7":
            return self._memory is not None
        return self._symbolic[transport] is not None

    def _access(self, m: SignalMapping) -> tuple[NodeAccess, str]:
        """Acceso tipado y dirección (NodeId o símbolo) de una señal ``opcua``/``plcsim``."""
        access = self._symbolic[m.transport]
        address = m.node_id if m.transport == "opcua" else m.symbol
        assert access is not None and address is not None
        return access, address

    # ------------------------------------------------------------------ PLC → gemelo
    def read_commands(self) -> ReadResult:
        result = ReadResult()
        dead: set[str] = set()
        for m in self._reads:
            if m.transport in dead:
                continue
            if not self._available(m.transport):
                dead.add(m.transport)
                result.issues.append(
                    BridgeIssue(m.transport, "transport_unavailable", "transporte sin conexión")
                )
                continue
            try:
                value, clipped = self._read_one(m)
            except PlcCommError as exc:
                dead.add(m.transport)
                result.comm_lost.add(m.transport)
                result.issues.append(BridgeIssue(m.signal_id, "comm_lost", str(exc)))
                continue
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
        if m.transport != "s7":
            return self._read_node(m)
        assert self._memory is not None
        assert m.byte_offset is not None and m.area is not None
        data = self._memory.read(m.area, m.db_number, m.byte_offset, m.size)
        if m.plc_type == "BOOL":
            assert m.bit_offset is not None
            return get_bit(data[0], m.bit_offset) != m.invert, False
        return raw_to_si(m.scaling, decode(m.plc_type, data))

    def _read_node(self, m: SignalMapping) -> tuple[Value, bool]:
        access, address = self._access(m)
        raw = access.read(address)
        if m.plc_type == "BOOL":
            if isinstance(raw, bool):
                state = raw
            elif isinstance(raw, int) and raw in (0, 1):
                state = bool(raw)
            else:
                raise CodecError(f"el nodo no es booleano: {raw!r}")
            return state != m.invert, False
        if isinstance(raw, bool):
            raise CodecError(f"el nodo es booleano y el mapping es {m.plc_type}")
        number = float(raw)
        if not math.isfinite(number):
            raise CodecError("valor no finito leído del nodo")
        return raw_to_si(m.scaling, number)

    # ------------------------------------------------------------------ gemelo → PLC
    def write_feedback(
        self,
        values: Mapping[str, Value | None],
        line_faults: Mapping[str, str] | None = None,
    ) -> WriteResult:
        """``line_faults``: señal → ``open_circuit``/``short_circuit`` de las medidas malas."""
        faults = line_faults or {}
        result = WriteResult()
        dead: set[str] = set()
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
            if m.transport in dead:
                continue
            if not self._available(m.transport):
                dead.add(m.transport)
                result.issues.append(
                    BridgeIssue(m.transport, "transport_unavailable", "transporte sin conexión")
                )
                continue
            value = values[m.signal_id]
            try:
                if self._write_one(m, value, faults.get(m.signal_id)):
                    result.written.append(m.signal_id)
                else:
                    result.skipped.append(BridgeIssue(m.signal_id, "bad_quality", ""))
            except PlcCommError as exc:
                dead.add(m.transport)
                result.comm_lost.add(m.transport)
                result.issues.append(BridgeIssue(m.signal_id, "comm_lost", str(exc)))
            except (CodecError, PlcMemoryError) as exc:
                result.issues.append(BridgeIssue(m.signal_id, "write_failed", str(exc)))
        return result

    def _write_one(self, m: SignalMapping, value: Value | None, fault: str | None) -> bool:
        """True si escribió; False si no había nada fiable que escribir."""
        if m.transport != "s7":
            return self._write_node(m, value, fault)
        assert self._memory is not None
        assert m.byte_offset is not None and m.area is not None
        if m.plc_type == "BOOL":
            if value is None:
                return False
            assert m.bit_offset is not None
            current = self._memory.read(m.area, m.db_number, m.byte_offset, 1)[0]
            new = set_bit(current, m.bit_offset, bool(value) != m.invert)
            self._memory.write(m.area, m.db_number, m.byte_offset, bytes([new]))
            return True
        raw = self._raw_for_write(m, value, fault)
        if raw is None:
            return False
        self._memory.write(m.area, m.db_number, m.byte_offset, encode(m.plc_type, raw))
        return True

    def _write_node(self, m: SignalMapping, value: Value | None, fault: str | None) -> bool:
        access, address = self._access(m)
        if m.plc_type == "BOOL":
            if value is None:
                return False
            access.write(address, "BOOL", bool(value) != m.invert)
            return True
        raw = self._raw_for_write(m, value, fault)
        if raw is None:
            return False
        access.write(address, m.plc_type, coerce_raw(m.plc_type, raw))
        return True

    def _raw_for_write(
        self, m: SignalMapping, value: Value | None, fault: str | None
    ) -> float | None:
        if value is None or (isinstance(value, float) and not math.isfinite(value)):
            if m.bad_raw is not None:
                return m.bad_raw  # el valor propio de la señal manda sobre el del perfil
            prof = self._profiles.get(m.signal_id)
            if prof is not None and fault == "open_circuit":
                return prof.open_circuit_raw
            if prof is not None and fault == "short_circuit":
                return prof.short_circuit_raw
            return None  # no hay nada fiable que escribir
        raw, _ = si_to_raw(m.scaling, float(value))
        return raw
