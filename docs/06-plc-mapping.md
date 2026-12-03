# 06 --- Diseño del PLC Mapping

## Propósito

Mantener la relación entre señales del gemelo y variables PLC fuera del
código del modelo.

## Campos de un mapping

-   `signal_id`: identificador interno.
-   `transport`: `opcua`, `s7` o `plcsim` (S7-PLCSIM Advanced, ver doc 25).
-   `plc_tag`: nombre descriptivo opcional.
-   `node_id`: para OPC UA.
-   `symbol`: para PLCSIM Advanced, nombre simbólico de la variable (`DB.Miembro`).
-   `db_number`, `byte_offset`, `bit_offset`: para S7 cuando aplique.
-   `plc_type`: BOOL, INT, DINT, REAL, LREAL, etc.
-   `direction`: `plc_to_twin`, `twin_to_plc` o `bidirectional`.
-   `engineering_unit`.
-   `raw_min`, `raw_max`, `engineering_min`, `engineering_max`.
-   `access`: read-only / write-allowed.
-   `enabled`.

## Reglas

-   Una señal interna no conoce direcciones PLC.
-   El mapping valida tipo, rango, dirección y transporte.
-   Las conversiones se prueban con casos límite.
-   Los offsets y NodeIds son configuración, nunca constantes dispersas.
-   Registrar versión del mapping utilizado en cada sesión.

## DB de intercambio recomendado

Diseñar UDT/DB separados por sentido: - `DB_TwinToPLC`: medidas
simuladas y estados de sensores. - `DB_PLCToTwin`: órdenes, consignas y
estados de actuadores. - `DB_TwinDiagnostics`: heartbeat, estado del
simulador, versión y diagnóstico.

Ajustar nombres y estructura junto al proyecto TIA Portal. Para S7
directo, confirmar acceso estándar/no optimizado cuando se requiera
direccionamiento absoluto. Para OPC UA, preferir una interfaz simbólica
y estable.

## Ejemplo conceptual

``` yaml
signals:
  - signal_id: tank_01.level
    transport: opcua
    node_id: "ns=3;s=DB_TwinToPLC.Tank01.Level"
    plc_type: REAL
    direction: twin_to_plc
    engineering_unit: m
    access: read-only
    enabled: true
```
