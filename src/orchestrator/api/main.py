"""Application FastAPI — point d'entrée ASGI de la Software Factory.

Jalons E0+E4+E6 : point de contrôle ``/health``, routes métier ``/api/v1/projects``,
traduction centralisée des erreurs métier en réponses HTTP sobres et interface Web
HTMX/Jinja2 (statiques vendorisés). La surface web V1 (écrans projets) est supprimée
le 23 décembre 2026 — décision propriétaire (option A) : l'API et le domaine V1 sont
conservés (``integrity_check`` §11.3, contrat manifeste D34) ; l'accueil redirige vers
l'interface usine (E10.10).
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from orchestrator.api.errors import register_error_handlers
from orchestrator.api.routes import projects as projects_routes
from orchestrator.config import ConfigurationError, Settings, load_settings
from orchestrator.filesystem import ProjectRepository
from orchestrator.pilote import alertes as pilote_alertes
from orchestrator.services import ProjectService
from orchestrator.web import alertes as web_alertes
from orchestrator.web import catalogue as web_catalogue
from orchestrator.web import diagnostics as web_diagnostics
from orchestrator.web import executions as web_executions
from orchestrator.web import pilotage as web_pilotage
from orchestrator.web import projet as web_projet
from orchestrator.web import usine as web_usine

logger = logging.getLogger(__name__)

APP_VERSION = "0.1.0"
#: Statiques vendorisés (app.css + htmx — zéro CDN D3), nécessaires aux écrans de l'usine.
STATICS_DIR = Path(__file__).resolve().parent.parent / "web" / "static"


def _installer_badge_alertes(app: FastAPI) -> None:
    """E11-F03 — injecte le compteur d'alertes actives dans tous les environnements de
    gabarits (badge de navigation, §6.3 « affichage »). Cache TTL 5 s : badge décoratif,
    fraîcheur bornée assumée — les écrans Alertes et Diagnostics restent relus à chaque
    visite. Toute panne se réduit à un badge muet ; les données métier gardent leur
    honnêteté forte ailleurs (§11)."""
    cache: dict[str, Any] = {"moment": 0.0, "valeur": None}

    def badge_alertes() -> dict[str, Any]:
        moment = time.monotonic()
        stockee: object = cache["valeur"]
        valeur: dict[str, Any] | None = stockee if isinstance(stockee, dict) else None
        if valeur is None or moment - float(cache["moment"]) > 5.0:
            try:
                comptes, motifs = pilote_alertes.agreger_actives(load_settings())
                construite: dict[str, Any] = {"comptes": comptes, "motifs": motifs}
            except Exception:  # décoration — jamais un écran qui casse
                construite = {"comptes": {}, "motifs": ("badge indisponible — sources illisibles",)}
            cache["valeur"] = construite
            cache["moment"] = moment
            valeur = construite
        return valeur

    for module in (
        web_alertes,
        web_catalogue,
        web_diagnostics,
        web_executions,
        web_pilotage,
        web_projet,
        web_usine,
    ):
        module.templates.env.globals["badge_alertes"] = badge_alertes


class HealthResponse(BaseModel):
    """Réponse du point de contrôle de disponibilité."""

    status: str
    version: str


def create_app(settings: Settings | None = None) -> FastAPI:
    """Fabrique l'application FastAPI (utilisée par uvicorn et par les tests)."""
    app = FastAPI(
        title="Software Factory V2 — usine",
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
    try:
        repository = ProjectRepository(app.state.settings.storage.projects_root)
    except OSError as exc:
        # E8.3 : emplacement de stockage inaccessible → échec explicite,
        # jamais de bascule silencieuse vers un autre répertoire.
        raise ConfigurationError(
            f"Répertoire de stockage des projets inutilisable : {exc}."
        ) from exc
    app.state.project_service = ProjectService(repository)

    register_error_handlers(app)
    app.include_router(projects_routes.router, prefix="/api/v1")

    # Interface Web : statiques vendorisées (app.css + htmx — nécessaires à l'usine).
    app.mount("/static", StaticFiles(directory=str(STATICS_DIR)), name="static")

    # Interface E11 (pilotage opérationnel) — montée avant l'usine : les littéraux
    # /usine/configuration*, /usine/<slug>/executions*, /usine/recipes*,
    # /usine/diagnostics* et /usine/alertes priment sur tout gabarit dynamique.
    app.include_router(web_pilotage.router)
    app.include_router(web_executions.router)
    app.include_router(web_catalogue.router)
    app.include_router(web_diagnostics.router)
    app.include_router(web_alertes.router)

    # Interface usine (E10.10) : écrans HTML de la fabrique. Les vues ne touchent jamais
    # Temporal : seule une action humaine (§7.3/§8.5) construit un lanceur, paresseusement.
    app.include_router(web_usine.router)

    # E11-F02 — détail projet par onglets. Monté APRÈS web_usine : les routes E10 à
    # segment littéral (/journal, /modifier, /executions…) priment sur le motif
    # générique /usine/{slug}/{onglet} ; l'ordre d'inclusion fait foi (FastAPI).
    app.include_router(web_projet.router)

    _installer_badge_alertes(app)

    @app.get("/", include_in_schema=False)
    async def accueil() -> RedirectResponse:
        """L'accueil redirige vers l'usine — surface web V1 supprimée (option A,
        décision propriétaire du 23 décembre 2026) ; API et domaine V1 conservés."""
        return RedirectResponse("/usine", status_code=307)

    @app.get(
        "/health",
        response_model=HealthResponse,
        tags=["meta"],
        summary="Disponibilité de l'API",
    )
    def health() -> HealthResponse:
        return HealthResponse(status="ok", version=APP_VERSION)

    return app


# Échec franc au démarrage (E8.3) : une configuration absente, invalide ou
# pointant sur un stockage inaccessible bloque le lancement avec une erreur
# explicite. Aucun repli silencieux vers des valeurs par défaut : il serait
# pire de basculer sur un répertoire de stockage inattendu. Les tests et
# incorporations passent par l'injection `create_app(settings)`.
app = create_app()
