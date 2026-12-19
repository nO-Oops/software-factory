"""Interface Web HTMX/Jinja2 de la Software Factory V1 (jalon E6).

Trois écrans conformément au §8 du cahier des charges : liste, détail et
formulaire de création/modification. Les règles métier restent exclusivement
dans ``ProjectService`` ; les templates ne font que rendre. Les mutations de
statut utilisent HTMX (échange de fragment sans rechargement) ; les formulaires
soumettent nativement (POST → redirection 303), donc utilisables sans JavaScript.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from orchestrator.errors import DomainError, ProjectNotFoundError
from orchestrator.models import (
    MAX_DESCRIPTION_LENGTH,
    MAX_ID_LENGTH,
    MAX_NAME_LENGTH,
    Project,
    ProjectCreate,
    ProjectStatus,
    ProjectUpdate,
    can_transition,
)
from orchestrator.services import ProjectService

logger = logging.getLogger(__name__)

#: Routes HTML volontairement hors schéma OpenAPI (réservé à l'API JSON).
router = APIRouter(include_in_schema=False)

_RACINE_WEB = Path(__file__).resolve().parent
TEMPLATES_DIR = _RACINE_WEB / "templates"
STATICS_DIR = _RACINE_WEB / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

LIBELLES_STATUT: dict[ProjectStatus, str] = {
    ProjectStatus.DRAFT: "Brouillon",
    ProjectStatus.ACTIVE: "Actif",
    ProjectStatus.BLOCKED: "Bloqué",
    ProjectStatus.ARCHIVED: "Archivé",
}

LIBELLES_CIBLE: dict[ProjectStatus, str] = {
    ProjectStatus.ACTIVE: "Activer",
    ProjectStatus.BLOCKED: "Bloquer",
    ProjectStatus.ARCHIVED: "Archiver",
    ProjectStatus.DRAFT: "Restaurer en brouillon",  # inatteignable en V1 (D1)
}


def _service(request: Request) -> ProjectService:
    """Dépendance interne : service métier partagé porté par l'application."""
    service: ProjectService = request.app.state.project_service
    return service


def _rendre(request: Request, gabarit: str, contexte: dict[str, object]) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name=gabarit, context=contexte)


def _analyser_metadonnees(brut: str) -> tuple[dict[str, object] | None, str | None]:
    """Analyse la zone « métadonnées (JSON) » ; retourne (valeur, erreur)."""
    texte = brut.strip()
    if not texte:
        return {}, None
    try:
        donnees = json.loads(texte)
    except json.JSONDecodeError:
        return (
            None,
            "Métadonnées : JSON invalide — objet attendu, "
            'par exemple {"owner": "admin"}.',
        )
    if not isinstance(donnees, dict):
        return None, "Métadonnées : un objet JSON est attendu (paire clé/valeur)."
    return donnees, None


def _messages_validation(exc: ValidationError) -> list[str]:
    """Messages courts et sûrs pour l'utilisateur (sans trace interne)."""
    messages: list[str] = []
    for erreur in exc.errors()[:3]:
        champ = ".".join(str(piece) for piece in erreur["loc"]) or "(corps)"
        messages.append(f"{champ} : {erreur.get('msg', 'valeur invalide')}")
    return messages


def _contexte_carte(
    request: Request, projet: Project, *, info: str | None = None, erreur: str | None = None
) -> dict[str, object]:
    """Contexte commun de la carte détail (page complète ou fragment HTMX)."""
    actions = [
        (cible, LIBELLES_CIBLE[cible])
        for cible in ProjectStatus
        if can_transition(projet.status, cible)
    ]
    try:
        evenements = list(reversed(_service(request).history(projet.id)[-20:]))
    except DomainError:  # défensif : l'historique ne doit jamais casser la page
        evenements = []
    return {
        "projet": projet,
        "actions": actions,
        # E8.2 : la règle vit ici (couche Python), pas dans le template ;
        # un projet archivé ne propose aucune voie d'édition.
        "edition_possible": projet.status is not ProjectStatus.ARCHIVED,
        "evenements": evenements,
        "metadonnees_affichees": json.dumps(projet.metadata, indent=2, ensure_ascii=False),
        "libelles_statut": LIBELLES_STATUT,
        "info": info if info is not None else request.query_params.get("info"),
        "erreur": erreur if erreur is not None else request.query_params.get("erreur"),
    }


