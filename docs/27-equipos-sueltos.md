# Equipos sueltos: simular un componente sin conexiones

## Motivo
Para probar un equipo (sus órdenes, rampas, finales de carrera, presostatos o la señal con el
PLC) no hace falta montar una línea completa. Antes, un componente sin conexiones daba el error
`orphan_component`, que permitía guardar la planta pero impedía cargarla en el motor, y una
válvula o un compresor sin conexiones se rechazaban en la topología (`valve_without_supply`,
`compressor_without_discharge`/`compressor_without_suction`).

## Decisión
- `orphan_component` pasa a ser un **aviso**: la planta es válida y se puede simular. El aviso
  se mantiene para que un equipo olvidado sin conectar siga viéndose en la pantalla Equipos.
- Un elemento en línea **sin ninguna conexión** se simula aislado (`ValveLink.isolated`:
  `upstream` y `downstream` a `None`). Responde a sus órdenes pero no mueve fluido.
- Un elemento **conectado a medias** sigue siendo un error de topología (válvula con salida y
  sin entrada, compresor con aspiración y sin descarga…): casi siempre es un fallo de montaje.

## Comportamiento de cada equipo suelto
| Equipo | Qué se simula | Qué no |
|---|---|---|
| Depósito de agua | Nivel constante, LSLL/LSL/LSH/LSHH, LT/PT | Llenado/vaciado |
| Depósito de gas | Presión constante, PSL/PSH, PT/TT | Llenado/vaciado |
| Válvula | Carrera, ZSO/ZSC, fallo seguro, posición | Caudal (0) y Δp (0) |
| Compresor | Rampas, `run_fb`, ST | Caudal; disparos y alarmas por presión |
| Motor | Ya funcionaba suelto (no tiene puertos) | — |

- El compresor suelto informa aspiración y descarga a la presión ambiente
  (`EngineConfig.ambient_pressure_pa`). Como no hay presiones reales que vigilar,
  `step_compressor_safety` acepta `suction_pa`/`discharge_pa = None` y entonces no genera
  disparos ni alarmas de presión nuevos; una protección de sobrepresión de motor que vigile un
  compresor suelto tampoco dispara.
- Se puede mezclar: una línea conectada y, en la misma planta, equipos sueltos.

## Tests
`backend/tests/test_isolated_components.py`.
