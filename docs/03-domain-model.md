# 03 --- Modelo de dominio

## Entidades principales

-   `TwinProject`: proyecto completo y versión de esquema.
-   `ProcessModel`: topología y parámetros del proceso.
-   `Component`: elemento físico del proceso.
-   `Port`: conexión de entrada/salida de un componente.
-   `Connection`: enlace entre puertos.
-   `Signal`: variable interna con tipo, unidad y dirección.
-   `SimulationState`: estado dinámico actual.
-   `PLCProfile`: endpoint y configuración de conexión, sin secretos
    persistidos en texto plano.
-   `SignalMapping`: asociación de señal interna con nodo OPC UA o
    dirección S7.
-   `DiagnosticEvent`: evento técnico con timestamp, severidad y origen.

## Componentes MVP

Diseño inicial. Lo implementado (depósitos de agua y gas multipuerto, válvulas, motores,
compresores, sensores analógicos y digitales) está descrito en los docs 11 a 14 y 18.

### Tank

Parámetros: área transversal, altura máxima, nivel inicial, nivel
mínimo/máximo y volumen inicial opcional. Salidas: nivel, volumen,
presión hidrostática si aplica. Entradas: caudales de entrada y salida.

### Pump

Parámetros: curva simplificada, caudal nominal, altura nominal,
velocidad mínima/máxima y estado. Entradas: orden de marcha y
velocidad/consigna. Salidas: caudal generado, estado y fallo simulado.

### Valve

Parámetros: tipo, coeficiente simplificado, apertura mínima/máxima y
característica. Entrada: orden de apertura. Salida: apertura real y
caudal resultante.

### Pipe

Parámetros: longitud, diámetro, pérdidas simplificadas y cotas si se
modelan. Salidas: caudal y pérdida de presión.

### Sensor

Tipos iniciales: nivel, presión y caudal. Parámetros: rango, unidad,
offset, ruido opcional y fallo simulado. Salida: valor medido y calidad.

## Convenciones

-   Unidades SI internamente: m, m³, s, Pa, m³/s; conversiones en
    límites de interfaz/mapping.
-   Cada señal tiene `id` estable, `name`, `data_type`, `unit`,
    `direction`, `quality` y valor.
-   No usar nombres de tags Siemens como identificadores internos.
-   Los `id` de equipos y sensores admiten tags de planta como `03-XV-101`: letras, números, `-` y
    `_`, empiezan por letra o número y llegan a 64 caracteres. El punto está reservado como
    separador (`id.puerto`, `id.señal`).
-   Validar que no existan conexiones incompatibles. Un componente sin
    conexiones es un aviso (`orphan_component`) y se simula aislado.
-   Versionar el esquema de configuración.
