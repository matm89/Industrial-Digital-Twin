# 24 — Tipo de señal analógica, perfiles de PLC y averías digitales (v0.13.0)

Desde la v0.13.0, cada entrada analógica tiene un tipo de señal (4-20 mA o 0-10 V) que cambia lo
que ve el PLC cuando falla la línea. Además, el valor que llega al PLC en caso de fallo se configura
por PLC mediante perfiles del mapping. Los interruptores (presostatos y flujostatos) pueden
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

## Perfiles de entrada analógica (mapping)

Cada PLC ve las entradas analógicas a su manera: el S7-1500 usa 0…27648; otros PLC usan 0…65535 o
un REAL en unidades de ingeniería por OPC UA. Por eso el perfil vive en el mapping, no en el sensor.

```json
{
  "id": "s7-1500-ai",
  "name": "S7-1500 entrada analógica",
  "plc_type": "INT",
  "raw_min": 0,
  "raw_max": 27648,
  "open_circuit_raw": 32767,
  "short_circuit_raw": 32767
}
```

- `MappingSet.analog_profiles` guarda los perfiles. Un mapping nuevo trae el de S7-1500 como
  **ejemplo editable**. Sus valores de fallo (7FFFh) dependen del módulo y de si el diagnóstico
  está activado, así que hay que comprobarlos contra el módulo real.
- Una señal con `analog_profile` no lleva `scaling`: el puente construye el escalado
  `range_min…range_max` (SI del sensor) ↔ `raw_min…raw_max`. Si se cambia el perfil, cambian todas
  las señales que lo usan.
- Valor escrito con medida mala:
  1. el `bad_raw` de la señal, si existe;
  2. si no, `open_circuit_raw` o `short_circuit_raw` del perfil, según el fallo de línea;
  3. si no hay ninguno, no se escribe (`bad_quality`).
- Con 0-10 V el perfil no interviene en los fallos: la medida es buena y se escribe el crudo de
  `range_min`.
- Validación:
  - Errores de modelo, que la API devuelve como 422 `mapping_invalid`:
    - ids de perfil duplicados;
    - un perfil inexistente;
    - un `plc_type` del mapping distinto del del perfil;
    - un perfil junto a `scaling`;
    - un perfil en BOOL;
    - crudo o valores de fallo fuera del rango del tipo.
  - Contra la planta: `profile_needs_analog_sensor` (solo se aplica a sensores analógicos).
- Las señales de sensores analógicos (`GET /plant/signals`) exponen `range_min`, `range_max` y
  `electrical_signal`, para que el FE y el puente sepan la escala.

API (`/api/v1/mapping`):

| Método | Ruta | Respuesta |
|---|---|---|
| `PUT` | `/analog-profiles/{id}` | Crea o cambia el perfil y revalida el mapping |
| `DELETE` | `/analog-profiles/{id}` | 204 si se borra; 404 si no existe; 409 `profile_in_use` si alguna señal lo usa |

## Entradas digitales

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
- Comprobar los valores de fallo del perfil S7-1500 contra el módulo real (PLCSIM Advanced no simula
  la rotura de hilo).
