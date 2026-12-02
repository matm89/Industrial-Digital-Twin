# Prompt 08 --- Integración end-to-end

Lee `CLAUDE.md` y `docs/09-development-roadmap.md` y
`docs/10-testing-strategy.md`.

Prepara un entorno de integración aislado para verificar: 1. Motor
offline con escenario de depósito/bomba/válvula. 2. API controlando
start/pause/reset. 3. Conector OPC UA contra servidor de pruebas. 4.
Mapping y escalado de señales. 5. Frontend configurando y mostrando
estado. 6. Pérdida y recuperación de comunicación.

Si hay PLC/PLCSIM disponible, prepara un procedimiento manual controlado
para validarlo, pero no escribas en hardware real automáticamente.
Genera un informe con resultados, fallos, limitaciones y pasos manuales
pendientes.
