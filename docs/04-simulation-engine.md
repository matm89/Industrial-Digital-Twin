# 04 --- Motor de simulación

## Objetivo

Implementar un motor discreto, desacoplado de API y conectores, que
avance el estado físico en pasos `dt`.

## Contrato conceptual

-   `load_model(config)`
-   `start()`
-   `pause()`
-   `resume()`
-   `reset()`
-   `step(dt, inputs) -> outputs`
-   `get_state()`

## Primera aproximación física

Para un depósito de sección constante: `dV/dt = Q_in - Q_out`
`level = V / area` `0 <= V <= V_max`

Para una bomba, empezar con un modelo simplificado y parametrizable. No
asumir una curva real si no se dispone de datos del fabricante.

Para válvulas, utilizar una relación simplificada entre apertura,
diferencial de presión y caudal, dejando el modelo sustituible.

## Requisitos

-   Separar parámetros estáticos y estado dinámico.
-   Limitar el paso temporal y evitar valores NaN/inf.
-   Aplicar saturaciones físicas y reportar cuando actúen.
-   Definir claramente el orden de cálculo de componentes.
-   Evitar dependencia de `asyncio` dentro del núcleo matemático.
-   Permitir semilla fija para ruido reproducible.
-   Medir tiempo de cálculo y desviación respecto al tiempo simulado.

## Pruebas

-   Conservación de volumen en depósito.
-   Límites de nivel.
-   Caudal cero con bomba parada.
-   Efecto monotónico de apertura de válvula en condiciones controladas.
-   Reproducibilidad con la misma configuración y entradas.
