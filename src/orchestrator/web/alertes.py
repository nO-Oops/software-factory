"""E11-F03 — Routeur web des alertes (conception §6.3, ADR-069).

``GET /usine/alertes`` : alertes actives + historique résolu, filtres locaux
(gravité, projet, catégorie, période) et pagination ordinaire (ARB-11). Aucune
recherche transversale, aucun export, aucune notification externe (interdits E11) ;
la résolution n'est jamais une action manuelle — elle découle de la vérification
effective opérée par la dérivation (§6.3, D09).
"""

from __future__ import annotations

import math
from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from orchestrator.config import load_settings
from orchestrator.journal.evenements import horodatage_courant
from orchestrator.pilote import alertes as pilote_alertes

router = APIRouter(include_in_schema=False)

_RACINE_WEB = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(_RACINE_WEB / "templates"))


@router.get("/usine/alertes")
async def ecran_alertes(
    request: Request,
    gravite: str = Query("", description="Filtre local — gravité close (D09)"),
    projet: str = Query("", description="Filtre local — slug du projet inscrit"),
    categorie: str = Query("", description="Filtre local — catégorie stabilisée"),
    periode: str = Query("tout", description="Filtre local — fenêtre relative"),
    page: int = Query(1, ge=1, description="Page ordinaire (ARB-11)"),
) -> HTMLResponse:
    """Écran Alertes — relevé frais à chaque visite (fraîcheur honnête, §6.3)."""
    reglages = load_settings()
    slugs = sorted(str(slug) for slug in reglages.factory.projets)
    toutes, motifs_lecture = pilote_alertes.collecter_toutes(reglages)
    comptes, motifs_comptes = pilote_alertes.agreger_actives(reglages)
    motifs = tuple(motifs_lecture) + tuple(
        motif for motif in motifs_comptes if motif not in motifs_lecture
    )

    # Filtres locaux — toute valeur hors ensembles clos est ignorée avec franchise.
    avis_filtres: list[str] = []
    gravite_eff = gravite if gravite in pilote_alertes.GRAVITES_VALIDES else ""
    if gravite and not gravite_eff:
        avis_filtres.append(f"gravité « {gravite} » inconnue — filtre ignoré (ensembles clos D09)")
    periode_eff = periode if periode in pilote_alertes.PERIODES else ""
    if periode and not periode_eff:
        avis_filtres.append(f"période « {periode} » inconnue — filtre ignoré")
    selection = pilote_alertes.filtrer(
        toutes,
        gravite=gravite_eff or None,
        projet=projet or None,
        categorie=categorie or None,
        periode=periode_eff or None,
    )
    ordonnee = pilote_alertes.trier_affichage(selection)
    actives = [alerte for alerte in ordonnee if alerte.etat is pilote_alertes.EtatAlerte.ACTIVE]
    resolues = [alerte for alerte in ordonnee if alerte.etat is pilote_alertes.EtatAlerte.RESOLUE]

    # Pagination ordinaire (ARB-11) — éléments par page configurés (F08).
    par_page = max(1, int(reglages.factory.affichage.elements_par_page))
    total_pages = max(1, math.ceil(len(ordonnee) / par_page))
    page_eff = min(page, total_pages)
    depart = (page_eff - 1) * par_page
    page_courante = ordonnee[depart : depart + par_page]

    categories_vues = sorted({alerte.categorie for alerte in toutes})
    return templates.TemplateResponse(
        request,
        "usine/alertes.html",
        {
            "actives": [a for a in page_courante if a.etat is pilote_alertes.EtatAlerte.ACTIVE],
            "resolues": [a for a in page_courante if a.etat is pilote_alertes.EtatAlerte.RESOLUE],
            "nb_actives_total": len(actives),
            "nb_resolues_total": len(resolues),
            "comptes": comptes,
            "gravites": pilote_alertes.ORDRE_GRAVITES,
            "libelles_gravites": pilote_alertes.LIBELLES_GRAVITES,
            "tons_gravites": pilote_alertes.TONS_GRAVITES,
            "periodes": list(pilote_alertes.PERIODES),
            "categories_vues": categories_vues,
            "slugs": slugs,
            "filtres": {
                "gravite": gravite_eff,
                "projet": projet,
                "categorie": categorie,
                "periode": periode_eff,
            },
            "avis_filtres": avis_filtres,
            "motifs": motifs,
            "page": page_eff,
            "total_pages": total_pages,
            "par_page": par_page,
            "releve_le": horodatage_courant(),
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )
