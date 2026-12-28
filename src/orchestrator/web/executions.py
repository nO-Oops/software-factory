"""E11 — Pilotage opérationnel : observabilité des exécutions (lot E11-F04).

Deux écrans HTML en lecture seule (zéro JavaScript — D3) : la liste des runs du
projet (plus récents d'abord, paginée selon ARB-11/ADR-074) et la fiche de
synthèse d'un run (suivi technique ``runs/<run-id>.json`` + journal + livrable +
journaux techniques paginés et masqués). Les règles vivent dans
``pilote/executions.py`` ; les templates ne rendent que (contrainte d'intégration
n°1). La fraîcheur est honnête : chaque page porte l'horodatage UTC de sa lecture
(ARIA-075/ADR-075 — aucune promesse de temps réel sans mécanisme associé).

Ces routes sont montées **avant** le routeur usine : les littéraux
``/usine/<slug>/executions…`` doivent primer sur toute correspondance générique.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from orchestrator.config import load_settings
from orchestrator.pilote import executions as obs_e11

#: Routes HTML volontairement hors schéma OpenAPI (réservé à l'API JSON) — doctrine V1.
router = APIRouter(include_in_schema=False)

_RACINE_WEB = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(_RACINE_WEB / "templates"))

_FLUX_VALIDES = ("tout", "sortie", "erreurs")


def _retour(url: str, message: str | None, *, erreur: bool = False) -> RedirectResponse:
    """303 avec bandeau (pattern V1 — aucun écran cassé, motif toujours rendu)."""
    cle = "erreur" if erreur else "info"
    separateur = "&" if "?" in url else "?"
    return RedirectResponse(f"{url}{separateur}{cle}={quote(message or '')}", status_code=303)


def _racine_projet(slug: str) -> Path | None:
    """Racine effective d'un projet inscrit au registre (D44) — ``None`` si absent."""
    inscrit = load_settings().factory.projets.get(slug)
    return inscrit.root if inscrit is not None else None


def _page_entiere(brut: str | None) -> int:
    try:
        return int(brut or "1")
    except ValueError:
        return 1  # paramètre mal formé — page 1 honnête plutôt qu'erreur obscure


@router.get("/usine/{slug}/executions", response_model=None)  # union — doctrine V1
def liste_executions(request: Request, slug: str) -> HTMLResponse | RedirectResponse:
    """Historique des exécutions du projet — plus récentes d'abord. La purge
    paresseuse des journaux expirés (ARB-02/ADR-066) est déclenchée ici même :
    consulter, c'est aussi conserver selon la rétention adoptée."""
    reglages = load_settings().factory
    racine = _racine_projet(slug)
    if racine is None:
        return _retour("/usine", f"projet « {slug} » absent du registre (D44).", erreur=True)
    resultat = obs_e11.lister_executions(
        racine, jours_conservation=reglages.conservation.jours_conservation_logs
    )
    par_page = max(reglages.affichage.elements_par_page, 1)
    nb_pages = max(-(-resultat.nb_total // par_page), 1)
    page = min(max(_page_entiere(request.query_params.get("page")), 1), nb_pages)
    debut = (page - 1) * par_page
    return templates.TemplateResponse(
        request,
        "usine/executions_liste.html",
        {
            "slug": slug,
            "resumes": resultat.resumes[debut : debut + par_page],
            "nb_total": resultat.nb_total,
            "page": page,
            "nb_pages": nb_pages,
            "purges": resultat.purges,
            "journal_motif": resultat.journal_motif,
            "releve_le": resultat.releve_le,
            "formater_duree": obs_e11.formater_duree,
            # Bandeaux après 303 (pattern V1).
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )


@router.get("/usine/{slug}/executions/{run_id}", response_model=None)  # union — doctrine V1
def fiche_execution(request: Request, slug: str, run_id: str) -> HTMLResponse | RedirectResponse:
    """Fiche de synthèse d'une exécution (E11-F04) — assemblage honnête : suivi
    technique, journal, verdicts D51, livrable §3.1, captures paginées et masquées.
    Un run inconnu de ce projet redirige vers la liste avec un motif explicite."""
    reglages = load_settings().factory
    url_liste = f"/usine/{slug}/executions"
    racine = _racine_projet(slug)
    if racine is None:
        return _retour("/usine", f"projet « {slug} » absent du registre (D44).", erreur=True)
    fiche = obs_e11.lire_fiche(racine, run_id)
    if fiche is None:
        return _retour(
            url_liste,
            f"exécution « {run_id} » inconnue pour ce projet — suivi technique absent.",
            erreur=True,
        )
    niveau = request.query_params.get("niveau", "tout")
    if niveau not in _FLUX_VALIDES:
        niveau = "tout"  # filtre inconnu — vue complète honnête plutôt qu'écran vide
    logs = obs_e11.lire_logs(
        racine,
        run_id,
        niveau=niveau,  # type: ignore[arg-type]
        page=_page_entiere(request.query_params.get("page")),
        lignes_par_page=max(reglages.affichage.lignes_logs_affichees, 1),
        jours_conservation=reglages.conservation.jours_conservation_logs,
    )
    return templates.TemplateResponse(
        request,
        "usine/executions_fiche.html",
        {
            "slug": slug,
            "fiche": fiche,
            "logs": logs,
            "niveau": niveau,
            "formater_duree": obs_e11.formater_duree,
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )
