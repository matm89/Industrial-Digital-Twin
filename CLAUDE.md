# Industrial Twin --- instrucciones para Claude Code

## Misión

Desarrollar un gemelo digital industrial modular para simular un banco
de proceso formado por depósitos, bombas, válvulas, tuberías, presión y
caudal, e intercambiar señales con un PLC Siemens S7-1500.

## Principios no negociables

1.  Separar el modelo físico, el backend/API, los conectores PLC y el
    frontend.
2.  El motor físico es la única fuente de verdad de la dinámica
    simulada.
3.  El frontend configura y diagnostica; no implementa cálculos físicos.
4.  El PLC conserva la lógica de control, secuencias, enclavamientos y
    seguridad. El gemelo digital simula el proceso y proporciona
    medidas/estados al PLC.
5.  Los conectores OPC UA y S7 directo deben implementar una interfaz
    común y ser intercambiables.
6.  No acoplar el núcleo a Siemens, FastAPI, React ni a un protocolo
    concreto.
7.  No inventar tags, direcciones, unidades ni escalados: deben proceder
    del mapping configurable.
8.  No ejecutar escrituras al PLC por defecto. Toda escritura debe estar
    explícitamente habilitada y validada.
9.  Priorizar código tipado, pruebas automatizadas, documentación y
    cambios pequeños.
10. No añadir tecnologías o servicios innecesarios sin justificarlo.

## Arquitectura acordada

-   Backend: Python, FastAPI, Pydantic.
-   Simulación: Python + NumPy; motor determinista y desacoplado del
    transporte.
-   OPC UA: `asyncua`.
-   Acceso S7 directo a DB: `python-snap7` (validar versión/API
    instalada antes de implementarlo).
-   Frontend: React + TypeScript, formularios sencillos.
-   PLC objetivo: Siemens S7-1500; entorno de pruebas compatible con
    S7-PLCSIM Advanced.
-   SCADA: WinCC Unified, conectado al PLC. No sustituir WinCC Unified
    por el frontend.
-   Orden de implementación de conectividad: OPC UA primero; S7 directo
    después.
-   Los DB de intercambio del PLC deben ser accesibles externamente.
    Para acceso S7 directo, revisar optimización de bloques, protección
    de acceso y configuración de comunicación en TIA Portal.

## Responsabilidades por capa

### simulation/core

-   Estado del proceso, reloj de simulación, paso temporal y ciclo de
    actualización.
-   Balances de masa/caudal y evolución de niveles/presiones.
-   Determinismo y posibilidad de pausar, reanudar y resetear.
-   Sin dependencias de red ni de PLC.

### simulation/components

-   Modelos de Tank, Pump, Valve, Pipe y sensores.
-   Parámetros y límites validados.
-   Entradas de mando y salidas medidas.

### connectors

-   Contrato `PLCConnector`.
-   Implementaciones OPC UA y S7.
-   Reconexión, timeout, estado de conexión, calidad y errores.
-   Conversión de tipos y transporte, sin lógica física.

### mapping

-   Definición de señales, tags, direcciones, tipos, unidades, escalado,
    permisos y sentido.
-   Validación de mapping y perfiles de PLC.
-   No codificar offsets o nombres DB en los modelos físicos.

### API

-   Configuración del proyecto y del proceso.
-   Ciclo de vida de simulación.
-   Estado, alarmas técnicas y diagnósticos.
-   Gestión de conectores y mappings.
-   Validación con Pydantic y OpenAPI.

### frontend

-   Formularios para equipos, parámetros, conexiones y mappings.
-   Panel de estado y diagnóstico.
-   Controles de simulación.
-   No implementar cálculos hidráulicos ni lógica de control PLC.

## Reglas de desarrollo

-   Antes de modificar, inspeccionar la estructura y los tests
    existentes.
-   Proponer un plan breve para cambios que afecten a varias capas.
-   Implementar una funcionalidad vertical pequeña cada vez.
-   Añadir tests unitarios y de integración para cada comportamiento.
-   Ejecutar formatter, linter y tests disponibles antes de cerrar una
    tarea.
-   Mantener `.env.example`; nunca incluir credenciales reales.
-   No realizar operaciones destructivas ni escribir en PLC real sin
    autorización explícita.
-   Documentar decisiones relevantes en `docs/` o ADRs.
-   Evitar abstracciones prematuras, pero mantener los límites
    arquitectónicos anteriores.
-   Responder con respuestas cortas y concisas.

## Criterios de calidad

-   Tipos y unidades explícitos.
-   Validación de límites y estados inválidos.
-   Errores claros y observables.
-   Logs estructurados sin secretos.
-   Pruebas reproducibles.
-   Configuración persistible en un formato versionado.
-   API y esquemas documentados.

## Flujo de trabajo esperado

1.  Leer `CLAUDE.md` y los documentos relevantes de `docs/`.
2.  Identificar el objetivo y criterios de aceptación.
3.  Proponer los archivos que se crearán/modificarán.
4.  Implementar sin saltarse las capas.
5.  Ejecutar pruebas y resumir resultados.
6.  Indicar limitaciones y próximos pasos.

## Fuera de alcance inicial

-   Editor gráfico P&ID.
-   Sustituir WinCC Unified por un SCADA propio.
-   Integración MQTT/Node-RED.
-   Modelado CFD o simulación de alta fidelidad.
-   Acceso remoto desde Internet al PLC.
-   Seguridad funcional certificada o sustitución de PLC de seguridad.
