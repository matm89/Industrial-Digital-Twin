"""Duplicado de un equipo o entrada de planta para crear otro parecido.

Se copia la configuración, nunca lo que identifica o sitúa al original: el id lo da el usuario y
las conexiones no se copian (los puertos del original ya están ocupados). El mapping al PLC vive
fuera de la planta y tampoco se toca: dos señales no pueden compartir dirección. Los fallos y
forzados de los sensores son estado de prueba y la copia nace sin ellos.
"""

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.catalog import COMPONENT_ADAPTER
from app.domain.components import ID_PATTERN
from app.domain.digital import DigitalSensor
from app.domain.plant import Plant
from app.domain.sensors import Sensor

NAME_MAX = 80


class SensorCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(pattern=ID_PATTERN, description="Sensor del equipo original")
    id: str = Field(pattern=ID_PATTERN, description="Id del sensor nuevo")


class DuplicateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(pattern=ID_PATTERN, description="Equipo o entrada de planta a duplicar")
    id: str = Field(pattern=ID_PATTERN, description="Id del equipo nuevo")
    name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX)
    sensors: list[SensorCopy] = Field(
        default_factory=list, description="Sensores del equipo que se copian con él"
    )


class DuplicateError(ValueError):
    """El duplicado no se puede hacer; ``code`` identifica el motivo."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _rename(name: str, ids: dict[str, str]) -> str:
    """Cambia en el nombre los ids originales por los nuevos (solo como palabra completa)."""
    pattern = "|".join(re.escape(i) for i in sorted(ids, key=len, reverse=True))
    renamed = re.sub(
        rf"(?<![A-Za-z0-9_-])(?:{pattern})(?![A-Za-z0-9_-])", lambda m: ids[m.group()], name
    )
    return renamed[:NAME_MAX]


def _copy_sensor(source: Sensor, ids: dict[str, str]) -> Sensor:
    data: dict[str, Any] = source.model_dump()
    data.update(id=ids[source.id], name=_rename(source.name, ids), fault="none", line_fault="none")
    if source.target is not None:
        data["target"] = ids[source.target]
        if source.mode == "simulated":  # valor forzado; en una entrada de planta es su valor propio
            data.update(mode="process", simulated_value=None)
    for when in ("start_when", "stop_when"):
        condition = (data["curve"] or {}).get(when)
        if condition is not None:  # si el sensor que dispara la curva también se copia, su copia
            condition["sensor_id"] = ids.get(condition["sensor_id"], condition["sensor_id"])
    return Sensor.model_validate(data)


def _copy_digital(source: DigitalSensor, ids: dict[str, str]) -> DigitalSensor:
    data: dict[str, Any] = source.model_dump()
    data.update(
        id=ids[source.id],
        name=_rename(source.name, ids),
        tag=None,  # el tag ISA identifica al instrumento original
        mode="process",
        forced_value=None,
        fault="none",
        line_fault="none",
    )
    if source.target is not None:
        data["target"] = ids[source.target]
    return DigitalSensor.model_validate(data)


def duplicate(plant: Plant, request: DuplicateRequest) -> Plant:
    """Planta nueva con el duplicado añadido; la original no se modifica."""
    result = plant.model_copy(deep=True)
    component = next((c for c in plant.components if c.id == request.source_id), None)
    owner = component.id if component is not None else None
    analog = {
        s.id: s
        for s in plant.sensors
        if s.target == owner and (owner is not None or s.id == request.source_id)
    }
    digital = {
        s.id: s
        for s in plant.digital_sensors
        if s.target == owner and (owner is not None or s.id == request.source_id)
    }
    if component is None and not analog and not digital:
        raise DuplicateError(
            "source_not_found", f"No existe el equipo o entrada de planta {request.source_id}"
        )

    ids = {request.source_id: request.id}
    for item in request.sensors:
        if component is None or (item.source_id not in analog and item.source_id not in digital):
            raise DuplicateError(
                "sensor_not_in_source", f"{item.source_id} no es un sensor de {request.source_id}"
            )
        if item.source_id in ids:
            raise DuplicateError("duplicate_sensor", f"{item.source_id} está repetido")
        ids[item.source_id] = item.id

    taken = {
        x.id
        for group in (plant.components, plant.connections, plant.sensors, plant.digital_sensors)
        for x in group
    }
    for new_id in ids.values():
        if new_id in taken:
            raise DuplicateError("id_exists", f"El id {new_id} ya está en uso")
        taken.add(new_id)

    if component is not None:
        data = component.model_dump()
        data.update(id=request.id, name=_rename(component.name, ids))
        result.components.append(COMPONENT_ADAPTER.validate_python(data))
    result.sensors += [_copy_sensor(s, ids) for i, s in analog.items() if i in ids]
    result.digital_sensors += [_copy_digital(s, ids) for i, s in digital.items() if i in ids]
    if request.name is not None:
        for group in (result.components, result.sensors, result.digital_sensors):
            for x in group:
                if x.id == request.id:
                    x.name = request.name
    return result


__all__ = ["DuplicateError", "DuplicateRequest", "SensorCopy", "duplicate"]
