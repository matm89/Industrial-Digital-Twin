# 25 — Transporte PLCSIM Advanced (etapa 1)

## Objetivo

Conectar el gemelo con un PLC virtual de **S7-PLCSIM Advanced** usando su API de Runtime, sin
pasar por OPC UA ni S7comm. Es la primera de cuatro etapas:

1. **Adaptador `plcsim`** (este documento).
2. Sincronización con el motor por tiempo virtual (modos de sincronización de PLCSIM Advanced).
3. Importador de TIA Portal Openness → mapping (V21 y V18–V20, con la exportación aislada por
   versión y el análisis del XML SimaticML en Python).
4. Frontend: botón «Importar desde TIA» con vista previa de cambios.

## Decisiones

- **Direccionamiento simbólico.** El mapping usa `transport: plcsim` y `symbol` con el nombre de
  la variable tal como la expone la instancia (`DB_TwinToPLC.Tank01.Level`). No hay offsets, así
  que funciona con DB optimizados.
- **Mismo contrato que OPC UA.** `PlcSimTags` implementa `NodeAccess` (lectura y escritura de
  valores tipados) sobre `ReconnectingAdapter`: conexión perezosa, espera tras fallo, escritura
  vetada por defecto y cuatro permisos (mapping, sesión, puente y adaptador).
- **Errores.** Los códigos de la API que se refieren a la variable (no existe, tipo distinto,
  argumento incorrecto) fallan esa señal. Cualquier otro (instancia apagada, enlace con el
  Runtime Manager) corta el transporte y activa la política de pérdida de comunicación.
- **Estado de la instancia.** Se conecta en `Run` o `Stop` (la memoria es accesible). En `Off`,
  `ShuttingDown` o estado inválido la conexión falla y se reintenta.
- **Tipo real al escribir.** Antes de escribir se lee la variable para conocer su tipo real; un
  `LREAL` en el PLC con `REAL` en el mapping se escribe como `Double`.
- **Lista de variables.** Se carga al conectar (`UpdateTagList`). Tras descargar un programa nuevo
  en la instancia, desconectar y volver a conectar.

## Requisitos

- Windows con S7-PLCSIM Advanced instalado y una instancia registrada (Control Panel o API).
- `pip install "industrial-twin-backend[plcsim]"` (instala `pythonnet`; solo en Windows). El
  ejecutable de Windows lo incluye.
- La DLL `Siemens.Simatic.Simulation.Runtime.Api.x64.dll` es de Siemens: **no se distribuye**. Por
  defecto se usa la versión más reciente de
  `C:\Program Files (x86)\Common Files\Siemens\PLCSIMADV\API\<versión>\`; `api_dll` en la
  configuración permite fijar otra.

## Configuración

```json
{ "plcsim": { "instance": "Twin", "api_dll": null } }
```

```yaml
- signal_id: lt_1
  transport: plcsim
  symbol: DB_TwinToPLC.Tank01.Level
  direction: twin_to_plc
  plc_type: REAL
  access: write_allowed
```

Sondeo de solo lectura:

```
python -m app.plc.probe plcsim --instance Twin --tag DB_TwinToPLC.Tank01.Level
```

## Pruebas

- `tests/test_plcsim_adapter.py`: adaptador con una instancia falsa (conexión, estados, errores
  de señal y de enlace, veto de escritura, búsqueda de la DLL).
- `tests/test_plcsim_transport.py`: mapping, puente, API de conexión de punta a punta y sonda.
- **Pendiente:** prueba contra PLCSIM Advanced real. La parte .NET (`_DotNetInstance`,
  `_load_api`) no tiene pruebas automáticas; usa `SimulationRuntimeManager.CreateInterface`,
  `OperatingState`, `UpdateTagList`, `Read` (con `SDataValue.Type`) y `Write<Tipo>` de la API .NET.
  Comprobar al instalarlo: formato exacto de los nombres de variable (con o sin comillas), runtime
  .NET de la DLL (`netfx`) y el empaquetado de `pythonnet` en el `.exe`.
