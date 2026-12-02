"""Mapping entre señales del gemelo y variables del PLC (sin direcciones en el modelo).

El mapping es configuración del usuario: **no hay direcciones, tipos ni escalados por defecto**.
Unidades SI en el gemelo; la conversión a valor crudo del PLC (p. ej. 0..27648 de una entrada
analógica) vive aquí. Dirección vista desde el PLC:
  ``plc_to_twin``: el PLC escribe, el gemelo lee (señales ``command``);
  ``twin_to_plc``: el gemelo escribe, el PLC lee (señales ``feedback``).
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.components import ID_PATTERN

PlcType = Literal["BOOL", "BYTE", "WORD", "DWORD", "INT", "UINT", "DINT", "UDINT", "REAL"]
Transport = Literal["s7", "opcua"]
S7Area = Literal["M", "DB"]  # M = marcas (MB/MW/MD), DB = bloque de datos
MappingDirection = Literal["plc_to_twin", "twin_to_plc"]
Access = Literal["read_only", "write_allowed"]

# tipo → (bytes, mínimo, máximo); BOOL ocupa un bit dentro de un byte
PLC_TYPES: dict[str, tuple[int, float, float]] = {
    "BOOL": (1, 0, 1),
    "BYTE": (1, 0, 255),
    "WORD": (2, 0, 65_535),
    "DWORD": (4, 0, 4_294_967_295),
    "INT": (2, -32_768, 32_767),
    "UINT": (2, 0, 65_535),
    "DINT": (4, -2_147_483_648, 2_147_483_647),
    "UDINT": (4, 0, 4_294_967_295),
    "REAL": (4, -3.4028235e38, 3.4028235e38),
}


class Scaling(BaseModel):
    """Conversión lineal SI ↔ valor crudo del PLC: raw = raw_min + (si − si_min)·k."""

    model_config = ConfigDict(extra="forbid")

    si_min: float = Field(allow_inf_nan=False, description="Valor SI que corresponde a raw_min")
    si_max: float = Field(allow_inf_nan=False, description="Valor SI que corresponde a raw_max")
    raw_min: float = Field(allow_inf_nan=False, description="Valor crudo en si_min")
    raw_max: float = Field(allow_inf_nan=False, description="Valor crudo en si_max")
    clamp: bool = Field(default=True, description="Saturar al rango en vez de extrapolar")

    @model_validator(mode="after")
    def _check(self) -> "Scaling":
        if self.si_min == self.si_max:
            raise ValueError("si_min y si_max no pueden ser iguales")
        if self.raw_min == self.raw_max:
            raise ValueError("raw_min y raw_max no pueden ser iguales")
        return self


class SignalMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signal_id: str = Field(min_length=1, max_length=80)
    transport: Transport
    direction: MappingDirection
    plc_type: PlcType
    enabled: bool = True
    access: Access = Field(
        default="read_only",
        description="write_allowed autoriza al gemelo a escribir esta señal en el PLC",
    )
    plc_tag: str | None = Field(default=None, max_length=120, description="Nombre descriptivo")
    engineering_unit: str | None = Field(default=None, max_length=20)
    # S7
    area: S7Area | None = None
    db_number: int | None = Field(default=None, ge=1, le=65_535)
    byte_offset: int | None = Field(default=None, ge=0, le=65_535)
    bit_offset: int | None = Field(default=None, ge=0, le=7)
    # OPC UA
    node_id: str | None = Field(default=None, min_length=1, max_length=200)
    # conversión
    scaling: Scaling | None = None
    invert: bool = Field(default=False, description="BOOL: polaridad invertida (NA/NC)")
    bad_raw: float | None = Field(
        default=None,
        allow_inf_nan=False,
        description="Valor crudo que se escribe si la medida es mala (línea abierta…); "
        "None = no escribir",
    )

    @property
    def size(self) -> int:
        return PLC_TYPES[self.plc_type][0]

    @model_validator(mode="after")
    def _check(self) -> "SignalMapping":
        if self.transport == "s7":
            if self.area is None or self.byte_offset is None:
                raise ValueError("s7 exige area y byte_offset")
            if self.area == "DB" and self.db_number is None:
                raise ValueError("area DB exige db_number")
            if self.area == "M" and self.db_number is not None:
                raise ValueError("area M (marcas) no lleva db_number")
            if self.node_id is not None:
                raise ValueError("s7 no usa node_id")
        else:
            if self.node_id is None:
                raise ValueError("opcua exige node_id")
            if any(v is not None for v in (self.area, self.db_number, self.byte_offset)):
                raise ValueError("opcua no usa area, db_number ni byte_offset")
        if self.plc_type == "BOOL":
            if self.transport == "s7" and self.bit_offset is None:
                raise ValueError("BOOL en s7 exige bit_offset")
            if self.scaling is not None:
                raise ValueError("BOOL no admite scaling")
        else:
            if self.bit_offset is not None:
                raise ValueError("bit_offset solo aplica a BOOL")
            if self.invert:
                raise ValueError("invert solo aplica a BOOL")
        if self.plc_type == "BOOL" and self.bad_raw is not None:
            raise ValueError("bad_raw no aplica a BOOL")
        if self.scaling is not None:
            _, low, high = PLC_TYPES[self.plc_type]
            if self.plc_type != "REAL":
                for name in ("raw_min", "raw_max"):
                    if not low <= getattr(self.scaling, name) <= high:
                        raise ValueError(f"{name} fuera del rango de {self.plc_type}")
        if self.bad_raw is not None and self.plc_type != "REAL":
            _, low, high = PLC_TYPES[self.plc_type]
            if not low <= self.bad_raw <= high:
                raise ValueError(f"bad_raw fuera del rango de {self.plc_type}")
        return self


class MappingSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    name: str = Field(default="Mapping", min_length=1, max_length=80)
    mappings: list[SignalMapping] = Field(default_factory=list)

    def get(self, signal_id: str) -> SignalMapping | None:
        return next((m for m in self.mappings if m.signal_id == signal_id), None)


__all__ = [
    "ID_PATTERN",
    "PLC_TYPES",
    "MappingSet",
    "Scaling",
    "SignalMapping",
]
