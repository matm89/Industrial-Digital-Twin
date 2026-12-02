# 13 · Catálogo de tipos, plantillas y señales

## Decisión (ADR-002)
La planta se describe con tres niveles:

1. **Tipo (código):** clase Pydantic con física, protecciones y señales (`WaterTank`, `GasTank`, `Valve`; próximos: `Motor`, `Compressor`, sensores digitales). Registrado en `app/domain/catalog.py` (`COMPONENT_CLASSES`) y en la unión `Component`. Un test exige que ambos coincidan.
2. **Plantilla (datos):** parámetros reutilizables (`app/domain/templates.py`). Hay una librería integrada de solo lectura (valores de **ejemplo**, no de la planta real) y plantillas propias creadas por API (en memoria por ahora).
   Las plantillas no llevan fluido ni tamaño en el nombre: la válvula pide el **fluido**, el compresor y el depósito de gas piden el **gas** (aire/H2) y el depósito de gas además el **volumen**, todo al añadirlos (`overrides` de `from-template`); el resto se ajusta luego en Parámetros. Plantillas (6): válvula on/off, válvula proporcional, motor (fijo o variador con `variable_speed`), compresor, depósito de agua y depósito de gas.
3. **Instancia (planta):** `POST /plant/components/from-template` con `template_id`, `id`, `name` opcional y `overrides`. `kind` e `id` no se pueden sobrescribir. El resultado se valida igual que un componente creado a mano.

## Señales declaradas
Cada tipo declara sus señales (`signal_specs()`); la instancia las genera como `<id>.<sufijo>`. Dirección vista desde el PLC: `command` (PLC→gemelo) y `feedback` (gemelo→PLC). Sin direcciones, polaridad ni escalados: eso es del mapping.

| Tipo | Señales |
|---|---|
| `water_tank` | `lsll`, `lsl`, `lsh`, `lshh` (feedback, bool) |
| `gas_tank` | `psl`, `psh` (feedback, bool) |
| `valve` on/off (`actuation=on_off`) | `open_cmd` (command, bool), `zso`, `zsc` (feedback, bool) |
| `valve` proporcional (`actuation=proportional`) | `position_sp` (command, real, 0..1), `zso`, `zsc` |
| `motor` | `run_cmd` (command, bool), `speed_sp` (command, real, solo con variador), `run_fb`, `fault` (feedback, bool) |
| `compressor` | `run_cmd`, `rearm_cmd` (solo con `has_rearm`), `reset_cmd` (command, bool), `run_fb`, `fault`, `alarm` (feedback, bool) |

Los sensores analógicos aportan una señal `feedback` real con su unidad. `GET /plant/signals` lista todas: es la base de la tabla de mapping (`06-plc-mapping`).

## Puertos
Todos los tipos con fluido tienen `inlet` y `outlet`. Los depósitos (`multi_port`) admiten varias conexiones por puerto; el resto, una. `GET /catalog/component-types` lo indica en `multi_port`. Un motor no tiene puertos (`unknown_port` si se conecta).

## Endpoints nuevos (`/api/v1`)
- `GET /catalog/component-types` · tipos con JSON schema y puertos.
- `GET /catalog/templates?kind=` · `GET /catalog/templates/{id}` · `POST /catalog/templates` · `DELETE /catalog/templates/{id}` (las integradas devuelven 409 `template_builtin`).
- `POST /plant/components/from-template` · errores: `template_not_found` (404), `component_exists` (409), `override_not_allowed` / `validation_error` (422).
- `GET /plant/signals`.

## Cómo añadir un tipo nuevo
Clase en `components.py` (con `label`, `summary`, `signal_specs`) → añadir a `Component` → registrar en `COMPONENT_CLASSES` → plantillas de ejemplo → tests.

## Pendiente
Persistencia de plantillas propias (JSON) y el adaptador S7comm a marcas (MB) con OpenPLC/OPC UA como entorno de pruebas.
