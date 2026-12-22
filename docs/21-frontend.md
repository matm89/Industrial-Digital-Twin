# 21 — Frontend ligero

## Decisiones

- **Estilo**: referencia aportada por el usuario (MES): barra superior azul, panel izquierdo
  con filtros y lista, cabecera de detalle con campos etiquetados sobre fondo azul claro, pestañas
  redondeadas y tablas numeradas. CSS propio en `frontend/src/styles.css`.
- **Tecnología**: React 18 + TypeScript + Vite; sin librerías de UI, de estado ni de rutas
  (router por `#/ruta`, ~50 líneas). Bundle ≈ 166 KB (52 KB gzip). Versiones fijadas.
- **Servicio**: `npm run build` → `frontend/dist`; FastAPI lo monta en `/` **después** de las rutas
  de la API (`ITWIN_STATIC_DIR`, por defecto `frontend/dist`). Rutas relativas (`base: "./"`).
- **Idioma**: interfaz en español.

## Pantallas (v0.4.0)

| Pantalla | Qué hace |
|---|---|
| Equipos | filtros (tipo, nombre, ID, estado), lista numerada, cabecera (tipo, fluido, puertos, estado por validación, nº de señales/sensores/conexiones), pestañas Señales · Parámetros · Sensores · Conexiones, alta desde plantilla, duplicado («Duplicar…», doc 34) y borrado con confirmación (botón o tecla Supr; Ctrl/Mayús + clic para varios) |
| Mapping PLC | revisión y huella, mapeadas/sin mapear, dirección en notación Siemens (M0.0, MW10, DB1.DBX0.0…) |
| Simulación | control del runner, cadencia y velocidad, órdenes manuales (BOOL/REAL), señales hacia el PLC con calidad, eventos |

Sondeo cada 0,5 s (`GET /simulation` y `/signals`); WebSocket queda para más adelante.

Desde 0.22.1, **Mapping PLC** tiene subpestañas: Señales (la tabla anterior), Explorador OPC UA
(doc 28) y Explorador S7 (doc 30), con rutas `#/mapping`, `#/mapping/opcua` y `#/mapping/s7`. Los
enlaces antiguos `#/opcua` y `#/s7` redirigen a su subpestaña. Equipos tiene «Importar…» (doc 31).

## Empaquetado como aplicación de escritorio (0.12.0)

Hecho con **PyInstaller** (backend + `frontend/dist` en un único ejecutable) y el navegador del
sistema en lugar de pywebview; con autoactualización desde las Releases de GitHub. Detalle y
decisiones en `docs/23-empaquetado-y-actualizacion.md`. La cabecera muestra las versiones del BE,
del FE y la última publicada en GitHub.

## Editor de mapping y conexiones (0.5.0)

- **Mapping PLC**: clic en una señal abre el editor (transporte S7comm/OPC UA, tipo PLC, área M/DB,
  byte/bit, NodeId, tag, inversión, escalado SI↔crudo con saturación, crudo si medida mala,
  escritura autorizada, activo). Guardar usa `PUT /mapping/signals/{id}` y «Quitar» el `DELETE`;
  los errores del servidor (solapes, tipos, escalado) se muestran en el diálogo y no se guarda nada.
  El escalado es obligatorio para tipos enteros y opcional para REAL.
- **Conexiones**: pestaña Conexiones con «+ Nueva conexión» (sentido, puerto propio, otro equipo,
  su puerto, id sugerido) y borrado por fila. El servidor valida sentido, fluido y puertos ocupados.
- Verificado con Playwright (editar, solape rechazado, quitar, crear y borrar conexión; sin errores
  de consola).

## Edición de componentes y sensores (0.6.0)

Los formularios se generan a partir del OpenAPI del backend (`/openapi.json`): tipos, listas
cerradas, valores por defecto y descripciones salen del modelo Pydantic, así que el FE no duplica
reglas (`schema.ts`, `SchemaForm.tsx`). Campos anidados u opcionales complejos se editan como JSON.

## Unidades de ingeniería
El BE trabaja siempre en SI; **el FE convierte** al mostrar y al enviar (`units.ts`, `UnitInput.tsx`).
- Cada campo numérico con magnitud lleva un selector de unidad: presión (Pa, kPa, bar, MPa, psi),
  longitud, área, volumen, temperatura (K, °C, °F), tiempo, potencia, caudal másico y volumétrico,
  velocidad. La magnitud se deduce del sufijo del campo (`_pa`, `_w`, `_kg_s`, `_s`, `_m`, `_k`…) o,
  en sensores, de la unidad SI del tipo (`range_min/max`, `offset`, `noise_std`, valor forzado).
