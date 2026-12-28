"""E11 — Pilotage opérationnel : console de configuration centralisée (lot E11-F08).

Écran unique (E11-D26) regroupant les paramètres E11 par section, application
immédiate après acceptation (D27), historique consultatif seulement (D28) et
confirmation renforcée des paramètres sensibles (D29). Les règles métier vivent
dans ``pilote/configuration.py`` ; les templates ne rendent que (contrainte
d'intégration n°1). Zéro JavaScript (D3) : formulaires natifs, redirections 303
avec bandeaux (pattern V1), lien d'annulation sans aucun effet métier.

Les paramètres E10 existants (intervalle de scan, Temporal, exécutions, registre
de projets…) restent gérés selon leur schéma et leurs règles propres — cette
console n'ouvre aucune seconde voie contradictoire (E11-D26).
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from orchestrator.config import load_settings
from orchestrator.errors import StorageError
from orchestrator.pilote import configuration as cfg_e11

#: Routes HTML volontairement hors schéma OpenAPI (réservé à l'API JSON) — doctrine V1.
router = APIRouter(include_in_schema=False)

_RACINE_WEB = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(_RACINE_WEB / "templates"))


def _retour_console(message: str | None, *, erreur: bool = False) -> RedirectResponse:
    """303 vers la console avec bandeau (pattern V1 — formulaires utilisables sans
    JavaScript) ; jamais vers un autre écran : une édition reste sur sa page."""
    cle = "erreur" if erreur else "info"
    return RedirectResponse(
        f"/usine/configuration?{cle}={quote(message or '')}", status_code=303
    )


@router.get("/usine/configuration")
def configuration(request: Request) -> HTMLResponse:
    """Console centralisée (E11-D26) : sections ordonnées, valeurs effectives
    courantes, marquage des paramètres sensibles (D29). Lecture seule — toute
    mutation passe par le formulaire explicite de la ligne concernée."""
    reglages = load_settings().factory
    return templates.TemplateResponse(
        request,
        "usine/configuration.html",
        {
            "sections": cfg_e11.sections_avec_valeurs(reglages),
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )


@router.post("/usine/configuration", response_model=None)  # union — doctrine V1
async def configuration_modifier(
    request: Request,
    section: str = Form(...),
    cle: str = Form(...),
    valeur: str = Form(...),
    confirmation: str | None = Form(default=None),
) -> HTMLResponse | RedirectResponse:
    """Modification d'un paramètre E11 — service ``pilote.configuration.appliquer``.

    Paramètre ordinaire : application immédiate (D27). Paramètre sensible (D29) :
    premier passage → page de confirmation détaillée (valeur actuelle, nouvelle
    valeur, conséquences, risques) sans aucun effet ; second passage avec
    ``confirmation=oui`` → application. Annuler/fermer la confirmation n'a aucun
    effet métier (principe E11-D08).
    """
    chemin = cfg_e11.chemin_configuration_defaut()
    try:
        resultat = cfg_e11.appliquer(
            chemin, section, cle, valeur, confirmer=(confirmation == "oui")
        )
    except (OSError, StorageError) as exc:
        return _retour_console(f"modification impossible — {exc}", erreur=True)
    if resultat.statut == cfg_e11.STATUT_CONFIRMATION_REQUISE:
        descr = resultat.descripteur
        assert descr is not None  # garanti par le service pour ce statut
        return templates.TemplateResponse(
            request,
            "usine/configuration_confirmation.html",
            {
                "descripteur": descr,
                "section": section,
                "cle": cle,
                "valeur_saisie": valeur.strip(),
                "valeur_courante": cfg_e11.representer(resultat.valeur_courante),
                "valeur_proposee": cfg_e11.representer(resultat.valeur_proposee),
                "info": request.query_params.get("info"),
                "erreur": request.query_params.get("erreur"),
            },
        )
    if resultat.statut == cfg_e11.STATUT_REFUSE:
        return _retour_console(resultat.message, erreur=True)
    return _retour_console(resultat.message)


@router.get("/usine/configuration/historique")
def configuration_historique(request: Request) -> HTMLResponse:
    """Historique consultatif des modifications de configuration (E11-D28) :
    date, paramètre, ancienne valeur, nouvelle valeur, périmètre, résultat.
    Aucune restauration n'est proposée — le retour arrière est une nouvelle
    modification. Journal illisible ou lignes corrompues : signalés honnêtement."""
    journal = cfg_e11.chemin_journal_global()
    entrees, motif, corrompues = cfg_e11.historique(journal)
    return templates.TemplateResponse(
        request,
        "usine/configuration_historique.html",
        {
            "entrees": entrees,
            "motif": motif,
            "corrompues": corrompues,
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )
