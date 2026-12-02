# 10 --- Estrategia de pruebas

## Estado (v0.11.1)

556 tests de backend (`pytest`), con `ruff`, `ruff format` y `mypy app` limpios (`mypy` sobre
`tests` aún tiene 3 avisos de tipos por corregir). Los adaptadores se
prueban contra servidores de software (el servidor S7 de python-snap7 y un servidor asyncua local),
incluido un ensayo de punta a punta con ambos a la vez. Los tests de librerías opcionales usan
`pytest.importorskip`. El frontend se verifica con `tsc` y con recorridos manuales en navegador
(Playwright, no versionados); la conversión de unidades del FE se comprobó con un script puntual, sin test automático todavía. **Sin cubrir:** PLC real, OpenPLC y PLCSIM Advanced.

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
