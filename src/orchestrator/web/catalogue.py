"""E11 — Pilotage opérationnel : catalogue et administration des Recipes (lot E11-F06).

Écrans HTML (zéro JavaScript — D3) posés sur le stock atelier E10 (D46) : inventaire
des versions publiées (lister = résoudre, D42), fiche détaillée avec manifeste haché
et historique du cycle de vie, dépôt de candidates par formulaire multipart (la limite
connue D47 est levée — ADR-070 pt 2) et actions humaines explicites (validation,
refus, publication write-once, indisponibilité/remise à disposition — D19/ADR-070).

Les règles vivent dans ``pilote/catalogue.py`` ; les templates ne rendent que
(contrainte d'intégration n°1). Ces routes sont montées **avant** le routeur usine :
les littéraux ``/usine/recipes…`` doivent primer sur toute correspondance générique.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from orchestrator.config import load_settings
from orchestrator.journal.evenements import horodatage_courant
from orchestrator.pilote import catalogue as cat_e11
from orchestrator.web.usine import (
    _fichiers_depot,  # privé mais même famille web — sémantique §9.2 identique
)

#: Routes HTML volontairement hors schéma OpenAPI (réservé à l'API JSON) — doctrine V1.
router = APIRouter(include_in_schema=False)

_RACINE_WEB = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(_RACINE_WEB / "templates"))


def _retour(url: str, message: str | None, *, erreur: bool = False) -> RedirectResponse:
    """303 avec bandeau (pattern V1 — aucun écran cassé, motif toujours rendu)."""
    cle = "erreur" if erreur else "info"
    separateur = "&" if "?" in url else "?"
    return RedirectResponse(f"{url}{separateur}{cle}={quote(message or '')}", status_code=303)


def _bandeaux(request: Request) -> dict[str, str | None]:
    parametres = request.query_params
    return {"info": parametres.get("info"), "erreur": parametres.get("erreur")}


@router.get("/usine/recipes")
async def recipes(request: Request) -> HTMLResponse:
    """Inventaire du stock atelier + file des candidates en attente (CA-1/CA-4)."""
    stock = load_settings().storage.recipes_root
    inventaire = cat_e11.inventorier(stock)
    return templates.TemplateResponse(
        request,
        "usine/recipes_liste.html",
        {
            "inventaire": inventaire,
            "stock": str(stock),
            "releve_le": horodatage_courant(),
            **_bandeaux(request),
        },
    )


@router.get("/usine/recipes/{bundle}/{libelle}", response_model=None)
async def fiche_recipe(
    request: Request, bundle: str, libelle: str
) -> RedirectResponse | HTMLResponse:
    """Fiche détaillée d'une version publiée — métadonnées réellement disponibles,
    manifeste haché fichier par fichier, historique du cycle de vie, action de
    disponibilité (CA-1/CA-2/CA-6)."""
    detail = cat_e11.detail_version(load_settings().storage.recipes_root, bundle, libelle)
    if detail is None:
        return _retour(
            "/usine/recipes",
            f"« {bundle}/{libelle} » introuvable au stock atelier (ou identifiants invalides)",
            erreur=True,
        )
    return templates.TemplateResponse(
        request,
        "usine/recipes_fiche.html",
        {
            "detail": detail,
            "releve_le": horodatage_courant(),
            **_bandeaux(request),
        },
    )


@router.post("/usine/recipes/candidats", response_model=None)
async def deposer_candidate_web(
    request: Request,
    bundle: str = Form(...),
    libelle: str = Form(""),  # vide → premier « vN » libre (même déterminisme que la route E10)
    fichier: UploadFile | None = File(None),
    sub_recipes: list[UploadFile] = File(default=[]),
    specifications: list[UploadFile] = File(default=[]),
    contenu: str = Form(""),
) -> RedirectResponse:
    """Dépôt d'une candidate (ADR-070 pt 2) — mêmes champs que la route E10 existante
    (limite D47 levée) ; contrôles automatiques immédiats ; RIEN n'est publié sans
    validation humaine explicite (CA-3/CA-4)."""
    fichiers, motif = await _fichiers_depot(fichier, sub_recipes, specifications, contenu)
    if fichiers is None:
        return _retour("/usine/recipes", motif or "dépôt refusé", erreur=True)
    resultat = cat_e11.deposer_candidate(
        load_settings().storage.recipes_root, bundle, libelle, fichiers
    )
    if not resultat.deposee:
        return _retour("/usine/recipes", resultat.motif or "dépôt refusé", erreur=True)
    mention_oracle = f" — oracles : {resultat.validation}" if resultat.validation else ""
    return _retour(
        "/usine/recipes",
        f"candidate « {resultat.bundle}@{resultat.libelle} » déposée "
        f"(id {(resultat.candidate_id or chr(63))[:8]}…) — statut : {resultat.statut}"
        f"{mention_oracle}"
        + (f" — {resultat.motif}" if resultat.motif else ""),
    )


@router.post("/usine/recipes/candidats/{candidate_id}/approuver")
async def approuver_candidate_web(request: Request, candidate_id: str) -> RedirectResponse:
    """Validation humaine explicite (CA-4) — réservée aux candidates aux contrôles réussis."""
    resultat = cat_e11.approuver_candidate(load_settings().storage.recipes_root, candidate_id)
    if not resultat.ok:
        return _retour("/usine/recipes", resultat.motif, erreur=True)
    return _retour(
        "/usine/recipes",
        "candidate validée — publication possible (action explicite séparée)",
    )


@router.post("/usine/recipes/candidats/{candidate_id}/refuser")
async def refuser_candidate_web(
    request: Request, candidate_id: str, motif: str = Form("")
) -> RedirectResponse:
    """Refus humain — la candidate reste non publiée et consultable (CA-4)."""
    resultat = cat_e11.refuser_candidate(
        load_settings().storage.recipes_root, candidate_id, motif.strip() or None
    )
    if not resultat.ok:
        return _retour("/usine/recipes", resultat.motif, erreur=True)
    return _retour("/usine/recipes", "candidate refusée — conservée non publiée pour consultation")


@router.post("/usine/recipes/candidats/{candidate_id}/publier")
async def publier_candidate_web(request: Request, candidate_id: str) -> RedirectResponse:
    """Publication write-once d'une candidate validée — délègue à ``publier_recipe``
    (oracles rejoués, création exclusive, empreinte, traçage global D46/ADR-046)."""
    resultat = cat_e11.publier_candidate(
        load_settings().storage.recipes_root,
        candidate_id,
        repertoire_logs=load_settings().logging.root,
    )
    if not resultat.ok:
        return _retour("/usine/recipes", resultat.motif, erreur=True)
    courte = (resultat.empreinte or "")[:16]
    return _retour(
        "/usine/recipes",
        f"candidate publiée au stock atelier (write-once §9.2/D46) — empreinte SHA-256 {courte}…",
    )


@router.post("/usine/recipes/{bundle}/{libelle}/disponibilite", response_model=None)
async def basculer_disponibilite(
    request: Request, bundle: str, libelle: str, action: str = Form(...)
) -> RedirectResponse:
    """Indisponibilité immédiate pour les nouveaux lancements (D19) ou remise à
    disposition — actions explicites tracées, jamais de suppression physique (CA-6)."""
    destination = f"/usine/recipes/{bundle}/{libelle}"
    if action == "marquer_indisponible":
        resultat = cat_e11.marquer_indisponible(
            load_settings().storage.recipes_root, bundle, libelle
        )
        message = (
            f"« {bundle}/{libelle} » marquée indisponible — exclue des nouveaux "
            "lancements ; exécutions engagées inchangées"
        )
    elif action == "remettre_disponible":
        resultat = cat_e11.remettre_disponible(
            load_settings().storage.recipes_root, bundle, libelle
        )
        message = f"« {bundle}/{libelle} » remise à disposition"
    else:
        return _retour(destination, f"action de disponibilité inconnue : « {action} »", erreur=True)
    if not resultat.ok:
        return _retour(destination, resultat.motif, erreur=True)
    return _retour(destination, message)
