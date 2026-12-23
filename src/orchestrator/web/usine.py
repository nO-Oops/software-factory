"""Interface Web de l'usine (E10.10) — poursuite HTMX/Jinja2, zéro CDN (D3).

Visibilité et décisions humaines (§7.3/§8.4) : fonctionnalités par position, motifs de
non-admission (§4.2 — verdicts recalculés D27), constats persistants (D31), formulaires
d'approbation/refus, autorisations de reprise (§8.4 — événement journal « deblocage »
détecté par le scanner au tick suivant : **aucune intention n'est émise directement par
l'interface**), bouton d'arrêt (§8.5), retour manuel en ``backlog`` des non-admis
(§4.2/D14 — atomique/tracé/loggué via le lanceur), annulation (§4.5 — signal si workflow
ouvert, sinon mouvement direct tracé), réglage de l'intervalle (§10/D26 — appliqué au
tick suivant).

Le glisser-déposer manuel n'autorise jamais rien (§4.2) : seuls des formulaires explicites
existent, chacun tracé sans identité d'acteur (D16). Les écrans projets V1 sont préservés —
routeur séparé ; les règles métier restent dans les services et primitives (§9.3), les
templates ne font que rendre."""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import yaml
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from orchestrator.config import (
    CONFIG_ENV_VAR,
    DEFAULT_CONFIG_PATH,
    FactorySettings,
    load_settings,
    resoudre_workflow,
)
from orchestrator.errors import StorageError
from orchestrator.features.admission import FICHIER_CONTRAT, evaluer_dossier_ready
from orchestrator.features.contract import decharger
from orchestrator.features.graph import construire_graphe_effectif
from orchestrator.features.mouvements import (
    FonctionnaliteIntrouvableError,
    MouvementRefuseError,
    VerrouIndisponibleError,
    localiser,
)
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.features.publication import publier_recipe
from orchestrator.features.squelette import creer_squelette
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal
from orchestrator.scanner.intentions import NatureIntention, emettre, nouvelle_intention
from orchestrator.workflows.activites import deplacer_fonctionnalite

if TYPE_CHECKING:  # pragma: no cover — les vues ne touchent jamais Temporal (import local)
    from orchestrator.workflows.lancement import LanceurTemporal

logger = logging.getLogger(__name__)

#: Routes HTML volontairement hors schéma OpenAPI (réservé à l'API JSON) — doctrine V1.
router = APIRouter(include_in_schema=False)

_RACINE_WEB = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(_RACINE_WEB / "templates"))


# -- Helpers ------------------------------------------------------------------------------


def _reglages_factory() -> FactorySettings:
    """Réglages fabrique relus à chaque requête (§10/D26 — toute modification s'applique
    au tick suivant ; la configuration n'est jamais mise en cache côté interface)."""
    return load_settings().factory


def _racine_projet(reglages: FactorySettings, slug: str) -> Path | None:
    """Racine du projet depuis le registre (D44) — ``None`` si absent ou racine manquante."""
    projet = reglages.projets.get(slug)  # type: ignore[arg-type]
    if projet is None or not Path(projet.root).is_dir():
        return None
    return Path(projet.root)


def _retour(message: str | None, *, erreur: bool = False) -> RedirectResponse:
    """303 vers l'écran usine avec bandeau (pattern V1 — formulaires utilisables sans
    JavaScript)."""
    cle = "erreur" if erreur else "info"
    return RedirectResponse(f"/usine?{cle}={quote(message or '')}", status_code=303)


async def _lanceur(request: Request) -> LanceurTemporal:
    """Lanceur des signaux — injecté (tests via ``app.state.usine_lanceur``) ou Temporal
    réel construit paresseusement. Les vues ne touchent jamais Temporal : seule une action
    humaine (§7.3/§8.5) le fait, et un serveur injoignable produit un bandeau honnête —
    l'écran usine continue de fonctionner."""
    lanceur = getattr(request.app.state, "usine_lanceur", None)
    if lanceur is not None:
        return lanceur  # type: ignore[no-any-return]
    from orchestrator.workflows.lancement import LanceurTemporalReel  # local — isolation
    from orchestrator.workflows.worker import construire_client

    client = await construire_client()  # adresse/espace depuis la configuration (C1)
    lanceur_reel: LanceurTemporal = LanceurTemporalReel(client)
    request.app.state.usine_lanceur = lanceur_reel
    return lanceur_reel


