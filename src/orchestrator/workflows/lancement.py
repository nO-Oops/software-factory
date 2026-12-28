"""Lanceur — Temporal seul lanceur (D12) : consommation des intentions pending (§6.3/C4).

Consommation sous verrou projet : validation TOCTOU a–e (l'intention est un **indice**,
le filesystem au moment de la consommation fait autorité — solde §14 pt 7), puis
exécution (les opérations revérifient internement et prennent leur propre verrou — le
``flock`` n'est pas réentrant dans un même processus, d'où la libération avant
exécution), puis **rename atomique** ``pending/ → consumed|rejected``. Un crash entre
l'exécution et le rename rend la reconsommption sûre : toute opération est idempotente
ou périmée-refusée (D40) ; le scanner redétectera la condition au tick suivant si elle
persiste (§6.3).

Les corrections d'intégrité (remise en place, reconstruction) sont exécutées directement
par le lanceur sous primitives §9.3 — ce ne sont pas des lancements de fonctionnalité
(D12 cible les exécutions) ; les enveloppes d'activité correspondantes existent pour la
complétude du catalogue (D39 pt 4, E10.9).

Élections (§5.1/§5.2) : au plus **une par projet et par cycle**, consommées dans
l'ordre alphabétique des noms de fonctionnalité (le nom de fichier uuid4 ne porte
aucun sens d'ordre) ; le mouvement ``ready`` → première étape est **synchrone**, sous
la primitive partagée avec MoveFolder, avant l'ouverture du workflow — la garde (e)
devient infaillible dans le même cycle, sans fenêtre de concurrence. Tant que le projet
occupe une étape ou est à l'arrêt global, les élections **attendent silencieusement**
pending (aucun bruit de rejet — §6.3 ne trace que les périmées véritables ; la
déduplication D40 conserve une seule intention par couple, le scanner redétectera si
la condition persiste).

Protocole durable de démarrage (P1-06/D57) : l'intention d'élection pending est le
**journal de bord du lancement** (mouvement synchrone puis ``start_workflow``). Une
défaillance technique du démarrage (Temporal indisponible, timeout, erreur réseau) ne
rejette jamais l'intention — statut ``differe``, pending conservé, ni trace de rejet
(c'est une condition transitoire, pas une intention périmée) ; la consommation
suivante reconnaît le dossier déjà déplacé vers une étape d'exécution (reprise de
lancement : mouvement non rejoué, aucun autre occupant ni arrêt global) et retente
uniquement le démarrage du workflow — jamais dupliqué (exactement-fois natif, D12/D39).
Les commandes humaines durables (P1-09/D58, ``workflows/commandes.py``) dont la
livraison n'a pas encore d'accusé définitif sont réconciliées à chaque cycle avant les
intentions.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml
from pydantic import ValidationError
from temporalio.client import Client
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from orchestrator.config import Settings, load_settings, resoudre_bornes, resoudre_workflow
from orchestrator.errors import StorageError
from orchestrator.features.admission import evaluer_dossier_ready
from orchestrator.features.contract import decharger, verifier_invariants
from orchestrator.features.graph import construire_graphe_effectif, successeurs_effectifs
from orchestrator.features.mouvements import (
    ExecutionEnCoursError,
    FonctionnaliteAmbigueError,
    FonctionnaliteIntrouvableError,
    VerrouIndisponibleError,
    deplacer_vers,
    localiser,
    localiser_unique,
    rechercher_dossier,
    revenir_en_backlog,
    verrou_projet,
)
from orchestrator.features.positions import (
    ETAPES_EXECUTION,
    Position,
    chemin_position,
)
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal
from orchestrator.scanner.intentions import Intention, NatureIntention
from orchestrator.workflows.activites import deplacer_fonctionnalite
from orchestrator.workflows.commandes import reconcilier_commandes
from orchestrator.workflows.feature import FeatureWorkflow
from orchestrator.workflows.identification import identifiant_workflow
from orchestrator.workflows.integrite import reconstruire, remise_en_place
from orchestrator.workflows.taches import DonneesLancement

logger = logging.getLogger(__name__)

#: File de tâches unique — normative (D39 pt 3) ; la séquentialité par projet est
#: structurelle (règle d'élection filesystem + garde au lancement), jamais portée par
#: des files distinctes.
FILE_DE_TACHES = "software-factory"

#: Sonde du lanceur — plus réactive que la cadence du scanner (D26) ; constante
#: documentée, aucune clé de configuration neuve (registre D44 inchangé).
INTERVALLE_LANCEUR_S = 1.0


@dataclass(frozen=True)
class ResultatConsommation:
    """Résultat d'une consommation — ``consomme`` (exécuté), ``rejete`` (intention
    périmée, §6.3 — rejet tracé aux journaux) ou ``differe`` (condition transitoire :
    l'intention reste pending, réessayée au cycle suivant — P1-06/D57)."""

    statut: str  # "consomme" | "rejete" | "differe"
    motif: str | None = None
    workflow_id: str | None = None


class LanceurTemporal(Protocol):
    """Ce que le lanceur demande à Temporal — injectable (tests unitaires sur faux
    déterministe ; implémentation réelle : ``LanceurTemporalReel``)."""

    async def demarrer(self, entree: DonneesLancement) -> str | None:
        """Ouvre le workflow de la fonctionnalité ; ``None`` si un workflow ouvert
        existe déjà (exactement-fois natif — condition d, §6.3/D12)."""
        ...

    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        """Adresse un signal au workflow ouvert ; ``False`` si aucun n'est ouvert ;
        lève si Temporal est injoignable (condition transitoire — P1-09/D58)."""
        ...

    async def porte_humaine(self, slug: str, nom: str) -> dict[str, str] | None:
        """Porte humaine actuellement ouverte (query Temporal — D52/ADR-052) ; ``None``
        hors attente, si le workflow est fermé/inconnu ou si Temporal est injoignable."""
        ...

    async def workflows_ouverts(self, slug: str) -> list[str]:
        """Identifiants des workflows encore ouverts pour ce projet — contrôle best
        effort avant une suppression de projet (visibilité Temporal, D39 pt 2)."""
        ...


class LanceurTemporalReel:
    """Implémentation réelle — exactement-fois natif (D39 pt 2).

    Politique ``ALLOW_DUPLICATE_FAILED_ONLY`` : refus tant que le workflow est **ouvert**
    (sémantique D39), redémarrage possible après échec (chemin de récupération humaine,
    §8.4/E10.6+) jamais après succès (positions terminales)."""

    def __init__(self, client: Client) -> None:
        self._client = client

    async def demarrer(self, entree: DonneesLancement) -> str | None:
        # File venue de la configuration (défaut : la file normative D39 pt 3) — relue
        # à chaque appel (§3.5/D20) ; une simulation d'intégration peut donc s'isoler.
        file = load_settings().factory.temporal.task_queue
        try:
            handle = await self._client.start_workflow(
                FeatureWorkflow.run,  # méthode @workflow.run — forme attendue par le SDK
                entree,
                id=identifiant_workflow(entree.slug, entree.fonctionnalite),
                task_queue=file,
                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
            )
        except WorkflowAlreadyStartedError:
            return None  # (d) — workflow ouvert concurrent, exactement-fois natif (§6.3/D12)
        return handle.id

    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        handle = self._client.get_workflow_handle(identifiant_workflow(slug, nom))
        try:
            await handle.signal(signal_name, payload)
            return True
        except RPCError as exc:
            if exc.status is RPCStatusCode.NOT_FOUND:
                # workflow fermé ou inconnu — pas une cible ouverte (§6.3 d)
                logger.debug(
                    "signal « %s » non délivré sur %s (workflow fermé ou inconnu)",
                    signal_name,
                    nom,
                )
                return False
            # Temporal injoignable / erreur indéterminée — condition transitoire : la
            # commande durable reste « en attente » et sera livrée à nouveau (P1-09/D58).
            raise

    async def porte_humaine(self, slug: str, nom: str) -> dict[str, str] | None:
        handle = self._client.get_workflow_handle(identifiant_workflow(slug, nom))
        try:
            resultat = await handle.query("porte_humaine")
        except Exception as exc:  # fermé/inconnu/injoignable — pas de porte ouverte
            logger.debug(
                "query « porte_humaine » indisponible sur %s (%s)", nom, type(exc).__name__
            )
            return None
        if not isinstance(resultat, dict):
            return None
        identifiant, etape = resultat.get("id"), resultat.get("etape")
        if not isinstance(identifiant, str) or not isinstance(etape, str):
            return None  # réponse inattendue — best effort, jamais un crash d'écran
        return {str(cle): str(valeur) for cle, valeur in resultat.items()}

    async def workflows_ouverts(self, slug: str) -> list[str]:
        """Workflows Temporal encore ouverts pour ce projet (``<slug>::…``) — lecture de
        visibilité best effort ; une erreur remonte à l'appelant (bandeau ou abstention)."""
        requete = f'ExecutionStatus = "Running" AND WorkflowId STARTS_WITH "{slug}::"'
        return [execution.id async for execution in self._client.list_workflows(requete)]


# -- Validation TOCTOU (§6.3 — solde §14 pt 7) --------------------------------------


def _occupation_racine(racine: Path, *, ignorer: str | None = None) -> str | None:
    """(e) — §5.1/§5.3 dérivés du filesystem : aucune fonctionnalité en ``blocked``
    (arrêt global) ni occupant une étape d'exécution (§5.1). ``ignorer`` exclut une
    fonctionnalité nommée — reprise de lancement P1-06/D57 : elle occupe elle-même sa
    première étape sans workflow ouvert. Aucune lecture d'état Temporal (D39 pt 3 — le
    filesystem demeure la source de vérité, §9.2)."""
    dossier_bloque = chemin_position(racine, Position.BLOCKED)
    if dossier_bloque.is_dir() and not dossier_bloque.is_symlink():
        for entree in sorted(dossier_bloque.iterdir(), key=lambda e: e.name):
            if entree.is_dir() and not entree.is_symlink() and entree.name != ignorer:
                return (
                    "arrêt global — fonctionnalité en blocked (§5.3) : "
                    "intervention humaine explicite"
                )
    for etape in ETAPES_EXECUTION:
        dossier = chemin_position(racine, etape)
        if not dossier.is_dir() or dossier.is_symlink():
            continue
        for entree in sorted(dossier.iterdir(), key=lambda e: e.name):
            if entree.is_dir() and not entree.is_symlink() and entree.name != ignorer:
                return (
                    f"séquentialité §5.1 — étape « {etape.value} » occupée par « {entree.name} »"
                )
    return None


def _arret_global_ou_sequentialite(racine: Path) -> str | None:
    """(e) — §5.1/§5.3 dérivés du filesystem (voir :func:`_occupation_racine`)."""
    return _occupation_racine(racine)


def _election_en_reprise(racine: Path, chemin: Path) -> bool:
    """P1-06/D57 — intention d'élection pending dont le dossier a déjà été déplacé vers
    une étape d'exécution par une tentative antérieure (échec du démarrage Temporal ou
    crash entre le mouvement et le rename) : le filesystem montre cette fonctionnalité
    occupant seule une étape, sans autre occupant ni arrêt global. La consommation est
    alors une **reprise de lancement** — le mouvement n'est pas rejoué, seul le
    démarrage du workflow est retenté ; la garde de séquence §5.1 ne la bloque pas."""
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(donnees, dict):
        return False
    nom = donnees.get("feature")
    if (
        donnees.get("kind") != NatureIntention.ELECTION.value
        or donnees.get("from") != Position.READY.value
        or not isinstance(nom, str)
    ):
        return False
    try:
        position, _ = localiser(racine, nom)
    except FonctionnaliteIntrouvableError:
        return False
    if position not in ETAPES_EXECUTION:
        return False
    return _occupation_racine(racine, ignorer=nom) is None


def _workflows_ouverts(reglages: Settings) -> int:
    """§12/D44 pt 7 — comptage filesystem dérivé des workflows ouverts (avis G6) :
    dossiers occupés dans les sept étapes d'exécution + ``blocked/`` (attente durable
    §8.4 — workflow ouvert). Aucune lecture d'état Temporal (doctrine des gardes
    §5.1 — le filesystem demeure la source de vérité, §9.2). Le surcomptage (dossier
    orphelin attendant sa reprise) est du côté sûr : il report des élections, jamais
    de surcharge."""
    total = 0
    for inscrit in reglages.factory.projets.values():
        racine = Path(inscrit.root)
        for position in (*ETAPES_EXECUTION, Position.BLOCKED):
            dossier = chemin_position(racine, position)
            if not dossier.is_dir() or dossier.is_symlink():
                continue
            total += sum(
                1
                for entree in dossier.iterdir()
                if entree.is_dir() and not entree.is_symlink()  # §11.3 — jamais suivi
            )
    return total


def _valider_toctou(
    racine: Path, intention: Intention, reglages: Settings
) -> tuple[str | None, dict[str, Any]]:
    """Conditions a–e de la consommation (§6.3) — retourne ``(motif_rejet, contexte)``.

    L'intention est un indice : le filesystem au moment de la consommation fait
    autorité. La décision (graphe effectif, successeur de ``ready``) est prise ici, sous
    verrou projet — §3.5/D20 : seule la dernière configuration effective s'applique."""
    nom = intention.feature
    workflow_resolu = resoudre_workflow(reglages.factory, intention.project)  # (c)
    graphe = construire_graphe_effectif(
        workflow_resolu.etapes_activees, workflow_resolu.arcs
    )

    if intention.kind is NatureIntention.RECONSTRUCTION:
        # (a inversée) — le dossier doit être absent ; sinon ce n'est pas une suppression
        # (l'investigation §10.1 prime, le scanner redétectera la condition).
        for position in Position:
            chemin = chemin_position(racine, position) / nom
            if chemin.exists() or chemin.is_symlink():
                return (
                    f"dossier présent en « {position.value} » — reconstruction sans objet (§10.2)",
                    {},
                )
        # §10.2 — investigation d'abord (TOCTOU) : un dossier présent hors positions
        # n'est pas supprimé ; la reconstruction dupliquerait l'identité — disposition
        # humaine prime (§9.1/§11.2). Rien n'est jamais supprimé automatiquement (§11).
        hors = rechercher_dossier(racine, nom)
        if hors is not None:
            relative = hors.relative_to(racine)
            return (
                f"dossier présent en « {relative} » — investigation §10.1 prime (§11.2)",
                {},
            )
        if intention.position_cible is None:
            return "aucune position cible — aucune trace au journal (§10.2)", {}
        try:
            cible_reconstruction = Position(intention.position_cible)
        except ValueError:
            return f"position cible « {intention.position_cible} » inconnue (§6.3)", {}
        return None, {"cible": cible_reconstruction}

    # (a) — le dossier existe toujours à la position constatée (identité non ambiguë,
    # P1-07 : une collision entre positions n'est jamais tranchée automatiquement)
    try:
        position, dossier = localiser_unique(racine, nom)
    except FonctionnaliteAmbigueError as exc:
        return f"{exc}", {}
    except FonctionnaliteIntrouvableError:
        return "dossier absent à la position constatée — intention périmée (§6.3 a)", {}

    # P1-06/D57 — protocole durable de démarrage : l'intention d'élection pending est
    # le journal de bord du lancement (mouvement ready → première étape puis
    # start_workflow). Si le dossier a déjà été déplacé vers une étape d'exécution par
    # une tentative antérieure (échec du démarrage Temporal, crash avant le rename), la
    # consommation reprend de manière idempotente : aucun nouveau mouvement, seul le
    # démarrage du workflow est retenté.
    reprise_lancement = False
    if (
        intention.kind is NatureIntention.ELECTION
        and intention.position_source == Position.READY.value
        and position is not Position.READY
    ):
        if position not in ETAPES_EXECUTION:
            return (
                f"position changée depuis la détection (constatée « ready », "
                f"trouvée « {position.value} ») — intention périmée (§6.3 a)",
                {},
            )
        reprise_lancement = True
    elif (
        intention.position_source is not None
        and position.value != intention.position_source
    ):
        return (
            f"position changée depuis la détection (constatée « {intention.position_source} », "
            f"trouvée « {position.value} ») — intention périmée (§6.3 a)",
            {},
        )

    # (b) — feature.yaml se parse et respecte les invariants (§9.4/D7)
    try:
        document = decharger(
            (chemin_position(racine, position) / nom / "feature.yaml").read_text(encoding="utf-8")
        )
    except (OSError, UnicodeDecodeError):
        return "feature.yaml illisible — intention périmée (§6.3 b)", {}
    except (ValidationError, yaml.YAMLError):
        return "feature.yaml non conforme au contrat clos (§9.4) — intention périmée (§6.3 b)", {}
    motifs_inv = verifier_invariants(document, position)
    if motifs_inv:
        return (
            f"invariant du contrat violé (§9.4) : {motifs_inv[0]} — intention périmée (§6.3 b)",
            {},
        )

    # (c) + garde-fous propres à chaque nature — décision prise à la consommation.
    if intention.kind is NatureIntention.ELECTION:
        if reprise_lancement:
            # P1-06/D57 — reprise de lancement : la position courante du dossier (réelle,
            # invariants §9.4 valides) devient la cible du workflow — mouvement
            # idempotent sans effet au démarrage de phase 1. Étape désactivée entre-
            # temps : lancement périmé (le scanner émettra l'intention de désactivation
            # D21 au tick suivant, la fonctionnalité part alors en blocked).
            if position not in workflow_resolu.etapes_activees:
                return (
                    f"étape « {position.value} » désactivée dans la configuration effective "
                    "— lancement périmé (§3.5/D21)",
                    {},
                )
            motif_occupation = _occupation_racine(racine, ignorer=nom)
            if motif_occupation is not None:
                # Autre occupant apparu (déplacement manuel, arrêt global) : attente
                # silencieuse — l'intention reste pending, rien n'est rejeté ni perdu.
                return None, {"differe": motif_occupation}
            return None, {"prochaine_etape": position, "reprise_lancement": True}
        # (e) — arrêt global (§5.3) et séquentialité (§5.1), dérivés du filesystem
        motif_arret = _arret_global_ou_sequentialite(racine)
        if motif_arret is not None:
            return motif_arret, {}
        # Admission revérifiée à la consommation (§4.2/D27 — verdicts jamais stockés)
        verdict = evaluer_dossier_ready(dossier)
        if not verdict.admis:
            motif_admission = verdict.motifs[0] if verdict.motifs else "motif non précisé"
            return f"dossier non admis (§4.2) : {motif_admission} — intention périmée", {}
        # (c) — successeur effectif unique de ready (§3.6 compression, D44)
        cibles = successeurs_effectifs(graphe, Position.READY)
        if len(cibles) != 1:
            return (
                f"successeur effectif de ready non unique ({len(cibles)} trouvé) — "
                "configuration à arbitrer (§3.5)",
                {},
            )
        # Le graphe effectif validé est réutilisé au mouvement synchrone (§5.1) —
        # décision unique, prise sous verrou (esprit §3.5/D20).
        return None, {"prochaine_etape": next(iter(cibles)), "arcs": graphe}

    if intention.kind is NatureIntention.REPRISE_BLOQUEE:
        if position is not Position.BLOCKED:
            return f"non bloquée (« {position.value} ») — intention périmée (§8.4)", {}
        if document.position_pre_blocage is None:
            return (
                "blocked sans position pré-blocage consignée (D21) — intention périmée",
                {},
            )
        if document.position_pre_blocage not in workflow_resolu.etapes_activees:
            # D55/ADR-055 — §3.6/D21 : la position cible doit figurer dans le graphe
            # effectif ; étape désactivée ⇒ reprise non admise, l'intention est rejetée
            # sans signal ni événement « Reprises » (l'autorisation n'est pas soldée —
            # la reprise redeviendra possible à la réactivation de l'étape).
            return (
                f"étape pré-blocage « {document.position_pre_blocage.value} » désactivée "
                "dans la configuration effective — reprise non admise (§3.6/D21)"
            ), {}
        return None, {"pre_blocage": document.position_pre_blocage}

    if intention.kind is NatureIntention.DESACTIVATION_ETAPE:
        if position not in ETAPES_EXECUTION:
            return (
                f"« {position.value} » n'est pas une étape d'exécution (§3.6) — "
                "intention périmée"
            ), {}
        if position in workflow_resolu.etapes_activees:
            return f"étape « {position.value} » réactivée — intention périmée (§3.5)", {}
        return None, {"cible": Position.BLOCKED}

    if intention.kind is NatureIntention.REMISE_EN_PLACE:
        if intention.position_cible is None:
            return "aucune position cible — trace du journal absente (§10.1)", {}
        try:
            cible_remise = Position(intention.position_cible)
        except ValueError:
            return f"position cible « {intention.position_cible} » inconnue (§6.3)", {}
        if cible_remise is position:
            return "déjà en place — intention périmée (§10.1)", {}
        if nom in EcrivainJournal(racine).fonctionnalites_en_execution():
            # P1-08 — une Recipe Goose ouverte peut encore écrire dans le dossier (elle
            # ne détient pas le verrou de mouvement) : réparation différée jusqu'à une
            # borne sûre (fin d'exécution), l'intention reste pending.
            return None, {
                "differe": (
                    f"« {nom} » — exécution Goose en cours : remise en place différée "
                    "jusqu'à la fin de la Recipe (§8.5, P1-08)"
                )
            }
        return None, {"cible": cible_remise}

    if intention.kind is NatureIntention.RETOUR_BACKLOG:
        # Humaine (§4.2/D14) — jamais émise par le scanner ; traitement défensif
        # (``revenir_en_backlog`` revérifie la position et le verdict D27).
        if position is not Position.READY:
            return f"« {position.value} » ≠ ready — intention périmée (§4.2)", {}
        return None, {}

    return f"nature inconnue « {intention.kind} » (§6.3 — ensemble clos)", {}


# -- Exécution et consommation -------------------------------------------------------


async def _dispatch(
    racine: Path,
    intention: Intention,
    reglages: Settings,
    lanceur: LanceurTemporal,
    contexte: dict[str, Any],
) -> ResultatConsommation:
    """Exécute l'intention validée — les opérations revérifient internement (D40)."""
    slug = intention.project
    nom = intention.feature
    # C5 épinglée au lancement (D43 — valeurs provisoires, jamais enterrées dans le
    # code) — surcharges projet résolues par héritage dynamique (§3.4/ADR-043 ;
    # câblage avis G6 — auparavant définies mais non consommées).
    max_duree, grace = resoudre_bornes(reglages.factory, slug)
    borne = max_duree + grace

    if intention.kind is NatureIntention.ELECTION:
        # §5.1 — mouvement synchrone ready → première étape **avant** l'ouverture du
        # workflow : la garde (e) devient infaillible dans le même cycle, sans fenêtre
        # de concurrence entre validation et occupation (le MoveFolder du workflow
        # s'exécuterait asynchronement). Journal d'abord (D24), gel D41 à l'entrée
        # dans analysis — primitive partagée avec l'activité MoveFolder (idempotente :
        # la phase 1 du workflow retrouve le dossier déjà en place).
        # P1-06/D57 — protocole durable de démarrage : l'intention pending reste le
        # journal de bord du lancement jusqu'au rename ``consumed`` ; une reprise de
        # lancement (dossier déjà déplacé, sans workflow ouvert) saute le mouvement.
        reprise = bool(contexte.get("reprise_lancement"))
        prochaine = contexte["prochaine_etape"]
        if not reprise:
            deplacer_fonctionnalite(racine, nom, prochaine, contexte["arcs"])  # type: ignore[arg-type]
        entree = DonneesLancement(
            slug=slug,
            fonctionnalite=nom,
            position_initiale=Position.READY,
            prochaine_etape=prochaine,  # type: ignore[arg-type]
            tick_id=intention.tick_id,
            borne_execution_s=borne,
        )
        try:
            workflow_id = await lanceur.demarrer(entree)
        except Exception as exc:
            # P1-06/D57 — défaillance technique du démarrage (Temporal indisponible,
            # timeout, erreur réseau) : ce n'est **pas** une intention métier périmée —
            # l'intention reste pending et la consommation reprend au cycle suivant
            # (mouvement déjà effectué non rejoué, workflow jamais dupliqué).
            return ResultatConsommation(
                "differe",
                f"démarrage Temporal impossible ({type(exc).__name__}) — élection "
                "conservée pending, reprise de lancement au prochain cycle",
            )
        if workflow_id is None:
            # Exactement-fois natif (D12/D39) : un workflow est déjà ouvert pour cette
            # fonctionnalité (course concurrente ou démarrage antérieur réussi dont la
            # réponse s'est perdue) — le lancement est effectif, l'intention est soldée.
            return ResultatConsommation(
                "consomme",
                "workflow déjà ouvert — exactement-fois natif (D12/D39)",
                workflow_id=identifiant_workflow(slug, nom),
            )
        return ResultatConsommation("consomme", workflow_id=workflow_id)

    if intention.kind is NatureIntention.REPRISE_BLOQUEE:
        try:
            signale = await lanceur.signaler(
                slug, nom, "reprise", {"intent_id": intention.intent_id}
            )
        except Exception as exc:  # Temporal injoignable — annulation différée (P1-06/D57)
            return ResultatConsommation(
                "differe",
                f"Temporal injoignable ({type(exc).__name__}) — reprise conservée "
                "pending, nouvelle tentative au prochain cycle",
            )
        if signale:
            _consigner_reprise(racine, intention)  # §8.4 — traçabilité de la reprise
            return ResultatConsommation("consomme")  # attente durable réveillée (§8.4/D21)
        # Redémarrage défensif : aucun workflow ouvert — nouvelle ouverture depuis la
        # position consignée (§8.4 ; D21 validé par la primitive à l'exécution).
        entree = DonneesLancement(
            slug=slug,
            fonctionnalite=nom,
            position_initiale=Position.BLOCKED,
            pre_blocage=contexte["pre_blocage"],  # type: ignore[arg-type]
            tick_id=intention.tick_id,
            borne_execution_s=borne,
        )
        try:
            workflow_id = await lanceur.demarrer(entree)
        except Exception as exc:
            # P1-R1 — défaillance technique du redémarrage défensif : état transitoire
            # au même titre que l'indisponibilité du signal — l'intention reste pending,
            # l'autorisation de reprise n'est pas consommée, aucun rejet n'est tracé.
            return ResultatConsommation(
                "differe",
                f"redémarrage Temporal impossible ({type(exc).__name__}) — reprise "
                "conservée pending, nouvelle tentative au prochain cycle",
            )
        if workflow_id is None:
            # Exactement-fois natif (D12/D39) — sémantique unifiée avec l'élection
            # (P1-R1) : le workflow ouvert satisfait la reprise ; l'intention est
            # soldée et la traçabilité §8.4 conservée (auparavant « rejete » sans trace).
            _consigner_reprise(racine, intention)
            return ResultatConsommation(
                "consomme",
                "workflow déjà ouvert — exactement-fois natif (D12/D39)",
                workflow_id=identifiant_workflow(slug, nom),
            )
        _consigner_reprise(racine, intention)  # §8.4 — traçabilité de la reprise
        return ResultatConsommation("consomme", workflow_id=workflow_id)

    if intention.kind is NatureIntention.DESACTIVATION_ETAPE:
        try:
            signale = await lanceur.signaler(
                slug, nom, "desactivation", {"intent_id": intention.intent_id}
            )
        except Exception as exc:  # Temporal injoignable — annulation différée (P1-06/D57)
            return ResultatConsommation(
                "differe",
                f"Temporal injoignable ({type(exc).__name__}) — désactivation conservée "
                "pending, nouvelle tentative au prochain cycle",
            )
        if signale:
            return ResultatConsommation(
                "consomme"
            )  # blocage après terminaison normale de la Recipe en cours (§3.5)
        # Aucun workflow ouvert — mouvement direct sous verrou de la primitive (D21 :
        # position pré-blocage écrite avant le mouvement). Journal d'abord (D24).
        source, _ = localiser(racine, nom)  # revérification — autorité à l'exécution
        EcrivainJournal(racine).consigner(
            CategorieJournal.DEPLACEMENTS_DOSSIERS,
            nom,
            source=source.value,
            cible=Position.BLOCKED.value,
        )
        deplacer_vers(
            racine, nom, Position.BLOCKED, frozenset(), raison_blocage="étape désactivée (§3.5/D21)"
        )
        return ResultatConsommation("consomme")

    if intention.kind is NatureIntention.REMISE_EN_PLACE:
        try:
            remise_en_place(racine, nom, contexte["cible"])  # type: ignore[arg-type]
        except ExecutionEnCoursError as exc:
            # P1-08 — course entre validation et exécution : déferer plutôt que rejeter.
            return ResultatConsommation("differe", str(exc))
        return ResultatConsommation("consomme")

    if intention.kind is NatureIntention.RECONSTRUCTION:
        ok, motif = reconstruire(racine, nom, contexte["cible"])  # type: ignore[arg-type]
        return ResultatConsommation("consomme" if ok else "rejete", motif)

    # RETOUR_BACKLOG — humaine (§4.2/D14), jamais émise par le scanner ; traitement
    # défensif : journal d'abord (D24), puis remède du §4.2 (verdict recalculé, D27).
    if intention.kind is NatureIntention.RETOUR_BACKLOG:
        source, _ = localiser(racine, nom)  # revérification — autorité à l'exécution
        EcrivainJournal(racine).consigner(
            CategorieJournal.DEPLACEMENTS_DOSSIERS,
            nom,
            source=source.value,
            cible=Position.BACKLOG.value,
        )
        revenir_en_backlog(racine, nom)  # refuse les dossiers admis (§4.2/D27)
        return ResultatConsommation("consomme")

    return ResultatConsommation(
        "rejete", f"nature inconnue « {intention.kind} » (§6.3 — ensemble clos)"
    )


def _renommer(chemin: Path, destination_dir: str) -> bool:
    """Rename atomique dans l'espace machine (§6.3/C4) — ``pending/ → consumed|rejected``."""
    dossier = chemin.parent.parent / destination_dir
    try:
        if dossier.is_symlink():
            raise StorageError(
                f"espace machine « {destination_dir} » lié par lien symbolique (§11.3)"
            )
        dossier.mkdir(parents=True, exist_ok=True)
        os.rename(chemin, dossier / chemin.name)
    except (OSError, StorageError):
        logger.exception("rename de l'intention « %s » impossible", chemin.name)
        return False  # le fichier reste pending — reconsommption au prochain cycle (D40)
    return True


def _tracer_rejet(racine: Path, intention: Intention, motif: str) -> None:
    """§6.3 — rejet tracé aux journaux (« Erreurs techniques et fonctionnelles »,
    nature « intention périmée » — simple trace technique, pas une erreur de traitement)."""
    try:
        EcrivainJournal(racine).consigner(
            CategorieJournal.ERREURS_TECHNIQUES_FONCTIONNELLES,
            intention.feature,
            nature="intention périmée",
            motif=motif,
            intent_id=intention.intent_id,
            kind=str(intention.kind),
        )
    except (OSError, StorageError):  # la trace ne bloque jamais le rejet — fichier en rejected/
        logger.exception("traçage du rejet de l'intention « %s » impossible", intention.intent_id)


def _consigner_reprise(racine: Path, intention: Intention) -> None:
    """§8.4 — traçabilité : chaque reprise est journalisée (« Reprises »), avec la date
    et la nature, sans identité d'acteur (D16). Aucune clé ``autorisation`` : cet
    événement **constate** la reprise consommée, il ne l'autorise pas — l'autorisation
    vient de l'interface (passe 6 du scanner) et n'est pas redétectée ici (§10)."""
    try:
        EcrivainJournal(racine).consigner(
            CategorieJournal.REPRISES,
            intention.feature,
            nature="deblocage",
            intent_id=intention.intent_id,
        )
    except (OSError, StorageError):  # trace non bloquante — le mouvement reste journalisé
        logger.exception(  # (D24 dans MoveFolder) — la reprise ne doit pas boucler
            "traçage de la reprise « %s » impossible", intention.intent_id
        )


async def consommer_intention(
    chemin: Path, reglages: Settings, lanceur: LanceurTemporal
) -> ResultatConsommation:
    """Consomme une intention pending — contrat §6.3 : validation TOCTOU sous verrou
    projet, exécution (opérations auto-validées), rename atomique."""
    # 1. Analyse — intention illisible : rejet sans trace journalisable (projet inconnu,
    #    pas de racine) ; le fichier reste la trace (rejected/).
    try:
        intention = Intention.model_validate_json(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError, ValidationError) as exc:
        _renommer(chemin, "rejected")
        logger.warning("intention « %s » illisible — rejet (%s)", chemin.name, type(exc).__name__)
        return ResultatConsommation("rejete", f"intention illisible ({type(exc).__name__})")

    # 2. Registre (D44 — jamais de parcours du dossier parent, D33)
    projet = reglages.factory.projets.get(intention.project)  # type: ignore[arg-type]
    if projet is None or not Path(projet.root).is_dir():
        _renommer(chemin, "rejected")
        logger.warning(
            "intention « %s » — projet « %s » hors registre (D44)",
            chemin.name,
            intention.project,
        )
        return ResultatConsommation(
            "rejete", f"projet « {intention.project} » absent du registre (D44)"
        )
    racine = Path(projet.root)

    # 3. Validation sous verrou projet (§6.3 — TOCTOU a–e) ; décision à la consommation
    try:
        with verrou_projet(racine):
            motif, contexte = _valider_toctou(racine, intention, reglages)
    except VerrouIndisponibleError:
        # Contention transitoire — le fichier reste pending (reconsommption, D40)
        return ResultatConsommation(
            "rejete", "verrou projet indisponible — reconsommption au prochain cycle"
        )
    if motif is not None:
        _renommer(chemin, "rejected")
        _tracer_rejet(racine, intention, motif)
        return ResultatConsommation("rejete", motif)
    if "differe" in contexte:  # P1-06/D57 — attente silencieuse : pending conservé
        return ResultatConsommation("differe", str(contexte["differe"]))

    # 4. Exécution — les opérations revérifient internement et prennent leur propre
    #    verrou (flock non réentrant dans un même processus — aucune interblocade)
    try:
        resultat = await _dispatch(racine, intention, reglages, lanceur, contexte)
    except VerrouIndisponibleError:  # contention transitoire — pending conservé (D40)
        return ResultatConsommation(
            "rejete", "verrou projet indisponible — reconsommption au prochain cycle"
        )
    except Exception as exc:  # défaillance technique — rejet tracé ; le scanner redétectera
        motif = (
            f"défaillance technique à la consommation ({type(exc).__name__}) — "
            "le scanner redétectera si la condition persiste (§6.3)"
        )
        _renommer(chemin, "rejected")
        _tracer_rejet(racine, intention, motif)
        logger.exception("consommation de l'intention « %s » en échec", chemin.name)
        return ResultatConsommation("rejete", motif)
    if resultat.statut == "differe":
        # P1-06/D57 — condition transitoire (démarrage Temporal impossible, Temporal
        # injoignable) : l'intention reste pending, réessayée au cycle suivant ; ni
        # rename ni trace de rejet (ce n'est pas une intention périmée).
        return resultat

    # 5. Rename atomique (§6.3/C4) — après exécution : rejets fidèles (``rejete`` →
    #    ``rejected/`` avec trace « intention périmée », §6.3) ; crash avant rename →
    #    reconsommption sûre par idempotence (D40)
    if resultat.statut == "rejete":
        _renommer(chemin, "rejected")
        _tracer_rejet(racine, intention, resultat.motif or "")
    else:
        _renommer(chemin, "consumed")
    return resultat


def _indice_intention(chemin: Path) -> tuple[str | None, str | None]:
    """Lecture légère d'une intention pending (nom de fonctionnalité, nature) — tri §5.2
    et filtrage des élections ; fichier illisible → ``(None, None)`` : ``consommer_intention``
    le rejettera légitimement (§6.3)."""
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    if not isinstance(donnees, dict):
        return None, None
    nom = donnees.get("feature")
    nature = donnees.get("kind")
    return (nom if isinstance(nom, str) else None, nature if isinstance(nature, str) else None)


def _candidats_consommables(pending: Path) -> list[tuple[Path, str | None, str | None]]:
    """Intentions pending triées par **nom de fonctionnalité** (§5.2) — le nom de
    fichier (uuid4) ne porte aucun sens d'ordre ; les illisibles viennent en dernier,
    par nom."""
    candidats = [
        (chemin, *_indice_intention(chemin)) for chemin in pending.iterdir() if chemin.is_file()
    ]
    return sorted(candidats, key=lambda item: (item[1] is None, item[1] or "", item[0].name))


async def boucle_lancement(
    obtenir_reglages: Callable[[], Settings], arreter: asyncio.Event, lanceur: LanceurTemporal
) -> None:
    """Boucle du lanceur — sonde ``pending/`` des projets inscrits (ordre déterministe
    D40). Un projet ou une intention en échec ne stoppe pas les autres (doctrine E10.4) ;
    configuration relue à chaque cycle (esprit §15/D20 — registre D44).

    Élections (§5.1/§5.3) : au plus une par projet et par cycle, dans l'ordre
    alphabétique des noms de fonctionnalité (§5.2) ; tant que le projet occupe une
    étape ou est à l'arrêt global, elles attendent **silencieusement** pending — aucun
    bruit de rejet (§6.3 ne trace que les périmées véritables).

    Plafond global (§12/D44 pt 7 — avis G6) : comptage filesystem dérivé des workflows
    ouverts sur l'ensemble du registre ; à saturation, les élections attendent pending
    (même doctrine silencieuse). Seules les élections sont gardées : les autres
    intentions reprennent un travail déjà compté (``blocked/`` entre dans le compte)."""
    while not arreter.is_set():
        reglages = obtenir_reglages()  # relue à chaque cycle — registre et workflows effectifs
        # §12/D44 pt 7 — plafond global (avis G6) : comptage dérivé du filesystem ;
        # incrémenté à chaque élection consommée (mouvement synchrone avant ouverture).
        plafond = reglages.factory.execution.max_concurrent_workflows
        ouverts = _workflows_ouverts(reglages)
        for slug, inscrit in sorted(
            reglages.factory.projets.items(), key=lambda item: str(item[0])
        ):
            racine = Path(inscrit.root)
            if not racine.is_dir():
                continue
            # P1-09/D58 — réconciliation des commandes humaines en attente (livraison
            # idempotente par decision_id), à chaque cycle donc aussi après un
            # redémarrage ; un échec ne stoppe ni le projet ni la boucle (E10.4).
            try:
                await reconcilier_commandes(racine, str(slug), lanceur)
            except Exception:
                logger.exception(
                    "réconciliation des commandes humaines en échec (%s)", slug
                )
            pending = racine / ".orchestrator" / "intents" / "pending"
            if not pending.is_dir():
                continue
            # §5.1/§5.3 — filtre dérivé du filesystem : projet occupé ou à l'arrêt
            # global ⇒ les élections attendent pending (la déduplication D40 conserve
            # une seule intention par couple — trace du scanner, jamais perdue).
            projet_occupe = _arret_global_ou_sequentialite(racine) is not None
            election_consommee = False  # au plus une élection par projet et par cycle (§5.2)
            for chemin, _nom, nature in _candidats_consommables(pending):
                election = nature == NatureIntention.ELECTION.value
                # P1-06/D57 — reprise de lancement : dossier déjà dans sa première étape
                # sans workflow ouvert (échec Temporal, crash) — elle est déjà comptée
                # dans le filesystem : ni séquence ni plafond ne la bloquent.
                reprise = election and _election_en_reprise(racine, chemin)
                if (
                    election
                    and not reprise
                    and (projet_occupe or election_consommee or ouverts >= plafond)
                ):
                    continue  # §5.1/§5.3/§12 — attend pending ; ni rejet, ni trace
                try:
                    resultat = await consommer_intention(chemin, reglages, lanceur)
                    if election and resultat.statut == "consomme":
                        # le dossier occupe désormais une étape — les élections
                        # suivantes du projet attendent (§5.1) ; le plafond global
                        # tient compte de l'occupation immédiatement (§12/G6)
                        election_consommee = True
                        if not reprise:
                            ouverts += 1
                    if resultat.statut == "rejete":
                        logger.info(
                            "intention « %s » (%s) rejetée : %s",
                            chemin.name,
                            slug,
                            resultat.motif,
                        )
                    elif resultat.statut == "differe":
                        logger.debug(
                            "intention « %s » (%s) différée : %s",
                            chemin.name,
                            slug,
                            resultat.motif,
                        )
                except Exception:  # un échec ne stoppe ni le projet ni la boucle (E10.4)
                    logger.exception(
                        "intention « %s » — échec de consommation (boucle continue)", chemin.name
                    )
        with contextlib.suppress(TimeoutError):  # intervalle écoulé → cycle suivant (§15/D20)
            await asyncio.wait_for(arreter.wait(), timeout=INTERVALLE_LANCEUR_S)
