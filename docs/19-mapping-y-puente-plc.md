# 19 — Mapping de señales y puente con la memoria del PLC

## Principios (de `06-plc-mapping.md` y `CLAUDE.md`)

- Una señal interna no conoce direcciones PLC: el mapping es **configuración del usuario**, sin
  direcciones, tipos ni escalados por defecto.
- Unidades SI en el gemelo; la conversión al valor crudo del PLC vive en el mapping.
- Sin escrituras al PLC por defecto.

## Modelo (`app/mapping/models.py`)

`SignalMapping` por señal: `signal_id`, `transport` (`s7` | `opcua`), `direction`, `plc_type`,
`enabled`, `access`, `plc_tag`, `engineering_unit`, dirección y conversión.

| Campo | Significado |
|---|---|
| `direction` | `plc_to_twin` (órdenes, señales `command`) · `twin_to_plc` (medidas, señales `feedback`) |
| S7 | `area` `M` (marcas MB/MW/MD) o `DB`; `db_number` (solo DB); `byte_offset`; `bit_offset` (solo BOOL) |
| OPC UA | `node_id` |
| `plc_type` | BOOL, BYTE, WORD, DWORD, INT, UINT, DINT, UDINT, REAL (S7 big-endian) |
| `scaling` | lineal `si_min/si_max ↔ raw_min/raw_max`, con `clamp` (satura) o extrapola |
| `invert` | BOOL: polaridad invertida (NA/NC) |
| `access` | `read_only` (por defecto) · `write_allowed` (autoriza al gemelo a escribir esa señal) |
| `bad_raw` | crudo a escribir si la medida es mala (línea abierta…); sin él no se escribe nada |

`MappingSet` agrupa los mappings y el almacén (`MappingStore`) le asigna una **revisión** y una
**huella** (sha256 de 12 hex del contenido) para registrar qué mapping se usó en cada sesión.
Persistencia en `mapping.json` dentro de `ITWIN_DATA_DIR`.

## Validación (`validate_mapping`)

Errores: `unknown_signal`, `duplicate_signal_mapping`, `direction_mismatch`, `type_mismatch`
(bool ↔ BOOL), `missing_scaling` (real en tipo entero), `duplicate_node_id`, `address_overlap`
(mismos bytes en la misma área/DB, también entre sentidos; dos BOOL del mismo byte solo chocan
en el mismo bit) y `byte_shared_between_directions` (un byte con bits de ambos sentidos: el
gemelo escribe el byte entero y podría pisar los bits del PLC; reservar bytes por sentido).
Avisos: `unmapped_signal`, `mapping_disabled`, `useless_write_access`.
Los mappings deshabilitados no participan en los solapes.

## Codec (`app/mapping/codec.py`)

Big-endian S7. Enteros: redondeo al más próximo y **error** fuera de rango; REAL: rechaza
NaN/Inf tanto al escribir como al leer. El escalado satura (o extrapola) y avisa de saturación.
Probado con límites, rango invertido y ida y vuelta.

## Puente (`app/plc/`)

- `PlcMemory` (contrato): `read(area, db, start, size)` / `write(...)`. Lo implementará el
  adaptador S7comm (python-snap7) a marcas y DB; `InMemoryPlc` es la versión simulada.
- `MappingBridge(mapping, signals, memory, write_enabled=False)`; rechaza un mapping inválido.
  - `read_commands()` → órdenes en SI para el motor (con polaridad y escalado); un fallo de
    lectura omite la señal y se informa; saturación del crudo se avisa (`raw_out_of_range`).
  - `write_feedback(valores)` → escribe medidas. **Dos permisos**: `write_enabled` del puente y
    `access="write_allowed"` del mapping. Una medida mala nunca reutiliza el valor anterior.
  - BOOL: lectura-modificación-escritura del byte conservando los demás bits.
- El puente solo trata el transporte `s7`; OPC UA tendrá su propio adaptador.

## API (`/api/v1/mapping`)

`GET` (con `revision` y `digest`), `PUT` (reemplazo total validado), `GET /validate`,
`GET /unmapped`, `GET /plc-types`, `PUT|DELETE /signals/{signal_id}`. Un mapping con errores
se rechaza (`422 mapping_invalid`) y no cambia la revisión.

## Entradas analógicas (v0.15.0)

`SignalMapping.analog_input`: crudo de la escala y valores de rotura/cortocircuito de cada entrada;
la escala SI sale de la entrada. Se edita desde Equipos. Detalle en
`docs/24-tipo-de-senal-y-averias-digitales.md`.

## Pendiente

- Adaptador S7comm real (python-snap7) y OPC UA (asyncua); estado `connected/degraded/…`,
  timeouts y reconexión (doc 05).
- Runner en tiempo real que una motor ↔ puente (leer órdenes, `step`, escribir medidas).
- Heartbeat y DB de diagnóstico.