async def _delivre_signal(
    request: Request, slug: str, nom: str, signal_name: str, payload: dict[str, str]
) -> tuple[bool, str | None]:
    """(délivré ?, message d'erreur). Temporal injoignable → ``(False, msg)`` ; aucun
    workflow ouvert (§6.3 d) → ``(False, None)`` — l'appelant distingue les deux cas."""
    try:
        lanceur = await _lanceur(request)
        delivered = await lanceur.signaler(slug, nom, signal_name, payload)
    except Exception as exc:  # serveur injoignable — bandeau honnête, jamais un crash
        return False, f"Temporal injoignable — {type(exc).__name__} : {exc}"
    return delivered, None


def _constats_ouverts(racine: Path) -> list[dict[str, str]]:
    """Constats persistants (D31) — état courant recalculé par relecture du journal ;
    message affiché quand le scanner l'a consigné."""
    try:
        evenements = EcrivainJournal(racine).lire_evenements()
    except (OSError, StorageError):
        return []  # journal illisible — l'écran continue de rendre (§12 best-effort)
    etats: dict[str, dict[str, str]] = {}
    for evenement in evenements:
        donnees = evenement.donnees if isinstance(evenement.donnees, dict) else {}
        constat = donnees.get("constat")
        if not isinstance(constat, dict) or not isinstance(constat.get("cle"), str):
            continue
        cle = str(constat["cle"])
        if bool(constat.get("resolu")):
            etats.pop(cle, None)  # résolution — état courant recalculé (D31 pt 2)
        else:
            etats[cle] = {
                "cle": cle,
                "fonctionnalite": evenement.fonctionnalite or "",
                "message": str(donnees.get("message") or cle),
            }
    return [etats[cle] for cle in sorted(etats)]


# -- Écran usine (§9.1 — le filesystem fait autorité) --------------------------------------


