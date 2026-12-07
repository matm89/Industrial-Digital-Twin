# 17 — Instrumentación de compresores, aspiración atmosférica y modo de parada

## Decisiones (del usuario)

1. Los boosters/compresores de **H2** tienen aspiración y descarga: llevan **PT y PS en ambos
   puertos**. Los compresores de **aire** llevan **PT y PS a la salida**.
2. La parada de motores y compresores es **de golpe o con rampa, a elegir por el usuario**.
3. Seguridad del compresor: **HH (disparo) exige rearme**; **H (alarma menor) solo reset**.
   Ya implementado (`has_rearm`, `max_discharge_alarm_pa`); sin rearme propio, el reset también
   rearma el disparo.

## Sensores en los puertos de un compresor

- `PT`, `PSH` y `PSL` admiten `target` = compresor con el campo `port`: `suction` | `discharge`.
- `port` es **obligatorio** para presiones de un compresor y **no se admite** en nada más
  (error `invalid_port`). Los sensores no de presión (p. ej. `ST`) no llevan `port`.
- El motor publica en `process[<compresor>]`: `suction_pressure`, `discharge_pressure` y
  `speed_fraction`. Los sensores leen `process_key` (`<port>_pressure`).
- Ejemplo (booster H2): `PT suction`, `PT discharge`, `PSL suction`, `PSH discharge`.
  Aire: `PT discharge`, `PSH discharge`.
- Setpoints, escalas y tags son de la planta real; aquí solo se modela la estructura.

## Compresor de aire: aspiración de la atmósfera

- Un compresor de **aire** puede tener la aspiración **sin conectar**: aspira de la atmósfera
  (`EngineConfig.ambient_pressure_pa`, fuente ilimitada) y el motor registra el caudal en la
  conexión de descarga. El de **H2** sigue exigiendo aspiración (`compressor_without_suction`).
- La descarga es obligatoria (`compressor_without_discharge`), salvo en un compresor sin
  ninguna conexión, que se simula aislado (`27-equipos-sueltos.md`).
- `ValveLink.upstream` pasa a `str | None` (None = atmósfera, solo compresores de aire).

## Modo de parada (`stop_mode`)

- Campo `stop_mode` en `Motor` y `Compressor`: `ramp` (por defecto, baja con `decel_time_s`) o
  `immediate` (a 0 de golpe).
- Aplica a cualquier parada: orden de marcha a 0 y **disparo de seguridad** del compresor.
  Bajar la consigna de un variador sin parar sigue siendo por rampa.
- La arrancada siempre es por rampa (`accel_time_s`).

## Protección por sobrepresión del motor

- `Motor.overpressure_protection` (opcional): `watch` (depósito o compresor), `port`
  (`suction`/`discharge`, obligatorio solo si se vigila un compresor) y `trip_pressure_pa`.
  **El umbral lo define el usuario** según las condiciones de funcionamiento; no hay valor por
  defecto ni dato inventado.
- Con la protección configurada, el motor gana la señal `reset_cmd`. El disparo se enclava,
  se borra con flanco de `reset_cmd` **solo si la presión ya está por debajo del umbral** y,
  después, hay que soltar y volver a dar `run_cmd`. `fault` y `trip_reason = "overpressure"`
  lo reflejan; evento `motor_trip`.
- Se valida en la planta: `unknown_target`, `unsupported_variable` (no se vigila un motor) e
  `invalid_port`.

## Pérdida de alimentación

- `set_actuator_supply(False)`: las válvulas van a su posición segura (con su carrera, como
  antes) y **motores y compresores paran de golpe**, sin rampa y sea cual sea su `stop_mode`.
- Al volver la alimentación no rearrancan solos: hay que soltar `run_cmd` y volver a darlo.
  Evento `supply_lost` por máquina.

## Derivaciones (T)

Las definirá el usuario mediante el **P&ID** (importador futuro). Hasta entonces el motor
rechaza elementos en línea encadenados y depósito–depósito; la solución prevista es un
componente colector/nodo generado por el importador.

## Pendiente

- Persistencia JSON de la planta y de las plantillas propias.
- Runner en tiempo real y endpoints de control (start/pause/step/state).
