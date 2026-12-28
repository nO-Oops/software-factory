"""E11 — Pilotage opérationnel : diagnostics et réconciliation contrôlée (lot E11-F07).

Écran HTML (zéro JavaScript — D3) : santé des six composants (ADR-071), derniers
scans historisés, propositions de correction issues de la matrice ADR-072 avec leurs
justification/préconditions/risque/effet attendus, décisions humaines explicites par
correction (approbation revalidée REC-023, refus tracés CA-6) et historique intégral
(E11-D25). Le scan manuel ajoute un passage sans toucher à la cadence (REC-021).

Les règles vivent dans ``pilote/diagnostics.py`` / ``pilote/scan_manuel.py`` ; les
templates ne rendent que (contrainte d'intégration n°1). Monté **avant** le routeur
usine : les littéraux ``/usine/diagnostics…`` priment sur tout gabarit dynamique.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from orchestrator.config import load_settings
from orchestrator.pilote import diagnostics as diag_e11
from orchestrator.pilote import scan_manuel as scan_e11
from orchestrator.pilote.diagnostics import LIBELLES_ACTIONS

#: Routes HTML volontairement hors schéma OpenAPI (réservé à l'API JSON) — doctrine V1.
router = APIRouter(include_in_schema=False)

_RACINE_WEB = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(_RACINE_WEB / "templates"))


def _retour(url: str, message: str | None, *, erreur: bool = False) -> RedirectResponse:
    """303 avec bandeau (pattern V1 — aucun écran cassé, motif toujours rendu)."""
    cle = "erreur" if erreur else "info"
    separateur = "&" if "?" in url else "?"
    return RedirectResponse(f"{url}{separateur}{cle}={quote(message or '')}", status_code=303)


@router.get("/usine/diagnostics")
async def ecran_diagnostics(request: Request) -> HTMLResponse:
    """Diagnostic complet à la demande (E11-D22) — sondes, propositions en attente,
    historique. Sans approbation, rien d'autre que les flux d'histoire n'est modifié."""
    reglages = load_settings()
    rapport = diag_e11.diagnostiquer(reglages)
    pendantes, motif_file = diag_e11.propositions_en_attente(reglages)
    historique, motif_histoire = diag_e11.historique_diagnostics(reglages, limite=20)
    scans, motif_scans = diag_e11.lire_scans(reglages.logging.root, limite=8)
    parametres = request.query_params
    return templates.TemplateResponse(
        request,
        "usine/diagnostics.html",
        {
            "rapport": rapport,
            "pendantes": pendantes,
            "libelles_actions": LIBELLES_ACTIONS,
            "historique": historique,
            "scans": scans,
            "motif_file": motif_file,
            "motif_histoire": motif_histoire,
            "motif_scans": motif_scans,
            "info": parametres.get("info"),
            "erreur": parametres.get("erreur"),
        },
    )


@router.post("/usine/diagnostics/scan")
async def declencher_scan_manuel(request: Request) -> RedirectResponse:
    """Scan manuel — un passage ajouté, cadence périodique intacte (REC-021)."""
    resultat = scan_e11.scan_manuel(load_settings())
    resume = " ; ".join(f"{slug} : {statut}" for slug, statut in resultat.resultats)
    destail = resume if resume else "aucun projet inscrit"
    message = f"scan manuel {resultat.tick_id} — {destail}"
    if resultat.motifs_ecriture:
        return _retour(
            "/usine/diagnostics",
            message + " — mais historisation : " + " ; ".join(resultat.motifs_ecriture),
            erreur=True,
        )
    return _retour("/usine/diagnostics", message)


@router.post("/usine/diagnostics/propositions/{prop_id}/approuver")
async def approuver_proposition(request: Request, prop_id: str) -> RedirectResponse:
    """Approbation humaine explicite PAR correction — revalidation des préconditions
    juste avant application (REC-023) ; état changé ⇒ différé tracé (CA-6)."""
    decision = diag_e11.acter_decision(
        prop_id, approuver=True, motif=None, reglages=load_settings()
    )
    if decision.proposition is None:
        return _retour("/usine/diagnostics", decision.motif or "décision impossible", erreur=True)
    etiquette = LIBELLES_ACTIONS.get(decision.proposition.action, decision.proposition.action)
    if decision.statut == "approuvee":
        detail = decision.application if decision.application else "résultat enregistré"
        return _retour(
            "/usine/diagnostics",
            f"correction « {etiquette} » approuvée puis appliquée — {detail}",
        )
    if decision.statut == "differee":
        return _retour(
            "/usine/diagnostics",
            f"correction « {etiquette} » différée après revalidation — {decision.motif} "
            "(tracé au journal)",
            erreur=True,
        )
    return _retour("/usine/diagnostics", decision.motif or "décision impossible", erreur=True)


@router.post("/usine/diagnostics/propositions/{prop_id}/refuser")
async def refuser_proposition(
    request: Request, prop_id: str, motif: str = Form("")
) -> RedirectResponse:
    """Refus humain — tracé dans l'historique intégral (CA-6), aucune modification."""
    decision = diag_e11.acter_decision(
        prop_id, approuver=False, motif=motif.strip() or None, reglages=load_settings()
    )
    if decision.proposition is None:
        return _retour("/usine/diagnostics", decision.motif or "décision impossible", erreur=True)
    return _retour("/usine/diagnostics", "correction refusée — décision tracée dans l'historique")
