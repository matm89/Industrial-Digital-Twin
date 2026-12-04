"""Pestañas abiertas del frontend (el ejecutable se cierra al cerrar la última)."""

from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel

from app.presence import ClientPresence

router = APIRouter(tags=["session"])

ClientId = Path(pattern=r"^[A-Za-z0-9-]{1,64}$", description="Identificador de la pestaña")


class SessionStatus(BaseModel):
    clients: int  # pestañas abiertas
    exit_on_close: bool  # la aplicación se cierra al cerrar la última pestaña
    closing: bool  # hay un cierre programado


def _presence(request: Request) -> ClientPresence:
    presence: ClientPresence = request.app.state.presence
    return presence


@router.get("/session", response_model=SessionStatus, summary="Pestañas abiertas")
async def get_session(request: Request) -> SessionStatus:
    p = _presence(request)
    return SessionStatus(clients=p.clients, exit_on_close=p.on_idle is not None, closing=p.closing)


# POST en ambos casos: navigator.sendBeacon solo envía POST.
@router.post("/session/clients/{client_id}", status_code=204, summary="Se ha abierto una pestaña")
async def open_client(request: Request, client_id: str = ClientId) -> Response:
    _presence(request).open(client_id)
    return Response(status_code=204)


@router.post(
    "/session/clients/{client_id}/close", status_code=204, summary="Se ha cerrado una pestaña"
)
async def close_client(request: Request, client_id: str = ClientId) -> Response:
    _presence(request).close(client_id)
    return Response(status_code=204)
