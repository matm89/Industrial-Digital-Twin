"""Fluidos y relaciones de gas ideal. Unidades SI: Pa (absolutos), m³, K, mol."""

import math
from enum import Enum

R_J_PER_MOL_K = 8.314462618


class Fluid(str, Enum):
    WATER = "water"
    AIR = "air"
    H2 = "h2"


class Gas(str, Enum):
    AIR = "air"
    H2 = "h2"

    @property
    def fluid(self) -> Fluid:
        return Fluid(self.value)

    @property
    def molar_mass_kg_per_mol(self) -> float:
        return {Gas.AIR: 0.028964, Gas.H2: 0.002016}[self]


def _check(**values: float) -> None:
    for name, v in values.items():
        if not math.isfinite(v) or v <= 0:
            raise ValueError(f"{name} debe ser finito y > 0 (recibido {v})")


def ideal_gas_pressure_pa(moles: float, volume_m3: float, temperature_k: float) -> float:
    """p = n·R·T / V (presión absoluta, isoterma)."""
    if not math.isfinite(moles) or moles < 0:
        raise ValueError(f"moles debe ser finito y >= 0 (recibido {moles})")
    _check(volume_m3=volume_m3, temperature_k=temperature_k)
    return moles * R_J_PER_MOL_K * temperature_k / volume_m3


def ideal_gas_moles(pressure_pa: float, volume_m3: float, temperature_k: float) -> float:
    """n = p·V / (R·T)."""
    if not math.isfinite(pressure_pa) or pressure_pa < 0:
        raise ValueError(f"pressure_pa debe ser finito y >= 0 (recibido {pressure_pa})")
    _check(volume_m3=volume_m3, temperature_k=temperature_k)
    return pressure_pa * volume_m3 / (R_J_PER_MOL_K * temperature_k)


NORMAL_PRESSURE_PA = 101_325.0
NORMAL_TEMPERATURE_K = 273.15  # 0 °C (condiciones normales, Nm³)


def normal_density_kg_per_m3(gas: Gas) -> float:
    """Densidad del gas en condiciones normales (0 °C, 101325 Pa), gas ideal."""
    return NORMAL_PRESSURE_PA * gas.molar_mass_kg_per_mol / (R_J_PER_MOL_K * NORMAL_TEMPERATURE_K)


def mass_flow_to_normal_flow(mass_flow_kg_s: float, gas: Gas) -> float:
    """kg/s → Nm³/s. Conversión de interfaz (mapping), no de modelo."""
    if not math.isfinite(mass_flow_kg_s):
        raise ValueError("mass_flow_kg_s no es finito")
    return mass_flow_kg_s / normal_density_kg_per_m3(gas)


def normal_flow_to_mass_flow(normal_flow_m3_s: float, gas: Gas) -> float:
    """Nm³/s → kg/s."""
    if not math.isfinite(normal_flow_m3_s):
        raise ValueError("normal_flow_m3_s no es finito")
    return normal_flow_m3_s * normal_density_kg_per_m3(gas)
