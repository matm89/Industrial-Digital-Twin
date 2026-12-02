# 08 --- Frontend

## Objetivo

Interfaz de configuración y diagnóstico sencilla. No se construirá un
editor gráfico P&ID en el MVP.

## Stack

React + TypeScript. Seleccionar librería de formularios/validación solo
cuando la estructura del proyecto esté creada y justificar la elección.

## Secciones

1.  **Proyecto:** crear, abrir, guardar y validar configuración.
2.  **Equipos:** alta/edición de depósitos, bombas, válvulas, tuberías y
    sensores.
3.  **Parámetros:** unidades, rangos y valores iniciales.
4.  **PLC Mapping:** seleccionar transporte y configurar NodeId o
    DB/offset/tipo/escalado.
5.  **Conexión:** endpoint OPC UA o parámetros S7, estado y prueba de
    conexión.
6.  **Simulación:** start, pause, resume, reset y modo offline/PLC.
7.  **Diagnóstico:** estado del ciclo, heartbeat, calidad de señales,
    errores y logs recientes.

## UX

-   Formularios por pasos o pestañas.
-   Validación inmediata y errores junto al campo.
-   Mostrar unidades en todos los parámetros.
-   Confirmación antes de acciones que cambien el estado.
-   No mostrar secretos después de guardarlos.
-   No permitir escritura PLC si el perfil no la autoriza.
-   Estado de conexión siempre visible.

## Fuera de alcance

Editor visual de tuberías, P&ID interactivo, lógica PLC y cálculo físico
en navegador.
