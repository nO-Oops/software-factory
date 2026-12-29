"""E11-F02 — Routeur du détail projet : coque + quatre onglets (conception §5.2).

``GET /usine/{slug}`` ouvre la coque avec l'onglet par défaut (Workflow) ;
``GET /usine/{slug}/{onglet}`` sert workflow | fonctionnalites | activite | alertes
(ensemble clos — toute autre valeur est refusée franchement). L'en-tête d'état est
un fragment autonome (``/usine/{slug}/etat``) rechargé par polling HTMX léger à
l'intervalle configuré ``interface.intervalle_actualisation_s`` (ARB-01/ADR-065,
bornes [2..300]) — zéro JavaScript maison (D3), bibliothèque vendorisée seule.

Composition sans duplication (§5.1) : les groupes par position viennent du modèle
E10 ``web.usine._donnees_projet``, la chronologie et les agrégats de
``pilote.lecture``, les alertes du cycle de vie F03 ``pilote.alertes``. Ce
routeur est monté **après** ``web_usine`` : les routes E10 existantes
(`/journal`, `/modifier`, `/executions`…) gardent la priorité sur le motif
générique ``{onglet}``. Toute erreur d'une source est visible dans l'onglet
concerné — jamais une liste vide trompeuse (REC-005, §11).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from orchestrator.config import Settings, load_settings
from orchestrator.features.positions import Position
from orchestrator.pilote import alertes as pilote_alertes
from orchestrator.pilote import lecture as pilote_lecture
from orchestrator.web.usine import _donnees_projet, _racine_projet

router = APIRouter(include_in_schema=False)

_RACINE_WEB = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(_RACINE_WEB / "templates"))

#: Quatre onglets — ensemble clos F02 (cahier §4 : « Workflow, Fonctionnalités,
#: Activité et Alertes »). Tout autre segment est refusé avec franchise.
ONGLETS: dict[str, str] = {
    "workflow": "Workflow",
    "fonctionnalites": "Fonctionnalités",
    "activite": "Activité",
    "alertes": "Alertes",
}

ONGLET_PAR_DEFAUT = "workflow"

TEMPLATES_ONGLETS: dict[str, str] = {
    "workflow": "usine/projet_workflow.html",
    "fonctionnalites": "usine/projet_fonctionnalites.html",
    "activite": "usine/projet_activite.html",
    "alertes": "usine/projet_alertes.html",
}


def _retour_shell(
    message: str | None, *, erreur: bool = False, slug: str = "", onglet: str = ONGLET_PAR_DEFAUT
) -> RedirectResponse:
    """303 vers la coque projet — les pages F02 ne font jamais quitter le détail
    (esprit §12), même en cas d'erreur. Motif porté par le bandeau ``info=``/``erreur=``."""
    cle = "erreur" if erreur else "info"
    return RedirectResponse(
        f"/usine/{slug}/{onglet}?{cle}={quote(message or '')}", status_code=303
    )


def _bandeaux(request: Request) -> dict[str, str]:
    """Bandeaux après 303 (pattern V1) — lus depuis la chaîne de requête."""
    return {
        "info": request.query_params.get("info", ""),
        "erreur": request.query_params.get("erreur", ""),
    }


def _charger(slug: str) -> tuple[Settings, Path, dict[str, Any]] | None:
    """Bases d'affichage : réglages relus à chaque requête (D26), racine du registre
    (D44) et modèle E10 ``_donnees_projet`` — ``None`` si le projet est absent."""
    reglages = load_settings()
    racine = _racine_projet(reglages.factory, slug)
    if racine is None:
        return None
    return reglages, racine, _donnees_projet(racine)


def _positions_affichees(donnees: dict[str, Any]) -> list[dict[str, Any]]:
    """Douze positions dans l'ordre de déclaration E10, avec leurs membres —
    rendues sans réinterprétation (cahier F02 §4) ; un groupe absent vaut vide."""
    groupes = {
        str(groupe.get("position", "")): groupe for groupe in donnees.get("positions", [])
    }
    affichees: list[dict[str, Any]] = []
    for position in Position:
        groupe = groupes.get(str(position), {})
        membres = groupe.get("membres", []) if isinstance(groupe, dict) else []
        affichees.append(
            {
                "position": str(position),
                "nb": len(membres) if isinstance(membres, list) else 0,
                "noms": [
                    str(membre.get("nom", "?"))
                    for membre in (membres if isinstance(membres, list) else [])
                ],
            }
        )
    return affichees


