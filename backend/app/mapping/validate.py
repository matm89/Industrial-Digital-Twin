"""Validación del mapping contra las señales de la planta (tipo, dirección, solapes)."""

from collections import Counter

from app.domain.plant import Issue, ValidationReport
from app.domain.signals import Signal
from app.mapping.models import MappingSet, SignalMapping
from app.mapping.nodeid import nodeid_problem

# (área, db) → rangos de bytes ocupados, con el bit si es BOOL
Span = tuple[int, int, int | None, str, str]  # (inicio, fin_exclusivo, bit, direction, signal_id)


def _span(m: SignalMapping) -> tuple[tuple[str, int | None], Span]:
    assert m.byte_offset is not None and m.area is not None
    bit = m.bit_offset if m.plc_type == "BOOL" else None
    return (m.area, m.db_number), (
        m.byte_offset,
        m.byte_offset + m.size,
        bit,
        m.direction,
        m.signal_id,
    )


def _overlap(a: Span, b: Span) -> bool:
    if a[0] >= b[1] or b[0] >= a[1]:
        return False
    if a[2] is not None and b[2] is not None:  # dos BOOL en el mismo byte: solo chocan en el bit
        return a[2] == b[2]
    return True


def validate_mapping(mapping: MappingSet, signals: list[Signal]) -> ValidationReport:
    issues: list[Issue] = []

    def err(code: str, message: str, path: str) -> None:
        issues.append(Issue(severity="error", code=code, message=message, path=path))

    def warn(code: str, message: str, path: str) -> None:
        issues.append(Issue(severity="warning", code=code, message=message, path=path))

    by_id = {s.id: s for s in signals}
    counts = Counter(m.signal_id for m in mapping.mappings)
    for sid, n in counts.items():
        if n > 1:
            err("duplicate_signal_mapping", f"La señal {sid} está mapeada {n} veces", sid)

    for m in mapping.mappings:
        path = f"mappings.{m.signal_id}"
        sig = by_id.get(m.signal_id)
        if sig is None:
            err("unknown_signal", f"La planta no tiene la señal {m.signal_id}", path)
            continue
        expected = "plc_to_twin" if sig.direction == "command" else "twin_to_plc"
        if m.direction != expected:
            err(
                "direction_mismatch",
                f"{m.signal_id} es {sig.direction}: su mapping debe ser {expected}",
                path,
            )
        if (sig.data_type == "bool") != (m.plc_type == "BOOL"):
            err(
                "type_mismatch",
                f"{m.signal_id} es {sig.data_type}: no encaja con {m.plc_type}",
                path,
            )
        elif m.analog_input is not None and sig.range_min is None:
            err(
                "analog_input_needs_sensor",
                f"{m.signal_id}: analog_input solo aplica a entradas analógicas",
                path,
            )
        elif (
            sig.data_type == "real"
            and m.plc_type != "REAL"
            and m.scaling is None
            and m.analog_input is None
        ):
            err(
                "missing_scaling",
                f"{m.signal_id}: un tipo entero ({m.plc_type}) exige scaling",
                path,
            )
        if m.transport == "opcua" and m.node_id is not None:
            problem = nodeid_problem(m.node_id)
            if problem is not None:
                err("invalid_node_id", f"{m.signal_id}: {problem}", path)
        if m.access == "write_allowed" and m.direction == "plc_to_twin":
            warn("useless_write_access", f"{m.signal_id}: el gemelo no escribe esta señal", path)
        if not m.enabled:
            warn("mapping_disabled", f"{m.signal_id} está deshabilitado", path)

    node_ids = Counter(m.node_id for m in mapping.mappings if m.transport == "opcua")
    for node, n in node_ids.items():
        if n > 1:
            err("duplicate_node_id", f"El NodeId {node} se usa {n} veces", f"node_id.{node}")
    symbols = Counter(m.symbol for m in mapping.mappings if m.transport == "plcsim")
    for symbol, n in symbols.items():
        if n > 1:
            err("duplicate_symbol", f"La variable {symbol} se usa {n} veces", f"symbol.{symbol}")

    # solapes de memoria S7 (entre direcciones también: el PLC y el gemelo no comparten bytes)
    spans: dict[tuple[str, int | None], list[Span]] = {}
    for m in mapping.mappings:
        if m.transport == "s7" and m.enabled:
            key, span = _span(m)
            spans.setdefault(key, []).append(span)
    for (area, db), items in spans.items():
        where = area if db is None else f"DB{db}"
        for i, a in enumerate(items):
            for b in items[i + 1 :]:
                if _overlap(a, b):
                    err(
                        "address_overlap",
                        f"{a[4]} y {b[4]} se solapan en {where} (bytes {a[0]}..{a[1] - 1})",
                        f"mappings.{a[4]}",
                    )
                elif a[2] is not None and b[2] is not None and a[0] == b[0] and a[3] != b[3]:
                    err(
                        "byte_shared_between_directions",
                        f"{a[4]} y {b[4]} comparten el byte {a[0]} de {where} con sentidos "
                        "distintos: reserva bytes enteros por sentido",
                        f"mappings.{a[4]}",
                    )

    mapped = {m.signal_id for m in mapping.mappings if m.enabled}
    for s in signals:
        if s.id not in mapped:
            warn("unmapped_signal", f"La señal {s.id} no tiene mapping activo", f"signals.{s.id}")

    return ValidationReport(valid=not any(i.severity == "error" for i in issues), issues=issues)
