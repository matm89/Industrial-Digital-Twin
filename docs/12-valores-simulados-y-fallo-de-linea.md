# 12 — Valores simulados de sensor y fallo de línea

## Objetivo
1. Poder **forzar** un sensor a un valor fijo (modo simulado), aunque el motor de simulación
   no exista o no esté en marcha, para probar alarmas y lógica del PLC.
2. Modelar el **fallo de línea** de la señal entre transmisor y PLC (rotura, cortocircuito,
   contacto intermitente), distinto de un fallo del propio transmisor.

## Cadena de señal (orden de aplicación)
```
proceso → transmisor → valor simulado → línea → PLC
          (lag, offset, ruido, saturación, congelado)
```
- El **valor simulado** sustituye la salida del transmisor: ignora ruido, offset y congelado,
  y no necesita valor de proceso. Debe estar dentro de la escala del sensor. El filtro sigue
  al proceso mientras tanto, para que al volver a `process` no haya un salto.
- La **línea** actúa al final y manda sobre todo lo anterior: con la línea rota no llega
  ningún valor, ni el simulado.

## Configuración de un sensor
| Campo | Valores | Efecto |
|---|---|---|
| `mode` | `process` · `simulated` | `simulated` exige `simulated_value` |
| `simulated_value` | número SI dentro de la escala | salida forzada |
| `fault` | `none` · `frozen` | fallo del transmisor; retiene su última salida y sigue con calidad buena (no es detectable desde el PLC) |
| `line_fault` | `none` · `open_circuit` · `short_circuit` · `intermittent` | fallo de línea |
| `intermittent_period_s`, `intermittent_open_fraction` | s > 0, 0..1 | la línea queda abierta durante esa fracción final de cada periodo (patrón determinista, sin azar) |

## Qué ve el PLC
Con la línea en fallo, la lectura sale con `quality="bad"`, **sin valor** y con
`line_state` (`open_circuit` / `short_circuit`) y `diagnostic`. El gemelo **no inventa** qué
número presenta un módulo analógico concreto ante una rotura. Eso depende del perfil del PLC
y debe venir del mapping. Propuesta para el hito del mapping, a confirmar con la tarjeta de
entradas analógicas y su configuración en TIA Portal:

- `raw_open_circuit` y `raw_short_circuit` por señal: valor bruto que el conector publica
  cuando `line_state` es `open_circuit` o `short_circuit`.
- Si no están definidos, el conector no escribe esa señal y la marca `bad` en diagnóstico.

## Visibilidad (seguridad)
Un valor forzado o un fallo inyectado nunca debe pasar desapercibido:
- `MeasurementBank.active_forcings()` lista sensores simulados, fallos de transmisor y
  fallos de línea, para el panel de diagnóstico.
- `validate` emite avisos `sensor_simulated`, `sensor_fault_active` y
  `sensor_line_fault_active`. No invalidan la planta, pero aparecen siempre.
- Solo afecta al gemelo. Las escrituras al PLC siguen deshabilitadas por defecto.

## API
Se configura con `PUT /api/v1/plant/sensors/{id}` (campos de la tabla). El cambio en caliente
durante una simulación (`set_simulated`, `set_fault`, `set_line_fault` de `MeasurementBank`)
se expondrá en la API de simulación (hito 3).

## Pendiente de decidir
- Valores brutos de rotura/cortocircuito por perfil de PLC (ver arriba).
- Si se quiere modelar la corriente del lazo (4–20 mA) y sus umbrales de fallo; hoy la
  señal se trata en unidades SI.
- Fallos de línea por grupo (p. ej. cable multipar o tarjeta completa), hoy solo por sensor.

## Curva simulada (`mode = "curve"`)

Una curva fuerza la salida del sensor siguiendo una **rampa lineal** entre un valor inicial y uno final, a velocidad constante. Se configura en `sensor.curve`:

| Campo | Significado |
|---|---|
| `start_value` / `end_value` | Valores inicial y final (en la unidad del sensor, dentro de `range_min..range_max`). Pueden ser ascendente o descendente; no pueden ser iguales. |
| `rate_per_s` | Velocidad en unidades/s (> 0). Duración = `|end-start| / rate`. |
| `on_end` | Qué hace al llegar al final: `hold` (se queda, fase `finished`), `restart` (diente de sierra) o `bounce` (triángulo). |
| `on_stop` | Qué hace al parar: `hold` (congela el valor) o `reset` (vuelve a `start_value`). |
| `start_when` / `stop_when` | Condición opcional `{sensor_id, operator: above\|below, threshold}` sobre **otro sensor**. |

### Máquina de estados

`idle → running → (stopped | finished)`. Los disparadores son **por flanco**: la curva arranca cuando la condición pasa de falsa a verdadera, no mientras permanece verdadera. Un nuevo flanco de arranque reinicia desde `start_value` (también desde `stopped` o `finished`); estando en marcha se ignora. **Parar tiene prioridad** si ambos flancos coinciden. Sin `start_when` la curva arranca sola al empezar la simulación.

### Semántica de los disparadores

- Leen la lectura del sensor disparador **del paso anterior** (retardo de un paso): no hay dependencias de orden ni ciclos.
- Una lectura mala (`None`: fallo de línea) o ausente cuenta como condición **no cumplida**.
- Un sensor no puede dispararse a sí mismo y el `sensor_id` debe existir (`unknown_trigger_sensor` es un error de validación de planta).
- Orden de la cadena de señal: proceso → transmisor → valor forzado (simulado/curva) → **fallo de línea** → PLC. El fallo de línea tiene prioridad sobre la curva.
- La planta con una curva activa emite el aviso `sensor_curve`, y `active_forcings().curves` informa de la fase.

### Mando manual (`MeasurementBank`)

`set_curve(id, curve|None)`, `start_curve`, `stop_curve`, `reset_curve`, `curve_phase`. Solo válidos para sensores con `mode="curve"`.

### Ejemplo

PT que sube de 1 a 8 bar a 0,1 bar/s cuando la válvula `v1` (ZT `zt_v1`) supera el 50 %, y se congela si cae por debajo del 10 %:

```json
{"kind": "PT", "id": "pt_h2", "target": "h2_01", "mode": "curve",
 "curve": {"start_value": 100000, "end_value": 800000, "rate_per_s": 10000,
           "on_end": "hold", "on_stop": "hold",
           "start_when": {"sensor_id": "zt_v1", "operator": "above", "threshold": 0.5},
           "stop_when":  {"sensor_id": "zt_v1", "operator": "below", "threshold": 0.1}}}
```