@router.get("/usine")
def usine_tableau(request: Request) -> HTMLResponse:
    """Fonctionnalités par position + motifs de non-admission (§4.2 — verdicts
    recalculés D27, jamais stockés) + constats persistants (D31). Lecture seule : toute
    mutation passe par un formulaire explicite (§4.2 — le glisser-déposer manuel
    n'autorise jamais rien), chacun tracé (D16/D24)."""
    reglages = _reglages_factory()
    projets: list[dict[str, Any]] = []
    for slug in sorted(reglages.projets):  # ordre déterministe (D27)
        entree: dict[str, Any] = {
            "slug": str(slug), "positions": [], "constats": [], "total": 0, "nb_bloquees": 0}
        racine = _racine_projet(reglages, str(slug))
        if racine is None:
            entree["erreur"] = f"projet « {slug} » absent du registre ou racine manquante (D44)"
            projets.append(entree)
            continue
        entree["racine"] = str(racine)
        for position in Position:  # ordre de déclaration — déterministe (D27)
            dossier_position = racine / str(position)
            if not dossier_position.is_dir() or dossier_position.is_symlink():  # §11.3
                continue
            membres: list[dict[str, Any]] = []
            for chemin in sorted(dossier_position.iterdir(), key=lambda e: e.name):
                if not chemin.is_dir() or chemin.is_symlink():  # §11.3 — jamais suivi
                    continue
                nom = chemin.name
                motifs: list[str] = []
                retournable = False
                if position is Position.READY:
                    verdict = evaluer_dossier_ready(chemin)  # recalculé D27 — jamais stocké
                    if not verdict.admis:
                        motifs = list(verdict.motifs)
                        retournable = True  # §4.2/D14 — les non-admis sont retournables
                membres.append(
                    {
                        "nom": nom,
                        "motifs": motifs,
                        # §7.2 — portes humaines : approbation/refus/arrêt proposés sur les
                        # étapes d'exécution ; feedback honnête si aucun workflow n'est ouvert.
                        "en_etape": position in ETAPES_EXECUTION,
                        "bloquee": position is Position.BLOCKED,  # §8.4 — reprise
                        "retournable": retournable,
                        # §4.5/D22 — annulation depuis tout état sauf completed ; cancelled
                        # est déjà terminal (idempotence D40).
                        "annulable": position not in (Position.COMPLETED, Position.CANCELLED),
                    }
                )
            entree["positions"].append({"position": position.value, "membres": membres})
        entree["total"] = sum(len(groupe["membres"]) for groupe in entree["positions"])
        entree["nb_bloquees"] = next(
            (len(groupe["membres"]) for groupe in entree["positions"]
             if groupe["position"] == Position.BLOCKED.value), 0)
        entree["constats"] = _constats_ouverts(racine)
        projets.append(entree)
    return templates.TemplateResponse(
        request,
        "usine/tableau.html",
        {
            "projets": projets,
            # Bandeaux après 303 (pattern V1 — formulaires utilisables sans JavaScript).
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )


@router.get("/usine/{slug}/journal", response_model=None)  # union — doctrine V1
def usine_journal(request: Request, slug: str) -> HTMLResponse | RedirectResponse:
    """Journal du projet (§12/D24 — mémoire indépendante) : les plus récents d'abord,
    cent dernières lignes."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour(f"projet « {slug} » absent du registre (D44).", erreur=True)
    try:
        evenements = EcrivainJournal(racine).lire_evenements()
    except (OSError, StorageError) as exc:
        return _retour(f"journal illisible — {exc}", erreur=True)
    lignes = [
        {
            "horodatage": evenement.horodatage,
            "categorie": str(evenement.categorie),
            "fonctionnalite": evenement.fonctionnalite or "",
            "donnees": json.dumps(evenement.donnees, ensure_ascii=False)[:400],
        }
        for evenement in reversed(evenements[-100:])  # les plus récents d'abord
    ]
    return templates.TemplateResponse(
        request, "usine/journal.html", {"slug": slug, "lignes": lignes}
    )


# -- Décisions humaines (§7.3 — approbation/refus ; §8.5 — arrêt) ----------------------------


@router.post("/usine/{slug}/{nom}/approbation")
async def approbation(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§7.3 — approbation du résultat global de la tâche : signal au workflow ouvert,
    puis décision consignée aux journaux (§12 — D16 : aucune identité d'acteur).

    Le signal précède la consignation (miroir du refus) : une approbation ne s'applique
    qu'à une porte ouverte — sans workflow ouvert, aucune entrée fantôme n'est écrite."""
    delivered, erreur = await _delivre_signal(request, slug, nom, "approbation", {})
    if erreur is not None:
        return _retour(f"approbation de « {nom} » impossible — {erreur}", erreur=True)
    if not delivered:
        return _retour(
            f"« {nom} » — aucun workflow ouvert, rien à approuver (§6.3 d).", erreur=True
        )
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:  # registre modifié entre-temps — traçabilité impossible, bandeau honnête
        return _retour(
            f"« {nom} » approuvé mais journal inaccessible (projet absent du registre).",
            erreur=True,
        )
    try:
        EcrivainJournal(racine).consigner(
            CategorieJournal.DECISIONS_HUMAINES, nom, decision="approbation"
        )  # clé distincte de « deblocage » — détection passe 6 du scanner inchangée
    except (OSError, StorageError) as exc:
        return _retour(
            f"« {nom} » approuvé mais décision non consignée — journal : {exc}", erreur=True
        )
    return _retour(f"« {nom} » approuvé — décision consignée (§7.3/§12), le workflow continue.")


@router.post("/usine/{slug}/{nom}/refus")
async def refus(
    request: Request, slug: str, nom: str, motif: str = Form(...), observations: str = Form("")
) -> RedirectResponse:
    """§7.3 — refus : motif consigné aux journaux et observations conservées (D24/D16),
    puis signal au workflow → ``blocked`` avec position pré-blocage (D21).

    Le signal précède la consignation : un refus ne s'applique qu'à une porte ouverte —
    sans workflow ouvert, aucune entrée fantôme n'est écrite (bandeau honnête)."""
    if not motif.strip():
        return _retour("refus sans motif — le §7.3 exige un motif consigné.", erreur=True)
    delivered, erreur = await _delivre_signal(
        request, slug, nom, "refus", {"motif": motif.strip()}
    )
    if erreur is not None:
        return _retour(f"refus de « {nom} » impossible — {erreur}", erreur=True)
    if not delivered:
        return _retour(f"« {nom} » — aucun workflow ouvert, rien à refuser (§6.3 d).", erreur=True)
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:  # registre modifié entre-temps — tracé impossible, bandeau honnête
        return _retour(
            f"« {nom} » refusé mais journal inaccessible (projet absent du registre).",
            erreur=True,
        )
    try:
        EcrivainJournal(racine).consigner(
            CategorieJournal.REFUS_ET_MOTIFS,
            nom,
            motif=motif.strip(),
            observations=observations.strip() or None,  # D16 — aucune identité d'acteur
        )
    except (OSError, StorageError) as exc:
        return _retour(f"« {nom} » refusé mais motif non consigné — journal : {exc}", erreur=True)
    return _retour(f"« {nom} » refusé — motif consigné (§7.3), workflow en blocked (D21).")


@router.post("/usine/{slug}/{nom}/arret")
async def arret(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§8.5 — bouton d'arrêt : signal au workflow ; l'exécution en cours se termine
    normalement puis l'étape est rejouée (§8.3). Retour d'escalade = bandeau honnête
    (délévré / non délivré)."""
    delivered, erreur = await _delivre_signal(request, slug, nom, "arret", {})
    if erreur is not None:
        return _retour(f"arrêt de « {nom} » impossible — {erreur}", erreur=True)
    if not delivered:
        return _retour(f"« {nom} » — aucun workflow ouvert, rien à arrêter (§6.3 d).", erreur=True)
    return _retour(
        f"arrêt demandé pour « {nom} » — l'exécution se termine normalement puis "
        "l'étape est rejouée (§8.5)."
    )


# -- Reprise autorisée (§8.4) et annulation (§4.5) ------------------------------------------


@router.post("/usine/{slug}/{nom}/reprise")
async def reprise(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§8.4 — autorisation de reprise : événement journal « deblocage » (Décisions
    humaines), détecté par le scanner au tick suivant — **aucune intention n'est émise
    directement par l'interface**.

    Conditions miroir de la passe 6 : dossier en ``blocked/`` + contrat lisible portant
    une position pré-blocage consignée (D21). Aucun compteur (§8.2) ; blocage global
    §5.3 appliqué jusqu'à la reprise effective."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour(f"projet « {slug} » absent du registre (D44).", erreur=True)
    try:
        position, dossier = localiser(racine, nom)
    except FonctionnaliteIntrouvableError:
        return _retour(f"« {nom} » introuvable dans toute position connue (§10.2).", erreur=True)
    if position is not Position.BLOCKED:
        return _retour(
            f"« {nom} » est en « {position.value} », pas bloquée — reprise sans objet (§8.4).",
            erreur=True,
        )
    try:
        document = decharger((dossier / FICHIER_CONTRAT).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, yaml.YAMLError):
        return _retour(f"« {nom} » — contrat illisible : reprise impossible (D21).", erreur=True)
    if document.position_pre_blocage is None:
        return _retour(
            f"« {nom} » bloquée sans position pré-blocage consignée (D21) — reprise impossible.",
            erreur=True,
        )
    try:
        EcrivainJournal(racine).consigner(
            CategorieJournal.DECISIONS_HUMAINES, nom, autorisation="deblocage"
        )  # D16 — aucune identité d'acteur ; passe 6 du scanner au tick suivant
    except (OSError, StorageError) as exc:
        return _retour(f"autorisation non consignée — journal : {exc}", erreur=True)
    return _retour(
        f"reprise de « {nom} » autorisée — détectée au tick suivant (§8.4), retour en "
        f"« {document.position_pre_blocage.value} »."
    )


@router.post("/usine/{slug}/{nom}/annulation")
async def annulation(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§4.5/D22 — annulation depuis tout état sauf ``completed`` : signal si le workflow
    est ouvert (terminaison gracieuse via l'escalade §8.5), sinon mouvement direct tracé
    (§9.3/D24 — journal d'abord).

    ``completed`` n'est jamais annulable — la primitive refuse elle-même (double garde)."""
    delivered, erreur = await _delivre_signal(request, slug, nom, "annulation", {})
    if erreur is not None:
        return _retour(f"Temporal injoignable — annulation de « {nom} » impossible : {erreur}",
                       erreur=True)
    if delivered:
        return _retour(f"annulation demandée pour « {nom} » — terminaison gracieuse (§4.5).")
    # Aucun workflow ouvert — mouvement direct tracé (journal d'abord D24).
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour(f"projet « {slug} » absent du registre (D44).", erreur=True)
    try:
        position, _ = localiser(racine, nom)
    except FonctionnaliteIntrouvableError:
        return _retour(f"« {nom} » introuvable dans toute position connue (§10.2).", erreur=True)
    if position is Position.CANCELLED:
        return _retour(f"« {nom} » déjà annulée (idempotence — D40).")
    if position is Position.COMPLETED:
        return _retour(
            f"« {nom} » terminée — annulation refusée (§4.5/D22).", erreur=True
        )
    workflow_resolu = resoudre_workflow(reglages, slug)
    arcs = construire_graphe_effectif(workflow_resolu.etapes_activees, workflow_resolu.arcs)
    try:
        deplacer_fonctionnalite(racine, nom, Position.CANCELLED, arcs)
    except MouvementRefuseError as exc:
        return _retour(f"annulation de « {nom} » refusée — {exc}", erreur=True)
    except (FonctionnaliteIntrouvableError, VerrouIndisponibleError) as exc:
        return _retour(f"annulation de « {nom} » impossible — {type(exc).__name__}.", erreur=True)
    except (OSError, StorageError) as exc:
        return _retour(
            f"annulation de « {nom} » refusée — journal inaccessible (D24) : {exc}", erreur=True
        )
    return _retour(f"« {nom} » annulée — tracée aux journaux (D24, §4.5).")


@router.post("/usine/{slug}/{nom}/retour-backlog")
async def retour_backlog(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§4.2/D14 — retour manuel en ``backlog`` des non-admis : intention émise ici
    (**jamais par le scanner**), consommée sous validation TOCTOU (§6.3) — atomique,
    tracé et loggué par le lanceur."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour(f"projet « {slug} » absent du registre (D44).", erreur=True)
    dossier_ready = racine / str(Position.READY) / nom
    if not dossier_ready.is_dir() or dossier_ready.is_symlink():  # §11.3
        return _retour(f"« {nom} » n'est pas en ``ready`` — retour backlog sans objet (§4.2).",
                       erreur=True)
    verdict = evaluer_dossier_ready(dossier_ready)  # recalculé D27 — jamais stocké
    if verdict.admis:
        return _retour(f"« {nom} » est admis — retour backlog sans objet (§4.2).", erreur=True)
    intention = nouvelle_intention(
        slug, nom, NatureIntention.RETOUR_BACKLOG,
        position_source=Position.READY.value, tick_id="interface",
    )
    try:
        emitted = emettre(racine, intention)  # déduplication par couple (D40)
    except StorageError as exc:  # espace machine illisible ou lié (§11.3)
        return _retour(f"intention non émise — espace machine : {exc}", erreur=True)
    if not emitted:
        return _retour(
            f"« {nom} » — intention déjà en attente (D40 — déduplication par couple).",
            erreur=True,
        )
    return _retour(
        f"retour de « {nom} » en backlog demandé — intention émise (§4.2/D14), "
        "consommée sous TOCTOU."
    )


# -- Réglage de l'intervalle (§10/D26) -------------------------------------------------------


@router.post("/usine/reglage-intervalle")
async def reglage_intervalle(request: Request, intervalle_s: str = Form(...)) -> RedirectResponse:
    """§10/D26 — intervalle global (plancher 5 s) : édition chirurgicale du fichier de
    configuration — tout le reste conservé octet pour octet, écriture atomique puis
    relecture de vérification intégrale ; échec → retour arrière (aucune dérive silencieuse).

    Appliqué au tick suivant (le scanner relit la configuration à chaque cycle). La
    configuration applicative n'a pas de journal projet : le filesystem fait foi (D20 —
    modifiable sans révision)."""
    chemin = Path(os.environ.get(CONFIG_ENV_VAR, str(DEFAULT_CONFIG_PATH)))
    try:
        valeur = int(intervalle_s.strip())
    except ValueError:
        return _retour("l'intervalle doit être un entier (secondes).", erreur=True)
    if valeur < 5:
        return _retour("plancher §10 : 5 s minimum.", erreur=True)
    try:
        texte_original = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        return _retour(f"fichier de configuration illisible — {exc}", erreur=True)
    motif_cle = re.compile(r"^(\s*scan_interval_s:\s*)(\S+)([ \t]*)$", re.MULTILINE)
    if not motif_cle.search(texte_original):
        return _retour(
            "clé ``scan_interval_s`` absente de la configuration — édition manuelle requise.",
            erreur=True,
        )
    nouveau = motif_cle.sub(lambda m: f"{m.group(1)}{valeur}{m.group(3)}", texte_original, count=1)
    try:  # écriture atomique (mkstemp + fsync + replace — §11.3)
        descriptor, temporaire = tempfile.mkstemp(dir=str(chemin.parent), suffix=".tmp")
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(nouveau)
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, chemin)
    except OSError as exc:
        return _retour(f"écriture impossible — {exc}", erreur=True)
    try:
        load_settings()  # vérification intégrale (YAML + pydantic) — aucune dérive silencieuse
    except Exception as exc:  # configuration invalide → retour arrière, bandeau honnête
        chemin.write_text(texte_original, encoding="utf-8")
        return _retour(
            f"intervalle rejeté par la configuration — retour arrière ({type(exc).__name__}).",
            erreur=True,
        )
    return _retour(f"intervalle réglé à {valeur} s — appliqué au tick suivant (§10/D26).")


# -- Assistant de création (E10.10 — enrichissement D37) --------------------------------------


def _enregistrer_projet(chemin: Path, slug: str, root: Path) -> tuple[bool, str]:
    """Insertion chirurgicale dans ``factory.projets`` (§5.1) — tout le reste conservé
    octet pour octet, relecture de vérification intégrale, retour arrière en cas d'échec
    (même doctrine que le réglage de l'intervalle).

    La configuration applicative n'a pas de journal projet : le filesystem fait foi (D20) —
    la « journalisation » du §5.1 est satisfaite par le fichier lui-même + vérification."""
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        return False, f"configuration illisible — {exc}"
    def entree(indent: str) -> str:  # entrée `<slug>:\n  root:` indentée sous la clé
        return f'{indent}  {slug}:\n{indent}    root: "{root}"'

    motif_vide = re.compile(r"^([ \t]*)projets:[ \t]*\{\}[ \t]*$", re.MULTILINE)
    motif_bare = re.compile(r"^([ \t]*)projets:[ \t]*$", re.MULTILINE)
    motif_factory = re.compile(r"^([ \t]*)factory:[ \t]*$", re.MULTILINE)
    if motif_vide.search(texte):  # `projets: {}` — remplacé par le bloc
        nouveau = motif_vide.sub(
            lambda m: f"{m.group(1)}projets:\n{entree(m.group(1))}", texte, count=1
        )
    elif motif_bare.search(texte):  # `projets:` — insertion après la clé (ordre YAML libre)
        nouveau = motif_bare.sub(
            lambda m: f"{m.group(0).rstrip()}\n{entree(m.group(1))}", texte, count=1
        )
    elif motif_factory.search(texte):  # factory sans projets — bloc complet après `factory:`
        nouveau = motif_factory.sub(
            lambda m: (
                f"{m.group(0).rstrip()}\n{m.group(1)}  projets:\n"
                f'{m.group(1)}    {slug}:\n{m.group(1)}      root: "{root}"'
            ),
            texte,
            count=1,
        )
    else:  # aucune fabrique — bloc complet ajouté en fin de fichier
        nouveau = (
            texte.rstrip("\n")
            + f'\n\nfactory:\n  projets:\n    {slug}:\n      root: "{root}"\n'
        )
    try:  # écriture atomique (§11.3) puis vérification intégrale — aucune dérive silencieuse
        descriptor, temporaire = tempfile.mkstemp(dir=str(chemin.parent), suffix=".tmp")
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(nouveau)
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, chemin)
    except OSError as exc:
        return False, f"écriture impossible — {exc}"
    try:
        load_settings()  # YAML + pydantic — rejeté → retour arrière (best effort)
    except Exception as exc:  # noqa: BLE001 — toute dérive configurée déclenche le rollback
        chemin.write_text(texte, encoding="utf-8")
        return False, (
            f"entrée rejetée par la configuration — retour arrière ({type(exc).__name__})"
        )
    return True, ""


@router.get("/usine/administration")
def administration(request: Request) -> HTMLResponse:
    """Assistant de création (E10.10/D37) — projet géré (§3.1) + dépôt de Recipes (§9.2)."""
    reglages = _reglages_factory()
    projets = sorted(str(slug) for slug in reglages.projets)  # déterministe (D27)
    return templates.TemplateResponse(
        request,
        "usine/administration.html",
        {
            "projets": projets,
            # Bandeaux après 303 (pattern V1 — formulaires utilisables sans JavaScript).
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )


@router.post("/usine/projet-gere")
async def projet_gere(
    request: Request,
    identifiant: str = Form(...),
    nom: str = Form(...),
    description: str = Form(""),
    dossier: str = Form(...),
) -> RedirectResponse:
    """§3.1/D33 — squelette géré (arbre §9.1 clos, manifeste V1 D34) + registre (§5.1).

    Le dossier parent hébergeant les racines n'est **jamais parcouru** : l'usine ne connaît
    les projets que par son registre. En cas d'échec du registre après création du squelette,
    le bandeau est honnête — aucune suppression automatique (§11)."""
    chemin_root = Path(dossier.strip())
    if not chemin_root.is_absolute():
        return _retour("le dossier du projet doit être un chemin absolu (§3.1/D33).", erreur=True)
    try:
        manifeste = creer_squelette(
            chemin_root, identifiant.strip(), nom.strip(), description.strip() or None
        )
    except FileExistsError as exc:  # write-once — aucune réécriture d'une racine peuplée
        return _retour(f"création refusée — {exc}", erreur=True)
    except ValidationError as exc:  # contrat V1 (D7/D34) — motif honnête
        erreurs = exc.errors()
        premier = str(erreurs[0].get("msg", "invalide")) if erreurs else "invalide"
        return _retour(f"identifiant ou nom non conformes au contrat V1 — {premier}", erreur=True)
    except OSError as exc:
        return _retour(f"création impossible — {exc}", erreur=True)
    chemin_config = Path(os.environ.get(CONFIG_ENV_VAR, str(DEFAULT_CONFIG_PATH)))
    ok, motif = _enregistrer_projet(chemin_config, str(manifeste.id), chemin_root)
    if not ok:  # squelette créé mais registre non mis à jour — honnête, jamais de suppression
        return _retour(
            f"squelette créé dans « {chemin_root} » mais registre non mis à jour — {motif}. "
            "Ajouter l'entrée manuellement (§5.1).",
            erreur=True,
        )
    return _retour(
        f"projet géré « {manifeste.id} » créé et enregistré (§5.1) — visible dans l'usine."
    )


@router.post("/usine/publication")
async def publication(
    request: Request,
    projet: str = Form(...),
    bundle: str = Form(...),
    libelle: str = Form(...),
    contenu: str = Form(...),
) -> RedirectResponse:
    """§9.2/D37 — dépôt de Recipe dans un projet enregistré : publication write-once avec
    oracles Goose best-effort (D38 pt 4), emprientement SHA-256 et traçage au journal du
    projet (« Modifications de configuration », nature « publication de recipe »)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, projet)
    if racine is None:
        return _retour(f"projet « {projet} » absent du registre (D44).", erreur=True)
    resultat = publier_recipe(racine, bundle.strip(), libelle.strip(), {"recipe.yaml": contenu})
    if not resultat.publiee:
        return _retour(f"publication refusée — {resultat.motif}", erreur=True)
    empreinte_courte = (resultat.empreinte or "")[:16]  # journal : empreinte complète
    return _retour(
        f"recipe « {bundle.strip()}@{libelle.strip()} » publiée (write-once §9.2) — "
        f"empreinte SHA-256 {empreinte_courte}… — validation : {resultat.validation}"
    )
