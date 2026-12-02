# Industrial Twin

Gemelo digital de un banco de proceso industrial para pruebas de
automatización con Siemens S7-1500.

## Objetivo

Simular el comportamiento físico de depósitos, bombas, válvulas, presión
y caudal. El PLC ejecuta el control y el gemelo digital devuelve las
variables de proceso simuladas.

## Arquitectura resumida

`Frontend React` → `FastAPI` → `Simulation Engine Python`

`Simulation Engine` ↔ `Mapping y puente` ↔ `Enlace PLC (hilo propio)` ↔
`Adaptadores S7comm / OPC UA` ↔ `S7-1500 / OpenPLC / PLCSIM Advanced`

`WinCC Unified` supervisa el PLC directamente. El frontend del gemelo
digital configura y diagnostica el simulador; no sustituye al SCADA.

## Estructura

- `backend/` — API FastAPI, dominio, motor de simulación, mapping y adaptadores PLC (ver `backend/README.md`).
- `frontend/` — interfaz React + TypeScript (Equipos, Mapping PLC, Conexión PLC y Simulación; ver `frontend/README.md`).
- `docs/` — diseño (01–10) y notas de implementación (11–22).
- `prompts/` — prompts de arranque para Claude Code.
- `CHANGELOG.md` — registro de cambios por versión (hoy v0.11.1).

## Inicio de desarrollo

1.  Leer `CLAUDE.md`.
2.  Leer `docs/01-architecture.md` y `docs/09-development-roadmap.md` (incluye el estado por fases).
3.  Backend: `backend/README.md`. Frontend: `frontend/README.md`.
4.  Conectar con un PLC: `docs/22-conectividad-plc-real.md` (empezar con el sondeo de solo lectura
    `python -m app.plc.probe`).

## Estado

Versión 0.11.1. Backend con componentes (depósitos de agua y gas, válvulas on/off o proporcionales, motores, compresores),
sensores analógicos y digitales con fallos y forzados, catálogo y plantillas, motor de simulación en
tiempo real, mapping de señales y adaptadores reales S7comm y OPC UA. Frontend con cuatro
pantallas y selector de unidad en cada parámetro (el FE convierte a SI para el BE). 556 tests. Los ids de equipos y sensores admiten tags de planta como `03-XV-101`.

Verificado con servidores de software (python-snap7 y asyncua). **Pendiente:** la prueba de
laboratorio (OpenPLC v4 y S7-1500 real), OPC UA con certificados y suscripciones, y el empaquetado
.exe/Linux (aplazado hasta tener un MVP aceptable). Las decisiones físicas, tags y escalados
concretos las pone el usuario en el mapping.

## Seguridad

Desarrollar y probar inicialmente en entorno aislado/PLCSIM. No conectar
ni escribir a un PLC de producción. La escritura al PLC está vetada por defecto y exige cuatro
permisos a la vez (mapping, sesión, puente y adaptador); ver `docs/22-conectividad-plc-real.md`.
