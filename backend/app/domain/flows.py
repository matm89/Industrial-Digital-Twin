"""Relaciones de caudal y presión del proceso (funciones puras, SI).

Los modelos son simplificados y sustituibles: válvula con característica lineal y coeficiente Kv,
líquido incompresible (agua) y gas con la fórmula simplificada de IEC 60534 (subcrítico y
crítico). No se asumen curvas de fabricante: Kv es un parámetro de la válvula.
"""

import math
from collections.abc import Callable

from app.domain.fluids import Gas, normal_density_kg_per_m3

WATER_DENSITY = 1000.0  # kg/m³
G = 9.80665  # m/s²
ATMOSPHERIC_PRESSURE_PA = 101_325.0
_BAR_PA = 1.0e5

Characteristic = Callable[[float], float]


def linear_characteristic(position: float) -> float:
    """Apertura efectiva (0..1) a partir de la posición del vástago (0..1): lineal."""
    return min(1.0, max(0.0, position))


def _finite(**values: float) -> None:
    for name, v in values.items():
        if not math.isfinite(v):
            raise ValueError(f"{name} no es finito")


def water_bottom_pressure_pa(level_m: float, ambient_pa: float = ATMOSPHERIC_PRESSURE_PA) -> float:
    """Presión absoluta en el fondo de un depósito abierto: P_atm + ρ·g·h."""
    _finite(level_m=level_m, ambient_pa=ambient_pa)
    if level_m < 0:
        raise ValueError("level_m no puede ser negativo")
    return ambient_pa + WATER_DENSITY * G * level_m


def water_valve_flow_m3_s(kv_max_m3h: float, opening: float, dp_pa: float) -> float:
    """Caudal volumétrico con signo (m³/s): Q = Kv·apertura·√(ΔP/1 bar), SG del agua = 1."""
    _finite(kv_max_m3h=kv_max_m3h, opening=opening, dp_pa=dp_pa)
    if kv_max_m3h <= 0 or not 0.0 <= opening <= 1.0:
        raise ValueError("kv_max_m3h debe ser > 0 y opening estar en 0..1")
    magnitude = kv_max_m3h * opening / 3600.0 * math.sqrt(abs(dp_pa) / _BAR_PA)
    return math.copysign(magnitude, dp_pa) if dp_pa != 0 else 0.0


def gas_specific_gravity(gas: Gas) -> float:
    """Densidad relativa respecto al aire."""
    return gas.molar_mass_kg_per_mol / Gas.AIR.molar_mass_kg_per_mol


def gas_normal_density_kg_per_nm3(gas: Gas) -> float:
    """kg por Nm³ (0 °C, 101325 Pa), gas ideal."""
    return normal_density_kg_per_m3(gas)


def gas_valve_mass_flow_kg_s(
    gas: Gas,
    kv_max_m3h: float,
    opening: float,
    p_high_pa: float,
    p_low_pa: float,
    temperature_k: float,
) -> float:
    """Caudal másico (kg/s ≥ 0) de la presión alta a la baja (IEC 60534 simplificada).

    Q_N [Nm³/h] = 514·Kv·√(Δp·p2/(SG·T)) si p2 > p1/2 (subcrítico);
    Q_N = 257·Kv·p1/√(SG·T) en caso contrario (crítico). Presiones en bar abs.
    """
    _finite(
        kv_max_m3h=kv_max_m3h,
        opening=opening,
        p_high_pa=p_high_pa,
        p_low_pa=p_low_pa,
        temperature_k=temperature_k,
    )
    if kv_max_m3h <= 0 or not 0.0 <= opening <= 1.0 or temperature_k <= 0:
        raise ValueError("kv_max_m3h y temperature_k deben ser > 0 y opening estar en 0..1")
    if p_high_pa < 0 or p_low_pa < 0:
        raise ValueError("las presiones deben ser >= 0")
    if p_high_pa < p_low_pa:
        raise ValueError("p_high_pa debe ser >= p_low_pa")
    if opening == 0.0 or p_high_pa == p_low_pa:
        return 0.0
    kv = kv_max_m3h * opening
    p1, p2 = p_high_pa / _BAR_PA, p_low_pa / _BAR_PA
    sg_t = gas_specific_gravity(gas) * temperature_k
    if p2 > p1 / 2.0:
        q_nm3_h = 514.0 * kv * math.sqrt((p1 - p2) * p2 / sg_t)
    else:
        q_nm3_h = 257.0 * kv * p1 / math.sqrt(sg_t)
    return q_nm3_h / 3600.0 * gas_normal_density_kg_per_nm3(gas)