def _charger_ou_erreur(
    request: Request, project_id: str
) -> tuple[Project | None, HTMLResponse | None]:
    """Charge le projet ; en cas d'échec, fournit la page d'erreur prête."""
    try:
        return _service(request).get(project_id), None
    except ProjectNotFoundError:
        page = _rendre(
            request,
            "erreur.html",
            {"message": f"Le projet « {project_id} » n'existe pas.", "retour": "/"},
        )
        page.status_code = 404
        return None, page
    except DomainError as exc:
        page = _rendre(
            request,
            "erreur.html",
            {"message": f"Données du projet illisibles : {exc}", "retour": "/"},
        )
        page.status_code = 422
        return None, page


def _formulaire(
    request: Request,
    *,
    mode: str,
    projet: Project | None,
    valeurs: dict[str, str],
    erreurs: list[str],
    action: str,
    annuler: str,
) -> HTMLResponse:
    return _rendre(
        request,
        "formulaire_projet.html",
        {
            "mode": mode,
            "projet": projet,
            "valeurs": valeurs,
            "erreurs": erreurs,
            "action_form": action,
            "annuler": annuler,
            "limites": {
                "id": MAX_ID_LENGTH,
                "nom": MAX_NAME_LENGTH,
                "description": MAX_DESCRIPTION_LENGTH,
            },
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )


# ---------------------------------------------------------------------------
# Écran 1 — liste des projets
# ---------------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def accueil(request: Request) -> HTMLResponse:
    """Liste les projets (nom, identifiant, statut, mise à jour, consultation)."""
    try:
        projets = _service(request).list_projects()
    except DomainError as exc:  # défensif : la liste tolère déjà les projets corrompus
        logger.warning("Liste indisponible : %s", exc)
        projets = []
    return _rendre(
        request,
        "index.html",
        {
            "projets": projets,
            "libelles_statut": LIBELLES_STATUT,
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )


# ---------------------------------------------------------------------------
# Écran 3a — création
# ---------------------------------------------------------------------------


@router.get("/projets/nouveau", response_class=HTMLResponse)
def formulaire_creation(request: Request) -> HTMLResponse:
    return _formulaire(
        request,
        mode="creation",
        projet=None,
        valeurs={"id": "", "nom": "", "description": "", "metadonnees": ""},
        erreurs=[],
        action="/projets/nouveau",
        annuler="/",
    )


@router.post("/projets/nouveau", response_class=HTMLResponse, response_model=None)
def creer_projet_html(
    request: Request,
    id_projet: str = Form(...),
    nom: str = Form(...),
    description: str = Form(""),
    metadonnees: str = Form(""),
) -> HTMLResponse | RedirectResponse:
    """Création par formulaire natif ; succès → 303 vers le détail, échec → bandeau."""
    valeurs = {"id": id_projet, "nom": nom, "description": description, "metadonnees": metadonnees}
    action = "/projets/nouveau"

    donnees_meta, erreur_meta = _analyser_metadonnees(metadonnees)
    if erreur_meta is not None:
        return _formulaire(
            request, mode="creation", projet=None, valeurs=valeurs,
            erreurs=[erreur_meta], action=action, annuler="/",
        )

    try:
        payload = ProjectCreate(
            id=id_projet,
            name=nom,
            description=description.strip() or None,
            metadata=donnees_meta or {},
        )
    except ValidationError as exc:
        return _formulaire(
            request, mode="creation", projet=None, valeurs=valeurs,
            erreurs=_messages_validation(exc), action=action, annuler="/",
        )

    try:
        projet = _service(request).create(payload)
    except DomainError as exc:
        return _formulaire(
            request, mode="creation", projet=None, valeurs=valeurs,
            erreurs=[str(exc)], action=action, annuler="/",
        )

    return RedirectResponse(
        url=f"/projets/{projet.id}?info={quote('Projet créé.')}", status_code=303
    )


# ---------------------------------------------------------------------------
# Écran 2 — détail (+ mutations de statut en fragment HTMX)
# ---------------------------------------------------------------------------


@router.get("/projets/{project_id}", response_class=HTMLResponse)
def detail_projet(request: Request, project_id: str) -> HTMLResponse:
    projet, page_erreur = _charger_ou_erreur(request, project_id)
    if page_erreur is not None:
        return page_erreur
    assert projet is not None  # garantie par _charger_ou_erreur
    return _rendre(request, "detail.html", _contexte_carte(request, projet))


@router.post("/projets/{project_id}/statut", response_class=HTMLResponse)
def changer_statut_htmx(
    request: Request, project_id: str, cible: str = Form(...)
) -> HTMLResponse:
    """Mutation déclenchée par HTMX : renvoie la carte détail à échanger.

    Une transition interdite ne casse rien : la carte est rendue inchangée
    avec un bandeau d'erreur (la règle reste appliquée par le service).
    """
    statut_voul: ProjectStatus | None
    try:
        statut_voul = ProjectStatus(cible)
    except ValueError:
        statut_voul = None

    projet, page_erreur = _charger_ou_erreur(request, project_id)
    if page_erreur is not None:
        return page_erreur
    assert projet is not None

    if statut_voul is None:
        contexte = _contexte_carte(request, projet, erreur="Statut demandé inconnu.")
        return _rendre(request, "_carte_projet.html", contexte)

    try:
        _service(request).change_status(project_id, statut_voul)
    except DomainError as exc:
        frais, _ = _charger_ou_erreur(request, project_id)
        contexte = _contexte_carte(request, frais or projet, erreur=str(exc))
        return _rendre(request, "_carte_projet.html", contexte)

    projet_frais, _ = _charger_ou_erreur(request, project_id)
    libelle = LIBELLES_STATUT[(projet_frais or projet).status]
    contexte = _contexte_carte(
        request, projet_frais or projet, info=f"Statut actualisé : {libelle}."
    )
    return _rendre(request, "_carte_projet.html", contexte)


# ---------------------------------------------------------------------------
# Écran 3b — modification
# ---------------------------------------------------------------------------


@router.get("/projets/{project_id}/modifier", response_class=HTMLResponse)
def formulaire_modification(request: Request, project_id: str) -> HTMLResponse:
    projet, page_erreur = _charger_ou_erreur(request, project_id)
    if page_erreur is not None:
        return page_erreur
    assert projet is not None
    if projet.status is ProjectStatus.ARCHIVED:
        # E8.2 : aucun formulaire d'édition n'est proposé sur un projet archivé.
        page = _rendre(
            request,
            "erreur.html",
            {
                "message": f"Le projet « {project_id} » est archivé : lecture seule.",
                "retour": f"/projets/{project_id}",
            },
        )
        page.status_code = 409
        return page
    return _formulaire(
        request,
        mode="modification",
        projet=projet,
        valeurs={
            "id": projet.id,
            "nom": projet.name,
            "description": projet.description or "",
            "metadonnees": json.dumps(projet.metadata, indent=2, ensure_ascii=False),
        },
        erreurs=[],
        action=f"/projets/{projet.id}/modifier",
        annuler=f"/projets/{projet.id}",
    )


@router.post(
    "/projets/{project_id}/modifier", response_class=HTMLResponse, response_model=None
)
def modifier_projet_html(
    request: Request,
    project_id: str,
    nom: str = Form(...),
    description: str = Form(""),
    metadonnees: str = Form(""),
) -> HTMLResponse | RedirectResponse:
    """PATCH par formulaire natif ; succès → 303 vers le détail, échec → bandeau."""
    projet, page_erreur = _charger_ou_erreur(request, project_id)
    if page_erreur is not None:
        return page_erreur
    assert projet is not None

    valeurs = {
        "id": project_id,
        "nom": nom,
        "description": description,
        "metadonnees": metadonnees,
    }
    action = f"/projets/{project_id}/modifier"
    annuler = f"/projets/{project_id}"

    donnees_meta, erreur_meta = _analyser_metadonnees(metadonnees)
    if erreur_meta is not None:
        return _formulaire(
            request, mode="modification", projet=projet, valeurs=valeurs,
            erreurs=[erreur_meta], action=action, annuler=annuler,
        )

    try:
        payload = ProjectUpdate(
            name=nom,
            description=description.strip() or None,
            metadata=donnees_meta or {},
        )
    except ValidationError as exc:
        return _formulaire(
            request, mode="modification", projet=projet, valeurs=valeurs,
            erreurs=_messages_validation(exc), action=action, annuler=annuler,
        )

    try:
        _service(request).update(project_id, payload)
    except DomainError as exc:
        return _formulaire(
            request, mode="modification", projet=projet, valeurs=valeurs,
            erreurs=[str(exc)], action=action, annuler=annuler,
        )

    return RedirectResponse(
        url=f"/projets/{project_id}?info={quote('Modifications enregistrées.')}",
        status_code=303,
    )
