# 22 · Conectividad real con el PLC (S7comm y OPC UA)

Estado: **v0.7.0**. Sustituye a la memoria simulada del doc 19 por adaptadores reales y añade la
conexión controlada desde la API. La pantalla de conexión del FE está en el doc 21 (0.8.0).

## Qué hay

| Pieza | Fichero | Función |
|---|---|---|
| Puente multi-transporte | `app/plc/bridge.py` | Despacha cada señal por su transporte (`s7` por bytes, `opcua` por NodeId) con la misma política de escritura y el mismo escalado |
| Adaptador S7comm | `app/plc/s7_adapter.py` | `S7Memory` (python-snap7): marcas `M` y bloques `DB` |
| Adaptador OPC UA | `app/plc/opcua_adapter.py` | `OpcUaNodes` (asyncua, API síncrona): lectura/escritura tipada por NodeId |
| Base de adaptadores | `app/plc/adapter_base.py` | Conexión perezosa, reconexión con espera, escritura vetada, cerrojo |
| Enlace en hilo | `app/plc/link.py` | `PlcLink`: sondeo en su hilo; el runner solo toca memoria local |
| Configuración | `app/plc/config.py` | `PlcConfig` persistida en `plc.json` (sin secretos) |
| Gestor | `app/plc/manager.py` | Une configuración + mapping + planta + runner |
| API | `app/api/plc.py` | `/api/v1/plc` |

Las librerías son **opcionales**: `pip install "industrial-twin-backend[s7]"`, `[opcua]` y/o `[plcsim]` (solo Windows, ver doc 25)
(`[dev]` incluye ambas). Sin ellas el backend arranca igual; solo falla al conectar ese transporte
con `adapter_unavailable` y la orden de instalación.

## Seguridad (CLAUDE.md: sin escrituras al PLC por defecto)

La escritura al PLC pasa por **cuatro** barreras, todas necesarias:

1. `access = write_allowed` en el mapping de esa señal.
2. `PUT /plc/write-enabled {"enabled": true}` en la sesión: **no se persiste** y se pone en falso en
   cada conexión y desconexión. Se registra el evento `plc_write_enabled`.
3. `write_enabled` del puente (se mueve junto con la anterior).
4. `allow_writes` del adaptador (segunda barrera: aunque algo llamase a `write` directamente, un
   adaptador sin permiso lo rechaza).

Además: una medida mala nunca reutiliza el valor anterior (escribe `bad_raw` o no escribe), y la
contraseña de OPC UA no está en ningún fichero del proyecto (ver «Contraseñas OPC UA»).

## Contraseñas OPC UA

- Se escriben en la pantalla «Conexión PLC» y se guardan en el almacén de credenciales del sistema
  (`keyring`: Administrador de credenciales de Windows; Secret Service/KWallet en Linux), con el
  servicio `IndustrialTwin OPC UA` y la clave `usuario@url`. Cada servidor y usuario tiene la suya.
- API: `GET /plc/credentials/opcua?url=…&username=…` → `{"stored": bool}`; `PUT` con
  `{url, username, password}` la guarda o cambia; `DELETE` con la misma consulta la borra. La
  contraseña nunca sale por la API ni aparece en `plc.json` ni en el estado.
- Al conectar: primero la guardada para (url, usuario); si no hay, `password_env`, que solo admite
  nombres `ITWIN_OPCUA_*` (antes cualquier variable: permitía enviar secretos del entorno a un
  servidor arbitrario). Sin ninguna de las dos → `missing_credentials`.
- Sin almacén del sistema (p. ej. Linux sin Secret Service) → `credential_store_unavailable` (503);
  `ITWIN_CREDENTIAL_STORE=memory` la guarda solo mientras la app está abierta.
- Con la política `None` la contraseña viaja sin cifrar (la pantalla lo avisa). Para cifrar el
  canal, elige una política con certificados: ver `docs/29-seguridad-opcua-certificados.md`.

## Enlace en hilo y pérdida de comunicación

- El simulador **no espera a la red**: `PlcLink` sondea con `poll_s` en su hilo; `read_commands()`
  devuelve la última lectura completa y `write_feedback()` deja las medidas en un buzón (gana la
  última). Probado con un PLC lentísimo: el lado del runner responde en <100 ms.
- Un fallo de enlace (`PlcCommError`) corta ese transporte durante el resto de la pasada (no se
  espera un timeout por señal); un fallo de dirección o de nodo solo afecta a esa señal.
- Una lectura más vieja que `stale_after_s` cuenta como pérdida: nunca se sirven órdenes viejas
  como actuales.
- Reconexión: la primera tras una caída es inmediata; si falla, se espera `reconnect_s` entre
  intentos (sin tocar la red mientras tanto).
- Política `on_comm_loss` (configurable):
  - `hold` (por defecto): el twin mantiene las últimas órdenes; el PLC real sigue mandando.
  - `safe_state`: se trata como pérdida de alimentación de actuadores (válvulas a fallo seguro,
    motores y compresores paran de golpe y **no rearrancan solos** al volver: hay que soltar y
    volver a dar la marcha). Desconectar durante una pérdida restaura la alimentación.
- Eventos: `plc_comm_lost` / `plc_comm_restored` (una vez por transición y transporte);
  `stats.plc_comm_lost` en `/simulation`.

## API `/api/v1/plc`

