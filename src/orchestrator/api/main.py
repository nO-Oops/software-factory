"""Application FastAPI — point d'entrée ASGI de la Software Factory V1.

Jalons E0+E4+E6 : point de contrôle ``/health``, routes métier ``/api/v1/projects``,
traduction centralisée des erreurs métier en réponses HTTP sobres et interface Web
HTMX/Jinja2 (écrans HTML, statiques vendorisés).
"""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from orchestrator.api.errors import register_error_handlers
from orchestrator.api.routes import projects as projects_routes
from orchestrator.config import Settings, load_settings
from orchestrator.filesystem import ProjectRepository
from orchestrator.services import ProjectService
from orchestrator.web import views as web_views

logger = logging.getLogger(__name__)

APP_VERSION = "0.1.0"


class HealthResponse(BaseModel):
    """Réponse du point de contrôle de disponibilité."""

    status: str
    version: str


def create_app(settings: Settings | None = None) -> FastAPI:
    """Fabrique l'application FastAPI (utilisée par uvicorn et par les tests)."""
    app = FastAPI(
        title="Software Factory V1",
        version=APP_VERSION,
        description=(
            "Gestion des projets — V1 : le filesystem est la source de vérité "
            "métier (pas de base de données)."
        ),
    )
    app.state.settings = settings if settings is not None else load_settings()

    # Couche métier partagée : une instance par application. Le repository ne
    # garde aucun état en mémoire (le filesystem fait foi) ; les verrouillages
    # protègent les écritures concurrentes.
    repository = ProjectRepository(app.state.settings.storage.projects_root)
    app.state.project_service = ProjectService(repository)

    register_error_handlers(app)
    app.include_router(projects_routes.router, prefix="/api/v1")

    # Interface Web (E6) : statiques vendorisées puis écrans HTML. Montés après
    # l'API pour que seuls les chemins exacts déclarés répondent en HTML.
    app.mount("/static", StaticFiles(directory=str(web_views.STATICS_DIR)), name="static")
    app.include_router(web_views.router)

    @app.get(
        "/health",
        response_model=HealthResponse,
        tags=["meta"],
        summary="Disponibilité de l'API",
    )
    def health() -> HealthResponse:
        return HealthResponse(status="ok", version=APP_VERSION)

    return app


try:
    app = create_app()
except Exception:  # pragma: no cover — dépend de la présence du fichier de configuration
    logger.warning(
        "Configuration absente ou invalide : repli sur les réglages par défaut.",
        exc_info=True,
    )
    app = create_app(Settings())
