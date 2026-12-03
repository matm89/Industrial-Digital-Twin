# Frontend — Industrial Twin

React 18 + TypeScript + Vite, sin librerías de UI (CSS propio, estilo tipo MES). ~61 KB gzip.

## Desarrollo
```
cd frontend
npm install
npm run dev        # http://localhost:5173, proxy /api → http://127.0.0.1:8000
```
Con el backend en marcha (`uvicorn app.main:app` desde `backend/`).

## Producción
```
npm run build      # genera frontend/dist
```
FastAPI sirve `frontend/dist` en `/` (variable `ITWIN_STATIC_DIR` para otra ruta). Las rutas son
relativas (`base: "./"`), de modo que el mismo build va dentro del ejecutable .exe/Linux
(`docs/23-empaquetado-y-actualizacion.md`). La cabecera muestra las versiones de BE, FE y la última
de GitHub (`GET /api/v1/version`); la del FE sale de `package.json`.

## Pantallas
- **Equipos**: maestro–detalle (filtros, lista, cabecera, pestañas Señales/Parámetros (editables)/Sensores (alta, edición, borrado)/Conexiones, alta desde plantilla, borrado, alta/borrado de conexiones).
- **Conexión PLC**: configuración S7comm/OPC UA, conectar/desconectar, estado por transporte y escritura con confirmación.
- **Mapping PLC**: revisión, huella, señales mapeadas y sin mapear; clic en una señal para editar su mapping.
- **Simulación**: cargar, iniciar, pausar, reanudar, paso, reiniciar, cadencia/velocidad, órdenes manuales, señales hacia el PLC, eventos (sondeo cada 0,5 s) y panel de forzados y fallos de sensores (valor forzado, transmisor congelado, fallo de línea; solo en la simulación en curso).
