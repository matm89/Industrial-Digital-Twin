"""Curvas simuladas: rampa lineal con inicio, fin y velocidad, disparada por condiciones.

Una curva genera el valor forzado de un sensor (modo `curve`). Es una máquina de estados
determinista y sin azar:

    idle ──inicio──▶ running ──fin (hold)──▶ finished
                        │  ▲
                      parada  └── inicio (reinicia desde start_value)
                        ▼
                     stopped

Los disparos son por flanco (la condición pasa de falsa a verdadera). Sin `start_when`
arranca sola en el primer paso. Sin `stop_when` solo se detiene por orden manual o al
llegar al final (`on_end="hold"`).
"""

import math
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.components import ID_PATTERN

Phase = Literal["idle", "running", "stopped", "finished"]


class CurveCondition(BaseModel):
    """Condición sobre la lectura de otro sensor (en la unidad SI de ese sensor)."""

    model_config = ConfigDict(extra="forbid")

    sensor_id: str = Field(pattern=ID_PATTERN)
    operator: Literal["above", "below"]
    threshold: float = Field(allow_inf_nan=False)


class SimulatedCurve(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_value: float = Field(allow_inf_nan=False, description="Valor inicial (SI)")
    end_value: float = Field(allow_inf_nan=False, description="Valor final (SI)")
    rate_per_s: float = Field(gt=0, allow_inf_nan=False, description="Velocidad (SI por s)")
    on_end: Literal["hold", "restart", "bounce"] = Field(
        default="hold", description="Al llegar al final: mantener, repetir o ir y volver"
    )
    on_stop: Literal["hold", "reset"] = Field(
        default="hold", description="Al detenerla: mantener el valor o volver al inicio"
    )
    start_when: CurveCondition | None = None
    stop_when: CurveCondition | None = None

    @model_validator(mode="after")
    def _check(self) -> "SimulatedCurve":
        if self.start_value == self.end_value:
            raise ValueError("start_value y end_value deben ser distintos")
        return self

    @property
    def length(self) -> float:
        return abs(self.end_value - self.start_value)

    @property
    def duration_s(self) -> float:
        """Tiempo de un recorrido de start_value a end_value."""
        return self.length / self.rate_per_s


@dataclass(frozen=True)
class CurveState:
    phase: Phase = "idle"
    distance: float = 0.0  # recorrido acumulado a lo largo de la curva
    start_prev: bool = False  # para detectar flancos
    stop_prev: bool = False


def curve_value(curve: SimulatedCurve, distance: float) -> float:
    length = curve.length
    sign = 1.0 if curve.end_value > curve.start_value else -1.0
    if curve.on_end == "hold":
        d = min(distance, length)
    elif curve.on_end == "restart":
        d = distance % length
    else:  # bounce: onda triangular
        m = distance % (2 * length)
        d = m if m <= length else 2 * length - m
    return curve.start_value + sign * d


def step_curve(
    curve: SimulatedCurve,
    dt_s: float,
    state: CurveState,
    start_active: bool,
    stop_active: bool,
) -> tuple[float, CurveState]:
    """Avanza la curva un paso y devuelve (valor, nuevo estado)."""
    if not math.isfinite(dt_s) or dt_s <= 0:
        raise ValueError("dt_s debe ser finito y > 0")
    start_edge = start_active and not state.start_prev
    stop_edge = stop_active and not state.stop_prev
    phase, distance = state.phase, state.distance

    if stop_edge and phase == "running":  # la parada tiene prioridad sobre el inicio
        phase = "stopped"
        if curve.on_stop == "reset":
            distance = 0.0
    elif phase == "idle" and curve.start_when is None:
        phase = "running"  # arranque automático
    elif start_edge and phase in ("idle", "stopped", "finished"):
        phase, distance = "running", 0.0

    if phase == "running":
        distance += curve.rate_per_s * dt_s
        if curve.on_end == "hold" and distance >= curve.length:
            phase, distance = "finished", curve.length

    new = CurveState(phase, distance, start_active, stop_active)
    return curve_value(curve, distance), new
