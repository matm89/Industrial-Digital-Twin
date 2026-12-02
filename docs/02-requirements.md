# 02 --- Requisitos funcionales y no funcionales

## Funcionales

-   Crear y cargar una configuración de banco.
-   Añadir depósitos, bombas, válvulas, tuberías y sensores.
-   Configurar parámetros físicos y límites.
-   Conectar componentes mediante puertos compatibles.
-   Ejecutar, pausar, reanudar y resetear la simulación.
-   Seleccionar modo offline, OPC UA o S7.
-   Configurar mapping entre señales internas y PLC.
-   Mostrar estado del conector, calidad de señales y errores.
-   Ver variables actuales y tendencias básicas.
-   Exportar/importar la configuración.
-   Validar configuración antes de ejecutar.

## No funcionales

-   Núcleo independiente del protocolo.
-   API documentada mediante OpenAPI.
-   Validación de datos en backend.
-   Ciclo de simulación estable y medible.
-   Logs estructurados y diagnóstico de fallos.
-   Tests reproducibles.
-   Sin credenciales en repositorio.
-   Arranque local sencillo.

## Requisitos de seguridad

-   Modo lectura por defecto para conectores.
-   Habilitar escrituras solo mediante configuración explícita.
-   Lista permitida de tags/direcciones escribibles.
-   Límites de ingeniería y validación de tipo antes de escribir.
-   No exponer PLC ni servicios industriales directamente a Internet.
-   Separar red de desarrollo/IT y red OT; usar controles de acceso
    adecuados.
-   El gemelo digital no es un sistema de seguridad funcional.

## Criterios de aceptación del MVP

1.  Simular un depósito y una bomba sin PLC.
2.  Ver nivel y caudal evolucionar con el tiempo.
3.  Configurar un mapping de señales desde la API.
4.  Conectar por OPC UA a un servidor de pruebas y leer/escribir solo
    tags permitidos.
5.  Diagnosticar pérdida de conexión y recuperar la sesión.
6.  Configurar el frontend mediante formularios y mostrar errores de
    validación.
