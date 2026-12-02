"""Banco de medidas simuladas: aplica los instrumentos a los valores reales del proceso.

Los valores reales (`process_values`) los aporta el motor de simulación, o el modo offline
con entradas manuales: {id_objetivo: {variable: valor_SI}}. El ruido es reproducible: cada
sensor tiene su propio generador sembrado con (semilla, id), así que añadir o quitar
sensores no cambia la secuencia de ruido de los demás.

Las condiciones de las curvas (`start_when`/`stop_when`) se evalúan sobre las lecturas del
paso anterior: así no hay orden de cálculo entre sensores ni bucles. Una lectura mala (sin
valor) hace que la condición se considere no cumplida.
"""

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.domain.curves import CurveCondition, CurveState, Phase, SimulatedCurve, step_curve
from app.domain.sensors import Sensor, SensorReading, SensorState, step_sensor


@dataclass(frozen=True)
class ActiveForcings:
    """Todo lo que altera las medidas respecto al proceso; debe mostrarse en diagnóstico."""

    simulated: dict[str, float]  # sensor → valor forzado
    curves: dict[str, Phase]  # sensor → fase de su curva simulada
    transmitter_faults: dict[str, str]
    line_faults: dict[str, str]

    @property
    def any(self) -> bool:
        return bool(self.simulated or self.curves or self.transmitter_faults or self.line_faults)