- `offset` y `noise_std` se convierten como **diferencias** (0 °C ≠ 0 K de offset).
- Los valores de presión son absolutos: no hay conversión manométrica.
- La unidad elegida se recuerda por magnitud en el navegador; la tabla de parámetros muestra los
  valores en esa unidad (el valor SI va en el tooltip). Forzados de sensor y comandos de la pantalla
  de simulación también usan el selector.
- Sin selector (valor tal cual): fracciones, ganancias, `kv_max_m3h` y el JSON de curvas.

- **Parámetros**: pestaña Parámetros → «Editar parámetros» (nombre y todos los parámetros menos
  `id` y `kind`). Guarda con `PUT /plant/components/{id}`; si el cambio rompe la integridad de la
  planta (409) o el modelo (422), el error se muestra con el campo y no se guarda.
- **Sensores**: pestaña Sensores → «+ Nuevo sensor» o clic en una fila. Clase analógica (transmisor)
  o digital (interruptor). El diálogo ofrece solo los tipos compatibles con el equipo y su fluido y
  muestra solo los campos que aplican: `port` en presiones de compresor, `source_variable`/`gain`/
  `bias`/`unit_label` en `AI` (variables según `GET /plant/process-variables`), `mount_height_m` en
  `UT`, `simulated_value` o `curve` según el modo, parámetros de fallo intermitente. Al elegir modo
  curva se propone una curva sobre la escala (editable). Eliminar pide confirmación.
- Backend: nuevo `GET /plant/process-variables` (+ test). Corrección: la cabecera mostraba «—» como
  fluido de las válvulas (el campo es `fluid`).
- Verificado con Playwright (parámetros válidos e inválidos, PT/AI/PSH, error de puerto, borrado).

Límites actuales: los sensores de operador (PB, SS, ES) y los de conexión no se crean desde el
equipo; los sensores sin equipo (`AI` simulado) tampoco aparecen en ninguna lista.

## Pantalla Conexión PLC (0.8.0)

Ruta `#/plc`. Maneja `/api/v1/plc` (doc 22):

- **Cabecera**: estado (desconectado / conectado / sin comunicación y qué transporte), escritura
  (vetada o HABILITADA), pasadas, tiempo de ciclo, edad de la última lectura y política ante fallo.
- **Configuración** (solo desconectado): S7comm (host, rack, slot, puerto) y/u OPC UA (URL, usuario,
  nombre de la variable de entorno de la contraseña), tiempos y política `hold`/`safe_state`. No
  hay valores de PLC por defecto en la lógica: rack, slot y puertos los pone el usuario.
  Conectar guarda lo que se ve en pantalla y conecta.
- **Transportes**: estado y último error de cada enlace; aviso si falta la librería opcional.
- **Escritura**: «Habilitar escritura…» abre una confirmación que indica cuántas señales tienen
  acceso `write_allowed`; se veta sola al desconectar y nunca se guarda.
- Avisos: mapping cambiado desde la conexión, fallo en la primera conexión y error interno del
  enlace. La pantalla Simulación avisa también si el PLC pierde la comunicación.
- Verificado con Playwright contra servidores S7 y OPC UA reales (conectar, escritura vetada y
  habilitada con la realimentación llegando por OPC UA, puerto erróneo con estado seguro, aviso en
  Simulación; sin errores de consola).

## Pendiente

- Forzados de sensores, curvas y fallos de línea desde la simulación.
- Tema y rótulos finales; pruebas de interfaz (Playwright).

## Simulación: forzados y fallos de sensores

El panel inferior de `#/simulacion` actúa sobre la simulación cargada (no sobre la planta
guardada): forzar el valor de un sensor analógico (en SI), congelar el transmisor, provocar un fallo
de línea (abierta, cortocircuito, intermitente) y forzar la condición de un sensor digital o su
línea. Las filas alteradas respecto a lo guardado se resaltan y se cuentan; «Quitar todos» y
«Reiniciar» los descartan. Un sensor ya forzado en la planta guardada se muestra como forzado pero
no cuenta como alteración. API en `app/api/forcings.py`.

## Guías «Cómo configurar» (0.22.2)

Cada pestaña tiene un botón **ⓘ Cómo configurar** que abre una guía por apartados para usuarios
nuevos: Equipos y Simulación en el título de la ficha; Mapping PLC a la derecha de sus subpestañas
(abre por el apartado de la subpestaña activa); Conexión PLC junto a Guardar. Todas comparten el
apartado «Primeros pasos» (Equipos → Mapping PLC → Conexión PLC → Simulación).

- `src/help.tsx`: `HelpDialog`, `HelpButton` y `FirstSteps` (componentes genéricos).
- `src/pages/Guides.tsx`: textos de Equipos, Mapping PLC y Simulación.
- `src/pages/PlcHelp.tsx`: textos de Conexión PLC (reutiliza el del Explorador S7 en Mapping).

Las guías son solo texto: no calculan ni llaman a la API. Al cambiar la interfaz, actualizar su
apartado.
