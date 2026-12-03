# 09 --- Roadmap de implementación

## Estado por fase (v0.10.1)

| Fase | Estado | Notas |
| --- | --- | --- |
| 0 Base del repositorio | Hecha | Backend, frontend, docs, ruff, mypy, pytest |
| 1 Núcleo de simulación offline | Hecha | Depósitos de agua y gas, válvulas, motores, compresores, sensores |
| 2 API | Hecha | Rutas en `/plant`, `/catalog`, `/mapping`, `/simulation`, `/plc` (doc 07) |
| 3 OPC UA | Hecha con servidor local | asyncua, NodeId `ns=` y `nsu=`; falta laboratorio, certificados y suscripciones |
| 4 S7 directo | Hecha con servidor de software | python-snap7; falta PLCSIM Advanced o hardware |
| 5 Frontend | Hecha en lo principal | Equipos, Mapping PLC, Conexión PLC, Simulación con forzados |
| 6 Integración industrial | Pendiente | Depende de la prueba de laboratorio |

## Próximos pasos (orden propuesto)

1. **Ahora.** Incorporar `infra/` del laboratorio, probar con OpenPLC v4 por OPC UA y después por
   S7comm a marcas (MB), y medir tiempos. *Puerta 1: enlace verificado con OpenPLC.*
2. **Siguiente.** Sensores de operador y de conexión desde la interfaz, importador de P&ID
   (derivaciones en T), streaming por WebSocket y prueba con S7-1500 real o PLCSIM Advanced.
   *Puerta 2: MVP aceptable con backend y frontend.*
3. **Después.** OPC UA con certificados y suscripciones, cambio de mapping
   sin reconectar e integración con WinCC Unified.

Hecho fuera de orden: ejecutables .exe/Linux con autoactualización desde GitHub (0.12.0,
`docs/23-empaquetado-y-actualizacion.md`). En 0.13.0: entradas analógicas 4-20 mA/0-10 V con
perfiles de PLC, flujostatos y avería de bloqueo de los interruptores
(`docs/24-tipo-de-senal-y-averias-digitales.md`).

El detalle y las decisiones están en `CHANGELOG.md` y `docs/22-conectividad-plc-real.md`.

## Plan original por fases

## Fase 0 --- Base del repositorio

-   Crear estructura backend/frontend/docs.
-   Configurar Python, TypeScript, lint, formatter y tests.
-   Añadir configuración de desarrollo y `.env.example`. **Salida:**
    aplicación mínima ejecutable y pipeline local de tests.

## Fase 1 --- Núcleo de simulación offline

-   Definir modelos Pydantic/dominio.
-   Implementar reloj y ciclo `step(dt)`.
-   Implementar Tank y caudal básico.
-   Añadir Pump y Valve simplificadas.
-   Crear escenarios de prueba reproducibles. **Salida:** simulación
    funcional sin PLC.

## Fase 2 --- API

-   Endpoints de proyectos y validación.
-   Ciclo de vida de simulación.
-   Consulta de señales y diagnóstico. **Salida:** control del motor
    mediante API.

## Fase 3 --- OPC UA

-   Contrato PLCConnector.
-   Cliente OPC UA con asyncua.
-   Servidor simulado para pruebas.
-   Mapping y validación de NodeIds.
-   Pruebas de pérdida y recuperación de conexión. **Salida:**
    intercambio controlado con servidor OPC UA de pruebas.

## Fase 4 --- S7 directo

-   Adaptador python-snap7.
-   DB de intercambio acordados en TIA Portal.
-   Conversión de tipos/offsets y escalados.
-   Pruebas con PLCSIM Advanced y/o hardware de laboratorio. **Salida:**
    lectura/escritura autorizada en DB de pruebas.

## Fase 5 --- Frontend

-   Formularios de proyecto y equipos.
-   Formularios de mapping.
-   Configuración de conectores.
-   Estado de simulación y diagnósticos. **Salida:** configuración
    completa sin editar JSON manualmente.

## Fase 6 --- Integración industrial

-   Integrar PLC, motor y WinCC Unified.
-   Validar tiempos, heartbeat, calidad y recuperación.
-   Probar escenarios normales y fallos. **Salida:** banco de pruebas
    integrado.

## Regla de alcance

No avanzar a una fase si los criterios de aceptación de la anterior no
están cubiertos por pruebas.
