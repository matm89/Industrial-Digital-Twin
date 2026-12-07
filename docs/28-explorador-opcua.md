# 28 · Explorador OPC UA y validación de NodeId

## Problema

Con un NodeId incompleto en el mapping (`03_XV_101_open` en vez de `ns=3;s=03_XV_101_open`),
asyncua fallaba al interpretar el texto (`Error parsing string ...`) y el adaptador lo trataba
como fallo de comunicación: todo el transporte quedaba «sin enlace».

## Decisiones

- **Formato validado sin asyncua** (`app/mapping/nodeid.py`): `[ns=<n>;]<i|s|g|b>=<id>` o
  `nsu=<uri>;<i|s|g|b>=<id>`. `validate_mapping` da el error `invalid_node_id`, así que guardar el
  mapping o conectar se rechaza con un mensaje que incluye el formato correcto. El frontend tiene
  una copia (`src/nodeid.ts`) solo para avisar mientras se escribe; el backend manda.
- **Un NodeId mal escrito es error de la señal, no del enlace** (`OpcUaNodes._resolve` y
  `UaStringParsingError` en `_translate`).
- **Explorador con sesión propia** (`app/plc/opcua_explorer.py`): usa la configuración OPC UA y la
  contraseña guardada, pero no el enlace del gemelo. Funciona antes de conectar y con el mapping
  aún con errores, que es justo cuando hace falta. La sesión se reutiliza mientras no cambie la
  configuración. Solo lee: `browse` (hijos con clase, DataType y valor, en pocas peticiones) e
  `inspect` (clase, tipo y valor de varios NodeId).
- **Compatibilidad de tipos** (`OPCUA_PLC_TYPES`): Boolean→BOOL, Byte→BYTE, UInt16→UINT/WORD,
  Int16→INT, UInt32→UDINT/DWORD, Int32→DINT, Float/Double→REAL. Es como el S7-1500 expone sus
  tipos. Tipos sin equivalente (String, Int64…) no se pueden enlazar.
- **Enlazar** construye el mapping en el frontend y lo guarda con la API de mapping existente
  (`PUT /mapping/signals/{id}`), que lo valida. Si la señal ya tenía mapping se conservan tag,
  escalado, entrada analógica, polaridad y permiso de escritura; si falta algo (p. ej. escalado
  de una señal REAL en un INT) el backend lo rechaza y se termina en «Mapping PLC».

## API

- `GET /api/v1/plc/opcua/browse[?node_id=...]`: hijos del nodo (por defecto, `Objects`).
- `GET /api/v1/plc/opcua/check`: estado de cada señal OPC UA del mapping: `ok`,
  `invalid_format`, `not_found`, `not_variable` o `type_mismatch`.

Errores: `opcua_not_configured` (422), `opcua_node_error` (422), `opcua_unreachable` (502),
`missing_credentials` (422), `adapter_unavailable` (422).

## Límites

- Hasta 2000 hijos por nodo.
- Un nodo sin hijos se despliega igual si es Object o una variable de tipo no escalar; muestra
  la lista vacía.
- Si el mapping cambia con el gemelo conectado, el enlace sigue con el mapping anterior hasta
  reconectar (como antes).
