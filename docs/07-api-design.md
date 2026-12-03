# 07 --- API inicial

## Convenciones

REST para configuración y comandos; WebSocket/SSE puede añadirse para
telemetría en vivo cuando sea necesario. La simulación no debe depender
de la conexión del navegador.

## Endpoints implementados (`/api/v1`)

Errores: `{"error": {"code", "message", "details"}}`. Los ids de equipos y sensores admiten
tags de planta como `03-XV-101` (letras, números, `-` y `_`, hasta 64 caracteres; el punto está
reservado como separador).

| Grupo | Endpoints |
| --- | --- |
| Salud y versión | `GET /health` · `GET /version` (backend y última Release de GitHub) |
| Planta | `GET\|PUT /plant` · `GET /plant/validation` · `POST /plant/validate` · `GET /plant/signals` · `GET /plant/process-variables` |
| Componentes | `GET\|POST /plant/components` · `POST /plant/components/from-template` · `GET\|PUT\|DELETE /plant/components/{id}` |
| Conexiones | `GET\|POST /plant/connections` · `DELETE /plant/connections/{id}` |
| Sensores analógicos | `GET /plant/sensor-kinds` · `GET\|POST /plant/sensors` · `GET\|PUT\|DELETE /plant/sensors/{id}` |
| Sensores digitales | `GET /plant/digital-sensor-kinds` · `GET\|POST /plant/digital-sensors` · `GET\|PUT\|DELETE /plant/digital-sensors/{id}` |
| Catálogo | `GET /catalog/component-types` · `GET\|POST /catalog/templates` · `GET\|DELETE /catalog/templates/{id}` |
| Mapping | `GET\|PUT /mapping` · `GET /mapping/plc-types` · `GET /mapping/validate` · `GET /mapping/unmapped` · `PUT\|DELETE /mapping/signals/{signal_id}` |
| Simulación | `GET /simulation` · `POST /simulation/{load,start,pause,resume,reset,step}` · `PUT /simulation/config` · `PUT /simulation/inputs` · `GET /simulation/{signals,events,snapshot}` |
| Forzados y fallos | `GET /simulation/forcings` · `PUT /simulation/forcings/analog/{id}` · `PUT /simulation/forcings/digital/{id}` · `POST /simulation/forcings/clear` |
| PLC | `GET /plc` · `GET\|PUT /plc/config` · `POST /plc/connect` · `POST /plc/disconnect` · `PUT /plc/write-enabled` |

Diferencias con la propuesta inicial: no hay `/projects` (la planta es única y se persiste en
JSON), el control del motor vive en `/simulation` y la conexión con el PLC en `/plc` (no en
`/connectors/{id}`). La telemetría en vivo se sondea cada 0,5 s; WebSocket queda como mejora.

## Esquemas

Usar Pydantic para request/response. No exponer objetos internos
mutables del motor. Los errores deben incluir código estable, mensaje
legible y contexto seguro.

## Persistencia

Configuración versionada en JSON en el directorio de datos (`ITWIN_DATA_DIR`): `plant.json`,
`mapping.json` y `plc.json` (sin secretos). No introducir una base de datos hasta que exista una
necesidad clara de multiusuario, histórico o persistencia transaccional.
