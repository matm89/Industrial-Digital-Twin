"""Catálogo: tipos de componente y librería de plantillas."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.domain.catalog import ComponentType, component_types
from app.domain.signals import SignalSpec
from app.domain.templates import ComponentTemplate
from app.errors import ApiError
from app.store import TemplateStore

router = APIRouter(prefix="/catalog", tags=["catalog"])


def get_template_store(request: Request) -> TemplateStore:
    store: TemplateStore = request.app.state.template_store
    return store


Templates = Annotated[TemplateStore, Depends(get_template_store)]


class TemplateView(ComponentTemplate):
    """Plantilla más las señales que expondrían sus instancias."""

    signals: list[SignalSpec]


def _view(template: ComponentTemplate) -> TemplateView:
    return TemplateView(**template.model_dump(), signals=list(template.signal_specs()))


@router.get("/component-types", response_model=list[ComponentType])
def list_component_types() -> list[ComponentType]:
    return component_types()


@router.get("/templates", response_model=list[TemplateView])
def list_templates(store: Templates, kind: str | None = None) -> list[TemplateView]:
    return [_view(t) for t in store.list(kind)]


@router.get("/templates/{template_id}", response_model=TemplateView)
def get_template(template_id: str, store: Templates) -> TemplateView:
    template = store.get(template_id)
    if template is None:
        raise ApiError(404, "template_not_found", f"No existe la plantilla {template_id}")
    return _view(template)


@router.post("/templates", response_model=TemplateView, status_code=201)
def create_template(template: ComponentTemplate, store: Templates) -> TemplateView:
    if store.get(template.id) is not None:
        raise ApiError(409, "template_exists", f"Ya existe la plantilla {template.id}")
    custom = template.model_copy(update={"builtin": False})
    store.add(custom)
    return _view(custom)


@router.delete("/templates/{template_id}", status_code=204)
def delete_template(template_id: str, store: Templates) -> Response:
    if store.get(template_id) is None:
        raise ApiError(404, "template_not_found", f"No existe la plantilla {template_id}")
    if store.is_builtin(template_id):
        raise ApiError(409, "template_builtin", "Las plantillas integradas no se pueden borrar")
    store.remove(template_id)
    return Response(status_code=204)
