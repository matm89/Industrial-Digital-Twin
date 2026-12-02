# Prompt 07 --- Diagnóstico y observabilidad

Lee `CLAUDE.md` y los documentos de arquitectura, conectividad y API.

Implementa diagnóstico consistente: - estado del motor y duración de
ciclo; - estado de conexión PLC; - heartbeat; - timestamp y calidad de
cada señal; - errores recientes con origen y severidad; - detección de
datos stale; - reconexión y transición de estados.

Expón los datos mediante API y preséntalos en el frontend. No ocultes
errores ni conviertas datos antiguos en valores válidos. Añade tests
para desconexión, timeout, calidad mala y recuperación.
