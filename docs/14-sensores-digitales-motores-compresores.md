# 14 · Sensores digitales, motores y compresores

## Sensores digitales (`digital_sensors` en la planta)
Tipos (ISA-5.1): `PSH/PSL` (presostato alta/baja, gas_tank, compresor y water_tank), `FSH/FSL` (flujostato, válvula o conexión; desde v0.13.0, ver doc 24), `LSH/LSL` (nivel, water_tank, m), `TSH/TSL` (termostato, gas_tank, K) y elementos de operador `PB` (pulsador), `SS` (selector) y `ES` (seta de emergencia, contacto NC por defecto).

Cadena de señal: proceso → **condición** con histéresis → **forzado** → **contacto** (NA: cerrado si hay condición; NC: cerrado si no la hay) → **línea** → bit del PLC.

- **Histéresis:** un interruptor de alta dispara en `v >= setpoint` y rearma en `v <= setpoint - hysteresis`; el de baja, al revés. Con `hysteresis = 0` conmuta exactamente en el umbral.
- **Forzado (`mode="forced"` + `forced_value`):** fija la condición (True = disparo/pulsado). El proceso real sigue evaluándose por debajo. La planta avisa con `digital_forced`.
- **Fallo de línea:** `open_circuit` ⇒ el PLC lee 0; `short_circuit` ⇒ lee 1, sea NA o NC. Un NA con el cable roto lee 0 aunque haya disparo (peligroso, silencioso); un NC lo lee como disparo (a prueba de fallos). La lectura lleva `diagnostic` (`line_open`, `line_short`, `forced`, `no_process_value`, `invalid_process_value`) y `condition` (la real). Aviso `digital_line_fault_active`.
- **Sin valor de proceso:** conserva el último estado y lo indica en `diagnostic`.
- **Operador:** `DigitalBank.set_input(id, pressed)`; `initial_state` fija el estado de partida. Sin target, setpoint ni histéresis.
- **Banco (`DigitalBank`):** `set_forced`, `set_line_fault`, `set_input`, `active_forcings`, `reset`, `step(process_values)`.

API (`/api/v1/plant`): `GET /digital-sensor-kinds`, CRUD en `/digital-sensors`. Cada sensor digital aparece en `GET /plant/signals` como señal `feedback` bool. Un componente con sensores digitales no se puede borrar (409 `component_in_use`).

## Motor
Sin puertos de fluido (no se conecta). Parámetros: `rated_power_w`, `rated_speed_rpm`, `accel_time_s`, `decel_time_s`, `variable_speed`, `min_speed_fraction`. Velocidad como fracción de la nominal: rampa lineal (sube a 1/accel, baja a 1/decel); velocidad fija ⇒ objetivo 1 con `run_cmd`; con variador ⇒ `speed_sp` acotada a `[min_speed_fraction, 1]` (sin consigna ⇒ 1). `run_fb` se activa con velocidad ≥ 5 %.

## Compresor
Puertos inlet/outlet de gas (aire o H2, mismo fluido en ambos extremos). Caudal másico:
`m = m_nom · velocidad · (1 − (r − 1)/(r_max − 1))`, `r = P_descarga / P_aspiración` (mínimo 1); 0 si `r ≥ r_max`. Incorpora su propia dinámica de arranque (`accel/decel`).

**Señales:** `run_cmd`, `rearm_cmd`, `reset_cmd` (órdenes del PLC, independientes) y `run_fb`, `fault`, `alarm` (hacia el PLC). **El rearme es opcional** (`has_rearm`, por defecto sí): sin él no existe `rearm_cmd` y `reset_cmd` rearma también el disparo.

**Seguridad autónoma** (`step_compressor_safety`, función pura con estado explícito; sin histéresis):
- **Disparo:** `P_descarga ≥ max_discharge_pressure_pa` (`high_discharge`, prioritario) o `P_aspiración < min_suction_pressure_pa` (`low_suction`). Se evalúa mientras haya orden de marcha o la máquina gire; parada y sin orden no hay nada que proteger. Arrancar con la condición presente dispara al instante. El disparo se **enclava** (`fault`) y para la máquina aunque la condición desaparezca.
- **Rearme (`rearm_cmd`):** solo con **flanco de subida** y con la condición ya despejada. Ni `run_cmd` ni `reset_cmd` rearman un disparo. **Sin rearme propio (`has_rearm = false`)** el disparo en HH queda enclavado hasta un flanco de `reset_cmd` con la condición despejada (que además borra las alarmas menores ya despejadas); `rearm_cmd` no existe.
- **Solo se para al alcanzar el umbral de disparo (HH):** las alarmas menores (H) nunca paran la máquina.
- **Sin rearranque automático:** tras rearmar, la marcha queda bloqueada hasta que el PLC suelte `run_cmd` y la vuelva a dar.
- **Alarmas menores** (`min_suction_alarm_pa` y `max_discharge_alarm_pa`, opcionales, entre ambos disparos): no paran la máquina; se **enclavan** (`alarm`) aunque la condición desaparezca, se anotan también con la máquina parada y se borran con **flanco de `reset_cmd`** solo si su condición ya no se cumple. El rearme no borra alarmas menores ni el reset rearma disparos.
- El resto de la lógica (marcha, secuencias, enclavamientos de proceso) sigue en el PLC. El estado de seguridad (`CompressorSafetyState`) se integrará en el motor de simulación en el hito 2.

## Sensor de velocidad `ST`
Fracción de la nominal (0..1) sobre `motor` o `compressor`, con la misma cadena que el resto de analógicos (ruido, forzado, curva, fallo de línea).

## Validación nueva
`unknown_port` (conectar a un puerto que el componente no tiene, p. ej. a un motor); los componentes sin puertos no cuentan como huérfanos; `id_conflict` incluye los sensores digitales; `digital_forced`, `digital_line_fault_active`.

## Pendiente
Conectar todo en el motor de simulación (balance de depósitos, caudales por válvula/compresor, estado del motor) y el mapping/adaptador S7comm a marcas.
