# 11 — Componentes de planta y protecciones físicas

## Decisión (ADR-001): dónde viven los interlocks
El backend **no** implementa lógica de enclavamiento. Modela el proceso y los dispositivos
de campo físicos (interruptores, válvula de alivio, finales de carrera, fallo del actuador)
y expone sus señales; el PLC conserva interlocks, secuencias y seguridad (CLAUDE.md,
principio 4). Si se decide lo contrario, hay que revisar CLAUDE.md antes de implementarlo.

## Componentes (SI, presiones absolutas)
| Tipo | Fluido | Parámetros clave |
|---|---|---|
| `water_tank` | agua | área, altura (rebose), nivel inicial, LSLL<LSL<LSH<LSHH |
| `gas_tank` | aire o H2 | volumen, T (isoterma), p inicial, PSL<PSH<=p trabajo<=tarado alivio<rotura |
| `valve` | agua/aire/H2 | on_off o proporcional (`proportional`), Kv máx., tiempo de carrera, posición de fallo, topes |

Puertos: `inlet`, `outlet`. Una conexión va de `outlet` a `inlet`, un puerto admite una sola
conexión y ambos extremos deben manejar el mismo fluido (H2 y aire nunca se mezclan).

## Protecciones simuladas (`app/domain/protections.py`)
Funciones puras: `evaluate_water_tank`, `evaluate_gas_tank`, `valve_feedback` (ZSC/ZSO),
`fail_safe_target`, `advance_valve_position`. Sin histéresis. Las consumirá el motor (hito 2).

## Validación de planta
Códigos: `duplicate_component_id`, `duplicate_connection_id`, `unknown_component`,
`wrong_direction`, `self_connection`, `fluid_mismatch`, `port_already_connected`,
`orphan_component`. Todos bloquean guardar y ejecutar salvo `orphan_component`, que es un
**aviso**: el componente sin conexiones se simula aislado (ver `27-equipos-sueltos.md`).

## Instrumentos de campo (`app/domain/sensors.py`)
Entidad propia de la planta (`sensors`), vinculada a un componente o conexión por `target`.
El tag ISA (`tag`, p. ej. "PT-101") es una etiqueta de instrumento, no un tag del PLC.

| Tipo | Variable | Unidad SI | Se puede medir en |
|---|---|---|---|
| LT | nivel | m | depósito de agua |
| PT | presión | Pa | depósito de gas (absoluta), depósito de agua (manométrica en el fondo) |
| TT | temperatura | K | depósito de gas |
| FT | caudal volumétrico (solo agua) | m³/s | válvula, conexión |
| MFT | caudal másico (solo gases: H2, aire) | kg/s | válvula, conexión |
| ZT | posición | fracción 0..1 | válvula |
| PDT | presión diferencial | Pa | válvula |

Parámetros: escala (`range_min/max`), `offset`, `noise_std`, `time_constant_s`, `fault`
(`none`, `frozen`). Los interruptores LSLL/LSL/LSH/LSHH y PSL/PSH ya son parte de las
protecciones del componente, no sensores aparte.

Medida (`step_sensor`, función pura): filtro de primer orden → offset → ruido (muestra N(0,1)
que aporta el motor con semilla fija) → saturación a escala. `frozen` mantiene el último valor
con calidad buena (un sensor atascado no es detectable desde el PLC). El valor simulado y el
fallo de línea (rotura, cortocircuito, intermitente) se describen en
`docs/12-valores-simulados-y-fallo-de-linea.md`. Un valor saturado se señala con `saturated=true`.

Validación añadida: `unknown_target`, `unsupported_variable`, `duplicate_sensor_id`,
`id_conflict` (los ids de componentes, conexiones y sensores comparten espacio de nombres) y el
aviso `range_may_clip` (escala que no cubre el rango esperable; no invalida la planta).

## Hidrógeno: caudal y medidas simuladas
- El caudal de gas se define como **másico (kg/s)**: es físico y no depende de p ni T.
  El caudal normalizado (Nm³/h, 0 °C y 101325 Pa) es una conversión de interfaz, para el
  mapping: `mass_flow_to_normal_flow` / `normal_flow_to_mass_flow` (H2 ≈ 0,0899 kg/Nm³;
  1 kg/h ≈ 11,1 Nm³/h). `FT` solo vale para agua y `MFT` solo para gases
  (`unsupported_fluid`).
- `MeasurementBank` (`app/domain/measurement.py`) convierte los valores reales del proceso
  `{id_objetivo: {variable: valor_SI}}` en lecturas de todos los sensores. El valor real lo da
  el motor, o el modo offline con entradas manuales. Ruido reproducible: un generador por
  sensor sembrado con (semilla, id). Un valor de proceso ausente o no finito da calidad `bad`
  (nunca se reutiliza el valor anterior como válido). `set_fault` inyecta `frozen`/`bad`.
- Un sensor `frozen` retiene su última lectura buena.

## Limitaciones
Sin analizadores (AT: H2/LEL): falta un modelo de fugas. Sin ecuaciones de caudal ni dinámica (motor pendiente), sin bombas ni tuberías aún, gas ideal
isotermo, sin persistencia en disco.
