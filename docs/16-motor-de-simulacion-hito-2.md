# 16 · Motor de simulación — hito 2: motores y compresores

Amplía `15-motor-de-simulacion-hito-1.md` (mismo contrato `load_model/start/step/reset/get_state`).

## Qué se añade
- **Motor** (`motor`): sin puertos de fluido; funciona por su cuenta. Órdenes `<id>.run_cmd` y, con variador, `<id>.speed_sp`. Velocidad como fracción de la nominal con rampa de arranque/parada. Señales `run_fb` (velocidad ≥ 5 %) y `fault` (de momento siempre falso: no hay disparos autónomos en el motor ni presión asociada).
- **Compresor** (`compressor`): lleva gas de un depósito de **aspiración** a uno de **descarga** (ambos obligatorios, mismo gas). Caudal `m = m_nom · velocidad · (1 − (r − 1)/(r_max − 1))`, `r = P_desc / P_asp`; limitado por lo que contiene la aspiración (reparto proporcional si otro elemento la vacía a la vez). No hay retorno por el compresor.
- **Seguridad autónoma del compresor**, evaluada en cada subpaso con las presiones de sus depósitos (lógica de `step_compressor_safety`, ver doc 14): disparo enclavado por descarga alta o aspiración baja, rearme (`rearm_cmd`, opcional con `has_rearm`), reset de alarmas menores (`reset_cmd`) y bloqueo hasta soltar y volver a dar `run_cmd`. Sin disparos por las alarmas menores.
- `ST` (velocidad, fracción) sobre motores y compresores; `FT/MFT` sobre las conexiones del compresor (caudal real bombeado).

## Cambios de contrato
- Entradas nuevas: las señales `command` de motores y compresores (`run_cmd`, `speed_sp`, `rearm_cmd`, `reset_cmd`). Persisten entre pasos y se validan igual (tipo, finitud, señales inexistentes como `rearm_cmd` sin rearme).
- Salidas nuevas: `run_fb`, `fault`, `alarm` de las máquinas en `StepResult.signals`; `process[<máquina>]["speed_fraction"]`.
- Eventos nuevos: `compressor_trip`, `compressor_rearmed`, `compressor_alarm` (una vez por transición).
- `SimSnapshot`: `speed`, `trip_reason`, `alarms` por máquina.
- Topología: `compressor_without_suction`, `compressor_without_discharge`, `element_chain_not_supported` (compresor junto a otro elemento en línea). `Topology.connection_valve` pasa a `connection_element`.

## Orden de cálculo (subpaso)
1. Válvulas avanzan su posición.
2. Máquinas: rampas del motor; seguridad del compresor y rampa de su velocidad (con las presiones del inicio del subpaso).
3. Transferencias de válvulas y compresores con el estado del inicio del subpaso; limitación por disponibilidad.
4. Integración y alivio del gas.

## Hipótesis y límites
- `set_actuator_supply` solo afecta a las válvulas (el fallo seguro de motores y compresores por pérdida de tensión se define aparte).
- El compresor no tiene dinámica térmica ni potencia: caudal y disparo dependen solo de velocidad y presiones.
- El disparo del motor por sobrepresión queda pendiente de definir qué presión vigila (pregunta abierta).
- La parada tarda su rampa (`decel_time_s`), por eso la presión sobrepasa un poco el umbral tras el disparo o la orden de parada.

## Escenarios verificados (`tests/test_engine_machines.py`)
- Llenado de H2: presión creciente, masa conservada, caudal igual a la curva.
- PLC simulado que para el compresor al saltar el presostato alto del depósito: sin disparo de seguridad, el alivio no abre y la presión solo sobrepasa el umbral por la rampa de parada.
- Disparo autónomo por descarga alta: enclavado aunque baje la presión, ni `run_cmd` ni `reset_cmd` rearman, el rearme exige condición despejada y tras él hay que soltar y volver a dar la marcha. Variante sin rearme (el reset rearma).
- Alarma menor: no para la máquina y se borra con el reset al despejarse.
- Disparo por aspiración baja con depósito pequeño: nunca moles negativos y masa conservada.
- Reproducibilidad con semilla y `reset`.