async def _afficher(
    request: Request,
    slug: str,
    onglet: str,
    *,
    position: str = "",
    famille: str = "",
    periode: str = "tout",
    page: int = 1,
) -> HTMLResponse | RedirectResponse:
    """Construction commune des quatre onglets — contexte partagé puis enrichissements
    locaux (filtres validés contre les ensembles clos, pagination ARB-11)."""
    bases = _charger(slug)
    if bases is None:
        return _retour_shell(
            f"projet « {slug} » absent du registre ou racine manquante (D44)",
            erreur=True,
            slug=slug,
            onglet=onglet,
        )
    reglages, racine, donnees = bases
    agreges = pilote_lecture.agreges_en_tete(
        reglages, slug=slug, racine=racine, donnees_projet=donnees
    )
    par_page = max(1, int(reglages.factory.affichage.elements_par_page))
    avis_filtres: list[str] = []

    contexte: dict[str, Any] = {
        "request": request,
        "slug": slug,
        "onglet": onglet,
        "libelle_onglet": ONGLETS[onglet],
        "onglets": ONGLETS,
        "donnees": donnees,
        "agreges": agreges,
        "distribution": pilote_lecture.construire_distribution(
            pilote_lecture.compter_positions(donnees.get("positions", []))
        ),
        "positions_affichees": _positions_affichees(donnees),
        "intervalle_actualisation_s": reglages.factory.interface.intervalle_actualisation_s,
        "par_page": par_page,
        "avis_filtres": avis_filtres,
        **_bandeaux(request),
    }

    if onglet == "fonctionnalites":
        plats = pilote_lecture.aplatir_positions(donnees.get("positions", []))
        selection, avis = pilote_lecture.filtrer_par_position(plats, position=position)
        if avis:
            avis_filtres.append(avis)
        page_selection, total_pages, page_eff = pilote_lecture.paginer(
            selection, page, par_page
        )
        contexte.update(
            {
                "membres": page_selection,
                "nb_avant_filtre": len(plats),
                "total_pages": total_pages,
                "page": page_eff,
                # Valeurs EFFECTIVES uniquement — jamais de reflet non validé.
                "filtres": {"position": position if not avis else ""},
            }
        )

    elif onglet == "activite":
        entrees = list(agreges.get("chronologie", []))
        famille_eff = famille if famille in pilote_lecture.FAMILLES_VALIDES else ""
        if famille and not famille_eff:
            avis_filtres.append(
                f"famille « {famille} » inconnue — filtre ignoré "
                "(quatre familles closes F02 : transitions, exécutions, décisions, constats)"
            )
        if famille_eff:
            entrees = [entree for entree in entrees if entree.famille == famille_eff]
        page_selection, total_pages, page_eff = pilote_lecture.paginer(
            entrees, page, par_page
        )
        contexte.update(
            {
                "entrees": page_selection,
                "nb_avant_filtre": len(list(agreges.get("chronologie", []))),
                "total_pages": total_pages,
                "page": page_eff,
                "familles": pilote_lecture.LIBELLES_FAMILLES,
                "filtres": {"famille": famille_eff},
                "motifs_chronologie": list(agreges.get("motifs_chronologie", [])),
            }
        )

    elif onglet == "alertes":
        periode_eff = periode if periode in pilote_alertes.PERIODES else ""
        if periode and not periode_eff:
            avis_filtres.append(
                f"période « {periode} » inconnue — filtre ignoré (ensembles clos D09)"
            )
        toutes, motifs_alertes = pilote_alertes.collecter_toutes(reglages)
        selection_proj = pilote_alertes.filtrer(
            toutes, projet=slug, periode=periode_eff or None
        )
        ordonnee = pilote_alertes.trier_affichage(selection_proj)
        page_selection, total_pages, page_eff = pilote_lecture.paginer(
            ordonnee, page, par_page
        )
        actives_page = [
            alerte
            for alerte in page_selection
            if alerte.etat is pilote_alertes.EtatAlerte.ACTIVE
        ]
        resolues_page = [
            alerte
            for alerte in page_selection
            if alerte.etat is not pilote_alertes.EtatAlerte.ACTIVE
        ]
        contexte.update(
            {
                "actives": actives_page,
                "resolues": resolues_page,
                "total_pages": total_pages,
                "page": page_eff,
                "nb_actives_total": sum(
                    1
                    for alerte in selection_proj
                    if alerte.etat is pilote_alertes.EtatAlerte.ACTIVE
                ),
                "nb_resolues_total": sum(
                    1
                    for alerte in selection_proj
                    if alerte.etat is not pilote_alertes.EtatAlerte.ACTIVE
                ),
                "gravites": list(pilote_alertes.ORDRE_GRAVITES),
                "libelles_gravites": pilote_alertes.LIBELLES_GRAVITES,
                "tonnes_gravites": pilote_alertes.TONS_GRAVITES,
                "periodes": list(pilote_alertes.PERIODES),
                "filtres": {"periode": periode_eff},
                "motifs_alertes": list(motifs_alertes),
            }
        )

    else:  # workflow — contenu entièrement porté par le contexte commun
        contexte.update({"total_pages": 1, "page": 1, "filtres": {}})

    return templates.TemplateResponse(request, TEMPLATES_ONGLETS[onglet], contexte)


