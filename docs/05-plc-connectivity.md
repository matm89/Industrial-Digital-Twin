# 05 --- Conectividad PLC

## Objetivo

Conectar el motor con un Siemens S7-1500 usando dos transportes: OPC UA
y acceso directo a DB.

## Interfaz común

Definir un contrato asíncrono equivalente a: - `connect()` -
`disconnect()` - `read(signals)` - `write(values)` - `get_status()` -
`health_check()`

El contrato debe devolver valores con timestamp, calidad, tipo y detalle
de error. La implementación concreta puede adaptar operaciones síncronas
a `asyncio` sin bloquear el event loop.

## OPC UA

-   Librería prevista: `asyncua`.
-   Configurar endpoint, namespace y NodeId por mapping.
-   Soportar seguridad de canal/certificados según el servidor.
-   Manejar sesión, suscripción o polling según necesidad.
-   Validar tipos y estados de calidad.
-   Empezar con un servidor OPC UA de pruebas antes de conectar
    PLCSIM/hardware.

## S7 directo a DB

-   Librería prevista: `python-snap7`; comprobar compatibilidad de
    versión con Python y API instalada.
-   Configurar IP, rack, slot y DB.
-   Definir offset, tipo, longitud, orden de bytes y escalado en
    mapping.
-   La lectura/escritura absoluta puede requerir DB no optimizados y
    ajustes de acceso en TIA Portal. Confirmar con la CPU y firmware
    concretos.
-   No asumir que el acceso directo a DB es equivalente a OPC UA.
-   Implementar lectura/escritura por bloques cuando sea seguro y
    eficiente.
-   Validar límites de offset y tamaño para evitar accesos fuera del DB.

## Política de escritura

-   Lectura por defecto.
-   Lista explícita de señales autorizadas para escritura.
-   Escritura deshabilitada en perfiles de producción por defecto.
-   Handshake de comandos y confirmación en PLC cuando corresponda.
-   No escribir bits de seguridad ni forzar salidas físicas.

## Resiliencia

-   Timeout configurable.
-   Reconexión con backoff.
-   Estado `connected/degraded/disconnected/fault`.
-   No reutilizar datos antiguos como si fueran actuales: marcar calidad
    stale/bad.
