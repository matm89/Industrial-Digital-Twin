# 07 --- API inicial

## Convenciones

REST para configuración y comandos; WebSocket/SSE puede añadirse para
telemetría en vivo cuando sea necesario. La simulación no debe depender
de la conexión del navegador.

## Endpoints propuestos

-   `GET /api/v1/health`
-   `GET /api/v1/projects`
-   `POST /api/v1/projects`
-   `GET /api/v1/projects/{project_id}`
-   `PUT /api/v1/projects/{project_id}`
-   `POST /api/v1/projects/{project_id}/validate`
-   `POST /api/v1/simulation/start`
-   `POST /api/v1/simulation/pause`
-   `POST /api/v1/simulation/resume`
-   `POST /api/v1/simulation/reset`
-   `GET /api/v1/simulation/status`
-   `GET /api/v1/signals`
-   `GET /api/v1/diagnostics`
-   `GET /api/v1/connectors/status`
-   `POST /api/v1/connectors/{connector_id}/connect`
-   `POST /api/v1/connectors/{connector_id}/disconnect`

## Esquemas

Usar Pydantic para request/response. No exponer objetos internos
mutables del motor. Los errores deben incluir código estable, mensaje
legible y contexto seguro.

## Persistencia

Para el primer hito, puede utilizarse configuración versionada en
JSON/YAML y almacenamiento local controlado. No introducir una base de
datos hasta que exista una necesidad clara de multiusuario, histórico o
persistencia transaccional.
