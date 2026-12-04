# 23 --- Ejecutables y autoactualización (0.12.0)

## Qué se publica

Cada Release de GitHub (`vX.Y.Z`) incluye dos ejecutables de un solo fichero, sin instalar Python ni
Node, y su suma SHA-256:

| Plataforma | Fichero | Suma |
| --- | --- | --- |
| Windows x64 | `IndustrialTwin-windows-x64.exe` | `IndustrialTwin-windows-x64.exe.sha256` |
| Linux x64 (glibc ≥ 2.35: Ubuntu 22.04, Debian 12 o posterior) | `IndustrialTwin-linux-x64` | `IndustrialTwin-linux-x64.sha256` |

Cada ejecutable lleva el backend, el frontend compilado y los adaptadores S7comm y OPC UA.

## Cómo funciona el ejecutable (`backend/app/desktop.py`)

1. Borra el `.old` que dejó la actualización anterior.
2. **Autoactualización**: consulta `GET /repos/{repo}/releases/latest` de la API de GitHub. Si la
   versión publicada es mayor que la propia, descarga el binario de su plataforma, comprueba su
   SHA-256 con el fichero `.sha256` de la Release, se sustituye y se relanza. En Windows el `.exe`
   en uso se renombra a `.old` (no se puede sobrescribir) y se borra en el siguiente arranque.
   Sin red, si la Release no tiene el binario de su plataforma o si la suma no coincide, el ejecutable
   **sigue con la versión actual** y lo deja en el log. El relanzamiento se reintenta hasta 5 veces
   (el antivirus puede bloquear unos segundos el `.exe` recién descargado) y se comprueba que la
   versión nueva sigue viva a los 3 s; si no arranca, continúa la versión actual (0.17.1).
   El proceso nuevo no hereda la ruta del frontend del anterior (su carpeta temporal `_MEIxxxx`
   se borra al salir); solo hereda las variables `ITWIN_*` que haya definido el usuario (0.17.2).
3. Arranca FastAPI en `127.0.0.1:8000`, sirve el frontend en `/` y abre el navegador.
4. Los datos (planta, mapping, conexión PLC) se guardan fuera del ejecutable, para que sobrevivan a
   las actualizaciones: `%LOCALAPPDATA%\IndustrialTwin\data` en Windows y
   `~/.local/share/industrial-twin` en Linux (`ITWIN_DATA_DIR` lo cambia).
5. **Cierre** (0.17.1): cada pestaña del frontend se anuncia (`POST /api/v1/session/clients/{id}`)
   y se despide al cerrarse (`.../close`, con `navigator.sendBeacon`). Cuando no queda ninguna
   durante `ITWIN_CLOSE_GRACE_S` (10 s) el ejecutable se apaga de forma ordenada; una recarga no lo
   cierra porque la página nueva se anuncia dentro del margen. Si el navegador se cuelga y no envía
   la despedida, el ejecutable sigue abierto (se cierra con la consola). `--keep-running` o
   `ITWIN_EXIT_ON_CLOSE=false` lo desactivan.

La actualización **solo ocurre al arrancar**: nunca interrumpe una simulación ni un enlace con el
PLC. Si se publica una versión con la aplicación abierta, la cabecera del frontend la muestra
(«⬆ GitHub vX.Y.Z») y basta con reiniciar el ejecutable.

Opciones: `--port`, `--host`, `--no-browser`, `--no-update`, `--keep-running`, `--version`. Variables:
`ITWIN_AUTO_UPDATE=false` (no actualizar), `ITWIN_UPDATE_CHECK=false` (la API no consulta GitHub),
`ITWIN_UPDATE_REPO` (otro repositorio `propietario/nombre`).

## Versiones en el frontend

`GET /api/v1/version` devuelve la versión del backend, si corre empaquetado, si se autoactualiza y la
última Release publicada (`up_to_date`, `update_available`, `checking`, `error` o `disabled`). La
consulta a GitHub se hace en segundo plano y se cachea una hora: la API nunca se bloquea por la red.

La cabecera muestra, junto a «Backend conectado»: **BE vX** · **FE vY** · **GitHub vZ**. BE y FE en
amarillo indican versiones distintas; «⬆ GitHub vZ» enlaza a la Release nueva.

La versión tiene una sola fuente por lado: `backend/app/__init__.py` (`pyproject.toml` la lee de ahí)
y `frontend/package.json` (Vite la inyecta como `__APP_VERSION__`). Un test exige que coincidan.

## Publicar una versión

1. Subir la versión en `backend/app/__init__.py` y `frontend/package.json` (y `package-lock.json`),
   y añadir su sección `## [X.Y.Z]` en `CHANGELOG.md`.
2. `git tag vX.Y.Z && git push origin vX.Y.Z`.
3. El workflow `.github/workflows/release.yml` comprueba que la etiqueta coincide con el código,
   pasa ruff, mypy, pytest y el build del FE, compila los ejecutables en Windows y Linux
   (PyInstaller no compila de una plataforma a otra), hace una prueba de humo (`--version`) y crea
   la Release con las notas de esa sección del CHANGELOG.

Lanzado a mano (*Run workflow*), el workflow solo compila y deja los binarios como artefactos.

## Compilar en local

```bash
cd frontend && npm ci && npm run build && cd ..
pip install -e "backend[desktop]"
pyinstaller --noconfirm --clean packaging/IndustrialTwin.spec    # → dist/IndustrialTwin(.exe)
```

## Decisiones

- **Navegador del sistema en lugar de pywebview**: evita WebView2/WebKitGTK como dependencias
  (en Linux habría que instalar paquetes del sistema) y una ventana propia no aporta nada a una
  herramienta de configuración y diagnóstico. La consola queda abierta con el log; cerrarla detiene
  el gemelo.
- **Sin dependencias nuevas en el backend**: el actualizador usa `urllib` (solo HTTPS) y
  PyInstaller es un extra (`[desktop]`) solo para compilar.
- **Integridad**: SHA-256 publicado por el propio workflow junto a cada binario. No hay firma de
  código: Windows SmartScreen puede avisar la primera vez («Más información → Ejecutar de todas
  formas»).

## Pendiente

- Firma de código del `.exe` (evitaría el aviso de SmartScreen).
- Binarios para Linux ARM64 y macOS si llegan a necesitarse.
