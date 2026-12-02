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
| Equipos | filtros (tipo, nombre, ID, estado), lista numerada, cabecera (tipo, fluido, puertos, estado por validación, nº de señales/sensores/conexiones), pestañas Señales · Parámetros · Sensores · Conexiones, alta desde plantilla y borrado con confirmación |
| Mapping PLC | revisión y huella, mapeadas/sin mapear, dirección en notación Siemens (M0.0, MW10, DB1.DBX0.0…) |
| Simulación | control del runner, cadencia y velocidad, órdenes manuales (BOOL/REAL), señales hacia el PLC con calidad, eventos |

Sondeo cada 0,5 s (`GET /simulation` y `/signals`); WebSocket queda para más adelante.

## Empaquetado como aplicación de escritorio (pendiente)

Plan: **PyInstaller** empaqueta backend + `frontend/dist` en un único ejecutable y **pywebview**
abre la ventana nativa (WebView2 en Windows, WebKitGTK en Linux), sin instalar Python ni Node.
El FastAPI arranca en `127.0.0.1` con un puerto libre y `ITWIN_DATA_DIR` en la carpeta de datos del
usuario. Alternativa si se quiere un binario más pequeño: Tauri con el backend como sidecar.
Pasos: spec de PyInstaller, selección de puerto, cierre limpio (el runner ya se detiene al apagar),
build en Windows y Linux (PyInstaller no compila de uno a otro).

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

## Pendiente

- Forzados de sensores, curvas y fallos de línea desde la simulación.
- Tema y rótulos finales; pruebas de interfaz (Playwright).
