# Prompt 04 --- Abstracción y conector OPC UA

Lee `CLAUDE.md` y `docs/05-plc-connectivity.md`.

Diseña el contrato común `PLCConnector` y un adaptador OPC UA usando
`asyncua`. Implementa primero tests con un servidor OPC UA de
pruebas/local. Debe incluir conexión/desconexión, lectura, escritura
explícitamente autorizada, timeout, calidad, timestamps, estado y
reconexión.

No conectes a PLC real ni habilites escritura por defecto. Mantén el
conector fuera del motor físico. Evita bloquear el event loop. Añade
configuración segura y documentación de certificados/seguridad del
canal.
