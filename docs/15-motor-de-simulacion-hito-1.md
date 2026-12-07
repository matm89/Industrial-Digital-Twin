# 15 · Motor de simulación — hito 1

Código en `backend/app/sim/` (motor y topología) y `backend/app/domain/flows.py` (relaciones de caudal). Núcleo síncrono: sin FastAPI, protocolos ni `asyncio`. El PLC conserva control y enclavamientos.

## Alcance
Depósitos de agua, depósitos de gas (aire/H2), válvulas, sensores analógicos y digitales. Los motores y compresores se añadieron en el hito 2 (ver `16-motor-de-simulacion-hito-2.md`).

## Contrato
```python
engine = SimulationEngine(EngineConfig(seed=0, max_dt_s=1.0, max_substep_s=0.05))
engine.load_model(plant)        # valida; ModelError(code, details) si no se puede simular
engine.start(); engine.pause(); engine.resume(); engine.reset()
result = engine.step(dt_s, {"v1.open_cmd": True, "pb_marcha": True})
engine.get_state()              # SimSnapshot (pydantic, serializable)
engine.measurements             # MeasurementBank: forzados, curvas, fallos de línea (analógicos)
engine.digital                  # DigitalBank: forzados, fallos de línea, pulsadores
engine.set_actuator_supply(False)   # pérdida de energía/aire → fallo seguro de las válvulas
```
Estados: `unloaded → idle → running ⇄ paused`, `faulted` (valor no finito; `reset()` recupera).

**Entradas (`inputs`)**: ids de señal `command` (`<válvula>.open_cmd` bool, `<válvula>.position_sp` real) y ids de elementos de operador (bool). Las órdenes **persisten** entre pasos; las desconocidas, las de tipo incorrecto, los NaN y las señales `feedback` se rechazan sin efectos secundarios.

**Salida (`StepResult`)**: `signals` (todas las `feedback`: finales de carrera, interruptores de nivel/presión, sensores analógicos y digitales), `analog`/`digital` (lecturas con calidad y diagnóstico), `process` (valores reales por objetivo), `events` (`overflow`, `relief_open`, `supply_lost`) y `metrics` (tiempo de cálculo, subpasos y factor de tiempo real).

## Orden de cálculo (por subpaso, fijo)
1. Actuadores: cada válvula avanza hacia la orden o hacia el fallo seguro (`advance_valve_position`).
2. Presiones de todos los depósitos con el estado del inicio del subpaso (estilo Jacobi).
3. Transferencia de cada válvula, limitada por (a) equalización de niveles/presiones, para no cruzar el equilibrio, y (b) lo que contiene el origen.
4. Integración de volúmenes (el exceso rebosa y se contabiliza) y moles; alivio ideal del gas.

Tras el último subpaso: protecciones, valores de proceso, sensores. `dt` ≤ `max_dt_s` y se divide en subpasos de ≤ `max_substep_s`. Cualquier valor no finito detiene el motor (`faulted`).

## Modelos (sustituibles)
- Característica de válvula lineal (`linear_characteristic`; se inyecta otra en el constructor).
- Agua: `Q = Kv·apertura·√(ΔP/1 bar)/3600` (m³/s). Presión en el fondo `P_atm + ρ·g·h`.
- Gas: IEC 60534 simplificada, subcrítica `Q_N = 514·Kv·√(Δp·p2/(SG·T))` y crítica `257·Kv·p1/√(SG·T)` (bar abs, Nm³/h) → kg/s con la densidad normal del gas.
- Depósito de gas ideal isotermo (`p = nRT/V`). Medida de caudal de una conexión = caudal real transferido por su válvula.

## Hipótesis y límites conocidos
- Depósitos de agua abiertos a la atmósfera y **bases a la misma cota** (no hay elevación en el modelo).
- Alivio **ideal**: sujeta la presión a su tarado con capacidad ilimitada (no hay datos de capacidad); por eso la rotura no se alcanza. La masa venteada se contabiliza (`vented_kg`).
- La atmósfera **solo recibe**: por una salida abierta no entra agua ni aire.
- Topología: depósito → válvula → depósito (o a la atmósfera). Se rechazan con código: depósito conectado directamente a otro (`direct_tank_connection`), dos válvulas seguidas (`valve_chain_not_supported`), válvula sin entrada pero con la salida conectada (`valve_without_supply`). Una válvula sin ninguna conexión se simula aislada (`27-equipos-sueltos.md`).
- **Varias entradas y salidas por depósito:** los depósitos admiten varias conexiones en `inlet` y en `outlet` (una por boquilla, cada una con su válvula). Las válvulas (y los compresores) siguen con una conexión por puerto. Con varias válvulas en un mismo depósito: (a) si varias lo vacían a la vez, se reparte lo que contiene de forma proporcional; (b) el límite de equalización de cada válvula se divide entre las válvulas que comparten sus depósitos. Un depósito puede superar un instante al origen porque el flujo por una válvula retrasa el equilibrio y se invierte: es físico; las garantías son el principio del máximo (ninguna presión o nivel sale del rango inicial), no ir bajo cero y la conservación.
- `realtime_factor` mide el cálculo de un paso; la desviación frente al reloj real corresponde al runner del backend (hito siguiente).

## Verificación (tests en `tests/test_flows.py` y `tests/test_engine.py`)
Conservación de volumen y masa (incluyendo rebose, descarga y alivio), niveles/presiones sin cruzar el equilibrio ni ir bajo cero, caudal cero con la válvula cerrada, monotonía con la apertura, tiempo de carrera y finales de carrera, fallo seguro (`closed` y `last`), señales de interruptores, sensores (forzado y fallo de línea a través del motor), entradas inválidas, reproducibilidad con semilla y tras `reset`, estabilidad frente al tamaño del subpaso y métricas con reloj inyectado.

## Siguiente
Hito 2: motores y compresores con un escenario de llenado de H2 hasta disparo del presostato; después, runner en tiempo real y endpoints de control (start/pause/step/estado).
