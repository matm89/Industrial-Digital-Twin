# 26 · Seguridad de la API local y auditoría (sin publicar)

Resultado de la auditoría de seguridad del 2026-12-07 (registro completo fuera del repositorio).
La API no tiene usuarios: cualquier proceso del equipo puede usarla. Lo que se protege es que una
**web que el usuario visita** con el navegador no pueda manejar el gemelo ni su conexión con el PLC.

## Qué hay (`backend/app/security.py`, middleware `LocalApiGuard`)

| Protección | Qué evita | Cómo |
|---|---|---|
| Lista de hosts (`ITWIN_ALLOWED_HOSTS`) | DNS rebinding: un dominio del atacante resuelto a 127.0.0.1 | Solo se aceptan `127.0.0.1`, `localhost` y `::1` en `Host` (421 `host_not_allowed`) |
| Cabecera `X-Industrial-Twin: 1` | CSRF: formularios de otra web que hacen `POST` simples | Obligatoria en `POST`/`PUT`/`DELETE` (403 `missing_csrf_header`); el frontend la envía siempre |
| `Origin` | Peticiones de otras webs | Si viene, debe ser el propio servidor o `ITWIN_CORS_ORIGINS` (403 `origin_not_allowed`) |
| CORS | — | Solo cabeceras `Content-Type` y `X-Industrial-Twin` |
| Cabeceras | *Clickjacking*, inyección | CSP estricta (`script-src 'self'`, `frame-ancestors 'none'`), `X-Frame-Options: DENY`, `nosniff`, `no-referrer`. En `/docs` solo `frame-ancestors` (Swagger usa un CDN) |

Excepción: `POST /session/clients/...` (anunciar/cerrar pestaña) no exige la cabecera porque
`navigator.sendBeacon` no la admite; solo cuenta pestañas.

**Scripts propios** que llamen a la API (curl, Python): añadir `-H "X-Industrial-Twin: 1"` en las
peticiones que cambian algo, y usar `127.0.0.1` o `localhost` como host.

## Escuchar en la red

Con `--host 0.0.0.0` o `ITWIN_HOST=0.0.0.0` se aceptan todos los nombres de host (si no se fija
`ITWIN_ALLOWED_HOSTS`) y el log avisa de que la API queda **sin autenticación** para toda la red.
La cabecera y el `Origin` se siguen exigiendo. Solo en una red de laboratorio aislada.

## Otras correcciones

- **DLL de PLCSIM** (`api_dll`): solo ruta local y absoluta al fichero
  `Siemens.Simatic.Simulation.Runtime.Api.x64.dll`; nunca rutas de red (`\\servidor\...`). Una DLL
  ajena se cargaría dentro del proceso y ejecutaría su código. Se comprueba al guardar (422
  `api_dll_not_allowed`) y al cargar.
- **Contraseña OPC UA**: en el almacén de credenciales del sistema, por servidor y usuario (doc 22);
  `password_env` solo admite `ITWIN_OPCUA_*`.
- **`.env`**: el ejecutable no lee el `.env` de la carpeta actual (suele ser «Descargas»: alguien
  podría dejar uno que cambiase el repositorio de actualizaciones). Las variables `ITWIN_*` del
  entorno siguen funcionando; en desarrollo (`uvicorn`) el `.env` se lee como antes.
- Vite 5.4.11 → 5.4.21 (avisos del servidor de desarrollo; no afecta al `.exe`).

## Pendiente (decisiones del responsable)

- **Firma de la autoactualización**: hoy el SHA-256 sale de la misma Release que el binario. Firmar
  con una clave fuera de GitHub (minisign/Sigstore o Authenticode) y verificarla antes de instalar;
  proteger las etiquetas `v*` y el job `release` con un *environment* con aprobación.
- Lockfile de Python con hashes para la build de la Release; Dependabot; acciones fijadas por SHA;
  CI en los PR.
- OPC UA con cifrado y certificados (hoy la contraseña viaja en claro).
- Vite 6.4.4+ / 7 para cerrar los avisos restantes de `npm audit` (solo servidor de desarrollo).
