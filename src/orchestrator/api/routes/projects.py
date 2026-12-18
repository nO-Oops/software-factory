"""Routes HTTP de gestion des projets — montées sous le préfixe ``/api/v1``.

Contrat du §7 du cahier des charges : six routes métier plus deux routes
d'observabilité (historique d'audit §13, contrôle d'intégrité F7). Les règles
métier vivent exclusivement dans ``ProjectService`` ; cette couche se contente
de typer entrées/sorties Pydantic et de paginer. Aucun chemin filesystem interne
ne traverse ces schémas (décision D7 : sorties strictement publiques).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel

from orchestrator.models import (
    Project,
    ProjectCreate,
    ProjectEvent,
    ProjectSummary,
    ProjectUpdate,
    StatusChangeRequest,
)
from orchestrator.services import ProjectService

router = APIRouter(tags=["projects"])

#: Bornes de pagination — simples mais extensibles (§7 du cahier).
TAILLE_PAGE_PAR_DEFAUT = 50
TAILLE_PAGE_MAXIMALE = 200
#: Plafonds de sécurité pour les routes d'observabilité.
EVENEMENTS_HISTORIQUE_MAX = 500
ANOMALIES_INTEGRITE_MAX = 500


def get_project_service(request: Request) -> ProjectService:
    """Dépendance FastAPI : service partagé porté par l'application."""
    service: ProjectService = request.app.state.project_service
    return service


class ProjectListResponse(BaseModel):
    """Enveloppe de liste : paginée dès maintenant, évolutive sans rupture."""

    items: list[ProjectSummary]
    total: int
    limit: int
    offset: int


class IntegrityIssueOut(BaseModel):
    """Anomalie d'intégrité telle qu'exposée publiquement (sans chemin interne)."""

    project_id: str
    kind: str
    detail: str


@router.post(
    "/projects",
    response_model=Project,
    status_code=status.HTTP_201_CREATED,
    summary="Créer un projet",
)
def creer_projet(
    payload: ProjectCreate,
    service: ProjectService = Depends(get_project_service),
) -> Project:
    """Crée un projet en statut ``draft`` ; 409 si l'identifiant est déjà pris."""
    return service.create(payload)


@router.get(
    "/projects",
    response_model=ProjectListResponse,
    summary="Lister les projets",
)
def lister_projets(
    limit: int = Query(TAILLE_PAGE_PAR_DEFAUT, ge=1, le=TAILLE_PAGE_MAXIMALE),
    offset: int = Query(0, ge=0),
    service: ProjectService = Depends(get_project_service),
) -> ProjectListResponse:
    """Liste paginée, triée par mise à jour décroissante (départage par id)."""
    projets = service.list_projects()
    page = projets[offset : offset + limit]
    return ProjectListResponse(
        items=[ProjectSummary.model_validate(projet) for projet in page],
        total=len(projets),
        limit=limit,
        offset=offset,
    )


@router.get(
    "/projects/{project_id}",
    response_model=Project,
    summary="Consulter un projet",
)
def consulter_projet(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
) -> Project:
    """Détail validé à la lecture ; 404 si absent, 422 si données corrompues."""
    return service.get(project_id)


@router.patch(
    "/projects/{project_id}",
    response_model=Project,
    summary="Modifier un projet",
)
def modifier_projet(
    project_id: str,
    payload: ProjectUpdate,
    service: ProjectService = Depends(get_project_service),
) -> Project:
    """PATCH strict : nom, description, métadonnées — jamais id/statut/dates."""
    return service.update(project_id, payload)


@router.post(
    "/projects/{project_id}/status",
    response_model=Project,
    summary="Changer le statut",
)
def changer_statut(
    project_id: str,
    payload: StatusChangeRequest,
    service: ProjectService = Depends(get_project_service),
) -> Project:
    """Applique la machine à états ; 409 si la transition est interdite."""
    return service.change_status(project_id, payload.target)


@router.post(
    "/projects/{project_id}/archive",
    response_model=Project,
    summary="Archiver un projet",
)
def archiver_projet(
    project_id: str,
    service: ProjectService = Depends(get_project_service),
) -> Project:
    """Façade d'archivage (décision D8) : mêmes règles que ``/status``."""
    return service.archive(project_id)


@router.get(
    "/projects/{project_id}/history",
    response_model=list[ProjectEvent],
    summary="Historique d'audit d'un projet",
)
def historiser_projet(
    project_id: str,
    limit: int = Query(EVENEMENTS_HISTORIQUE_MAX, ge=1, le=EVENEMENTS_HISTORIQUE_MAX),
    service: ProjectService = Depends(get_project_service),
) -> list[ProjectEvent]:
    """Événements importants, du plus ancien au plus récent, plafonnés."""
    evenements = service.history(project_id)
    return evenements[-limit:]


@router.get(
    "/integrity",
    response_model=list[IntegrityIssueOut],
    summary="Contrôle d'intégrité du stockage",
)
def controler_integrite(
    service: ProjectService = Depends(get_project_service),
) -> list[IntegrityIssueOut]:
    """Rapport agrégé (F7) : n'échoue jamais, dresse la liste des anomalies."""
    anomalies = service.integrity_report()[: ANOMALIES_INTEGRITE_MAX]
    return [
        IntegrityIssueOut(project_id=item.project_id, kind=item.kind, detail=item.detail)
        for item in anomalies
    ]
