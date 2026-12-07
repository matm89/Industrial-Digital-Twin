"""Protección de la API local frente a páginas web ajenas.

La API no tiene usuarios: cualquier proceso que llegue al puerto puede usarla. Lo que sí se puede
impedir es que una web que el usuario visita con el navegador la maneje sin que él lo sepa:

- **DNS rebinding**: un dominio del atacante que se resuelve a 127.0.0.1 llega con su propio
  nombre en ``Host``. Solo se aceptan los nombres de ``allowed_hosts`` (por defecto, loopback).
- **CSRF**: una web puede enviar un ``POST`` simple (formulario) sin permiso de CORS. Las
  peticiones que cambian algo deben llevar la cabecera ``X-Industrial-Twin`` (una web ajena no
  puede añadirla sin pasar la comprobación previa de CORS) y, si traen ``Origin``, debe ser el
  propio servidor o uno de ``cors_origins``.
- **Cabeceras**: CSP y ``frame-ancestors 'none'`` (nadie puede enmarcar la UI para inducir clics).

Excepción: anunciar/cerrar pestañas (``/session/clients``) usa ``navigator.sendBeacon``, que no
admite cabeceras; esas rutas solo cuentan pestañas abiertas.
"""

from __future__ import annotations

from collections.abc import Iterable

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

CSRF_HEADER = "x-industrial-twin"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
BEACON_PREFIX = "/api/v1/session/clients/"

# Swagger UI (/docs) y ReDoc cargan scripts de un CDN: CSP estricta solo para la app.
APP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; "
    "frame-ancestors 'none'; form-action 'self'"
)
DOCS_CSP = "frame-ancestors 'none'"
DOCS_PATHS = ("/docs", "/redoc")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status, content={"error": {"code": code, "message": message, "details": None}}
    )


def _host_name(host_header: str) -> str:
    """``127.0.0.1:8000`` → ``127.0.0.1``; ``[::1]:8000`` → ``::1``."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[1 : host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


class LocalApiGuard:
    """Middleware ASGI (puro, sin dependencias nuevas) con las tres comprobaciones."""

    def __init__(
        self, app: ASGIApp, *, allowed_hosts: Iterable[str], cors_origins: Iterable[str]
    ) -> None:
        self.app = app
        hosts = {h.strip().lower() for h in allowed_hosts}
        self.any_host = "*" in hosts
        self.allowed_hosts = hosts - {"*"}
        self.cors_origins = {o.rstrip("/").lower() for o in cors_origins}

    async def __call__(self, scope, receive, send):  # type: ignore[no-untyped-def]
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        rejection = self._check(request)
        if rejection is not None:
            await rejection(scope, receive, send)
            return

        async def send_with_headers(message):  # type: ignore[no-untyped-def]
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                path = scope.get("path", "")
                csp = DOCS_CSP if path.startswith(DOCS_PATHS) else APP_CSP
                headers.append((b"content-security-policy", csp.encode()))
                headers.append((b"x-content-type-options", b"nosniff"))
                headers.append((b"x-frame-options", b"DENY"))
                headers.append((b"referrer-policy", b"no-referrer"))
            await send(message)

        await self.app(scope, receive, send_with_headers)

    def _check(self, request: Request) -> Response | None:
        host = request.headers.get("host", "")
        if not self.any_host and _host_name(host) not in self.allowed_hosts:
            return _error(
                421,
                "host_not_allowed",
                f"Nombre de host no permitido: {host!r}. Abre la app en http://127.0.0.1",
            )
        if request.method in SAFE_METHODS:
            return None
        origin = request.headers.get("origin")
        if origin is not None and origin.lower() != "null":
            own = f"{request.url.scheme}://{host}".lower()
            if origin.rstrip("/").lower() not in self.cors_origins | {own}:
                return _error(403, "origin_not_allowed", f"Origen no permitido: {origin}")
        elif origin is not None:
            return _error(403, "origin_not_allowed", "Origen no permitido: null")
        if request.url.path.startswith(BEACON_PREFIX):
            return None
        if request.headers.get(CSRF_HEADER) != "1":
            return _error(
                403,
                "missing_csrf_header",
                f"Falta la cabecera {CSRF_HEADER}: 1 (la usa el frontend en cada cambio)",
            )
        return None
