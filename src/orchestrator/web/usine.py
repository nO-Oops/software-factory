"""Interface Web de l'usine (E10.10) — poursuite HTMX/Jinja2, zéro CDN (D3).

Visibilité et décisions humaines (§7.3/§8.4) : fonctionnalités par position, motifs de
non-admission (§4.2 — verdicts recalculés D27), constats persistants (D31), formulaires
d'approbation/refus, autorisations de reprise (§8.4 — événement journal « deblocage »
détecté par le scanner au tick suivant : **aucune intention n'est émise directement par
l'interface**), bouton d'arrêt (§8.5), retour manuel en ``backlog`` des non-admis (§4.2 —
mouvement contrôlé, atomique et tracé, journal d'abord), passage explicite ``backlog → ready``
(§4.2/D14 — mouvement direct tracé journal d'abord), annulation (§4.5 — signal si workflow
ouvert, sinon mouvement direct tracé), réglage de l'intervalle (§10/D26 — appliqué au
tick suivant), suppression d'un projet depuis le tableau (§5.1/D44 — corbeille à droite
du nom, confirmation explicite par saisie de l'identifiant : retrait chirurgical du
registre puis données supprimées sous garde anti-erreur de registre).

Création d'une fonctionnalité (§4.1/D62) : formulaire explicite du nom (et description
facultative), garde-fous en amont (nom valide D28, unicité NFC + casse sur l'index global
nom → positions D60), dossier ``states/backlog/<nom>`` créé par la Software Factory sous
verrou projet et dépôt tracé aux journaux (``features/creation.py``).

Le glisser-déposer manuel n'autorise jamais rien (§4.2) : seuls des formulaires explicites
existent, chacun tracé sans identité d'acteur (D16). Les écrans projets V1 sont préservés —
routeur séparé ; les règles métier restent dans les services et primitives (§9.3), les
templates ne font que rendre.

Commandes humaines durables (P1-09/D58) : approbation et refus sont consignés **d'abord**
au journal sous un ``decision_id`` avec l'état de livraison ``en_attente`` (D24), puis
livrés par signal portant ``gate_id`` et ``decision_id`` et accusés (``livree`` /
``non_livree`` / ``en_attente`` réconciliée par le lanceur, ``workflows/commandes.py``).
Un succès n'est annoncé que lorsque la trace durable et la livraison sont acquises."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import yaml
from fastapi import APIRouter, File, Form, Request, UploadFile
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
from orchestrator.errors import CorruptProjectDataError, StorageError, UnsafePathError
from orchestrator.features.admission import FICHIER_CONTRAT, evaluer_dossier_ready
from orchestrator.features.contract import decharger
from orchestrator.features.creation import CreationRefuseeError, creer_fonctionnalite
from orchestrator.features.graph import construire_graphe_effectif
from orchestrator.features.mouvements import (
    FonctionnaliteAmbigueError,
    FonctionnaliteIntrouvableError,
    MouvementRefuseError,
    VerrouIndisponibleError,
    localiser_unique,
    positions_du_nom,
    revenir_en_backlog,
)
from orchestrator.features.positions import (
    ETAPES_EXECUTION,
    Position,
    chemin_position,
)
from orchestrator.features.projet import FICHIER_PROJET, lire_projet, modifier_projet
from orchestrator.features.publication import (
    POINT_ENTREE,
    consigner_changement_global,
    publier_recipe,
)
from orchestrator.features.recipes import (
    motif_libelle,
    motif_nom_bundle,
    reconnaitre,
)
from orchestrator.features.squelette import creer_squelette
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal, horodatage_courant
from orchestrator.pilote import jetons as pilote_jetons
from orchestrator.pilote import lecture as pilote_lecture
from orchestrator.pilote import qualite as pilote_qualite
from orchestrator.workflows.activites import deplacer_fonctionnalite
from orchestrator.workflows.commandes import (
    STATUT_LIVREE,
    STATUT_NON_LIVREE,
    CommandeHumaine,
    ResultatLivraison,
    consigner_commande,
    livrer_commande,
)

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


#: Attente maximale sur le verrou d'édition de la configuration (secondes).
_ATTENTE_VERROU_CONFIG_S = 5.0
#: Sondage du verrou de configuration (secondes).
_SONDAGE_VERROU_CONFIG_S = 0.05
#: Drapeau « fichier sans suivi de lien » (durcissement E8.1).
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


@contextlib.contextmanager
def _verrou_configuration(chemin: Path, *, attente_s: float | None = None) -> Iterator[None]:
    """Sérialise les éditions de ``chemin`` (``configuration/application.yaml``) —
    ``fcntl.flock`` sur un verrou système dérivé du chemin résolu (jamais dans le dépôt) :
    deux éditions concurrentes (registre, intervalle) ne peuvent plus se perdre. La
    fermeture du descripteur libère le verrou (crash-safe)."""
    delai = _ATTENTE_VERROU_CONFIG_S if attente_s is None else attente_s
    cle = hashlib.sha256(str(chemin.resolve()).encode("utf-8")).hexdigest()[:16]
    verrou = Path(tempfile.gettempdir()) / f"software-factory-config-{cle}.lock"
    try:
        descripteur = os.open(verrou, os.O_CREAT | os.O_RDWR | _O_NOFOLLOW, 0o600)
    except OSError as exc:
        raise StorageError("ouverture du verrou de configuration impossible") from exc
    echeance = time.monotonic() + delai
    try:
        while True:
            try:
                fcntl.flock(descripteur, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= echeance:
                    raise StorageError(
                        "verrou de configuration non acquis dans le délai imparti"
                    ) from None
                time.sleep(_SONDAGE_VERROU_CONFIG_S)
        yield
    finally:
        os.close(descripteur)  # la fermeture libère le flock — crash-safe


def _ecrire_configuration(chemin: Path, contenu: str) -> None:
    """Écriture atomique d'une configuration (§11.3 — mkstemp + fsync + replace) —
    utilisée pour les éditions ET les retours arrière (jamais de ``write_text`` nu)."""
    descriptor, temporaire = tempfile.mkstemp(dir=str(chemin.parent), suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(contenu)
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, chemin)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporaire)
        raise


def _consigner_configuration(payload: dict[str, object]) -> str | None:
    """D44 pt 8/D46 — consigne une modification de la configuration applicative au
    journal global ``logging.root/config-changes.jsonl`` (horodatage UTC, nature,
    différence avant/après, sans identité d'acteur — D16). Retourne un motif d'échec
    honnête, ou ``None`` si la consignation a réussi."""
    try:
        consigner_changement_global(
            {"horodatage": horodatage_courant(), **payload},
            repertoire_logs=load_settings().logging.root,
        )
    except OSError as exc:
        return f"journal global inaccessible ({type(exc).__name__})"
    return None


def _stock_recettes() -> Path:
    """Stock atelier de Recipes (D46/ADR-046) — version unique partagée par tous les
    projets ; relu à chaque requête comme les autres réglages (§10/D26)."""
    return load_settings().storage.recipes_root


def _catalogue_recettes(
    defaits: dict[Position, str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Catalogue des Recipes pour les formulaires de création et de modification
    (D46/D42 — lister = résoudre).

    Une entrée par étape exécutable : références plates ``bundle@libellé`` reconnues au
    stock, réparties en « principales » (même famille que la référence de pré-cochage).
    ``defaits`` : map étape→référence du pré-cochage — défauts globaux (création) ou
    valeurs effectuelles du projet (modification, §3.4). Les anomalies d'agencement
    sont retournées telles quelles — affichées honnêtement, jamais corrigées
    silencieusement (§11)."""
    versions, anomalies = reconnaitre(_stock_recettes())
    par_bundle: dict[str, list[str]] = {}
    for version in versions:
        if version.point_entree:  # sans recipe.yaml la résolution échouerait — non proposée
            par_bundle.setdefault(version.bundle, []).append(version.libelle)
    base = _reglages_factory().workflow.recipes if defaits is None else defaits
    etapes: list[dict[str, Any]] = []
    for position in ETAPES_EXECUTION:
        defaut = base.get(position)
        toutes = sorted(
            f"{nom}@{libelle}" for nom, libelles in par_bundle.items() for libelle in libelles
        )
        famille = defaut.partition("@")[0] if defaut else ""  # bundle mappé au yaml (D42)
        principales = [r for r in toutes if famille and r.startswith(famille + "@")]
        autres = [r for r in toutes if r not in principales]
        if defaut is not None and defaut not in toutes:
            principales.insert(0, defaut)  # défaut affiché même hors stock — le POST validera
        etapes.append(
            {
                "position": str(position),
                "defaut": defaut,
                "principales": principales,
                "autres": autres,
            }
        )
    return etapes, anomalies


def _reference_refusee(reference: str, stock: Path) -> str | None:
    """Motif de refus D42/D46 d'une référence soumise par le formulaire, ou ``None``.

    Format strict ``<bundle>@<libellé>`` (pas d'empreinte — l'épinglage relève du
    lancement, D29), puis existence réelle au stock : toute référence invraisemblable
    est refusée avant tout effet de bord (§11.3)."""
    if reference.count("@") != 1 or "#" in reference:
        return "format attendu <bundle>@<libellé>"
    bundle, _, libelle = reference.partition("@")
    motif = motif_nom_bundle(bundle) or motif_libelle(libelle)
    if motif is not None:
        return motif
    if not (stock / bundle / libelle / POINT_ENTREE).is_file():
        return "absent du stock atelier"
    return None


def _racine_projet(reglages: FactorySettings, slug: str) -> Path | None:
    """Racine du projet depuis le registre (D44) — ``None`` si absent ou racine manquante."""
    projet = reglages.projets.get(slug)  # type: ignore[arg-type]
    if projet is None or not Path(projet.root).is_dir():
        return None
    return Path(projet.root)


def _retour(
    message: str | None, *, erreur: bool = False, projet: str | None = None
) -> RedirectResponse:
    """303 avec bandeau (pattern V1 — formulaires utilisables sans JavaScript) : vers
    l'écran usine par défaut, ou vers l'écran du ``projet`` donné — les actions sur
    une fonctionnalité ne font jamais quitter sa fiche (§12)."""
    cle = "erreur" if erreur else "info"
    base = f"/usine/{projet}/journal" if projet else "/usine"
    return RedirectResponse(f"{base}?{cle}={quote(message or '')}", status_code=303)


async def _lanceur(request: Request) -> LanceurTemporal:
    """Lanceur injecté (tests via ``app.state.usine_lanceur``) ou Temporal réel construit
    paresseusement. Seule la consultation des portes humaines (query ``porte_humaine``,
    D52/ADR-052) et les actions humaines (§7.3/§8.5) le sollicitent, toujours en best
    effort : un serveur injoignable produit un bandeau honnête ou aucune porte affichée —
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


async def _livrer_decision(
    request: Request, racine: Path, slug: str, commande: CommandeHumaine
) -> ResultatLivraison:
    """Livre une commande humaine durable (P1-09/D58) — le signal porte ``gate_id`` et
    ``decision_id`` ; l'accusé est consigné au journal. Temporal injoignable laisse la
    commande ``en_attente`` (la réconciliation du lanceur la livrera au cycle suivant)."""
    try:
        lanceur = await _lanceur(request)
    except Exception as exc:  # construction du client impossible — retenté par le lanceur
        return ResultatLivraison(
            "en_attente", f"Temporal injoignable — {type(exc).__name__} : {exc}"
        )
    return await livrer_commande(racine, slug, commande, lanceur)


async def _porte_ouverte(
    request: Request, slug: str, nom: str
) -> dict[str, str] | None:
    """Porte humaine actuellement ouverte pour une fonctionnalité (query Temporal,
    D52/ADR-052) — best effort : ``None`` si aucun workflow, hors attente, lanceur sans
    capacité de query ou Temporal injoignable. Jamais un crash de l'écran usine."""
    try:
        lanceur = await _lanceur(request)
    except Exception as exc:
        logger.debug("lanceur indisponible (%s)", type(exc).__name__)
        return None
    methode = getattr(lanceur, "porte_humaine", None)
    if methode is None:
        return None
    try:
        resultat = await methode(slug, nom)
    except Exception as exc:
        logger.debug("query de porte indisponible pour %s (%s)", nom, type(exc).__name__)
        return None
    if not isinstance(resultat, dict):
        return None
    identifiant, etape = resultat.get("id"), resultat.get("etape")
    if not isinstance(identifiant, str) or not isinstance(etape, str):
        return None
    return {
        "id": identifiant,
        "etape": etape,
        "run_id": str(resultat.get("run_id") or ""),
        "mode": str(resultat.get("mode") or ""),
    }


async def _portes_ouvertes(
    request: Request, slug: str, racine: Path
) -> dict[str, dict[str, str]]:
    """Portes humaines ouvertes des fonctionnalités en étapes d'exécution (D52)."""
    portes: dict[str, dict[str, str]] = {}
    for position in ETAPES_EXECUTION:
        dossier = chemin_position(racine, position)
        if not dossier.is_dir() or dossier.is_symlink():  # §11.3 — jamais suivi
            continue
        for chemin in sorted(dossier.iterdir(), key=lambda e: e.name):
            if not chemin.is_dir() or chemin.is_symlink():
                continue
            porte = await _porte_ouverte(request, slug, chemin.name)
            if porte is not None:
                portes[chemin.name] = porte
    return portes


async def _verifier_porte(
    request: Request, slug: str, racine: Path, nom: str, gate_id: str
) -> tuple[dict[str, str] | None, str | None]:
    """(porte, message d'erreur) — une décision n'est recevable que pour la porte
    ouverte de l'étape où se trouve la fonctionnalité, avec son ``gate_id`` (D52)."""
    try:
        position, _ = localiser_unique(racine, nom)
    except FonctionnaliteAmbigueError as exc:
        return None, str(exc)
    except FonctionnaliteIntrouvableError:
        return None, f"« {nom} » introuvable dans toute position connue (§10.2)."
    porte = await _porte_ouverte(request, slug, nom)
    if porte is None:
        return None, f"« {nom} » — aucune porte humaine ouverte, décision sans objet (D52)."
    if porte.get("etape") != position.value:
        return None, (
            f"« {nom} » — porte ouverte pour l'étape « {porte.get('etape')} » mais "
            f"fonctionnalité en « {position.value} » (D52)."
        )
    if not gate_id or gate_id != porte.get("id"):
        return None, (
            f"« {nom} » — décision orpheline : porte attendue « {porte.get('id')} » (D52)."
        )
    return porte, None


async def _workflows_ouverts(request: Request, slug: str) -> list[str]:
    """Identifiants des workflows Temporal encore ouverts pour ce projet (D39 pt 2) —
    contrôle **best effort** avant une suppression : un lanceur sans capacité de listing
    (injecté en test) ou un serveur injoignable renvoie une liste vide (le filesystem
    demeure la source de vérité, §9.2) — jamais un crash de l'écran usine."""
    lanceur = getattr(request.app.state, "usine_lanceur", None)
    methode = getattr(lanceur, "workflows_ouverts", None) if lanceur is not None else None
    if methode is None:
        return []
    try:
        return list(await methode(slug))
    except Exception as exc:  # serveur injoignable — on continue sans vérification
        logger.debug("listing des workflows indisponible pour %s (%s)", slug, type(exc).__name__)
        return []


def _constats_ouverts(racine: Path) -> list[dict[str, str]]:
    """Constats persistants (D31) — état courant recalculé par relecture du journal ;
    message affiché quand le scanner l'a consigné."""
    try:
        evenements = EcrivainJournal(racine).lire_evenements()
    except (OSError, StorageError, CorruptProjectDataError):
        # Journal illisible OU non conforme (§12) — l'écran continue de rendre ;
        # la chronologie F02 affiche de son côté le motif franc (jamais un vide trompeur).
        return []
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


#: Libellés d'affichage des verdicts de critères (D51/ADR-051) — zéro JavaScript (D3).
_STATUTS_CRITERES: dict[str, str] = {
    "passed": "réussi",
    "failed": "échoué",
    "not_applicable": "sans objet",
    "requires_human": "appréciation humaine requise",
}


def _derniers_verdicts(racine: Path) -> dict[tuple[str, str], list[dict[str, str]]]:
    """Derniers verdicts de validation par (fonctionnalité, étape) — D51/ADR-051.

    Lus dans l'événement « Résultats des validations » (§12 — le journal est la
    mémoire, D24) : chaque critère porte statut, libellé et motif/preuve. Best-effort :
    un journal illisible OU non conforme laisse l'écran rendre sans verdicts."""
    try:
        evenements = EcrivainJournal(racine).lire_evenements()
    except (OSError, StorageError, CorruptProjectDataError):
        return {}  # §12 best-effort — la chronologie F02 affiche le motif franc ailleurs
    verdicts: dict[tuple[str, str], list[dict[str, str]]] = {}
    for evenement in evenements:
        if evenement.categorie is not CategorieJournal.RESULTATS_VALIDATIONS:
            continue
        if not evenement.fonctionnalite:
            continue
        donnees = evenement.donnees if isinstance(evenement.donnees, dict) else {}
        criteres = donnees.get("criteres")
        etape = donnees.get("etape")
        if not isinstance(criteres, list) or not isinstance(etape, str):
            continue
        lignes: list[dict[str, str]] = []
        for critere in criteres:
            if not isinstance(critere, dict):
                continue
            code = str(critere.get("verdict") or "")
            detail = critere.get("motif")
            if not detail and isinstance(critere.get("preuve"), dict):
                detail = ", ".join(
                    f"{cle}={valeur}" for cle, valeur in critere["preuve"].items()
                )
            lignes.append(
                {
                    "verdict": code,
                    "libelle": str(critere.get("libelle") or critere.get("id") or ""),
                    "statut": _STATUTS_CRITERES.get(code, code),
                    "detail": str(detail or ""),
                }
            )
        verdicts[(evenement.fonctionnalite, etape)] = lignes
    return verdicts


def _donnees_projet(
    racine: Path, portes: dict[str, dict[str, str]] | None = None
) -> dict[str, Any]:
    """État courant d'un projet lu depuis le filesystem (§9.1 — le filesystem fait
    autorité) : groupes par position avec leurs membres (verdicts READY recalculés D27,
    jamais stockés), totaux et constats persistants (D31). Partagé par l'écran usine
    (compteurs de synthèse) et l'écran projet (liste des états complète)."""
    verdicts = _derniers_verdicts(racine)
    positions: list[dict[str, Any]] = []
    for position in Position:  # ordre de déclaration — déterministe (D27)
        dossier_position = chemin_position(racine, position)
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
            porte = (portes or {}).get(nom)
            if porte is not None and porte.get("etape") != position.value:
                porte = None  # porte d'une autre étape — jamais proposée sur cette ligne
            raison_blocage = ""
            pre_blocage = ""
            if position is Position.BLOCKED:  # §8.4/D21/D55 — motif clair affiché
                try:
                    document_bloque = decharger(
                        (chemin / FICHIER_CONTRAT).read_text(encoding="utf-8")
                    )
                except (OSError, UnicodeDecodeError, ValueError, yaml.YAMLError):
                    document_bloque = None  # contrat illisible — signalé par ailleurs (D31)
                if document_bloque is not None:
                    raison_blocage = document_bloque.raison_blocage or ""
                    if document_bloque.position_pre_blocage is not None:
                        pre_blocage = document_bloque.position_pre_blocage.value
            membres.append(
                {
                    "nom": nom,
                    "motifs": motifs,
                    # D55/ADR-055 — étape pré-blocage et raison du blocage (D21), affichées
                    # sur la carte de la fonctionnalité bloquée (« motif clair »).
                    "raison_blocage": raison_blocage,
                    "pre_blocage": pre_blocage,
                    # D51/ADR-051 — verdicts de la dernière validation de l'étape
                    # courante (contrôles exécutés + appréciations à recueillir).
                    "criteres": verdicts.get((nom, position.value), []),
                    # D52/ADR-052 — porte humaine ouverte (query Temporal) : seule
                    # condition d'affichage des décisions approbation/refus.
                    "porte": porte,
                    # §7.2/§8.5 — arrêt proposé sur les étapes d'exécution (ordre global,
                    # non lié à une porte).
                    "en_etape": position in ETAPES_EXECUTION,
                    "bloquee": position is Position.BLOCKED,  # §8.4 — reprise
                    "retournable": retournable,
                    # §4.2/D14 — décision explicite : le passage backlog → ready est un arc
                    # structurel hors graphe ; mouvement direct tracé journal d'abord (D24).
                    "en_backlog": position is Position.BACKLOG,
                    # §4.5/D22 — annulation depuis tout état sauf completed ; cancelled
                    # est déjà terminal (idempotence D40).
                    "annulable": position not in (Position.COMPLETED, Position.CANCELLED),
                }
            )
        positions.append({"position": position.value, "membres": membres})
    return {
        "positions": positions,
        "total": sum(len(groupe["membres"]) for groupe in positions),
        "nb_bloquees": next(
            (len(groupe["membres"]) for groupe in positions
             if groupe["position"] == Position.BLOCKED.value), 0),
        "constats": _constats_ouverts(racine),
    }


# -- Écran usine (§9.1 — le filesystem fait autorité) --------------------------------------


@router.get("/usine")
def usine_tableau(request: Request) -> HTMLResponse:
    """E11-F01 — tableau de bord global : cartes complètes de tous les projets
    inscrits dès l'ouverture de l'application.

    Les compteurs dérivent des dossiers sous ``states/`` et ne sont jamais stockés
    comme état métier ; la barre représente la distribution des neuf étapes
    opérationnelles (D03), les nœuds structurels étant séparés ; collisions
    d'identité, lectures partielles et sources indisponibles sont signalées —
    aucune donnée ambiguë n'est attribuée arbitrairement (cahier F01 §4).
    Lecture seule (CA-6) : aucun rafraîchissement ne touche un dossier, un
    workflow ou une Recipe.
    """
    reglages = load_settings()
    cartes: list[pilote_lecture.CarteProjet] = []
    erreurs_registre: list[dict[str, str]] = []
    for slug in sorted(reglages.factory.projets):  # ordre déterministe (D27)
        identifiant = str(slug)
        racine = _racine_projet(reglages.factory, identifiant)
        if racine is None:
            erreurs_registre.append(
                {
                    "slug": identifiant,
                    "erreur": (
                        f"projet « {identifiant} » absent du registre ou racine manquante (D44)"
                    ),
                }
            )
            continue
        erreur_filesystem = pilote_lecture.sonder_filesystem(racine)
        if erreur_filesystem is not None:
            # Source indisponible — repli sur la dernière carte connue marquée
            # « périmée » (REC-003 / scénario 4) ; sans mémoire, carte « indisponible ».
            memorisee = pilote_lecture.carte_memorisee(identifiant, erreur_filesystem)
            cartes.append(
                memorisee
                if memorisee is not None
                else pilote_lecture.carte_indisponible(identifiant, erreur_filesystem)
            )
            continue
        synthese = _donnees_projet(racine)
        cartes.append(
            pilote_lecture.construire_carte(
                reglages, slug=identifiant, racine=racine, synthese=synthese
            )
        )

    # Niveau consolidé « état global » — option B (arbitrage propriétaire
    # 2026-12-29) : pire niveau des projets, erreurs de registre comprises ;
    # chaque niveau reste expliquable par les faits énumérés joints au bandeau.
    etat_global, motifs_etat = pilote_lecture.etat_global_usine(
        cartes, erreurs_registre=erreurs_registre
    )

    # Agrégats globaux — factuels, complétés par le niveau consolidé ci-dessus.
    tick, motif_scans = pilote_lecture.dernier_scan(reglages)
    agregats = {
        "nb_projets": len(cartes) + len(erreurs_registre),
        "nb_bloquees": sum(
            int(carte.comptes.get(str(Position.BLOCKED), 0)) for carte in cartes
        ),
        # Ensemble clos des gravités D09 — les critiques attirent l'attention.
        "critiques": sum(
            int(carte.actives_par_gravite.get("critique", 0)) for carte in cartes
        ),
        "sources_en_echec": sum(
            1
            for carte in cartes
            if carte.erreur_totale is not None
            or any(modele.erreur is not None for modele in carte.fraicheurs)
        ),
        "actualise_le": horodatage_courant(),
        "dernier_scan": tick,
        "motif_scans": motif_scans,
        "libelle_etat": pilote_lecture.LIBELLES_ETATS_GLOBAUX[etat_global],
        "ton_etat": pilote_lecture.TONS_ETATS_GLOBAUX[etat_global],
        "motifs_etat": motifs_etat,
    }
    return templates.TemplateResponse(
        request,
        "usine/tableau.html",
        {
            "cartes": cartes,
            "erreurs_registre": erreurs_registre,
            "agregats": agregats,
            "libelles_etats": pilote_lecture.LIBELLES_ETATS_GLOBAUX,
            "tons_etats": pilote_lecture.TONS_ETATS_GLOBAUX,
            # Bandeaux après 303 (pattern V1 — formulaires utilisables sans JavaScript).
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )


@router.get("/usine/{slug}/journal", response_model=None)  # union — doctrine V1
async def usine_projet(request: Request, slug: str) -> HTMLResponse | RedirectResponse:
    """Écran projet — plusieurs informations réunies sur une seule page : liste des
    états par position (portes humaines §7.2/§8.4 incluses), constats persistants
    (D31) et historique des modifications du projet (§12/D24 — mémoire indépendante,
    cent derniers événements, les plus récents d'abord).

    L'URL historique « /journal » est conservée (surface V1 testée ; une route nue
    « /usine/<slug>» masquerait « /usine/administration » — ordre d'enregistrement
    FastAPI)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour(f"projet « {slug} » absent du registre (D44).", erreur=True)
    try:
        evenements = EcrivainJournal(racine).lire_evenements()
    except (OSError, StorageError, CorruptProjectDataError) as exc:
        # Journal illisible OU non conforme — bandeau franc, jamais une page morte.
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
    portes = await _portes_ouvertes(request, slug, racine)
    # E11-F05 — contrôles applicables par étape (socle commun + ajouts projet).
    # Affichage honnête : une source illisible rend son motif, jamais une liste vide.
    resume_qualite = pilote_qualite.resume_pour_affichage(reglages, slug)
    return templates.TemplateResponse(
        request,
        "usine/projet.html",
        {
            "slug": slug,
            "projet": _donnees_projet(racine, portes),
            "lignes": lignes,
            "referentiel": resume_qualite,
            "qualite_politiques": pilote_qualite.POLITIQUES_LIBELLES,
            # Bandeaux après 303 (pattern V1 — formulaires utilisables sans JavaScript).
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )


# -- Confirmation détaillée des actions E11-F03 (CA-2 + jetons §6.7) ----------------------------

#: Tables figées du dialogue de confirmation — libellés et conséquences par action.
#: Aucune règle métier nouvelle : chaque conséquence reformate la doctrine E10 citée
#: (D52/D58 approbation-refus, D53 arrêt, D55 reprise, D22 annulation).
ACTIONS_CONFIRMATION: dict[str, dict[str, object]] = {
    "approbation": {
        "libelle": "Approuver la porte humaine",
        "consequences": (
            "La décision est consignée **d'abord** au journal (decision_id, D24/P1-09), puis "
            "le signal portant gate_id et decision_id est livré au workflow avec accusé.",
            "Une fois livrée, la porte humaine se ferme et l'exécution reprend (D52).",
            "Si la porte ferme entre-temps, rien n'est émis — la décision est marquée "
            "« non livrée » au journal (§6.3 d).",
        ),
    },
    "refus": {
        "libelle": "Refuser avec motif",
        "consequences": (
            "Le motif et les observations sont consignés **d'abord** au journal (decision_id), "
            "puis le signal est livré au workflow avec accusé.",
            "Après livraison, la fonctionnalité passe en « blocked » en conservant sa position "
            "de pré-blocage (D21).",
            "La reprise devra ensuite être autorisée explicitement depuis l'interface (§8.4).",
        ),
    },
    "arret": {
        "libelle": "Arrêter l'exécution",
        "consequences": (
            "L'exécution en cours est interrompue par escalade réelle : SIGTERM puis SIGKILL "
            "sur le groupe de processus (§8.5/D53) — pas seulement un signal d'interface.",
            "La terminaison de l'arbre de processus est confirmée avant tout relancement "
            "(aucun orphelin laissé pour compte).",
            "L'étape est rejouée une fois la terminaison confirmée (§8.3).",
        ),
    },
    "reprise": {
        "libelle": "Autoriser la reprise",
        "consequences": (
            "L'autorisation est consignée comme décision humaine au journal — **aucune "
            "intention n'est émise directement par l'interface** (§8.4).",
            "Le scanner la détecte au tick suivant et ramène la fonctionnalité vers sa "
            "position de pré-blocage (D21).",
            "Prérequis vérifiés au moment du clic : dossier en « blocked/ », contrat lisible "
            "portant une position pré-blocage activée dans la configuration effective (D55).",
        ),
    },
    "annulation": {
        "libelle": "Annuler la fonctionnalité",
        "consequences": (
            "L'annulation est possible depuis tout état sauf « completed » (double garde "
            "§4.5/D22 — la primitive refuse elle-même).",
            "Si le workflow est ouvert : terminaison gracieuse via l'escalade (§8.5) ; sinon "
            "mouvement direct tracé, journal d'abord (D24).",
            "Disposition métier irréversible — la fonctionnalité s'installe dans « cancelled/ ».",
        ),
    },
}


@router.get("/usine/{slug}/{nom}/confirmation/{action}", response_model=None)
async def confirmation_action(
    request: Request, slug: str, nom: str, action: str
) -> HTMLResponse | RedirectResponse:
    """E11-F03 — Dialogue de confirmation détaillé (CA-2) autour des routes d'action
    E10 existantes : projet, fonctionnalité, position, conséquences, motif éventuel —
    plus le jeton d'idempotence généré pour cette visite (§6.7/D07). Zéro JavaScript :
    formulaire natif, retour 303 + bandeaux. Cette page ne décide rien : toutes les
    gardes métier restent celles des POST existants (revalidation à la consommation)."""
    fiche = ACTIONS_CONFIRMATION.get(action)
    if fiche is None:
        return _retour(
            f"action « {action} » inconnue — confirmation impossible (ensemble clos F03).",
            erreur=True,
            projet=slug,
        )
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour(f"projet « {slug} » absent du registre (D44).", erreur=True)
    try:
        position, _ = localiser_unique(racine, nom)
    except FonctionnaliteAmbigueError as exc:
        return _retour(f"« {nom} » — {exc}", erreur=True, projet=slug)
    except FonctionnaliteIntrouvableError:
        return _retour(
            f"« {nom} » introuvable dans toute position connue (§10.2).", erreur=True, projet=slug
        )
    porte: dict[str, str] | None = None
    if action in ("approbation", "refus"):
        porte = await _porte_ouverte(request, slug, nom)
    return templates.TemplateResponse(
        request,
        "usine/confirmation_action.html",
        {
            "slug": slug,
            "nom": nom,
            "position": position.value,
            "action": action,
            "libelle": fiche["libelle"],
            "consequences": fiche["consequences"],
            "route_post": f"/usine/{slug}/{nom}/{action}",
            "porte": porte,
            "gate_requise": action in ("approbation", "refus"),
            "motif_obligatoire": action == "refus",
            "motif_recommande": action == "annulation",
            "observations": action == "refus",
            "commande_id": pilote_jetons.generer_jetons(),
            "info": request.query_params.get("info"),
            "erreur": request.query_params.get("erreur"),
        },
    )


# -- Création d'une fonctionnalité (§4.1/D62) -------------------------------------------------


@router.post("/usine/{slug}/fonctionnalites")
async def creation_fonctionnalite(
    request: Request, slug: str, nom: str = Form(""), description: str = Form("")
) -> RedirectResponse:
    """§4.1/D62 — création d'une fonctionnalité depuis l'interface : dossier
    ``states/backlog/<nom>`` créé par la Software Factory sous verrou projet, garde-fous
    en amont (nom valide D28, unicité NFC + casse sur l'index global nom → positions,
    D60), aucun écrasement. Description facultative → ``feature.yaml`` (contrat §9.4) ;
    le dépôt est tracé aux journaux (catégorie « Déplacements de dossiers »,
    ``source: null``, ``creation: true``) — aucun signal, aucune intention."""

    def _retour_projet(message: str | None, *, erreur: bool = False) -> RedirectResponse:
        """Bandeau porté par l'écran projet — l'action ne fait jamais quitter la fiche (§12)."""
        return _retour(message, erreur=erreur, projet=slug)

    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour_projet(
            f"création refusée — projet « {slug} » absent du registre (D44).", erreur=True
        )
    try:
        creer_fonctionnalite(racine, nom, description=description)
    except CreationRefuseeError as exc:
        return _retour_projet(f"création refusée — {exc}", erreur=True)
    except (OSError, StorageError, UnsafePathError, VerrouIndisponibleError) as exc:
        return _retour_projet(
            f"création de « {nom} » impossible — {type(exc).__name__} : {exc}", erreur=True
        )
    return _retour_projet(
        f"« {nom} » créée en « backlog » — dépôt tracé aux journaux (§4.1/D62)."
    )


# -- Décisions humaines (§7.3 — approbation/refus ; §8.5 — arrêt) ----------------------------


@router.post("/usine/{slug}/{nom}/approbation")
async def approbation(
    request: Request,
    slug: str,
    nom: str,
    gate_id: str = Form(""),
    commande_id: str = Form(""),
) -> RedirectResponse:
    """E11-F03 — §6.7/D07 : idempotence de la commande UI (REC-008). Jeton connu →
    même accusé rejoué (second effet nul) ; issue terminale consignée au registre
    append-only ; issue transitoire (marqueurs explicites) ne consomme pas le jeton.
    Le corps métier reste celui des gardes E10 — inchangées (D52/D58)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if commande_id and racine is not None:
        deja = pilote_jetons.rejeu(racine, commande_id)
        if deja is not None:
            return _retour(deja.message, erreur=deja.erreur, projet=slug)
    reponse = await _approbation_interne(request, slug, nom, gate_id)
    if commande_id and racine is not None:
        pilote_jetons.enregistrer(
            reponse.headers.get("location", ""),
            commande_id=commande_id,
            racine=racine,
            action="approbation",
            slug=slug,
            fonctionnalite=nom,
        )
    return reponse


async def _approbation_interne(
    request: Request, slug: str, nom: str, gate_id: str
) -> RedirectResponse:
    """§7.3 — approbation du résultat global d'une porte ouverte (D52/ADR-052), commande
    humaine durable (P1-09/D58) : la décision est consignée **d'abord** avec un
    ``decision_id`` et l'état de livraison ``en_attente`` (D24), puis le signal portant
    ``gate_id`` et ``decision_id`` est livré et accusé (``livree`` / ``non_livree`` /
    ``en_attente`` réconciliée par le lanceur). Un succès n'est annoncé que lorsque la
    consignation et la livraison sont acquises ; sans porte ouverte ou avec un
    identifiant divergent, rien n'est consigné ni émis (D52 — D16 sans acteur)."""

    def _retour_projet(message: str | None, *, erreur: bool = False) -> RedirectResponse:
        """Bandeau porté par l'écran projet — l'action ne fait jamais quitter la fiche (§12)."""
        return _retour(message, erreur=erreur, projet=slug)

    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour_projet(
            f"« {nom} » non approuvée — projet « {slug} » absent du registre (D44).",
            erreur=True,
        )
    porte, motif_refus = await _verifier_porte(request, slug, racine, nom, gate_id)
    if porte is None:
        return _retour_projet(motif_refus or "décision sans porte ouverte (D52).", erreur=True)
    try:  # journal d'abord (D24) — aucun signal sans trace durable (P1-09/D58)
        commande = consigner_commande(
            racine,
            fonctionnalite=nom,
            decision="approbation",
            gate_id=porte["id"],
            etape=porte["etape"],
            run_id=porte["run_id"],
        )
    except (OSError, StorageError) as exc:
        return _retour_projet(
            f"« {nom} » non approuvée — décision non consignée (journal : {exc}) ; "
            "aucun signal émis.",
            erreur=True,
        )
    livraison = await _livrer_decision(request, racine, slug, commande)
    if livraison.statut == STATUT_LIVREE:
        return _retour_projet(
            f"« {nom} » approuvé — porte {porte['id']} (D52), décision consignée et "
            "livrée (accusé), le workflow continue."
        )
    if livraison.statut == STATUT_NON_LIVREE:
        return _retour_projet(
            f"« {nom} » — porte fermée entre-temps, rien à approuver (§6.3 d) ; "
            "décision marquée non livrée au journal.",
            erreur=True,
        )
    detail = livraison.erreur or "Temporal injoignable"
    return _retour_projet(
        f"« {nom} » — approbation consignée (decision_id {commande.decision_id}) mais non "
        f"encore livrée ({detail}) : livraison réessayée automatiquement (P1-09).",
        erreur=True,
    )


@router.post("/usine/{slug}/{nom}/refus")
async def refus(
    request: Request,
    slug: str,
    nom: str,
    motif: str = Form(...),
    observations: str = Form(""),
    gate_id: str = Form(""),
    commande_id: str = Form(""),
) -> RedirectResponse:
    """E11-F03 — §6.7/D07 : idempotence de la commande UI (REC-008), cf. wrapper
    d'approbation. Gardes métier E10 inchangées (D52/D58, motif exigé §7.3)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if commande_id and racine is not None:
        deja = pilote_jetons.rejeu(racine, commande_id)
        if deja is not None:
            return _retour(deja.message, erreur=deja.erreur, projet=slug)
    reponse = await _refus_interne(request, slug, nom, motif, observations, gate_id)
    if commande_id and racine is not None:
        pilote_jetons.enregistrer(
            reponse.headers.get("location", ""),
            commande_id=commande_id,
            racine=racine,
            action="refus",
            slug=slug,
            fonctionnalite=nom,
        )
    return reponse


async def _refus_interne(
    request: Request,
    slug: str,
    nom: str,
    motif: str,
    observations: str,
    gate_id: str,
) -> RedirectResponse:
    """§7.3 — refus d'une porte ouverte (D52/ADR-052), commande humaine durable
    (P1-09/D58) : le ``gate_id`` doit correspondre à la porte ouverte de l'étape
    courante ; sinon rien n'est consigné ni émis. Motif et observations sont consignés
    **d'abord** avec un ``decision_id`` et l'état de livraison ``en_attente`` (D24/D16),
    puis le signal est livré et accusé (``livree`` / ``non_livree`` / ``en_attente``
    réconciliée) → ``blocked`` avec position pré-blocage (D21)."""

    def _retour_projet(message: str | None, *, erreur: bool = False) -> RedirectResponse:
        """Bandeau porté par l'écran projet — l'action ne fait jamais quitter la fiche (§12)."""
        return _retour(message, erreur=erreur, projet=slug)

    if not motif.strip():
        return _retour_projet("refus sans motif — le §7.3 exige un motif consigné.", erreur=True)
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour_projet(
            f"« {nom} » non refusée — projet « {slug} » absent du registre (D44).", erreur=True
        )
    porte, motif_refus = await _verifier_porte(request, slug, racine, nom, gate_id)
    if porte is None:
        return _retour_projet(motif_refus or "décision sans porte ouverte (D52).", erreur=True)
    try:  # journal d'abord (D24) — aucun signal sans trace durable (P1-09/D58)
        commande = consigner_commande(
            racine,
            fonctionnalite=nom,
            decision="refus",
            gate_id=porte["id"],
            etape=porte["etape"],
            run_id=porte["run_id"],
            motif=motif.strip(),
            observations=observations.strip(),
        )
    except (OSError, StorageError) as exc:
        return _retour_projet(
            f"« {nom} » non refusée — motif non consigné (journal : {exc}) ; aucun signal émis.",
            erreur=True,
        )
    livraison = await _livrer_decision(request, racine, slug, commande)
    if livraison.statut == STATUT_LIVREE:
        return _retour_projet(
            f"« {nom} » refusé — porte {porte['id']} (D52), motif consigné (§7.3) et "
            "livré (accusé), workflow en blocked (D21)."
        )
    if livraison.statut == STATUT_NON_LIVREE:
        return _retour_projet(
            f"« {nom} » — porte fermée entre-temps, rien à refuser (§6.3 d) ; "
            "décision marquée non livrée au journal.",
            erreur=True,
        )
    detail = livraison.erreur or "Temporal injoignable"
    return _retour_projet(
        f"« {nom} » — refus consigné (decision_id {commande.decision_id}) mais non encore "
        f"livré ({detail}) : livraison réessayée automatiquement (P1-09).",
        erreur=True,
    )


@router.post("/usine/{slug}/{nom}/arret")
async def arret(
    request: Request, slug: str, nom: str, commande_id: str = Form("")
) -> RedirectResponse:
    """E11-F03 — §6.7/D07 : idempotence de la commande UI (REC-008), cf. wrapper
    d'approbation. Corps métier E10 inchangé (§8.5/D53 — escalade réelle)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if commande_id and racine is not None:
        deja = pilote_jetons.rejeu(racine, commande_id)
        if deja is not None:
            return _retour(deja.message, erreur=deja.erreur, projet=slug)
    reponse = await _arret_interne(request, slug, nom)
    if commande_id and racine is not None:
        pilote_jetons.enregistrer(
            reponse.headers.get("location", ""),
            commande_id=commande_id,
            racine=racine,
            action="arret",
            slug=slug,
            fonctionnalite=nom,
        )
    return reponse


async def _arret_interne(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§8.5/D53 — bouton d'arrêt : signal au workflow ; l'activité en cours est
    annulée (escalade réelle sur le groupe de processus, crans consignés), la
    terminaison est confirmée puis l'étape est rejouée (§8.3). Retour d'escalade =
    bandeau honnête (délivré / non délivré)."""

    def _retour_projet(message: str | None, *, erreur: bool = False) -> RedirectResponse:
        """Bandeau porté par l'écran projet — l'action ne fait jamais quitter la fiche (§12)."""
        return _retour(message, erreur=erreur, projet=slug)

    delivered, erreur = await _delivre_signal(request, slug, nom, "arret", {})
    if erreur is not None:
        return _retour_projet(f"arrêt de « {nom} » impossible — {erreur}", erreur=True)
    if not delivered:
        return _retour_projet(
            f"« {nom} » — aucun workflow ouvert, rien à arrêter (§6.3 d).", erreur=True
        )
    return _retour_projet(
        f"arrêt demandé pour « {nom} » — l'exécution en cours est interrompue par "
        "escalade (SIGTERM puis SIGKILL sur le groupe, §8.5/D53) ; l'étape est rejouée "
        "une fois la terminaison confirmée."
    )


# -- Reprise autorisée (§8.4) et annulation (§4.5) ------------------------------------------


@router.post("/usine/{slug}/{nom}/reprise")
async def reprise(
    request: Request, slug: str, nom: str, commande_id: str = Form("")
) -> RedirectResponse:
    """E11-F03 — §6.7/D07 : idempotence de la commande UI (REC-008), cf. wrapper
    d'approbation. Corps métier E10 inchangé (§8.4/D55 — autorisation consignée)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if commande_id and racine is not None:
        deja = pilote_jetons.rejeu(racine, commande_id)
        if deja is not None:
            return _retour(deja.message, erreur=deja.erreur, projet=slug)
    reponse = await _reprise_interne(request, slug, nom)
    if commande_id and racine is not None:
        pilote_jetons.enregistrer(
            reponse.headers.get("location", ""),
            commande_id=commande_id,
            racine=racine,
            action="reprise",
            slug=slug,
            fonctionnalite=nom,
        )
    return reponse


async def _reprise_interne(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§8.4 — autorisation de reprise : événement journal « deblocage » (Décisions
    humaines), détecté par le scanner au tick suivant — **aucune intention n'est émise
    directement par l'interface**.

    Conditions miroir de la passe 6 : dossier en ``blocked/`` + contrat lisible portant
    une position pré-blocage consignée (D21) **et activée dans la configuration effective**
    (§3.6/D21, D55/ADR-055 — sinon refus motivé, aucune autorisation consignée). Aucun
    compteur (§8.2) ; blocage global §5.3 appliqué jusqu'à la reprise effective."""

    def _retour_projet(message: str | None, *, erreur: bool = False) -> RedirectResponse:
        """Bandeau porté par l'écran projet — l'action ne fait jamais quitter la fiche (§12)."""
        return _retour(message, erreur=erreur, projet=slug)

    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour_projet(f"projet « {slug} » absent du registre (D44).", erreur=True)
    try:
        position, dossier = localiser_unique(racine, nom)
    except FonctionnaliteAmbigueError as exc:
        return _retour_projet(f"reprise de « {nom} » refusée — {exc}", erreur=True)
    except FonctionnaliteIntrouvableError:
        return _retour_projet(
            f"« {nom} » introuvable dans toute position connue (§10.2).", erreur=True
        )
    if position is not Position.BLOCKED:
        return _retour_projet(
            f"« {nom} » est en « {position.value} », pas bloquée — reprise sans objet (§8.4).",
            erreur=True,
        )
    try:
        document = decharger((dossier / FICHIER_CONTRAT).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, yaml.YAMLError):
        return _retour_projet(
            f"« {nom} » — contrat illisible : reprise impossible (D21).", erreur=True
        )
    if document.position_pre_blocage is None:
        return _retour_projet(
            f"« {nom} » bloquée sans position pré-blocage consignée (D21) — reprise impossible.",
            erreur=True,
        )
    workflow_resolu = resoudre_workflow(reglages, slug)  # §3.5/D20 — relue à chaque appel
    if document.position_pre_blocage not in workflow_resolu.etapes_activees:
        # D55/ADR-055 — §3.6/D21 : reprise non admise vers une étape désactivée ; aucune
        # autorisation n'est consignée (elle n'est pas consommée comme une reprise).
        return _retour_projet(
            f"reprise de « {nom} » refusée — étape pré-blocage "
            f"« {document.position_pre_blocage.value} » désactivée dans la configuration "
            "effective (§3.6/D21) : réactivez l'étape ou annulez la fonctionnalité.",
            erreur=True,
        )
    try:
        # Commande durable (P1-09/D58) : autorisation consignée d'abord avec son
        # identifiant (D24), livrée de manière asynchrone et idempotente par le scanner
        # (passe 6) puis le lanceur ; un échec d'écriture n'annonce jamais de succès.
        EcrivainJournal(racine).consigner(
            CategorieJournal.DECISIONS_HUMAINES,
            nom,
            autorisation="deblocage",
            decision_id=str(uuid.uuid4()),
        )  # D16 — aucune identité d'acteur ; passe 6 du scanner au tick suivant
    except (OSError, StorageError) as exc:
        return _retour_projet(
            f"autorisation non consignée — journal : {exc} ; reprise non autorisée.", erreur=True
        )
    return _retour_projet(
        f"reprise de « {nom} » autorisée et consignée — détectée au tick suivant (§8.4), "
        f"retour en « {document.position_pre_blocage.value} »."
    )


@router.post("/usine/{slug}/{nom}/annulation")
async def annulation(
    request: Request,
    slug: str,
    nom: str,
    motif: str = Form(""),
    commande_id: str = Form(""),
) -> RedirectResponse:
    """E11-F03 — §6.7/D07 : idempotence de la commande UI (REC-008), cf. wrapper
    d'approbation. Le motif recommandé (§4 du cadrage F03) est tracé durablement
    dans le registre des jetons ; corps métier E10 inchangé (§4.5/D22)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if commande_id and racine is not None:
        deja = pilote_jetons.rejeu(racine, commande_id)
        if deja is not None:
            return _retour(deja.message, erreur=deja.erreur, projet=slug)
    reponse = await _annulation_interne(request, slug, nom)
    if commande_id and racine is not None:
        pilote_jetons.enregistrer(
            reponse.headers.get("location", ""),
            commande_id=commande_id,
            racine=racine,
            action="annulation",
            slug=slug,
            fonctionnalite=nom,
            motif=motif,
        )
    return reponse


async def _annulation_interne(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§4.5/D22 — annulation depuis tout état sauf ``completed`` : signal si le workflow
    est ouvert (terminaison gracieuse via l'escalade §8.5), sinon mouvement direct tracé
    (§9.3/D24 — journal d'abord).

    ``completed`` n'est jamais annulable — la primitive refuse elle-même (double garde)."""

    def _retour_projet(message: str | None, *, erreur: bool = False) -> RedirectResponse:
        """Bandeau porté par l'écran projet — l'action ne fait jamais quitter la fiche (§12)."""
        return _retour(message, erreur=erreur, projet=slug)

    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour_projet(f"projet « {slug} » absent du registre (D44).", erreur=True)
    # P1-07 — identité en collision : aucune décision ni signal sur une copie ambiguë.
    positions = positions_du_nom(racine, nom)
    if len(positions) > 1:
        return _retour_projet(
            f"annulation de « {nom} » refusée — {FonctionnaliteAmbigueError(nom, positions)}",
            erreur=True,
        )
    delivered, erreur = await _delivre_signal(request, slug, nom, "annulation", {})
    if erreur is not None:
        return _retour_projet(
            f"Temporal injoignable — annulation de « {nom} » impossible : {erreur}", erreur=True
        )
    if delivered:
        return _retour_projet(f"annulation demandée pour « {nom} » — terminaison gracieuse (§4.5).")
    # Aucun workflow ouvert — mouvement direct tracé (journal d'abord D24).
    try:
        position, _ = localiser_unique(racine, nom)
    except FonctionnaliteAmbigueError as exc:
        return _retour_projet(f"annulation de « {nom} » refusée — {exc}", erreur=True)
    except FonctionnaliteIntrouvableError:
        return _retour_projet(
            f"« {nom} » introuvable dans toute position connue (§10.2).", erreur=True
        )
    if position is Position.CANCELLED:
        return _retour_projet(f"« {nom} » déjà annulée (idempotence — D40).")
    if position is Position.COMPLETED:
        return _retour_projet(
            f"« {nom} » terminée — annulation refusée (§4.5/D22).", erreur=True
        )
    workflow_resolu = resoudre_workflow(reglages, slug)
    arcs = construire_graphe_effectif(workflow_resolu.etapes_activees, workflow_resolu.arcs)
    try:
        deplacer_fonctionnalite(racine, nom, Position.CANCELLED, arcs)
    except MouvementRefuseError as exc:
        return _retour_projet(f"annulation de « {nom} » refusée — {exc}", erreur=True)
    except (FonctionnaliteIntrouvableError, VerrouIndisponibleError) as exc:
        return _retour_projet(
            f"annulation de « {nom} » impossible — {type(exc).__name__}.", erreur=True
        )
    except (OSError, StorageError) as exc:
        return _retour_projet(
            f"annulation de « {nom} » refusée — journal inaccessible (D24) : {exc}", erreur=True
        )
    return _retour_projet(f"« {nom} » annulée — tracée aux journaux (D24, §4.5).")


@router.post("/usine/{slug}/{nom}/retour-backlog")
async def retour_backlog(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§4.2/D14 — retour manuel en ``backlog`` des non-admis.

    Décision humaine explicite exécutée **synchronement** par Software Factory de
    manière contrôlée, atomique et tracée (§4.2) : journal d'abord (D24 — catégorie
    « Déplacements de dossiers »), puis remède du §4.2 (``revenir_en_backlog`` —
    verdict recalculé D27, verrou projet, renommage atomique). Le canal asynchrone
    par intention (consommation Temporal) est abandonné pour cette action : la
    spécification ne l'imposait jamais, et sans worker l'intention demeurait en
    attente indéfiniment (incident de terrain du 26/12/2026)."""

    def _retour_projet(message: str | None, *, erreur: bool = False) -> RedirectResponse:
        """Bandeau porté par l'écran projet — l'action ne fait jamais quitter la fiche (§12)."""
        return _retour(message, erreur=erreur, projet=slug)

    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour_projet(f"projet « {slug} » absent du registre (D44).", erreur=True)
    dossier_ready = chemin_position(racine, Position.READY) / nom
    if not dossier_ready.is_dir() or dossier_ready.is_symlink():  # §11.3
        return _retour_projet(
            f"« {nom} » n'est pas en ``ready`` — retour backlog sans objet (§4.2).", erreur=True
        )
    verdict = evaluer_dossier_ready(dossier_ready)  # recalculé D27 — jamais stocké
    if verdict.admis:
        return _retour_projet(
            f"« {nom} » est admis — retour backlog sans objet (§4.2).", erreur=True
        )
    positions = positions_du_nom(racine, nom)
    if len(positions) > 1:  # P1-07 — aucune copie choisie arbitrairement
        return _retour_projet(
            f"retour de « {nom} » en backlog refusé — {FonctionnaliteAmbigueError(nom, positions)}",
            erreur=True,
        )
    try:  # journal d'abord (D24) — convention source/cible du rejeu E10.4
        EcrivainJournal(racine).consigner(
            CategorieJournal.DEPLACEMENTS_DOSSIERS, nom,
            source=Position.READY.value, cible=Position.BACKLOG.value,
        )
    except (OSError, StorageError) as exc:
        return _retour_projet(
            f"retour de « {nom} » refusé — journal inaccessible (D24) : {exc}", erreur=True
        )
    try:  # remède du §4.2 — revérifie position et verdict à l'exécution (D27)
        revenir_en_backlog(racine, nom)
    except MouvementRefuseError as exc:
        return _retour_projet(f"retour de « {nom} » en backlog refusé — {exc}", erreur=True)
    except (FonctionnaliteIntrouvableError, VerrouIndisponibleError) as exc:
        return _retour_projet(
            f"retour de « {nom} » impossible — {type(exc).__name__}.", erreur=True
        )
    except OSError as exc:
        return _retour_projet(
            f"retour de « {nom} » refusé — système de fichiers : {exc}", erreur=True
        )
    return _retour_projet(
        f"« {nom} » retournée en backlog — décision tracée aux journaux (§4.2/D14)."
    )


@router.post("/usine/{slug}/{nom}/vers-ready")
async def vers_ready(request: Request, slug: str, nom: str) -> RedirectResponse:
    """§4.2/D14 — décision explicite : faire passer une fonctionnalité du ``backlog``
    au ``ready``.

    Arc structurel hors graphe configurable (D14) : aucun workflow n'est ouvert en
    backlog — mouvement direct tracé journal d'abord par la primitive (D24), bandeau
    honnête si la fonctionnalité n'est pas en backlog (sans objet sinon)."""

    def _retour_projet(message: str | None, *, erreur: bool = False) -> RedirectResponse:
        """Bandeau porté par l'écran projet — l'action ne fait jamais quitter la fiche (§12)."""
        return _retour(message, erreur=erreur, projet=slug)

    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour_projet(f"projet « {slug} » absent du registre (D44).", erreur=True)
    try:
        position, _ = localiser_unique(racine, nom)
    except FonctionnaliteAmbigueError as exc:
        return _retour_projet(f"passage de « {nom} » en « ready » refusé — {exc}", erreur=True)
    except FonctionnaliteIntrouvableError:
        return _retour_projet(
            f"« {nom} » introuvable dans toute position connue (§10.2).", erreur=True
        )
    if position is not Position.BACKLOG:
        return _retour_projet(
            f"« {nom} » n'est pas en backlog — passage à « ready » sans objet (§4.2/D14).",
            erreur=True,
        )
    workflow_resolu = resoudre_workflow(reglages, slug)
    arcs = construire_graphe_effectif(workflow_resolu.etapes_activees, workflow_resolu.arcs)
    try:
        deplacer_fonctionnalite(racine, nom, Position.READY, arcs)
    except MouvementRefuseError as exc:
        return _retour_projet(f"passage de « {nom} » en « ready » refusé — {exc}", erreur=True)
    except (FonctionnaliteIntrouvableError, VerrouIndisponibleError) as exc:
        return _retour_projet(
            f"passage de « {nom} » impossible — {type(exc).__name__}.", erreur=True
        )
    except (OSError, StorageError) as exc:
        return _retour_projet(
            f"passage de « {nom} » refusé — journal inaccessible (D24) : {exc}", erreur=True
        )
    return _retour_projet(
        f"« {nom} » passée en « ready » — décision tracée aux journaux (§4.2/D14)."
    )


# -- Réglage de l'intervalle (§10/D26) -------------------------------------------------------


@router.post("/usine/reglage-intervalle")
async def reglage_intervalle(request: Request, intervalle_s: str = Form(...)) -> RedirectResponse:
    """§10/D26 — intervalle global (plancher 5 s) : édition chirurgicale du fichier de
    configuration — tout le reste conservé octet pour octet, écriture atomique puis
    relecture de vérification intégrale ; échec → retour arrière atomique (aucune dérive
    silencieuse).

    Appliqué au tick suivant (le scanner relit la configuration à chaque cycle). Édition
    sous **verrou fichier** (éditions concurrentes sérialisées) ; le changement effectif
    est consigné au journal global ``logging.root/config-changes.jsonl`` (D44 pt 8/D46)."""
    chemin = Path(os.environ.get(CONFIG_ENV_VAR, str(DEFAULT_CONFIG_PATH)))
    try:
        valeur = int(intervalle_s.strip())
    except ValueError:
        return _retour("l'intervalle doit être un entier (secondes).", erreur=True)
    if valeur < 5:
        return _retour("plancher §10 : 5 s minimum.", erreur=True)
    echec_journal: str | None = None
    try:
        with _verrou_configuration(chemin):
            try:
                texte_original = chemin.read_text(encoding="utf-8")
            except OSError as exc:
                return _retour(f"fichier de configuration illisible — {exc}", erreur=True)
            motif_cle = re.compile(r"^(\s*scan_interval_s:\s*)(\S+)([ \t]*)$", re.MULTILINE)
            correspondance = motif_cle.search(texte_original)
            if not correspondance:
                return _retour(
                    "clé ``scan_interval_s`` absente de la configuration — édition manuelle "
                    "requise.",
                    erreur=True,
                )
            brut_avant = correspondance.group(2)
            avant: int | str = int(brut_avant) if brut_avant.lstrip("-").isdigit() else brut_avant
            nouveau = motif_cle.sub(
                lambda m: f"{m.group(1)}{valeur}{m.group(3)}", texte_original, count=1
            )
            try:  # écriture atomique (mkstemp + fsync + replace — §11.3)
                _ecrire_configuration(chemin, nouveau)
            except OSError as exc:
                return _retour(f"écriture impossible — {exc}", erreur=True)
            try:
                load_settings()  # vérification intégrale (YAML + pydantic) — aucune dérive
            except Exception as exc:  # configuration invalide → retour arrière, bandeau honnête
                with contextlib.suppress(OSError):
                    _ecrire_configuration(chemin, texte_original)  # retour arrière atomique
                return _retour(
                    f"intervalle rejeté par la configuration — retour arrière "
                    f"({type(exc).__name__}).",
                    erreur=True,
                )
            echec_journal = _consigner_configuration(
                {
                    "nature": "modification de configuration",
                    "cle": "scan_interval_s",
                    "avant": avant,
                    "apres": valeur,
                }
            )
    except (OSError, StorageError) as exc:
        return _retour(f"réglage de l'intervalle impossible — {exc}", erreur=True)
    if echec_journal is not None:
        return _retour(
            f"intervalle réglé à {valeur} s mais changement non consigné — {echec_journal}.",
            erreur=True,
        )
    return _retour(f"intervalle réglé à {valeur} s — appliqué au tick suivant (§10/D26).")


# -- Assistant de création (E10.10 — enrichissement D37) --------------------------------------


def _enregistrer_projet(
    chemin: Path,
    slug: str,
    root: Path,
    surcharges_recipes: dict[str, str] | None = None,
) -> tuple[bool, str]:
    """Enregistrement d'un projet au registre sous **verrou fichier** (éditions
    concurrentes sérialisées — §11.3) ; délègue la chirurgie YAML à
    ``_enregistrer_projet_sous_verrou``."""
    try:
        with _verrou_configuration(chemin):
            return _enregistrer_projet_sous_verrou(chemin, slug, root, surcharges_recipes)
    except (OSError, StorageError) as exc:
        return False, f"verrou de configuration indisponible — {exc}"


def _enregistrer_projet_sous_verrou(
    chemin: Path,
    slug: str,
    root: Path,
    surcharges_recipes: dict[str, str] | None = None,
    surcharges_validation: dict[str, list[str]] | None = None,
) -> tuple[bool, str]:
    """Insertion chirurgicale dans ``factory.projets`` (§5.1) — tout le reste conservé
    octet pour octet, relecture de vérification intégrale, retour arrière atomique en cas
    d'échec (même doctrine que le réglage de l'intervalle). ``surcharges_recipes`` :
    écarts de Recipes choisis au formulaire de création (D46/Lecture A) — absents ⇒
    entrée pure. Le verrou de configuration est tenu par l'appelant."""
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        return False, f"configuration illisible — {exc}"
    def entree(indent: str) -> str:
        """Entrée `<slug>:` complète sous la clé `projets` (dont on passe l'indentation) :
        ``root:`` puis, le cas échéant, ``surcharges: recipes:`` — uniquement les écarts
        au défaut global, triés pour un registre déterministe."""
        lignes = [f'{indent}  {slug}:', f'{indent}    root: "{root}"']
        if surcharges_recipes or surcharges_validation:
            lignes.append(f"{indent}    surcharges:")
            if surcharges_recipes:
                lignes.append(f"{indent}      recipes:")
                lignes.extend(
                    f'{indent}        {cle}: "{ref}"'
                    for cle, ref in sorted(surcharges_recipes.items())
                )
            if surcharges_validation:
                # Micro-lot E11 (F05) — contrôles qualité ajoutés au projet : fusion
                # strictement additive au socle commun au lancement (REC-016).
                lignes.append(f"{indent}      validation:")
                for cle in sorted(surcharges_validation):
                    lignes.append(f"{indent}        {cle}:")
                    lignes.append(f"{indent}          controles:")
                    lignes.extend(
                        f'{indent}            - "{identifiant}"'
                        for identifiant in surcharges_validation[cle]
                    )
        return "\n".join(lignes)

    # PyYAML retient la DERNIÈRE clé en cas de doublon (régression terrain E10.11) :
    # l'insertion vise la dernière occurrence ; commentaire final toléré et préservé.
    motif_projets = re.compile(
        r"^([ \t]*)projets:[ \t]*(\{\})?([ \t]*#.*)?[ \t]*$", re.MULTILINE
    )
    motif_factory = re.compile(r"^([ \t]*)factory:[ \t]*$", re.MULTILINE)
    candidats = list(motif_projets.finditer(texte))
    if candidats:
        dernier = candidats[-1]  # la clé que PyYAML lit réellement — insertion dessus
        indent, fin = dernier.group(1), dernier.end()
        if dernier.group(2):  # `projets: {}` — remplacé par le bloc (commentaire conservé)
            commentaire = (dernier.group(3) or "").rstrip()
            # YAML : « # » doit être précédé d'un espace pour amorer un commentaire. Une
            # forme collée (« projets: {}# … », laissée par une édition antérieure ou une
            # rédaction manuelle) produirait « projets:# … » → ScannerError → retour
            # arrière à tort : squelette créé mais registre vide (incident terrain 26/12).
            if commentaire and not commentaire[0].isspace():
                commentaire = f" {commentaire}"
            cle = f"{indent}projets:{commentaire}" if commentaire else f"{indent}projets:"
            nouveau = texte[: dernier.start()] + cle + f"\n{entree(indent)}" + texte[fin:]
        else:  # `projets:` nu — insertion après la clé (ordre YAML libre)
            nouveau = texte[:fin] + f"\n{entree(indent)}" + texte[fin:]
    elif motif_factory.search(texte):  # factory sans projets — bloc complet après `factory:`
        nouveau = motif_factory.sub(
            lambda m: (
                f"{m.group(0).rstrip()}\n{m.group(1)}  projets:\n"
                + entree(f"{m.group(1)}  ")
            ),
            texte,
            count=1,
        )
    else:  # aucune fabrique — bloc complet ajouté en fin de fichier
        nouveau = texte.rstrip("\n") + '\n\nfactory:\n  projets:\n' + entree("  ") + "\n"
    try:  # écriture atomique (§11.3) puis vérification intégrale — aucune dérive silencieuse
        _ecrire_configuration(chemin, nouveau)
    except OSError as exc:
        return False, f"écriture impossible — {exc}"
    try:
        verification = load_settings(chemin)  # chemin explicite — le fichier qui vient d'être écrit
    except Exception as exc:  # noqa: BLE001 — toute dérive configurée déclenche le rollback
        with contextlib.suppress(OSError):
            _ecrire_configuration(chemin, texte)  # retour arrière atomique (§11.3)
        return False, (
            f"entrée rejetée par la configuration — retour arrière ({type(exc).__name__})"
        )
    inscrit = verification.factory.projets.get(slug)  # présence — jamais mentir (régression E10.11)
    if inscrit is None or str(inscrit.root) != str(root):  # clé dupliquée → entrée invisible
        with contextlib.suppress(OSError):
            _ecrire_configuration(chemin, texte)
        return False, "entrée non visible après insertion (clés dupliquées ?) — retour arrière"
    if surcharges_recipes:  # même doctrine : la surcharge doit être EFFECTIVE après relecture
        brutes = (inscrit.surcharges.recipes or {}) if inscrit.surcharges else {}
        lues = {str(cle): valeur for cle, valeur in brutes.items()}
        if lues != surcharges_recipes:
            with contextlib.suppress(OSError):
                _ecrire_configuration(chemin, texte)
            return False, "surcharges Recipes invisibles après insertion — retour arrière"
    if surcharges_validation:  # micro-lot E11 (F05) — idem pour les contrôles qualité
        brut_validation = (inscrit.surcharges.validation or {}) if inscrit.surcharges else {}
        lues_validation = {
            str(position.value): list(regles.controles or [])
            for position, regles in brut_validation.items()
        }
        attendues = {cle: list(ids) for cle, ids in surcharges_validation.items()}
        if lues_validation != attendues:
            with contextlib.suppress(OSError):
                _ecrire_configuration(chemin, texte)
            return False, "surcharges qualité invisibles après insertion — retour arrière"
    return True, ""


@router.get("/usine/administration")
def administration(request: Request) -> HTMLResponse:
    """Assistant de création (E10.10/D37) — projet géré (§3.1) + dépôt de Recipes (§9.2)."""
    reglages = _reglages_factory()
    projets = sorted(str(slug) for slug in reglages.projets)  # déterministe (D27)
    etapes_recettes, anomalies_stock = _catalogue_recettes()  # D46 — choix par étape
    return templates.TemplateResponse(
        request,
        "usine/administration.html",
        {
            "projets": projets,
            "etapes_recettes": etapes_recettes,
            "anomalies_stock": anomalies_stock,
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

    La racine du projet est la **concaténation « dossier saisi / identifiant »** : le
    champ « Dossier » désigne le dossier parent qui héberge le projet, jamais sa racine.
    Le dossier parent hébergeant les racines n'est **jamais parcouru** : l'usine ne connaît
    les projets que par son registre. En cas d'échec du registre après création du squelette,
    le bandeau est honnête — aucune suppression automatique (§11)."""
    chemin_parent = Path(dossier.strip())
    if not chemin_parent.is_absolute():
        return _retour("le dossier du projet doit être un chemin absolu (§3.1/D33).", erreur=True)
    # Choix des Recipes par étape (Lecture A/D46) : validés AVANT tout effet de bord ;
    # seuls les écarts au défaut global deviendront des surcharges (§3.4) — le vide hérite.
    formulaire = await request.form()
    reglages_creation = _reglages_factory()
    stock = _stock_recettes()
    ecarts: dict[str, str] = {}
    for position in ETAPES_EXECUTION:
        soumise = str(formulaire.get(f"recipe_{position}") or "").strip()
        if not soumise:
            continue
        raison = _reference_refusee(soumise, stock)
        if raison is not None:
            return _retour(
                f"recipe « {soumise} » refusée ({position}) — {raison}.", erreur=True
            )
        if soumise != reglages_creation.workflow.recipes.get(position):
            ecarts[str(position)] = soumise
    # Concaténation chemin + slug — l'identifiant respecte le contrat V1 (SLUG_PATTERN :
    # [a-z0-9]+(-[a-z0-9]+)*) : ni « .. », ni séparateur, aucune évasion de répertoire.
    racine_projet = chemin_parent / identifiant.strip()
    try:
        manifeste = creer_squelette(
            racine_projet, identifiant.strip(), nom.strip(), description.strip() or None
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
    ok, motif = _enregistrer_projet(
        chemin_config, str(manifeste.id), racine_projet, ecarts or None
    )
    if not ok:  # squelette créé mais registre non mis à jour — honnête, jamais de suppression
        return _retour(
            f"squelette créé dans « {racine_projet} » mais registre non mis à jour — {motif}. "
            "Ajouter l'entrée manuellement (§5.1).",
            erreur=True,
        )
    echec_journal = _consigner_configuration(
        {
            "nature": "creation de projet",
            "projet": str(manifeste.id),
            "root": str(racine_projet),
            "surcharges_recipes": dict(ecarts),
        }
    )
    precision = f" — surcharges Recipes : {', '.join(sorted(ecarts))}" if ecarts else ""
    if echec_journal is not None:
        return _retour(
            f"projet géré « {manifeste.id} » créé et enregistré (§5.1){precision} mais "
            f"changement non consigné — {echec_journal}.",
            erreur=True,
        )
    return _retour(
        f"projet géré « {manifeste.id} » créé et enregistré (§5.1){precision} — "
        "visible dans l'usine."
    )


# -- Suppression d'un projet (§5.1/D44 — corbeille du tableau) ---------------------------------


def _suppression_physique_admise(racine: Path) -> bool:
    """Garde anti-erreur de registre : une racine n'est supprimée physiquement que si
    elle ressemble à un projet géré — manifeste ``project.yaml`` (D34) ou au moins un
    dossier de position (§9.1). Une entrée de registre erronée (chemin arbitraire)
    n'est donc jamais détruite par cette voie ; le retrait du registre seul s'applique."""
    if (racine / FICHIER_PROJET).is_file():
        return True
    return any(chemin_position(racine, position).is_dir() for position in Position)


def _retirer_projet(chemin: Path, slug: str) -> tuple[bool, str]:
    """Retrait d'une entrée du registre sous **verrou fichier** (éditions concurrentes
    sérialisées — §11.3) ; délègue la chirurgie YAML à ``_retirer_projet_sous_verrou``."""
    try:
        with _verrou_configuration(chemin):
            return _retirer_projet_sous_verrou(chemin, slug)
    except (OSError, StorageError) as exc:
        return False, f"verrou de configuration indisponible — {exc}"


def _retirer_projet_sous_verrou(chemin: Path, slug: str) -> tuple[bool, str]:
    """Retrait chirurgical d'une entrée du registre ``factory.projets`` (§5.1/D44) —
    tout le reste conservé octet pour octet, écriture atomique puis relecture de
    vérification intégrale ; échec → retour arrière atomique (même doctrine que
    l'insertion). Le verrou de configuration est tenu par l'appelant.

    Toutes les occurrences de la clé sont retirées : PyYAML retient la dernière en cas
    de doublon, seul le retrait complet garantit la disparition effective. Si une
    section se vide, ``projets:`` est replié en ``projets: {}`` — la nullité YAML
    échouerait au contrat pydantic (D7). Seule la forme bloc est reconnue ; toute
    autre forme (valeur en flux, indentation par tabulation) → retour arrière honnête,
    édition manuelle requise."""
    motif_tabs = "indentation par tabulation dans la configuration — édition manuelle requise"
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        return False, f"configuration illisible — {exc}"
    lignes = texte.splitlines(keepends=True)
    motif_cle = re.compile(r"^([ \t]*)projets:[ \t]*(\{\})?([ \t]*#.*)?[ \t]*$")
    motif_entree = re.compile(rf"^([ \t]*){re.escape(slug)}:[ \t]*(#.*)?[ \t]*$")
    motif_entree_fluide = re.compile(rf"^([ \t]*){re.escape(slug)}:[ \t]+\S")
    motif_commentaire = re.compile(r"^[ \t]*#")

    def _indent(ligne: str) -> int | None:
        """Indentation en espaces ; ``None`` si tabulation — forme hors jeu."""
        prefixe = ligne[: len(ligne) - len(ligne.lstrip())]
        return None if "\t" in prefixe else len(prefixe)

    a_supprimer: set[int] = set()
    a_replier: list[tuple[int, re.Match[str]]] = []  # clés de section vidées → `projets: {}`
    trouve = False
    for index_cle, ligne_cle in enumerate(lignes):
        correspondance = motif_cle.match(ligne_cle.rstrip("\r\n"))
        if correspondance is None:
            continue
        indent_cle = _indent(ligne_cle)
        if indent_cle is None:
            return False, motif_tabs
        # Portée de la section (jusqu'à la première ligne d'indentation <= clé) et
        # niveau des entrées (premier contenu non commentaire).
        entree_indent: int | None = None
        fin_section = len(lignes)
        for index in range(index_cle + 1, len(lignes)):
            ligne = lignes[index]
            if not ligne.strip():
                continue
            indent = _indent(ligne)
            if indent is None:
                return False, motif_tabs
            if indent <= indent_cle:
                fin_section = index
                break
            if entree_indent is None and not motif_commentaire.match(ligne):
                entree_indent = indent
        if entree_indent is None:
            continue  # section sans contenu — rien à retirer ici
        # Retrait des blocs d'entrée portant la clé (toutes les occurrences) : ligne
        # de l'entrée + contenu plus profond absorbé (vides compris).
        for index in range(index_cle + 1, fin_section):
            if index in a_supprimer or _indent(lignes[index]) != entree_indent:
                continue
            nue = lignes[index].rstrip("\r\n")
            if not (motif_entree.match(nue) or motif_entree_fluide.match(lignes[index])):
                continue
            trouve = True
            a_supprimer.add(index)
            for suivant in range(index + 1, fin_section):
                ligne_suivante = lignes[suivant]
                indent_suivante = _indent(ligne_suivante)
                if not ligne_suivante.strip():  # vide — absorbé par le bloc
                    a_supprimer.add(suivant)
                elif indent_suivante is not None and indent_suivante > entree_indent:
                    a_supprimer.add(suivant)  # contenu plus profond — absorbé par le bloc
                else:  # même niveau ou moins (ou tabulation) — fin du bloc
                    break
        # Section vidée → repli de la clé en `projets: {}` (nullité refusée par D7).
        reste = any(
            index not in a_supprimer
            and lignes[index].strip()
            and not motif_commentaire.match(lignes[index])
            for index in range(index_cle + 1, fin_section)
        )
        if trouve and not reste:
            a_replier.append((index_cle, correspondance))
    if not trouve:
        return False, f"entrée « {slug} » introuvable en forme bloc — édition manuelle requise"
    for index_cle, correspondance in a_replier:  # commentaire final et fin de ligne préservés
        indentation = correspondance.group(1)
        commentaire = correspondance.group(3) or ""
        if commentaire and not commentaire[0].isspace():  # forme collée → espace restauré
            commentaire = f" {commentaire}"  # auto-réparation : jamais de « {}# » émis
        nue = lignes[index_cle].rstrip("\r\n")
        fin = lignes[index_cle][len(nue):]  # saut de ligne conservé (EOF sans saut toléré)
        lignes[index_cle] = f"{indentation}projets: {{}}{commentaire}{fin}"
    nouveau = "".join(ligne for index, ligne in enumerate(lignes) if index not in a_supprimer)
    try:  # écriture atomique (§11.3) puis vérification intégrale — aucune dérive silencieuse
        _ecrire_configuration(chemin, nouveau)
    except OSError as exc:
        return False, f"écriture impossible — {exc}"
    try:
        verification = load_settings(chemin)  # chemin explicite — le fichier qui vient d'être écrit
    except Exception as exc:  # noqa: BLE001 — toute dérive configurée déclenche le rollback
        with contextlib.suppress(OSError):
            _ecrire_configuration(chemin, texte)  # retour arrière atomique (§11.3)
        return False, f"retrait rejeté par la configuration — retour arrière ({type(exc).__name__})"
    if slug in verification.factory.projets:  # occurrence résiduelle — jamais mentir
        with contextlib.suppress(OSError):
            _ecrire_configuration(chemin, texte)
        return False, "entrée toujours visible après retrait (doublons ?) — retour arrière"
    return True, ""


@router.post("/usine/{slug}/suppression")
async def projet_supprimer(
    request: Request, slug: str, confirmation: str = Form(...)
) -> RedirectResponse:
    """§5.1/D44 — suppression d'un projet depuis l'usine : retrait chirurgical du
    registre puis suppression physique des données, sous **confirmation explicite** —
    saisie exacte de l'identifiant (§12 V1 : « confirmation explicite avant toute
    suppression physique »).

    Garde de la suppression physique : la racine doit ressembler à un projet géré
    (manifeste ``project.yaml`` D34 ou dossiers de positions §9.1) et n'être jamais un
    lien symbolique (§11.3) — une erreur de registre ne détruit donc jamais un dossier
    arbitraire ; à défaut, le retrait du registre seul s'applique et le bandeau est
    honnête.

    Sûreté (dettes soldées le 27 décembre 2026) : **refus** si des workflows Temporal
    sont encore ouverts pour ce projet (contrôle best effort D39 pt 2) ; retrait du
    registre sous **verrou fichier** ; **consignation au journal global**
    ``logging.root/config-changes.jsonl`` avant toute suppression physique — sans trace,
    pas de ``rmtree`` ; retours arrière atomiques."""
    if confirmation.strip() != slug:  # §12 V1 — confirmation explicite, saisie exacte
        return _retour(
            f"suppression annulée — confirmer par la saisie exacte de « {slug} ».",
            erreur=True,
        )
    reglages = _reglages_factory()
    inscrit = reglages.projets.get(slug)  # type: ignore[arg-type]
    if inscrit is None:
        return _retour(f"projet « {slug} » absent du registre (D44).", erreur=True)
    racine = Path(inscrit.root)  # root ancré par la validation de configuration (D44)
    ouverts = await _workflows_ouverts(request, slug)  # D39 pt 2 — best effort
    if ouverts:
        return _retour(
            f"suppression refusée — {len(ouverts)} workflow(s) Temporal encore ouvert(s) "
            f"pour « {slug} » ; attendre leur fin ou les annuler (§6.3).",
            erreur=True,
        )
    chemin_config = Path(os.environ.get(CONFIG_ENV_VAR, str(DEFAULT_CONFIG_PATH)))
    ok, motif = _retirer_projet(chemin_config, slug)
    if not ok:  # registre intact — aucune donnée n'est touchée (§11)
        return _retour(f"suppression refusée — {motif}", erreur=True)
    # Registre déjà mis à jour : on détermine la suite — et on la consigne avant toute
    # suppression physique (D44 pt 8 : pas de rmtree sans trace au journal global).
    physique = (
        not racine.is_symlink() and racine.is_dir() and _suppression_physique_admise(racine)
    )
    echec_journal = _consigner_configuration(
        {
            "nature": "suppression de projet",
            "projet": slug,
            "root": str(racine),
            "suppression_physique": physique,
        }
    )

    def _avec_journal(message: str) -> str:
        if echec_journal is None:
            return message
        return f"{message} — changement non consigné ({echec_journal})"

    if racine.is_symlink():  # §11.3 — jamais suivi ni supprimé à travers un lien
        return _retour(
            _avec_journal(
                f"projet « {slug} » retiré du registre (§5.1/D44) — lien symbolique conservé "
                "(jamais suivi, §11.3)."
            ),
            erreur=True,
        )
    if not racine.is_dir():  # déjà absent — le retrait du registre suffit
        return _retour(
            _avec_journal(
                f"projet « {slug} » supprimé — retiré du registre (§5.1/D44) ; "
                "dossier déjà absent, aucune donnée supprimée."
            )
        )
    if not _suppression_physique_admise(racine):  # garde anti-erreur de registre
        return _retour(
            _avec_journal(
                f"projet « {slug} » retiré du registre (§5.1/D44) — données conservées : "
                f"racine sans manifeste {FICHIER_PROJET} ni positions connues (§9.1), "
                "suppression physique refusée."
            ),
            erreur=True,
        )
    if echec_journal is not None:  # jamais de suppression physique sans trace au journal
        return _retour(
            f"projet « {slug} » retiré du registre mais données conservées — "
            f"suppression physique refusée sans trace au journal : {echec_journal}.",
            erreur=True,
        )
    try:
        shutil.rmtree(racine)  # suppression physique — confirmée et consignée avant l'acte
    except OSError as exc:  # jamais mentir : registre déjà mis à jour, données conservées
        return _retour(
            f"projet « {slug} » retiré du registre mais données conservées — "
            f"suppression impossible : {exc}",
            erreur=True,
        )
    return _retour(
        f"projet « {slug} » supprimé — retiré du registre (§5.1/D44) et données "
        "supprimées définitivement."
    )


def _formulaire_qualite_projet(
    reglages: FactorySettings, slug: str
) -> tuple[list[dict[str, object]], str | None]:
    """Micro-lot E11 (E11-F05/F07) — ajouts de contrôles qualité propres au projet.

    Pré-cochage : valeurs EFFECTIVES hors socle commun (fusion §3.4) ; les entrées du
    socle sont affichées figées — il ne peut être ni retiré ni affaibli (REC-016).
    Un socle illisible se rend honnêtement (motif) au lieu d'un formulaire trompeur."""
    from orchestrator.pilote import qualite as pilote_qualite

    try:
        socle = pilote_qualite.charger_socle()
    except pilote_qualite.ReferentielRefuseError as exc:
        return [], f"référentiel qualité commun illisible — {exc}"
    workflow = resoudre_workflow(reglages, slug)
    from orchestrator.features.controles import CONTROLES_DETERMINISTES

    lignes: list[dict[str, object]] = []
    for position in ETAPES_EXECUTION:
        instantane_vide = pilote_qualite.instantaner(position, socle, [])
        identifiants_socle = sorted(
            entree.id
            for entree in instantane_vide.entrees
            if entree.origine == "socle_commun"
        )
        effectifs = sorted(workflow.controles.get(position) or [])
        # Options filtrées par applicabilité réelle (D51) — un contrôle non applicable
        # à l'étape ne serait de toute façon pas recevable en configuration.
        options = [
            identifiant
            for identifiant in sorted(pilote_qualite.MOTEURS_CONNUES - set(identifiants_socle))
            if identifiant not in CONTROLES_DETERMINISTES
            or position in CONTROLES_DETERMINISTES[identifiant].etapes_applicables
        ]
        lignes.append(
            {
                "position": position.value,
                "socle": identifiants_socle,
                "options": options,
                "coches": sorted(set(effectifs) - set(identifiants_socle)),
            }
        )
    return lignes, None


@router.get("/usine/{slug}/modifier", response_model=None)  # union — doctrine V1
def projet_modifier_formulaire(request: Request, slug: str) -> HTMLResponse | RedirectResponse:
    """§3.1/D34 — formulaire d'édition pré-rempli (nom, description, Recipes effectuelles
    §3.4) ; le dossier d'enregistrement est en lecture seule (§11 — aucun déplacement)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour(f"projet « {slug} » absent du registre (D44).", erreur=True)
    try:
        manifeste = lire_projet(racine)
    except CorruptProjectDataError as exc:  # manifeste absent/invalide — motif honnête
        return _retour(f"manifeste « {slug} » illisible — {exc}", erreur=True)
    # Pré-cochage sur les valeurs EFFECTIVES du projet (surcharges fusionnées au défaut
    # global — §3.4/D44) : la modification mirror le catalogue de la création.
    etapes, anomalies = _catalogue_recettes(resoudre_workflow(reglages, slug).recipes)
    qualite_formulaire, qualite_motif = _formulaire_qualite_projet(reglages, slug)
    return templates.TemplateResponse(
        request,
        "usine/modifier.html",
        {
            "slug": slug,
            "racine": str(racine),
            "manifeste": manifeste,
            "etapes_recettes": etapes,
            "anomalies_stock": anomalies,
            "qualite_formulaire": qualite_formulaire,
            "qualite_motif": qualite_motif,
        },
    )


@router.post("/usine/{slug}/modifier")
async def projet_modifier_post(
    request: Request,
    slug: str,
    nom: str = Form(...),
    description: str = Form(""),
) -> RedirectResponse:
    """§3.1/D34 — édition du projet : manifeste (nom, description) consigné au journal
    (« Modifications de configuration », D16 — aucune identité d'acteur) ; le jeu de cases
    Recipes ajuste les surcharges du projet (§3.4/D44 — validées avant toute écriture).
    Le dépôt de Recipes vit dans la route dédiée ``/usine/publication`` (§9.2/D46). Sans
    changement effectif, aucune écriture n'est émise (doctrine V1)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, slug)
    if racine is None:
        return _retour(f"projet « {slug} » absent du registre (D44).", erreur=True)
    # Choix des Recipes par étape (Lecture A/D46) — mêmes garanties qu'à la création :
    # validation AVANT tout effet de bord ; seuls les écarts au défaut global deviennent
    # des surcharges (§3.4). Aucun champ recipe_* soumis → registre laissé intact.
    formulaire = await request.form()
    champs_recettes = [cle for cle in formulaire if str(cle).startswith("recipe_")]
    champs_qualite = [cle for cle in formulaire if str(cle).startswith("ctrl_")]
    # Marqueurs par étape (micro-lot E11) : le formulaire n'en émet que pour les étapes
    # offrant réellement une saisie — ils distinguent « étape présentée, rien de coché »
    # (effacement explicite des ajouts de cette étape) de « étape non présentée »
    # (valeur conservée — le formulaire ne détruit jamais ce qu'il ne présente pas).
    etapes_marquees = {
        str(cle)[len("qualite_etape_") :]
        for cle in formulaire
        if str(cle).startswith("qualite_etape_")
    }
    # Marqueur de section : soumission SANS aucune étape exprimée = remise à zéro
    # explicite de tous les ajouts qualité — sinon indistinguable d'un envoi étranger
    # à la section (rétrocompatibilité : sans marqueur ni champ, comportement E10).
    qualite_soumise = bool(
        "qualite_section" in formulaire or champs_qualite or etapes_marquees
    )
    # État courant des deux familles de surcharges — relu UNE fois ici (instantané de la
    # requête) pour la comparaison honnête « avant/après » et la consignation au journal.
    entree_projet = reglages.projets.get(slug)  # type: ignore[arg-type]
    surcharges_projet = entree_projet.surcharges if entree_projet is not None else None
    validation_courantes = {
        str(position.value): list(regles.controles or [])
        for position, regles in (
            (surcharges_projet.validation if surcharges_projet else None) or {}
        ).items()
    }
    courantes = {
        str(cle): valeur
        for cle, valeur in (
            (surcharges_projet.recipes if surcharges_projet else {}) or {}
        ).items()
    }
    # Micro-lot E11 (E11-F05) — contrôles qualité ajoutés : catalogue fermé uniquement
    # (D51), étapes du cycle connues, validé AVANT toute écriture comme les Recipes.
    validation_nouvelles: dict[str, list[str]] = {}
    if champs_qualite or etapes_marquees:
        from orchestrator.pilote.qualite import MOTEURS_CONNUES

        positions_valides = {str(position) for position in ETAPES_EXECUTION}
        exprimees = {str(cle)[len("ctrl_") :] for cle in champs_qualite} | etapes_marquees
        etapes_inconnues = sorted(exprimees - positions_valides)
        if etapes_inconnues:
            return _retour(
                f"étape « {', '.join(etapes_inconnues)} » hors du cycle d'exécution — refusée.",
                erreur=True,
            )
        for cle in sorted(champs_qualite):
            position = str(cle)[len("ctrl_") :]
            identifiants = sorted({str(valeur) for valeur in formulaire.getlist(cle)})
            inconnus = [
                identifiant
                for identifiant in identifiants
                if identifiant not in MOTEURS_CONNUES
            ]
            if inconnus:
                return _retour(
                    f"contrôle(s) « {', '.join(inconnus)} » inconnu(s) du catalogue fermé "
                    f"pour « {position} » — refusé (D51).",
                    erreur=True,
                )
        # Mise à jour chirurgicale PAR ÉTAPE : les étapes exprimées prennent leurs
        # valeurs cochées (rien de coché ⇒ effacement de cette étape) ; les étapes non
        # exprimées conservent leur valeur actuelle. Marqueur de section seul (aucune
        # étape exprimée) ⇒ remise à zéro explicite de tous les ajouts.
        validation_nouvelles = {cle: list(ids) for cle, ids in validation_courantes.items()}
        for position in sorted(exprimees):
            proposes = sorted(
                {str(valeur) for valeur in formulaire.getlist(f"ctrl_{position}")}
            )
            if proposes:
                validation_nouvelles[position] = proposes
            else:
                validation_nouvelles.pop(position, None)
    ecarts: dict[str, str] = {}
    if champs_recettes:
        stock = _stock_recettes()
        for position in ETAPES_EXECUTION:
            soumise = str(formulaire.get(f"recipe_{position}") or "").strip()
            if not soumise:
                continue
            raison = _reference_refusee(soumise, stock)
            if raison is not None:
                return _retour(
                    f"recipe « {soumise} » refusée ({position}) — {raison}.", erreur=True
                )
            if soumise != reglages.workflow.recipes.get(position):
                ecarts[str(position)] = soumise
    morceaux: list[str] = []  # bandeau honnête — chaque partie rend son compte
    echec_journal: str | None = None
    try:
        _, modifies = modifier_projet(racine, nom.strip(), description)
    except ValidationError as exc:  # contrat V1 (D7) — motif honnête, rien d'écrit
        erreurs = exc.errors()
        premier = str(erreurs[0].get("msg", "invalide")) if erreurs else "invalide"
        return _retour(f"modification refusée — contrat V1 : {premier}", erreur=True)
    except CorruptProjectDataError as exc:  # manifeste absent/invalide — motif honnête
        return _retour(f"modification refusée — {exc}", erreur=True)
    except OSError as exc:  # écriture impossible — rien de partiel sur disque
        return _retour(f"modification impossible — {exc}", erreur=True)
    if modifies:
        try:
            EcrivainJournal(racine).consigner(
                CategorieJournal.MODIFICATIONS_CONFIGURATION, projet=slug, champs=modifies
            )  # D16 — aucune identité d'acteur ; §12 « Modifications de configuration »
        except (OSError, StorageError) as exc:  # modifié mais non consigné — jamais mentir
            return _retour(f"projet modifié mais non consigné — journal : {exc}", erreur=True)
        morceaux.append(f"projet modifié (§3.1/D34) — champs : {', '.join(modifies)}")
    # Déclenchement sur ÉCart REAL des deux familles de surcharges (Recipes E10 et
    # contrôles qualité du micro-lot E11) — sinon une soumission qualité seule serait
    # silencieusement ignorée (« aucun changement effectif » trompeur).
    if (champs_recettes or qualite_soumise) and (
        ecarts != courantes or validation_nouvelles != validation_courantes
    ):  # surcharges — mise à jour chirurgicale du registre
        chemin_config = Path(os.environ.get(CONFIG_ENV_VAR, str(DEFAULT_CONFIG_PATH)))
        try:
            with _verrou_configuration(chemin_config):  # paire retrait + insertion atomique
                sauvegarde = chemin_config.read_text(encoding="utf-8")
                ok, motif_registre = _retirer_projet_sous_verrou(chemin_config, slug)
                if not ok:
                    return _retour(
                        f"projet modifié mais registre non mis à jour — {motif_registre}.",
                        erreur=True,
                    )
                ok, motif_registre = _enregistrer_projet_sous_verrou(
                    chemin_config, slug, racine, ecarts or None, validation_nouvelles or None
                )
                if not ok:
                    with contextlib.suppress(OSError):  # restauration atomique (§11.3)
                        _ecrire_configuration(chemin_config, sauvegarde)
                    return _retour(
                        f"projet modifié mais registre non mis à jour — {motif_registre} "
                        "(configuration restaurée).",
                        erreur=True,
                    )
        except (OSError, StorageError) as exc:
            return _retour(
                f"projet modifié mais registre non mis à jour — verrou de configuration "
                f"indisponible : {exc}.",
                erreur=True,
            )
        payloads: dict[str, object] = {
            "nature": "modification de projet",
            "projet": slug,
            "surcharges_recipes": {"avant": dict(courantes), "apres": dict(ecarts)},
        }
        if qualite_soumise:
            payloads["surcharges_qualite"] = {
                "avant": validation_courantes,
                "apres": dict(validation_nouvelles),
            }
        echec_journal = _consigner_configuration(payloads)
        if ecarts != courantes:
            precision = (
                f" — surcharges Recipes : {', '.join(sorted(ecarts))}"
                if ecarts
                else " — surcharges Recipes effacées (entrée pure)"
            )
            morceaux.append(f"surcharges Recipes mises à jour (§3.4/D44){precision}")
        if qualite_soumise:
            detail_qualite = (
                "; ".join(
                    f"{position} : {', '.join(identifiants)}"
                    for position, identifiants in sorted(validation_nouvelles.items())
                )
                or "tous les ajouts qualité effacés (retour au défaut global)"
            )
            morceaux.append(f"contrôles qualité projet mis à jour (E11-F05) — {detail_qualite}")
    if not morceaux:  # sans changement effectif — aucune écriture (doctrine V1)
        return _retour(f"projet « {slug} » — aucun changement effectif, manifeste intact.")
    if echec_journal is not None:
        return _retour(
            " — ".join(morceaux) + f" — mais changement non consigné — {echec_journal}.",
            erreur=True,
        )
    return _retour(" — ".join(morceaux))


def _references_sub_recipes(contenu_recipe: str) -> tuple[list[str] | None, str | None]:
    """Extrait les chemins référencés par le champ ``sub_recipes`` de recipe.yaml.

    Retourne ``(references, None)`` — chemins relatifs résolus par Goose depuis le
    dossier du bundle (forme dict ``{name, path, description}`` ou chaîne simple) —
    ou ``(None, motif)`` pour un champ illisible. Le confinement §11.3 reste garanti
    côté domaine (``publier_recipe`` refuse absolu et traversée)."""
    try:
        brut = yaml.safe_load(contenu_recipe)
    except yaml.YAMLError as exc:  # motif honnête — évite l'erreur cryptique de l'oracle
        premiere = str(exc).splitlines()[0][:120] if str(exc) else "illisible"
        return None, f"recipe.yaml — YAML illisible : {premiere}"
    if not isinstance(brut, dict):  # document attendu — refus honnête
        return None, "recipe.yaml — document YAML attendu"
    champ = brut.get("sub_recipes", [])  # absent → aucune référence déclarée
    if not isinstance(champ, list):
        return None, "champ « sub_recipes » — liste attendue"
    references: list[str] = []
    for entree in champ:  # dict {name, path} (forme réelle) ou chaîne simple
        chemin = entree.get("path") if isinstance(entree, dict) else entree
        if not isinstance(chemin, str) or not chemin.strip():
            return None, "champ « sub_recipes » — entrée sans « path »"
        references.append(chemin.strip())
    return references, None


async def _fichiers_depot(
    fichier: UploadFile | None,
    sub_recipes: list[UploadFile],
    specifications: list[UploadFile],
    contenu: str,
) -> tuple[dict[str, str] | None, str | None]:
    """§9.2 — construit les fichiers du bundle à partir des dépôts (fichiers téléversés,
    repli : contenu collé). Retourne ``(fichiers, None)`` en succès ou ``(None, motif)``
    pour un refus honnête — rien n'est écrit dans les deux cas (oracles après, D38 pt 4).

    La recipe principale devient toujours le point d'entrée conventionnel ``recipe.yaml`` ;
    les sub-recipes rattachées sont placées aux chemins déclarés dans le champ ``sub_recipes``
    de recipe.yaml (résolution relative au bundle — dict {name, path} ou chaîne simple) ;
    la zone « spécifications » alimente le sous-dossier
    ``specifications/`` du bundle — tous couverts par l'empreinte SHA-256 (§9.2). Un nom
    dupliqué est refusé, jamais écrasé."""
    fichiers: dict[str, str] = {}
    if fichier is not None and fichier.filename:  # recipe principale — point d'entrée §9.2
        try:
            fichiers[POINT_ENTREE] = (await fichier.read()).decode("utf-8")
        except UnicodeDecodeError:  # motif honnête — rien n'est écrit (oracles après)
            return None, "fichier de recipe — décodage UTF-8 impossible"
    elif contenu:  # repli — contenu collé (route V1, testée)
        fichiers[POINT_ENTREE] = contenu
    else:  # ni fichier ni contenu — refus honnête, rien n'est écrit
        return None, "fichier de recipe (ou contenu) requis"
    references, motif = _references_sub_recipes(fichiers[POINT_ENTREE])
    if references is None:  # champ illisible — refus honnête avant l'oracle
        return None, motif
    par_base: dict[str, list[str]] = {}  # nom de base → références correspondantes
    for ref in references:
        par_base.setdefault(Path(ref).name, []).append(ref)
    for sous in sub_recipes:  # sub-recipes placées aux chemins référencés (D42/§9.2)
        relatif = Path(sous.filename or "").name  # nom de base seul — aucun dossier navigateur
        if not relatif:
            return None, "sub-recipe — nom de fichier vide"
        if not references:  # recipe.yaml ne référence rien — refus honnête
            return None, (f"sub-recipe « {relatif} » — recipe.yaml ne déclare "
                          "aucune référence sub_recipes")
        correspondances = par_base.get(relatif, [])
        if not correspondances:  # fichier que la recipe n'utiliserait jamais — refus honnête
            return None, (f"sub-recipe « {relatif} » — aucune référence sub_recipes "
                          "correspondante dans recipe.yaml")
        if len(correspondances) > 1:  # ambiguïté — refus honnête plutôt qu'un choix aveugle
            return None, f"sub-recipe « {relatif} » — référence ambiguë dans recipe.yaml"
        cle = correspondances[0]  # chemin référencé — ex. subrecipes/audit-depot.yaml
        if cle in fichiers:  # jamais d'écrasement silencieux — refus honnête
            return None, f"nom de fichier « {relatif} » dupliqué — rien n'est écrit"
        try:
            fichiers[cle] = (await sous.read()).decode("utf-8")
        except UnicodeDecodeError:
            return None, f"sub-recipe « {relatif} » — décodage UTF-8 impossible"
    manquantes = [ref for ref in references if ref not in fichiers]  # référence sans dépôt
    if manquantes:  # refus honnête — évite l'erreur cryptique de l'oracle (rendu)
        return None, f"recipe.yaml référence « {manquantes[0]} » — fichier absent du dépôt"
    for spec in specifications:  # zone « spécifications » — sous-dossier du bundle (§11.3)
        relatif = Path(spec.filename or "").name  # nom de base seul — aucun dossier navigateur
        if not relatif:
            return None, "spécification — nom de fichier vide"
        cle = f"specifications/{relatif}"  # confinement : chemin relatif sans traversée
        if cle in fichiers:  # jamais d'écrasement silencieux — refus honnête
            return None, f"nom de fichier « {relatif} » dupliqué — rien n'est écrit"
        try:
            fichiers[cle] = (await spec.read()).decode("utf-8")
        except UnicodeDecodeError:
            return None, f"spécification « {relatif} » — décodage UTF-8 impossible"
    return fichiers, None


def _prochain_libelle(stock: Path, dossier: str) -> str:
    """D46 — attribue le libellé absent du formulaire : premier « vN » libre sous
    ``<stock>/<dossier>/`` (v1, v2, …) — déterministe vu le disque ; write-once §9.2
    préservé par version (un redépôt du même nom de dossier crée la version suivante)."""
    repertoire = stock / dossier
    pris: set[str] = set()
    if repertoire.is_dir():  # noms déjà pris — symlinks compris (§11.3 : jamais suivis)
        pris = {e.name for e in repertoire.iterdir() if e.is_dir()}
    numero = 1
    while f"v{numero}" in pris:
        numero += 1
    return f"v{numero}"


def _annexes_depot(sub_recipes: list[UploadFile], specifications: list[UploadFile]) -> str:
    """Bandeau — compte des annexes du bundle (sub-recipes et zone « spécifications »)."""
    parties: list[str] = []
    if sub_recipes:
        parties.append(f"{len(sub_recipes)} sub-recipe(s)")
    if specifications:
        parties.append(f"{len(specifications)} spécification(s)")
    return f" — annexes : {', '.join(parties)}" if parties else ""


@router.post("/usine/publication")
async def publication(
    request: Request,
    projet: str = Form(...),
    bundle: str = Form(...),
    libelle: str = Form(""),  # vide → vN auto (D42)
    fichier: UploadFile | None = File(None),  # recipe principale — point d'entrée §9.2
    sub_recipes: list[UploadFile] = File(default=[]),  # sub-recipes rattachées (champ Goose)
    specifications: list[UploadFile] = File(default=[]),  # zone « spécifications » du bundle
    contenu: str = Form(""),  # repli — contenu collé (route V1, testée)
) -> RedirectResponse:
    """§9.2/D37 amendé D46/ADR-046 — dépôt de Recipe au **stock atelier** (version unique
    partagée par tous les projets) : le champ ``projet`` reste exigé comme contexte honnête
    (registre D44) mais le dépôt ne dépend plus d'aucun projet. Publication write-once avec
    oracles Goose best-effort (D38 pt 4), emprientement SHA-256 et traçage global
    ``logs/config-changes.jsonl`` (nature « publication de recipe »).

    La recipe principale est téléversée en fichier — son nom importe peu : le point
    d'entrée conventionnel ``recipe.yaml`` est celui de la §9.2. Les sub-recipes
    rattachées (champ ``sub_recipes`` du schéma Recipe, G2) voyagent comme fichiers
    additionnels du bundle ; un nom dupliqué est refusé honnêtement, jamais écrasé.
    Le contenu collé reste accepté en repli (route V1)."""
    reglages = _reglages_factory()
    racine = _racine_projet(reglages, projet)
    if racine is None:
        return _retour(f"projet « {projet} » absent du registre (D44).", erreur=True)
    fichiers, motif = await _fichiers_depot(fichier, sub_recipes, specifications, contenu)
    if fichiers is None:  # refus honnête — rien n'est écrit (oracles après, D38 pt 4)
        return _retour(motif or "dépôt refusé", erreur=True)
    nom_dossier = bundle.strip()  # « nom de dossier » — D42 ; libellé vide → vN auto
    stock = _stock_recettes()  # D46 — le dépôt vise le stock atelier, non le projet
    version = libelle.strip() or _prochain_libelle(stock, nom_dossier)
    resultat = publier_recipe(
        stock, nom_dossier, version, fichiers,
        repertoire_logs=load_settings().logging.root,  # D46 — journal global
    )
    if not resultat.publiee:
        return _retour(f"publication refusée — {resultat.motif}", erreur=True)
    empreinte_courte = (resultat.empreinte or "")[:16]  # journal : empreinte complète
    annexes = _annexes_depot(sub_recipes, specifications)
    return _retour(
        f"recipe « {nom_dossier}@{version} » publiée au stock atelier "
        f"(write-once §9.2/D46){annexes} — empreinte SHA-256 {empreinte_courte}… — "
        f"validation : {resultat.validation}"
    )
