# Prompt 05 --- PLC Mapping y S7 DB

Lee `CLAUDE.md`, `docs/05-plc-connectivity.md` y
`docs/06-plc-mapping.md`.

Implementa el modelo de SignalMapping independiente del transporte y los
validadores para OPC UA y S7. Después implementa el adaptador S7 usando
`python-snap7`, verificando primero la API y compatibilidad de la
versión instalada.

Soporta tipos PLC necesarios, offsets, bit offsets, longitud, endianess
y escalado mediante pruebas. Valida que el acceso no exceda el tamaño
del DB. Documenta los requisitos TIA Portal: DB accesible, ajustes de
optimización/protección y parámetros rack/slot.

No inventes DB number, offsets, tags ni estructura UDT. Usa fixtures de
test y deja el perfil real como configuración pendiente. Lectura por
defecto; escrituras en allowlist únicamente.