| Método y ruta | Función |
|---|---|
| `GET /plc` | Estado: conectado, escritura, estado del enlace por transporte, `mapping_changed`, librerías |
| `GET /plc/config`, `PUT /plc/config` | Configuración (el `PUT` exige estar desconectado: `plc_connected`) |
| `POST /plc/connect` | Conecta; devuelve `first_connection_errors` por transporte |
| `POST /plc/disconnect` | Desconecta y veta la escritura |
| `PUT /plc/write-enabled` | Permite o veta escribir en esta sesión |

Códigos de error de conexión: `plc_already_connected` (409), `plc_not_connected` (409),
`mapping_invalid`, `no_mapping`, `transport_not_configured`, `adapter_unavailable`,
`missing_credentials`, `password_env_not_allowed` (422), `credential_store_unavailable` (503).

Un fallo en la **primera** conexión (host caído) no aborta: el enlace queda acoplado y reintenta; el
estado muestra `last_error` y `comm_lost`. Los errores de configuración sí abortan. Si cambias el
mapping estando conectado, `mapping_changed` avisa de que hay que reconectar para aplicarlo.

### Configuración (`plc.json`)

```json
{
  "s7":    {"host": "192.168.0.10", "rack": 0, "slot": 1, "port": 102},
  "opcua": {"url": "opc.tcp://192.168.0.10:4840", "username": "twin", "password_env": "ITWIN_OPCUA_PW"},
  "timeout_s": 2.0, "reconnect_s": 2.0, "poll_s": 0.05, "stale_after_s": 1.0,
  "on_comm_loss": "hold"
}
```

Los valores de `rack`, `slot` y puertos son de ejemplo: **los define el usuario**.

## Requisitos del lado del PLC (a comprobar en TIA Portal)

Habituales para S7comm con un S7-1200/1500; no se han podido verificar con hardware real:

- Permitir el acceso PUT/GET de un interlocutor remoto en la protección de la CPU.
- Los DB a los que se accede, sin «acceso optimizado al bloque».
- Marcas (`M`) y DB direccionados por byte como en el mapping.
- OPC UA: servidor habilitado en la CPU y NodeId de cada variable en el mapping (`ns=…;s=…`).
- OPC UA, NodeId por URI de espacio de nombres: el índice `ns=<n>` lo asigna el servidor y puede
  cambiar entre arranques o entre servidores; la URI es estable. El mapping admite
  `nsu=<uri>;s=<nombre>` (p. ej. `nsu=urn:industrial-twin:process;s=Tank01.Level`): el adaptador
  consulta el índice al conectar, lo recuerda por conexión y lo descarta al desconectar. Una URI
  que el servidor no tiene, o un `nsu=` mal formado, falla solo esa señal (no corta el enlace).
  Los `ns=<n>` siguen funcionando.

## Sondeo de solo lectura (`app.plc.probe`)

Antes de conectar el gemelo a un PLC real conviene comprobar el enlace con una herramienta que
**no escribe nunca** (adaptadores con escritura vetada; no llama a `write`):

```
cd backend
python -m app.plc.probe s7 --host <ip> --rack <r> --slot <s> --read M:0:INT --read DB1:4:REAL --read M:10.3:BOOL
python -m app.plc.probe opcua --url opc.tcp://<ip>:<puerto> --node "nsu=<uri>;s=<nombre>" [--username U --password-env VARIABLE]
```

- `--read ÁREA:OFFSET[.BIT]:TIPO` con área `M` o `DB<n>`; tipos de `PLC_TYPES`; BOOL exige bit.
- Host, rack, slot, DB y offsets los pone el usuario: la herramienta no trae valores por defecto
  de ninguna instalación (solo rack 0, slot 1 y puerto 102 como valores habituales del protocolo).
- Salida: `OK` / `FALLO` por lectura. Código 0 = todo bien; 1 = fallo de conexión o de alguna
  lectura; 2 = argumentos o librería opcional ausente.
- La contraseña OPC UA solo se lee de la variable de entorno indicada, nunca de la línea de órdenes.

Orden recomendado con un S7-1500: 1) PUT/GET habilitado y DB sin acceso optimizado (arriba);
2) sondeo de una marca; 3) sondeo de los DB del mapping; 4) conectar desde la pantalla «Conexión
PLC» con la escritura vetada; 5) solo con autorización explícita, habilitar la escritura.

## Qué se ha verificado y qué no

Verificado automáticamente (suite completa, ruff y mypy limpios):

- Adaptador S7 contra el servidor S7 de software de python-snap7: lectura y escritura de marcas y
  DB, errores de rango sin romper el enlace, escritura vetada, reconexión con espera.
- Adaptador OPC UA contra un servidor asyncua local: tipos bool/int/float/double, nodo inexistente,
  nodo de solo lectura, servidor que desaparece sin colgarse, escritura con el tipo real del nodo.
- API y gestor con adaptadores simulados; y **de punta a punta con ambos servidores reales a la
  vez** (órdenes por S7comm, realimentación por OPC UA).

**No verificado**: S7-1500 real, OpenPLC (S7comm u OPC UA), seguridad OPC UA con cifrado contra
un servidor que no sea asyncua (verificada contra asyncua con Basic256Sha256, ver doc 29),
suscripciones OPC UA (se sondea).

## Pendiente

- **Prueba de laboratorio (pendiente):** probar contra el laboratorio Docker (OpenPLC Runtime v4,
  pasarela OPC UA con namespace `urn:industrial-twin:process`) y contra el S7-1500 real; ajustar
  tiempos con medidas. Requiere el `infra/` del laboratorio, que aún no está en este repositorio.
- OPC UA con suscripciones en lugar de sondeo; autenticación de usuario por certificado X.509.
- Aplicar un cambio de mapping sin reconectar (hoy: reconectar).