class MeasurementBank:
    def __init__(self, sensors: Sequence[Sensor], seed: int = 0) -> None:
        ids = [s.id for s in sensors]
        if len(set(ids)) != len(ids):
            raise ValueError("ids de sensor duplicados")
        self._seed = seed
        self._sensors: dict[str, Sensor] = {s.id: s for s in sensors}
        for s in sensors:
            self._check_triggers(s.curve)
        self._states: dict[str, SensorState] = {}
        self._rngs: dict[str, random.Random] = {}
        self._curves: dict[str, CurveState] = {}
        self._prev: dict[str, SensorReading] = {}
        self._pending: dict[str, set[str]] = {}
        self.reset()

    def _check_triggers(self, curve: SimulatedCurve | None) -> None:
        if curve is None:
            return
        for cond in (curve.start_when, curve.stop_when):
            if cond is not None and cond.sensor_id not in self._sensors:
                raise ValueError(f"sensor disparador inexistente: {cond.sensor_id}")

    def reset(self) -> None:
        """Vuelve al estado inicial: filtros vacíos y ruido desde el principio."""
        self._states = {sid: SensorState() for sid in self._sensors}
        self._rngs = {sid: random.Random(f"{self._seed}:{sid}") for sid in self._sensors}
        self._curves = {sid: CurveState() for sid in self._sensors}
        self._prev = {}
        self._pending = {}

    def _update(self, sensor_id: str, **changes: object) -> None:
        sensor = self._sensors[sensor_id]  # KeyError si no existe
        self._sensors[sensor_id] = Sensor.model_validate({**sensor.model_dump(), **changes})

    def sensors(self) -> list[Sensor]:
        """Sensores con sus forzados y fallos actuales."""
        return list(self._sensors.values())

    def restore(self, original: Sensor) -> None:
        """Devuelve un sensor a su definición guardada (quita forzados, fallos y curva en curso)."""
        if original.id not in self._sensors:
            raise KeyError(original.id)
        self._sensors[original.id] = original
        self._curves[original.id] = CurveState()
        self._pending.pop(original.id, None)

    def set_fault(self, sensor_id: str, fault: str) -> None:
        """Fallo del transmisor: `none` o `frozen`."""
        self._update(sensor_id, fault=fault)

    def set_line_fault(self, sensor_id: str, line_fault: str) -> None:
        """Fallo de línea: `none`, `open_circuit`, `short_circuit` o `intermittent`."""
        self._update(sensor_id, line_fault=line_fault)

    def set_simulated(self, sensor_id: str, value: float | None) -> None:
        """Fuerza la salida del sensor a `value` (SI), o vuelve al proceso con None."""
        if value is None:
            self._update(sensor_id, mode="process")
        else:
            self._update(sensor_id, mode="simulated", simulated_value=value)

    def set_curve(self, sensor_id: str, curve: SimulatedCurve | None) -> None:
        """Asigna una curva simulada (y pasa a modo curve), o la retira con None."""
        if sensor_id not in self._sensors:
            raise KeyError(sensor_id)
        self._check_triggers(curve)
        if curve is None:
            self._update(sensor_id, mode="process", curve=None)
        else:
            self._update(sensor_id, mode="curve", curve=curve.model_dump())
        self._curves[sensor_id] = CurveState()

    def _require_curve(self, sensor_id: str) -> None:
        if self._sensors[sensor_id].mode != "curve":
            raise ValueError(f"{sensor_id} no está en modo curve")

    def start_curve(self, sensor_id: str) -> None:
        """Orden manual de inicio (efectiva en el siguiente paso)."""
        self._require_curve(sensor_id)
        self._pending.setdefault(sensor_id, set()).add("start")

    def stop_curve(self, sensor_id: str) -> None:
        """Orden manual de parada (efectiva en el siguiente paso)."""
        self._require_curve(sensor_id)
        self._pending.setdefault(sensor_id, set()).add("stop")

    def reset_curve(self, sensor_id: str) -> None:
        """Vuelve la curva a su estado inicial (idle, en start_value)."""
        self._require_curve(sensor_id)
        self._curves[sensor_id] = CurveState()

    def curve_phase(self, sensor_id: str) -> Phase:
        self._require_curve(sensor_id)
        return self._curves[sensor_id].phase

    def _holds(self, cond: CurveCondition | None) -> bool:
        if cond is None:
            return False
        reading = self._prev.get(cond.sensor_id)
        if reading is None or reading.value is None:
            return False
        if cond.operator == "above":
            return reading.value > cond.threshold
        return reading.value < cond.threshold

    def active_forcings(self) -> ActiveForcings:
        sensors = list(self._sensors.values())
        return ActiveForcings(
            simulated={
                s.id: s.simulated_value
                for s in sensors
                if s.mode == "simulated" and s.simulated_value is not None
            },
            curves={s.id: self._curves[s.id].phase for s in sensors if s.mode == "curve"},
            transmitter_faults={s.id: s.fault for s in sensors if s.fault != "none"},
            line_faults={s.id: s.line_fault for s in sensors if s.line_fault != "none"},
        )

    def step(
        self, process_values: Mapping[str, Mapping[str, float]], dt_s: float
    ) -> dict[str, SensorReading]:
        if not math.isfinite(dt_s) or dt_s <= 0:
            raise ValueError("dt_s debe ser finito y > 0")
        readings: dict[str, SensorReading] = {}
        for sid, sensor in self._sensors.items():
            noise = self._rngs[sid].gauss(0.0, 1.0)  # se consume siempre: secuencia estable
            true_value = process_values.get(sensor.target or "", {}).get(sensor.process_key)
            if true_value is not None and math.isfinite(true_value):
                true_value = sensor.transform(true_value)
            if true_value is None and sensor.mode == "process":
                readings[sid] = SensorReading(None, "bad", False, "no_process_value")
                continue
            if true_value is not None and not math.isfinite(true_value):
                readings[sid] = SensorReading(None, "bad", False, "invalid_process_value")
                continue
            curve_out: float | None = None
            if sensor.mode == "curve" and sensor.curve is not None:
                manual = self._pending.pop(sid, set())
                curve_out, self._curves[sid] = step_curve(
                    sensor.curve,
                    dt_s,
                    self._curves[sid],
                    start_active=self._holds(sensor.curve.start_when) or "start" in manual,
                    stop_active=self._holds(sensor.curve.stop_when) or "stop" in manual,
                )
            readings[sid], self._states[sid] = step_sensor(
                sensor, true_value, dt_s, self._states[sid], noise, curve_out
            )
        self._prev = readings
        return readings
