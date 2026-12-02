"""Codificación S7 (big-endian) y escalado SI ↔ crudo. Funciones puras, con casos límite."""

import math
import struct

from app.mapping.models import PLC_TYPES, Scaling

_FORMAT = {
    "BYTE": ">B",
    "WORD": ">H",
    "DWORD": ">I",
    "INT": ">h",
    "UINT": ">H",
    "DINT": ">i",
    "UDINT": ">I",
    "REAL": ">f",
}


class CodecError(ValueError):
    """Valor o bytes que no se pueden codificar/decodificar."""


def coerce_raw(plc_type: str, raw: float) -> int | float:
    """Valida un valor crudo para el tipo: finito y en rango; los enteros se redondean."""
    if plc_type == "BOOL":
        raise CodecError("BOOL no es numérico")
    if not math.isfinite(raw):
        raise CodecError("valor no finito")
    _, low, high = PLC_TYPES[plc_type]
    if plc_type == "REAL":
        if not low <= raw <= high:
            raise CodecError("REAL fuera de rango")
        return float(raw)
    value = round(raw)
    if not low <= value <= high:
        raise CodecError(f"{raw} fuera del rango de {plc_type}")
    return value


def encode(plc_type: str, raw: float) -> bytes:
    """Valor crudo → bytes S7. Enteros: redondeo al más próximo; fuera de rango → error."""
    if plc_type == "BOOL":
        raise CodecError("BOOL se escribe por bit (set_bit)")
    return struct.pack(_FORMAT[plc_type], coerce_raw(plc_type, raw))


def decode(plc_type: str, data: bytes) -> float:
    if plc_type == "BOOL":
        raise CodecError("BOOL se lee por bit (get_bit)")
    size = PLC_TYPES[plc_type][0]
    if len(data) != size:
        raise CodecError(f"{plc_type} necesita {size} bytes, recibidos {len(data)}")
    (value,) = struct.unpack(_FORMAT[plc_type], data)
    if isinstance(value, float) and not math.isfinite(value):
        raise CodecError("REAL no finito (NaN/Inf) leído del PLC")
    return float(value)


def get_bit(byte: int, bit: int) -> bool:
    return bool(byte >> bit & 1)


def set_bit(byte: int, bit: int, value: bool) -> int:
    return (byte | 1 << bit) if value else (byte & ~(1 << bit) & 0xFF)


def si_to_raw(scaling: Scaling | None, si: float) -> tuple[float, bool]:
    """(crudo, saturado). Sin escalado el valor pasa tal cual."""
    if not math.isfinite(si):
        raise CodecError("valor SI no finito")
    if scaling is None:
        return si, False
    k = (scaling.raw_max - scaling.raw_min) / (scaling.si_max - scaling.si_min)
    raw = scaling.raw_min + (si - scaling.si_min) * k
    return _clamp(raw, scaling.raw_min, scaling.raw_max, scaling.clamp)


def raw_to_si(scaling: Scaling | None, raw: float) -> tuple[float, bool]:
    """(SI, saturado)."""
    if not math.isfinite(raw):
        raise CodecError("valor crudo no finito")
    if scaling is None:
        return raw, False
    k = (scaling.si_max - scaling.si_min) / (scaling.raw_max - scaling.raw_min)
    si = scaling.si_min + (raw - scaling.raw_min) * k
    return _clamp(si, scaling.si_min, scaling.si_max, scaling.clamp)


def _clamp(value: float, a: float, b: float, clamp: bool) -> tuple[float, bool]:
    if not clamp:
        return value, False
    low, high = min(a, b), max(a, b)
    clipped = min(high, max(low, value))
    return clipped, clipped != value
