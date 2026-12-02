# 01 --- Arquitectura técnica

## Visión

Sistema modular en el que el simulador representa el proceso físico y el
PLC representa el sistema de automatización/control.

## Diagrama lógico

``` mermaid
flowchart LR
  FE[React + TypeScript<br/>Configuración y diagnóstico]
  API[FastAPI<br/>REST + WebSocket opcional]
  SIM[Simulation Engine<br/>Python + NumPy]
  MAP[Signal Mapping]
  CON[PLCConnector]
  UA[OPC UA / asyncua]
  S7[S7 DB / python-snap7]
  PLC[Siemens S7-1500<br/>PLCSIM Advanced o hardware]
  HMI[WinCC Unified]

  FE --> API
  API --> SIM
  SIM <--> MAP
  MAP <--> CON
  CON --> UA
  CON --> S7
  UA <--> PLC
  S7 <--> PLC
  HMI <--> PLC
```

## Separación de responsabilidades

-   **Simulation Engine:** integra las ecuaciones y actualiza estados
    físicos.
-   **PLC:** ejecuta la lógica de control, secuencias, PID, interlocks y
    alarmas de proceso.
-   **Mapping:** traduce señales internas a nodos OPC UA o ubicaciones
    de DB.
-   **Connector:** transporta datos, informa calidad/estado y gestiona
    reconexión.
-   **API:** orquesta configuración, ejecución y diagnóstico.
-   **Frontend:** permite editar configuración y observar el estado.

## Ciclo de simulación

1.  Leer órdenes del PLC: marcha, velocidad de bomba, apertura de
    válvula, consignas.
2.  Validar calidad, límites y permisos.
3.  Aplicar las órdenes como entradas al modelo físico.
4.  Ejecutar un paso temporal `dt`.
5.  Calcular nivel, caudal, presión y estados de sensores.
6.  Publicar medidas al PLC.
7.  Registrar errores, calidad y duración del ciclo.

El ciclo debe tener un reloj propio. No debe depender de la latencia de
la API ni del navegador.

## Modos

-   `offline`: simulación sin PLC, con entradas manuales o escenarios.
-   `opcua`: intercambio mediante OPC UA.
-   `s7`: intercambio directo con DB Siemens.
-   `paused`, `running`, `fault`: estados del motor.

## Decisiones pendientes

-   Topología definitiva del banco.
-   Unidades y rangos físicos.
-   Periodo de integración y política de tiempo real.
-   Estructura final de DB/UDT Siemens.
-   Si el PLC publica OPC UA Server o el simulador actúa como cliente,
    según configuración real.
