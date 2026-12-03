"""Señales que un componente expone al PLC (sin direcciones: eso es del mapping).

Dirección vista desde el PLC:
- ``command``: el PLC escribe, el gemelo lee (órdenes de marcha, apertura, consigna).
- ``feedback``: el gemelo escribe, el PLC lee (finales de carrera, contactos, medidas).

El nombre de la señal se genera como ``<id_instancia>.<sufijo>``. Las direcciones, tipos de
PLC, polaridad (NA/NC) y escalados se definen en el mapping, nunca aquí.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

SignalDirection = Literal["command", "feedback"]
SignalDataType = Literal["bool", "real"]


class SignalSpec(BaseModel):
    """Señal declarada por un tipo de componente (genérica, sin instancia)."""

    model_config = ConfigDict(frozen=True)

    suffix: str
    direction: SignalDirection
    data_type: SignalDataType
    unit: str | None = None
    description: str


class Signal(BaseModel):
    """Señal concreta de una instancia de la planta."""

    id: str
    source: Literal["component", "sensor"]
    owner_id: str
    direction: SignalDirection
    data_type: SignalDataType
    unit: str | None = None
    description: str
    # Solo sensores analógicos: escala (SI) y señal eléctrica, para los perfiles del mapping
    range_min: float | None = None
    range_max: float | None = None
    electrical_signal: Literal["4-20mA", "0-10V"] | None = None

    @classmethod
    def of(cls, owner_id: str, spec: SignalSpec) -> "Signal":
        return cls(
            id=f"{owner_id}.{spec.suffix}",
            source="component",
            owner_id=owner_id,
            direction=spec.direction,
            data_type=spec.data_type,
            unit=spec.unit,
            description=spec.description,
        )
