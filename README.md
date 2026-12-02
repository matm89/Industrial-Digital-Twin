# Industrial Twin

Gemelo digital de un banco de proceso industrial para pruebas de
automatización con Siemens S7-1500.

## Objetivo

Simular el comportamiento físico de depósitos, bombas, válvulas, presión
y caudal. El PLC ejecuta el control y el gemelo digital devuelve las
variables de proceso simuladas.

## Arquitectura resumida

`Frontend React` → `FastAPI` → `Simulation Engine Python`

`Simulation Engine` ↔ `PLC Connector (OPC UA / S7 DB)` ↔
`S7-1500 / PLCSIM Advanced`

`WinCC Unified` supervisa el PLC directamente. El frontend del gemelo
digital configura y diagnostica el simulador; no sustituye al SCADA.

## Estructura

- `backend/` — API FastAPI, dominio y motor de simulación (ver `backend/README.md`).
- `docs/` — diseño (01–10) y notas de implementación (11–16).
- `prompts/` — prompts de arranque para Claude Code.

## Inicio de desarrollo

1.  Leer `CLAUDE.md`.
2.  Leer `docs/01-architecture.md` y `docs/09-development-roadmap.md`.
3.  Usar `prompts/00-project-bootstrap.md` en Claude Code.
4.  Implementar primero el backend mínimo y el motor sin PLC.
5.  Incorporar OPC UA y, posteriormente, S7 directo a DB.

## Estado

Backend con componentes, sensores analógicos y digitales, catálogo y
plantillas, motores, compresores y motor de simulación (hitos 1 y 2).
Las decisiones físicas, tags y escalados concretos deberán cerrarse
durante el diseño del banco y del DB de intercambio.

## Seguridad

Desarrollar y probar inicialmente en entorno aislado/PLCSIM. No conectar
ni escribir a un PLC de producción. Las órdenes peligrosas deben quedar
sujetas a validación y permisos.
