import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import (
    catalog,
    forcings,
    health,
    mapping,
    plant,
    plant_import,
    plc,
    session,
    simulation,
    synoptic,
    version,
)
from app.config import LOOPBACK, effective_allowed_hosts, get_settings
from app.errors import register_error_handlers
from app.plant_import.vision import KEY_SERVICE, anthropic_client
from app.plc.credentials import make_store
from app.plc.manager import PlcManager
from app.presence import ClientPresence
from app.security import CSRF_HEADER, LocalApiGuard
from app.sim.runner import SimulationRunner
from app.store import (
    ImportRuleStore,
    MappingStore,
    PlantStore,
    PlcConfigStore,
    S7SymbolStore,
    TemplateStore,
    VisionSettingsStore,
)
from app.synoptic.store import SynopticStore
from app.update import UpdateChecker

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    await asyncio.to_thread(app.state.plc.shutdown)  # corta el enlace con el PLC
    await app.state.runner.shutdown()  # detiene el bucle de simulación al apagar


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Industrial Twin API", version=__version__, lifespan=lifespan)
    app.state.runner = SimulationRunner()
    app.state.plant_store = PlantStore(settings.data_dir)
    app.state.template_store = TemplateStore(settings.data_dir)
    app.state.mapping_store = MappingStore(settings.data_dir)
    app.state.import_rule_store = ImportRuleStore(settings.data_dir)
    # lector de P&ID con IA: desactivado por defecto; API key propia en el almacén del sistema
    app.state.vision_store = VisionSettingsStore(settings.data_dir)
    app.state.vision_keys = make_store(settings.credential_store, KEY_SERVICE)
    app.state.vision_client_factory = anthropic_client
    app.state.synoptic_store = SynopticStore(settings.data_dir)
    app.state.plc_config_store = PlcConfigStore(settings.data_dir)
    app.state.plc = PlcManager(
        app.state.runner,
        app.state.mapping_store,
        app.state.plant_store,
        app.state.plc_config_store,
        credentials=make_store(settings.credential_store),
        data_dir=settings.data_dir,
        s7_symbols=S7SymbolStore(settings.data_dir),
    )
    # el lanzador del ejecutable fija on_idle para cerrarse al cerrar la última pestaña
    app.state.presence = ClientPresence(settings.close_grace_s)
    app.state.update_checker = UpdateChecker(
        __version__, settings.update_repo, enabled=settings.update_check
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", CSRF_HEADER],
    )
    allowed_hosts = effective_allowed_hosts(settings)
    if settings.host not in LOOPBACK:
        log.warning(
            "API escuchando en %s SIN autenticación: cualquiera en la red puede manejar el "
            "gemelo y su conexión con el PLC. Úsalo solo en una red de laboratorio aislada.",
            settings.host,
        )
    # el último añadido es el más externo: el guardián actúa antes que CORS y que la API
    app.add_middleware(
        LocalApiGuard, allowed_hosts=allowed_hosts, cors_origins=settings.cors_origins
    )
    register_error_handlers(app)
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(version.router, prefix="/api/v1")
    app.include_router(plant.router, prefix="/api/v1")
    app.include_router(plant_import.router, prefix="/api/v1")
    app.include_router(catalog.router, prefix="/api/v1")
    app.include_router(mapping.router, prefix="/api/v1")
    app.include_router(plc.router, prefix="/api/v1")
    app.include_router(simulation.router, prefix="/api/v1")
    app.include_router(forcings.router, prefix="/api/v1")
    app.include_router(synoptic.router, prefix="/api/v1")
    app.include_router(session.router, prefix="/api/v1")
    if settings.static_dir is not None and (settings.static_dir / "index.html").is_file():
        # al final: las rutas de la API tienen prioridad sobre los ficheros estáticos
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="frontend")
    elif settings.static_dir is not None:
        log.warning("Frontend no encontrado en %s: solo se sirve la API", settings.static_dir)
    return app


app = create_app()
