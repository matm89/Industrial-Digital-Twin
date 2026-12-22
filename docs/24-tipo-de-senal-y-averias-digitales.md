# 24 — Entradas analógicas (señal, crudo y fallos) y averías digitales (v0.13.0–v0.15.0)

Desde la v0.13.0, cada entrada analógica tiene un tipo de señal (4-20 mA o 0-10 V) que cambia lo
que ve el PLC cuando falla la línea. Desde la v0.15.0, las entradas son elementos propios de la
lista de Equipos y cada una lleva su crudo y sus valores de fallo. Los interruptores (presostatos y flujostatos) pueden
averiarse quedándose bloqueados.

## Entrada analógica: `signal`

| Campo | Valores | Por defecto |
|---|---|---|
| `signal` | `4-20mA`, `0-10V` | `4-20mA` |

La lectura (`SensorReading`) añade `electrical` y `electrical_unit`, que valen 4…20 mA o 0…10 V
proporcionales a `range_min…range_max`. El valor simulado y las curvas también mueven la señal
eléctrica.

| Fallo de línea | 4-20 mA | 0-10 V |
|---|---|---|
| Hilo roto | 0 mA; lectura **mala**, sin valor | 0 V; lectura **buena** con valor `range_min` (`line_open_undetected`) |
| Cortocircuito | 24 mA (por encima del desbordamiento de 22,8 mA); lectura **mala** | 0 V; lectura **buena** con valor `range_min` (`line_short_undetected`) |
| Intermitente | Igual que el hilo roto durante la fracción abierta | Igual que el hilo roto durante la fracción abierta |

Así se prueba en el PLC la diferencia real: un lazo 4-20 mA detecta la rotura y uno 0-10 V la confunde
con un 0 de proceso. La interfaz conserva el diagnóstico (`line_state`, `diagnostic`) aunque el PLC
lea un valor bueno.

`StepResult.line_faults` contiene las medidas malas por la línea (`open_circuit` o `short_circuit`).
El runner se las pasa al puente (`write_feedback(values, line_faults)`) para que elija el valor de
fallo.

## Entradas analógicas de planta en Equipos (v0.15.0–v0.16.0)

Hay dos tipos de sensor:

- **Sensores de los equipos** (con `target`). Miden el proceso simulado de un depósito, una
  válvula o un compresor. Se gestionan en la pestaña Sensores de ese equipo. Las protecciones
  propias del equipo (paro por sobrepresión, disparos del compresor) son parámetros del equipo.
- **Entradas analógicas de planta** (sin `target`). Son un componente en sí: tienen su propio
  valor de proceso simulado, fijo (`mode=simulated`) o con curva (`mode=curve`). El PLC las lee
  para su lógica, por ejemplo para abrir una válvula según ese valor.
  - Aparecen en la lista de Equipos con el tipo «Entrada analógica».
  - Se crean como los demás componentes: «+» → plantilla «Entrada analógica» → ID, Tipo
    (presión, caudal, nivel…) y Nombre. `POST /api/v1/plant/analog-inputs` (`{id, kind, name?}`)
    la crea con la escala inicial del tipo (`KindInfo.default_range`; p. ej. PT 0…10 bar) en modo
    `simulated` con el valor en el inicio de escala. Los parámetros del tipo elegido (señal, escala,
    valor o curva, fallos) se ajustan después en su ficha. El tipo no se cambia una vez creada.
  - Errores del alta: 409 `sensor_exists` o `component_exists` si el id ya se usa; 422
    `not_a_plant_input` para `UT`; 422 `unknown_kind`.
  - `GET /plant/sensor-kinds` indica `plant_input` y `default_range` de cada tipo.
  - Su señal aparece en Mapping PLC en cuanto se crean.

Reglas del modelo para una entrada sin `target`:
- `mode` debe ser `simulated` o `curve`; `process` se rechaza, también al forzar en caliente (422);
- no admite `source_variable` ni `port`;
- `UT` no admite entrada sin `target`, porque necesita la altura del depósito;
- no genera los avisos `sensor_simulated`/`sensor_curve`, porque para ella es lo normal.

La ficha de una entrada tiene estas pestañas:

| Pestaña | Contenido |
|---|---|
| Parámetros | Tipo, señal y escala (sin `tag`: el ID hace de tag de instrumento) |
| PLC | Dirección, crudo y valores de fallo |
| Simulación | Modo, valor simulado, curva y fallos |
| Señales | La señal que va al PLC |

En el dominio siguen siendo `plant.sensors`: la lista de Equipos es solo una vista.

### Crudo y valores de fallo de cada entrada: `analog_input`

En la v0.15.0 se quitaron los perfiles compartidos de la v0.13.0. Ahora cada entrada lleva sus
propios valores en el mapping de su señal:

