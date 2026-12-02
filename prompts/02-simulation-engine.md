# Prompt 02 --- Simulation Engine

Lee `CLAUDE.md`, `docs/03-domain-model.md` y
`docs/04-simulation-engine.md`.

Implementa el núcleo de simulación offline: - reloj y paso temporal
configurable; - estado del motor: stopped/running/paused/fault; -
contrato `step(dt, inputs) -> outputs`; - primer modelo Tank con balance
de volumen y nivel; - validación de límites y protección ante NaN/inf; -
pruebas de conservación de volumen, saturación y reproducibilidad.

No añadas FastAPI, PLC, OPC UA ni dependencias de frontend al núcleo.
Usa unidades SI internamente. Explica las hipótesis físicas y deja
parametrizaciones explícitas; no inventes curvas de fabricante.
