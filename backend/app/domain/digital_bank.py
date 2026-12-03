"""Banco de sensores digitales: estado por sensor y órdenes de operador/forzado en caliente."""

from collections.abc import Mapping, Sequence

from app.domain.digital import (
    DigitalFault,
    DigitalLineFault,
    DigitalReading,
    DigitalSensor,
    DigitalState,
    step_digital,
)


class DigitalBank:
    def __init__(self, sensors: Sequence[DigitalSensor]) -> None:
        ids = [s.id for s in sensors]
        if len(ids) != len(set(ids)):
            raise ValueError("Ids de sensor digital duplicados")
        self._sensors = {s.id: s for s in sensors}
        self.reset()

    def reset(self) -> None:
        self._state = {i: DigitalState() for i in self._sensors}
        self._inputs = {i: s.initial_state for i, s in self._sensors.items()}
        self._forced = {
            i: s.forced_value if s.mode == "forced" else None for i, s in self._sensors.items()
        }
        self._line: dict[str, DigitalLineFault] = {
            i: s.line_fault for i, s in self._sensors.items()
        }
        self._fault: dict[str, DigitalFault] = {i: s.fault for i, s in self._sensors.items()}

    def _require(self, sensor_id: str) -> DigitalSensor:
        try:
            return self._sensors[sensor_id]
        except KeyError:
            raise ValueError(f"Sensor digital desconocido: {sensor_id}") from None

    def set_input(self, sensor_id: str, pressed: bool) -> None:
        """Estado de un elemento de operador (pulsador, selector, seta)."""
        if not self._require(sensor_id).is_operator:
            raise ValueError(f"{sensor_id} no es un elemento de operador")
        self._inputs[sensor_id] = pressed

    def set_forced(self, sensor_id: str, value: bool | None) -> None:
        """Fija la condición (True = disparo/pulsado); None vuelve al proceso."""
        self._require(sensor_id)
        self._forced[sensor_id] = value

    def set_line_fault(self, sensor_id: str, fault: DigitalLineFault) -> None:
        self._require(sensor_id)
        self._line[sensor_id] = fault

    def set_fault(self, sensor_id: str, fault: DigitalFault) -> None:
        """Avería del interruptor: none, stuck_inactive o stuck_active."""
        self._require(sensor_id)
        self._fault[sensor_id] = fault

    def overrides(self) -> dict[str, tuple[bool | None, DigitalFault, DigitalLineFault]]:
        """(condición forzada o None, avería, fallo de línea) de cada sensor, ahora mismo."""
        return {i: (self._forced[i], self._fault[i], self._line[i]) for i in self._sensors}

    def restore(self, original: DigitalSensor) -> None:
        """Devuelve un sensor a su definición guardada (quita forzado, avería y fallo de línea)."""
        sensor = self._require(original.id)
        self._forced[sensor.id] = original.forced_value if original.mode == "forced" else None
        self._fault[sensor.id] = original.fault
        self._line[sensor.id] = original.line_fault

    def active_forcings(self) -> dict[str, dict[str, object]]:
        """Qué hay forzado o averiado ahora mismo (para avisar en la interfaz)."""
        return {
            "forced": {i: v for i, v in self._forced.items() if v is not None},
            "faults": {i: f for i, f in self._fault.items() if f != "none"},
            "line_faults": {i: f for i, f in self._line.items() if f != "none"},
        }

    def step(self, process_values: Mapping[str, Mapping[str, float]]) -> dict[str, DigitalReading]:
        readings: dict[str, DigitalReading] = {}
        for sid, base in self._sensors.items():
            forced = self._forced[sid]
            sensor = base.model_copy(
                update={
                    "mode": "forced" if forced is not None else "process",
                    "forced_value": forced,
                    "fault": self._fault[sid],
                    "line_fault": self._line[sid],
                }
            )
            value: float | None = None
            if not sensor.is_operator and sensor.target is not None:
                value = _process_value(sensor, process_values.get(sensor.target, {}))
            readings[sid], self._state[sid] = step_digital(
                sensor, value, self._inputs[sid], self._state[sid]
            )
        return readings


def _process_value(sensor: DigitalSensor, values: Mapping[str, float]) -> float | None:
    """Valor vigilado; el caudal se busca como volumétrico (agua) o másico (gas)."""
    for fluid in ("water", "gas"):
        key = sensor.process_key(fluid)
        if key is not None and key in values:
            return values[key]
    return None