```json
{
  "signal_id": "03-LT-101", "transport": "s7", "direction": "twin_to_plc", "plc_type": "INT",
  "area": "M", "byte_offset": 10,
  "analog_input": {"raw_min": 0, "raw_max": 27648, "open_circuit_raw": 32767, "short_circuit_raw": 32767}
}
```

- En las entradas de planta se editan en Equipos → entrada → PLC; Mapping PLC solo los muestra
  y allí se edita la dirección. En los sensores de un equipo se editan en Mapping PLC.
  Los valores se guardan en el mapping (CLAUDE.md: los escalados salen del mapping configurable).
- La escala SI (`range_min…range_max`) se toma siempre de la entrada y no se copia en el mapping.
  Si cambia la escala, el escalado la sigue.
- El botón «Valores típicos S7-1500» rellena 0…27648 y 32767. Solo se aplica si se pulsa.
  Hay que comprobarlo contra el módulo real: depende del módulo y de si el diagnóstico está
  activado.
- Valor escrito con medida mala:
  1. el `bad_raw` de la señal, si existe;
  2. si no, `open_circuit_raw` o `short_circuit_raw`, según el fallo de línea;
  3. si no hay ninguno, no se escribe (`bad_quality`).
- Con 0-10 V la medida es buena y se escribe el crudo de `range_min`.
- Validación:
  - errores de modelo (422 `mapping_invalid`): `analog_input` junto a `scaling`, en BOOL, crudo
    igual en mínimo y máximo, o valores fuera del rango del tipo;
  - contra la planta: `analog_input_needs_sensor` (solo para entradas analógicas).
- Las señales de las entradas (`GET /plant/signals`) exponen `range_min`, `range_max` y
  `electrical_signal`.
- Al borrar una entrada desde Equipos también se quita su mapping.

## Entradas digitales

### Entradas digitales de planta

Como las analógicas, no tienen `target`: son un componente en sí, con su propio estado. Aparecen en
la lista de Equipos con el tipo «Entrada digital» y se crean con «+» → «Entrada digital» → ID, tipo y
nombre (`POST /api/v1/plant/digital-inputs`, `{id, kind?, name?}`; `kind` es `DI` por defecto).

| Tipo | Uso | Contacto por defecto |
|---|---|---|
| `DI` | genérica: permiso externo, contacto de puerta, confirmación… | NA |
| `PB` / `SS` | pulsador / selector | NA |
| `ES` | seta de emergencia | NC |

El bit que lee el PLC sale de `initial_state` pasado por el contacto NA/NC y el fallo de línea. En
marcha se cambia forzando la entrada (`PUT /simulation/forcings/digital/{id}`). Los interruptores de
proceso (`PSH`, `LSL`…) no se admiten aquí: necesitan medir un equipo.

### Flujostatos y presostatos

| Tipo | Objetivo | Variable vigilada |
|---|---|---|
| `FSH` (alto caudal) | válvula o conexión | agua: `flow` (m³/s); gas H2/aire: `mass_flow` (kg/s) |
| `FSL` (bajo caudal) | válvula o conexión | igual que `FSH` |
| `PSH`/`PSL` | depósito de gas, compresor y, desde esta versión, depósito de agua | presión; en agua, manométrica en el fondo |

En los flujostatos, el umbral debe ser mayor que 0. El contacto NA/NC (`contact`) se elige como en el
resto de interruptores.

### Avería de bloqueo: `fault`

| Valor | Comportamiento |
|---|---|
| `none` | Normal |
| `stuck_inactive` | Llega la condición y el interruptor no conmuta: sigue en reposo |
| `stuck_active` | El interruptor se queda disparado aunque la condición desaparezca |

Cadena de señal: proceso → condición con histéresis → **avería** → forzado → contacto NA/NC → línea → bit
del PLC.

- La histéresis sigue al proceso mientras dura la avería. Al repararla, el interruptor vuelve al
  estado real.
- El forzado manda sobre la avería, como el valor simulado en los analógicos. La línea rota o en
  cortocircuito manda sobre todo.
- `DigitalReading` añade `process_condition` (la condición real) y `fault`. La pantalla de
  Simulación muestra «proceso → bit PLC».
- Los elementos de operador también admiten la avería (p. ej. un pulsador que no conmuta).
- En caliente: `PUT /simulation/forcings/digital/{id}` con `{"fault": "stuck_inactive"}`.
  `POST /simulation/forcings/clear` la quita. Una avería guardada en la planta genera el aviso
  `digital_fault_active`.
- Una conexión con sensores digitales no se puede borrar (409 `connection_in_use`).

## Pendiente

- Rango extendido de 4-20 mA (NAMUR NE43, 3,8…20,5 mA) antes de saturar.
- Retardo configurable de conmutación en los interruptores.
- Comprobar los valores típicos S7-1500 (rotura y cortocircuito) contra el módulo real (PLCSIM Advanced no simula
  la rotura de hilo).
