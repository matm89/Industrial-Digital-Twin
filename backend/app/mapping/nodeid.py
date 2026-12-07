"""Formato textual de un NodeId OPC UA, sin depender de asyncua.

Formas admitidas (OPC UA Parte 6, 5.3.1.10): ``[ns=<índice>;]<tipo>=<id>`` o
``nsu=<uri>;<tipo>=<id>``, con ``<tipo>`` ``i`` (numérico), ``s`` (texto), ``g`` (GUID) o
``b`` (ByteString). Ejemplo de un S7-1500: ``ns=3;s="DB_Twin"."Level"``.

Se valida aquí para avisar al guardar el mapping con un mensaje claro, en vez de que la librería
falle al conectar con ``Error parsing string ...``.
"""

import re
import uuid

EXAMPLE = 'ns=3;s="DB_Twin"."Level"'
_UINT = re.compile(r"^\d+$")


def nodeid_problem(text: str) -> str | None:
    """None si ``text`` es un NodeId bien formado; si no, qué falla y cómo escribirlo."""
    value = text.strip()
    if not value:
        return "El NodeId está vacío"
    last = value.rsplit(";", 1)[-1].strip()
    ident = last if last and "=" not in last else "Variable"
    hint = (
        f"escribe el NodeId completo, p. ej. ns=3;s={ident} (el índice ns lo ves en UaExpert, "
        "atributo NodeId)"
    )
    if "=" not in value:
        return f"«{value}» no es un NodeId: falta el espacio de nombres y el tipo; {hint}"
    rest = value
    has_ns = False
    while rest:
        part, sep, tail = rest.partition(";")
        key, eq, val = part.partition("=")
        key = key.strip()
        if not eq:
            return f"«{value}»: el fragmento «{part}» no tiene la forma clave=valor; {hint}"
        if key == "ns":
            if has_ns or not _UINT.match(val.strip()):
                return f"«{value}»: ns debe ser un número de espacio de nombres (ns=3)"
            has_ns = True
        elif key == "nsu":
            if has_ns or not val.strip():
                return f"«{value}»: nsu debe llevar la URI del espacio de nombres (nsu=urn:...)"
            has_ns = True
        elif key == "s":
            # el identificador de texto llega hasta el final (puede contener ; e =)
            return None if (val + sep + tail).strip() else f"«{value}»: s= está vacío"
        elif key == "i":
            if not _UINT.match(val.strip()) or tail:
                return f"«{value}»: i= debe ser un número entero (i=1001)"
            return None
        elif key == "g":
            try:
                uuid.UUID(val.strip())
            except ValueError:
                return f"«{value}»: g= debe ser un GUID"
            return None if not tail else f"«{value}»: sobra texto tras el GUID"
        elif key == "b":
            return None if val.strip() and not tail else f"«{value}»: b= está vacío"
        else:
            return f"«{value}»: clave «{key}» desconocida; usa ns=, nsu= y luego i=, s=, g= o b="
        if not sep:
            break
        rest = tail
    return f"«{value}»: falta el identificador (s=..., i=..., g=... o b=...); {hint}"


# Tipo de dato OPC UA (nombre del DataType estándar) → tipos de PLC del mapping que encajan.
# Así expone el S7-1500 sus tipos: BOOL→Boolean, BYTE/USINT→Byte, WORD/UINT→UInt16,
# INT→Int16, DWORD/UDINT→UInt32, DINT→Int32, REAL→Float, LREAL→Double.
OPCUA_PLC_TYPES: dict[str, tuple[str, ...]] = {
    "Boolean": ("BOOL",),
    "Byte": ("BYTE",),
    "UInt16": ("UINT", "WORD"),
    "Int16": ("INT",),
    "UInt32": ("UDINT", "DWORD"),
    "Int32": ("DINT",),
    "Float": ("REAL",),
    "Double": ("REAL",),
}


def compatible_plc_types(data_type: str | None) -> tuple[str, ...]:
    """Tipos de PLC compatibles con un DataType OPC UA; vacío si ninguno (String, Int64…)."""
    return OPCUA_PLC_TYPES.get(data_type or "", ())
