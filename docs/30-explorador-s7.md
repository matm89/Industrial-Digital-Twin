# 30 · Explorador S7 (variables importadas de TIA Portal)

## Problema

El Explorador OPC UA navega el servidor y enlaza nodos con señales. Con S7comm no se puede hacer
lo mismo: PUT/GET solo lee y escribe bytes por área, DB y offset; el PLC no responde con los
nombres ni con la estructura de sus variables. Escribir a mano DB, byte y bit de cada señal es
lento y propenso a errores (un BOOL desplazado, un offset tras un UDT…).

## Decisión

La definición de las variables sale de **TIA Portal**, que es donde está la verdad:

- **Fuente de bloques** (`.db`, `.udt`, `.scl`; «Generar fuente a partir de bloques», mejor con
  «Incluir todos los bloques dependientes»). Se interpretan `TYPE … END_TYPE` y
  `DATA_BLOCK … END_DATA_BLOCK` (STRUCT, ARRAY de una o varias dimensiones, STRUCT anidados,
  UDT, STRING[n], tipos elementales). Las DB de instancia de FB no se resuelven (aviso).
- **Tabla de variables PLC** exportada a `.xlsx` (sin dependencias nuevas: se lee el XML del
  fichero con la biblioteca estándar) o `.csv`/`.txt` con columnas Name, Data Type y Logical
  Address (inglés, como exporta TIA, o español/alemán). La dirección puede ser de DB
  (`%DB5.DBD4`), así sirve también para listas hechas a mano.

Los offsets de las DB se **calculan** con las reglas de acceso estándar del S7-1500: BOOL por
bits; BYTE/CHAR/USINT/SINT en el byte siguiente; el resto de elementales, STRING, STRUCT, ARRAY y
UDT empiezan en byte par; STRUCT y ARRAY ocupan un número par de bytes. Son las mismas que la
columna «Offset» de TIA tras compilar una DB no optimizada.

- Una DB con `S7_Optimized_Access := 'TRUE'` se importa sin direcciones y con aviso: S7comm no
  puede leerla. Hay que desmarcar «Acceso optimizado al bloque» (o usar OPC UA / PLCSIM).
- La fuente de TIA **no incluye el número de DB**: el usuario lo indica una vez por DB en la
  tabla de bloques. Se conserva al reimportar el mismo bloque. `DATA_BLOCK DB 10` sí lo trae.
- Las entradas y salidas (`%I`, `%Q`) se muestran pero no se enlazan: el mapping S7 solo admite
  marcas (M) y DB.
- Lo importado se guarda en `s7_symbols.json` (directorio de datos). Reimportar un fichero
  sustituye lo que vino de él; una DB con el mismo nombre sustituye a la anterior.

**Enlazar** construye el mapping en el frontend (área, DB, byte, bit y el tipo de PLC equivalente;
`plc_tag` = nombre TIA si estaba vacío) y lo guarda con `PUT /mapping/signals/{id}`, que lo valida.
Igual que en OPC UA se conservan escalado, entrada analógica, polaridad y permiso de escritura.

Equivalencia de tipos TIA → mapping: Bool→BOOL, Byte/USInt→BYTE, Word→WORD/UINT,
UInt→UINT/WORD, Int→INT, DWord→DWORD/UDINT, UDInt→UDINT/DWORD, DInt→DINT, Real→REAL. El resto
(String, LReal, Time, SInt, Char…) se muestra pero no se enlaza.

**Comprobar mapping** revisa cada señal S7 del mapping:

| Estado | Significado |
|---|---|
| `ok` | Hay una variable importada en esa dirección y su tipo encaja |
| `not_in_import` | Ninguna variable importada en esa dirección (aviso: puede faltar importar) |
| `type_mismatch` | La variable importada es de otro tipo |
| `optimized_db` | La DB importada con ese número es optimizada |
| `read_error` | El PLC no deja leer la dirección (DB inexistente, más corta, PUT/GET…) |

Si hay conexión S7 configurada lee además cada dirección con su tamaño, con una conexión propia
de solo lectura (no hace falta conectar el gemelo; el adaptador nunca escribe) y muestra el valor.
Los códigos de retorno de S7comm se explican en términos de TIA (0x05 fuera de rango, 0x0A objeto
inexistente, 0x03 acceso denegado → activar PUT/GET). Sin conexión configurada o con el PLC caído
compara solo con lo importado y lo dice.

## API

- `GET /api/v1/plc/s7/symbols`: bloques, variables (con dirección, tipos de PLC, si se puede
  enlazar y por qué no), avisos y ficheros.
- `POST /api/v1/plc/s7/symbols/import` `{files: [{name, content_base64}]}`: hasta 50 ficheros y
  10 MB en total. Los tipos de una fuente sirven para las DB de otra del mismo envío.
- `PUT /api/v1/plc/s7/symbols/block-number` `{name, number}`: número de una DB (409 si ya lo usa
  otra).
- `DELETE /api/v1/plc/s7/symbols[?source=fichero]`: borra todo o lo de un fichero.
- `GET /api/v1/plc/s7/check`: `{plc, plc_message, items[]}`; `plc` es `read`, `not_configured`,
  `unreachable` o `unavailable`.

Errores: `s7_import_invalid` (422), `s7_import_too_large` (422), `s7_block_not_found` (404),
`s7_block_number_in_use` (409).

## Límites

- Constantes en límites de array (`Array[0.."N"]`) no se resuelven: error con el nombre.
- Hasta 20 000 variables y 100 000 elementos por array.
- No se leen valores en el árbol, solo en «Comprobar mapping».
- Si la DB cambia en TIA hay que reimportarla: el gemelo no puede detectar el cambio por S7comm.
