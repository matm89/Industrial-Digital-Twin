# 20 — Runner en tiempo real y control de la simulación

## Runner (`app/sim/runner.py`)

El motor sigue siendo síncrono y sin tiempo real. `SimulationRunner` añade:

- **Bucle asyncio** con cadencia fija `tick_s` (por defecto 0,1 s) y factor `speed` (tiempo
  simulado por tiempo real). Cada paso simula `dt = tick_s · speed`.
- **Atraso**: si el cálculo no llega a tiempo, el atraso de más de 5 ticks se **descarta** (no se
  acumula) y se cuenta en `overruns`. Nunca duerme un tiempo negativo.
- **Pausa/reanudación** sin perder estado; `reset` vuelve al estado inicial y borra estadísticas.
- **Paso manual** (`step`) en reposo o en pausa; no se permite con el bucle en marcha.
- **Entradas manuales** validadas al recibirlas (error inmediato, sin efecto parcial).
- **Eventos recientes** (hasta 200) y últimos resultados para consultar.
- Si un paso falla (valor no finito…), el motor queda en pausa y el error en `last_error`.
- **Puente con el PLC** opcional (`attach_bridge`): cada paso lee las órdenes del PLC, que
  **mandan sobre las manuales** en las señales mapeadas, y después escribe las medidas según la
  política de doble permiso del doc 19. Aún no se activa desde la API: falta el adaptador real.
- Reloj y `sleep` inyectables: los tests no esperan tiempo real.

## API (`/api/v1/simulation`)

| Método | Ruta | Acción |
|---|---|---|
| GET | `` | estado, configuración y estadísticas |
| POST | `/load` | carga la planta actual en el motor (errores de modelo con su código) |
| POST | `/start` · `/pause` · `/resume` · `/reset` | ciclo de vida |
| POST | `/step` | un paso a mano (`dt_s` opcional) |
| PUT | `/config` | `tick_s` (0,005–1) y `speed` (0,01–100) |
| PUT | `/inputs` | órdenes y pulsadores manuales |
| GET | `/signals` | últimas señales, lecturas analógicas/digitales y valores de proceso |
| GET | `/events` · `/snapshot` | eventos recientes · estado dinámico completo |

Códigos: `simulation_state` (409, acción no válida en ese estado), `invalid_input` (422),
`invalid_config` (422), `no_data` (409). El bucle se detiene al apagar la aplicación.

## Pendiente

- Adaptador S7comm real (python-snap7) y OPC UA; conexión del puente desde la API/configuración.
- Forzados de sensores y arranque/parada de curvas desde la API de simulación.
- Streaming por WebSocket para el frontend (hoy, sondeo con `GET /signals`).
