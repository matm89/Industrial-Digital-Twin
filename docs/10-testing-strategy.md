# 10 --- Estrategia de pruebas

## Unitarias

-   Modelos y validadores.
-   Ecuaciones de cada componente.
-   Conversión de unidades y escalado.
-   Serialización de configuración.
-   Reglas de mapping y permisos.

## Integración

-   API con motor offline.
-   Motor con conector fake.
-   OPC UA contra servidor de pruebas.
-   S7 contra simulador/laboratorio aislado.
-   Frontend contra API mock y API real.

## Escenarios de fallo

-   PLC desconectado.
-   Timeout y reconexión.
-   Valor fuera de rango.
-   Calidad OPC UA mala/incierta.
-   Mapping con tipo incompatible.
-   Offset S7 fuera de DB.
-   Sensor defectuoso o congelado.
-   Depósito vacío/lleno.
-   Bomba en marcha sin caudal.
-   Válvula ordenada pero sin respuesta.

## Criterios

-   No ocultar fallos de comunicación.
-   No publicar valores antiguos como válidos.
-   No escribir señales no autorizadas.
-   Resultados reproducibles con configuración y semilla conocidas.
