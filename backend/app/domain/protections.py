"""Protecciones físicas simuladas (funciones puras, sin estado).

Representan dispositivos de campo: interruptores de nivel/presión, válvula de alivio,
finales de carrera y comportamiento de fallo del actuador. NO implementan lógica de
enclavamiento: esa lógica, las secuencias y la seguridad residen en el PLC, que consume
estas señales. Sin histéresis (los interruptores conmutan exactamente en su umbral).
"""

import math
from dataclasses import dataclass

from app.domain.components import GasTank, Valve, WaterTank

LIMIT_SWITCH_BAND = 0.02  # fracción de carrera para ZSC/ZSO


@dataclass(frozen=True)
class WaterTankSwitches:
    lsll: bool  # nivel <= umbral muy bajo
    lsl: bool  # nivel <= umbral bajo
    lsh: bool  # nivel >= umbral alto
    lshh: bool  # nivel >= umbral muy alto
    overflow: bool  # nivel >= altura del depósito (rebose)


@dataclass(frozen=True)
class GasTankProtections:
    psl: bool  # presión <= umbral bajo
    psh: bool  # presión >= umbral alto
    relief_open: bool  # válvula de alivio abierta (p >= tarado)
    burst: bool  # rotura (p >= presión de rotura): fallo irreversible


@dataclass(frozen=True)
class ValveFeedback:
    zsc: bool  # final de carrera cerrada
    zso: bool  # final de carrera abierta


def _finite(name: str, value: float) -> None:
    if not math.isfinite(value):
        raise ValueError(f"{name} no es finito")


def evaluate_water_tank(tank: WaterTank, level_m: float) -> WaterTankSwitches:
    _finite("level_m", level_m)
    return WaterTankSwitches(
        lsll=level_m <= tank.lsll_m,
        lsl=level_m <= tank.lsl_m,
        lsh=level_m >= tank.lsh_m,
        lshh=level_m >= tank.lshh_m,
        overflow=level_m >= tank.height_m,
    )


def evaluate_gas_tank(tank: GasTank, pressure_pa: float) -> GasTankProtections:
    _finite("pressure_pa", pressure_pa)
    return GasTankProtections(
        psl=pressure_pa <= tank.psl_pa,
        psh=pressure_pa >= tank.psh_pa,
        relief_open=pressure_pa >= tank.relief_set_pa,
        burst=pressure_pa >= tank.burst_pa,
    )


def valve_feedback(position: float) -> ValveFeedback:
    _finite("position", position)
    return ValveFeedback(zsc=position <= LIMIT_SWITCH_BAND, zso=position >= 1.0 - LIMIT_SWITCH_BAND)


def fail_safe_target(valve: Valve) -> float | None:
    """Posición objetivo al perder energía/aire; None = mantiene la última posición."""
    if valve.fail_position == "open":
        return valve.max_position
    if valve.fail_position == "closed":
        return valve.min_position
    return None


def advance_valve_position(current: float, target: float, dt_s: float, valve: Valve) -> float:
    """Mueve la válvula hacia `target` limitada por el tiempo de carrera y sus topes."""
    _finite("current", current)
    _finite("target", target)
    if not math.isfinite(dt_s) or dt_s <= 0:
        raise ValueError("dt_s debe ser finito y > 0")
    target = min(max(target, valve.min_position), valve.max_position)
    max_step = dt_s / valve.stroke_time_s
    delta = target - current
    if abs(delta) <= max_step:
        return target
    return current + math.copysign(max_step, delta)