@router.get("/usine/{slug}/etat", response_model=None)
async def etat_fragment(request: Request, slug: str) -> HTMLResponse | RedirectResponse:
    """Fragment d'état de l'en-tête — pollé par HTMX (ARB-01/ADR-065).

    Déclaré **avant** ``{onglet}`` pour que « etat » ne soit jamais capturé comme
    un onglet. Autonomisant : le fragment rendu porte ses propres attributs de
    polling, il survit à son propre échange ``outerHTML``.
    """
    bases = _charger(slug)
    if bases is None:
        return _retour_shell(
            f"projet « {slug} » absent du registre ou racine manquante (D44)",
            erreur=True,
            slug=slug,
        )
    reglages, racine, donnees = bases
    agreges = pilote_lecture.agreges_en_tete(
        reglages, slug=slug, racine=racine, donnees_projet=donnees
    )
    return templates.TemplateResponse(
        request,
        "usine/_projet_etat.html",
        {
            "request": request,
            "slug": slug,
            "agreges": agreges,
            "intervalle_actualisation_s": reglages.factory.interface.intervalle_actualisation_s,
            **_bandeaux(request),
        },
    )


@router.get("/usine/{slug}", response_model=None)
async def projet_defaut(request: Request, slug: str) -> HTMLResponse | RedirectResponse:
    """Coque projet — onglet par défaut Workflow (conception : « coque + onglet par
    défaut »). Monté après ``web_usine`` : aucune route E10 n'est éclipsée."""
    return await _afficher(request, slug, ONGLET_PAR_DEFAUT)


@router.get("/usine/{slug}/{onglet}", response_model=None)
async def projet_onglet(
    request: Request,
    slug: str,
    onglet: str,
    position: str = Query("", description="Filtre local — douze positions E10"),
    famille: str = Query("", description="Filtre local — quatre familles de chronologie"),
    periode: str = Query("tout", description="Filtre local — fenêtre relative (D09)"),
    page: int = Query(1, ge=1, description="Page ordinaire (ARB-11)"),
) -> HTMLResponse | RedirectResponse:
    """Quatre onglets — ensemble clos F02 ; toute autre valeur est refusée franchement."""
    if onglet not in ONGLETS:
        return _retour_shell(
            f"onglet « {onglet} » inconnu — ensemble clos F02 "
            "(workflow, fonctionnalites, activite, alertes)",
            erreur=True,
            slug=slug,
        )
    return await _afficher(
        request,
        slug,
        onglet,
        position=position,
        famille=famille,
        periode=periode,
        page=page,
    )
