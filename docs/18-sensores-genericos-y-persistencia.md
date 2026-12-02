# 18 — Sensores analógicos genéricos y persistencia JSON

## Sensor de ultrasonidos (`UT`)

- Mide la **distancia del sensor a la superficie** de un depósito de agua:
  `distancia = mount_height_m − nivel`. `mount_height_m` (altura del sensor sobre el fondo) es
  obligatorio y solo aplica a `UT`; unidad SI: m.
- La escala (`range_min`/`range_max`) modela la zona ciega y el alcance reales del sensor: la
  saturación del transmisor ya recorta fuera de ella. Si el sensor queda montado por debajo del
  nivel máximo posible, la validación avisa (`range_may_clip`).
- Como el resto de analógicos admite ruido, offset, constante de tiempo, congelado, valor
  simulado, curva y fallo de línea.

## Entrada analógica genérica (`AI`)

Para "cosas varias" que no son un instrumento típico (pH, ppm, vibración, una señal de laboratorio…).

- Con `target` + `source_variable`: toma una variable de proceso y la escala
  `valor = gain·x + bias`. La unidad que ve la interfaz la define `unit_label` (p. ej. `mm`).
- Sin `target`: solo puede ser `simulated` o `curve` (una señal libre que el usuario controla).
- Variables disponibles (las que publica el motor):

| Objetivo | Variables |
|---|---|
| depósito de agua | `level`, `pressure` |
| depósito de gas | `pressure`, `temperature` |
| válvula | `position`, `differential_pressure`, `flow`/`mass_flow` |
| motor | `speed_fraction` |
| compresor | `speed_fraction`, `suction_pressure`, `discharge_pressure` |
| conexión | `flow`/`mass_flow` |

- Una variable que el objetivo no publica es un error (`unsupported_variable`).
- Unidades SI internas; la conversión a PLC sigue siendo del mapping.

## Persistencia JSON

- Variable `ITWIN_DATA_DIR` (por defecto vacía = solo memoria). Con un directorio, la planta se
  guarda en `plant.json` y las plantillas propias en `templates.json` tras **cada cambio**, y
  se cargan al arrancar. Las plantillas integradas no se escriben.
- Escritura atómica (temporal + `os.replace` + fsync): un corte no deja un fichero a medias.
- Un fichero ilegible o inválido **no se sobrescribe**: el arranque falla con `PersistenceError`
  para que el usuario restaure una copia o lo borre.
- El motor de simulación sigue sin tocar disco: carga una copia de la planta.

## Pendiente

- Runner en tiempo real y endpoints de control (start/pause/step/state).
