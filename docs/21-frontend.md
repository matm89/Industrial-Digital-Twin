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

## Pendiente

- Editor visual del mapping (hoy solo lectura; edición por API).
- Edición de componentes y sensores, y creación de conexiones desde la interfaz.
- Forzados de sensores, curvas y fallos de línea desde la simulación.
- Tema y rótulos finales; pruebas de interfaz (Playwright).
