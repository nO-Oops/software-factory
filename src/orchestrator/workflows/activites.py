"""Activités prédéfinies (D39 pt 4 / conception §7.3 — catalogue clos du §13).

Aucune activité Git : aucune étape du cadrage courant n'en assigne (§13, conditionnel
prospectif de D32). Chaque activité **relit la configuration à chaque appel** (§3.5/D20 —
seule la dernière configuration effective s'applique ; les bornes d'étape rechargent le
graphe effectif et épinglent critères/Recipes).

Classification des erreurs (§8.1) : les défaillances techniques transitoires deviennent
des ``ApplicationError`` **avec rejeu** (Temporal rejoue dans l'étape — interdiction 5 :
un retry technique n'est pas une transition, §8.3 aucun état partiel sauvé) ; les refus
légitimes (mouvement interdit, configuration incomplète) sont **non rejouables** — le
workflow échoue visiblement, l'intervention humaine relève du §8.4 (E10.6+). Les messages
n'exposent jamais de chemins filesystem (convention V1 E8.1).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError
from temporalio import activity
from temporalio.exceptions import ApplicationError

from orchestrator.config import MODES_PAR_DEFAUT, ModeValidation, load_settings, resoudre_workflow
from orchestrator.executors.contrat import (
    NATURE_TECHNIQUE,
    ErreurExecution,
    ExecuteurRecipe,
    ResultatExecution,
)
from orchestrator.executors.factice import LIVRABLE_MARQUEUR, ExecuteurFactice
from orchestrator.executors.goose import ExeciteurGoose, resoudre_reference
from orchestrator.features.contract import decharger
from orchestrator.features.controles import VerdictCritere, evaluer_controles
from orchestrator.features.criteres import contexte_validation
from orchestrator.features.graph import (
    Arc,
    construire_graphe_effectif,
    prochaine_etape,
)
from orchestrator.features.mouvements import (
    ExecutionEnCoursError,
    FonctionnaliteIntrouvableError,
    MouvementRefuseError,
    RepriseEtapeDesactiveeError,
    VerrouIndisponibleError,
    deplacer_vers,
    localiser,
    localiser_unique,
    verifier_reprise_active,
)
from orchestrator.features.positions import Position, chemin_position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import (
    CategorieJournal,
    TypeFinExecution,
    horodatage_courant,
)
from orchestrator.pilote import catalogue as pilote_catalogue
from orchestrator.pilote import qualite as pilote_qualite
from orchestrator.workflows.integrite import (
    reconstruire,
    remise_en_place,
    traces_positions,
)
from orchestrator.workflows.reconciliation import (
    ReconciliationBloqueeError,
    assurer_reconcilie,
)
from orchestrator.workflows.taches import (
    ContexteValidation,
    ExecutionTask,
    ecrire_suivi_run,
    nouvelle_tache,
)

logger = logging.getLogger(__name__)

#: Intervalle du heartbeat d'activité (D53/ADR-053) — canal d'arrêt §8.5 : Temporal
#: ne délivre la demande d'annulation d'une activité en cours qu'en réponse à ses
#: heartbeats (``heartbeat_timeout`` posé côté workflow, ``workflow/feature.py``).
INTERVALLE_HEARTBEAT_S = 0.5

#: Emplacement factice — défaut Tier 1 CI (D38) : scénarios testables sans Goose.
#: Conservé tel quel pour l'injection déterministe des tests (monkeypatch).
EXECUTEUR: ExecuteurRecipe = ExecuteurFactice()

#: Exécuteur réel (E10.7 — porte G2 levée le 22 décembre 2026) : cycle de vie
#: complet, groupe de processus dédié, escalade §8.5 (D38/D43).
EXECUTEUR_GOOSE: ExecuteurRecipe = ExeciteurGoose()


def _executeur_en_service(reglages_factory: Any) -> ExecuteurRecipe:
    """Moteur en service — sélection par configuration ``factory.execution.moteur``
    (D38), relue à chaque appel (§3.5/D20). Le défaut ``factice`` conserve
    l'emplacement ``EXECUTEUR`` (Tier 1 CI) ; ``goose`` bascule vers l'exécuteur
    réel derrière la porte G2."""
    if reglages_factory.execution.moteur == "goose":
        return EXECUTEUR_GOOSE
    return EXECUTEUR


def _reglages_factory() -> Any:
    """Configuration relue à chaque appel (§3.5/D20) — jamais mise en cache."""
    return load_settings().factory


def _racine(slug: str) -> Path:
    projet = _reglages_factory().projets.get(slug)  # type: ignore[arg-type]
    if projet is None or not Path(projet.root).is_dir():
        raise ApplicationError(
            f"projet « {slug} » absent du registre ou racine manquante (D44)",
            non_retryable=True,
        )
    return Path(projet.root)


def _contrat(racine: Path, position: Position, nom: str) -> Any:
    """Lit et valide ``feature.yaml`` à la position observée.

    Absent ou non conforme : **erreur technique** — la disparition d'un dossier sous
    exécution se manifeste ainsi (§10.2, retry Temporal dans l'étape) ; un contrat corrompu
    est signalé par le scanner (constat D31) et réparé par l'humain, les rejeux restent
    visibles en attendant.
    """
    chemin = chemin_position(racine, position) / nom / "feature.yaml"
    try:
        texte = chemin.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ApplicationError(
            "feature.yaml illisible — erreur technique (§10.2, rejeu dans l'étape)"
        ) from exc
    try:
        return decharger(texte)
    except (ValidationError, yaml.YAMLError) as exc:
        raise ApplicationError(
            "feature.yaml non conforme au contrat clos (§9.4) — erreur technique"
        ) from exc


def _empreinte_recipe(reference: str, racine_recettes: Path) -> str | None:
    """Empreinte du manifeste canonique au lancement — **best effort** (D50) : la
    référence est résolue depuis le stock atelier (refus des liens symboliques,
    revérification du ``#<sha256>`` éventuel, D42/D46) ; en cas de résolution
    impossible (référence absente, exécuteur factice sans stock), ``None`` est
    consigné et l'exécuteur conserve le classement fonctionnel/technique de l'échec."""
    try:
        _chemin, empreinte = resoudre_reference(reference, racine_recettes)
    except ErreurExecution:
        return None
    return empreinte


def _ecrire_run(racine: Path, tache: ExecutionTask) -> None:
    """``runs/<run-id>.json`` — suivi technique jetable (§8.2/D43) ; écriture atomique
    (temporaire + fsync + ``os.replace``, protections §11.3). La mémoire indépendante
    demeure le journal (événements critiques D25) ; ``runs/`` n'est qu'un suivi."""
    ecrire_suivi_run(racine, tache)


# -- JournalWrite ---------------------------------------------------------------


@activity.defn
async def journal_write(
    slug: str, categorie: str, fonctionnalite: str | None, donnees: dict[str, Any]
) -> None:
    """Écriture JSONL générique (§12) — catégories critiques synchrones + fsync (D24/D25).
    Ensemble clos : aucune catégorie neuve (D31 pt 5)."""

    def _impl() -> None:
        racine = _racine(slug)
        try:
            categorie_journal = CategorieJournal(categorie)
        except ValueError as exc:
            raise ApplicationError(
                f"catégorie « {categorie} » inconnue (§12 — ensemble clos, D31)",
                non_retryable=True,
            ) from exc
        EcrivainJournal(racine).consigner(categorie_journal, fonctionnalite, **donnees)

    await asyncio.to_thread(_impl)


# -- MoveFolder ------------------------------------------------------------------


#: Type de l'``ApplicationError`` signalant qu'une sortie de ``blocked`` est refusée
#: parce que l'étape pré-blocage est désactivée dans la configuration effective
#: (D55/ADR-055) — contrat activité ↔ workflow : le workflow maintient le dossier en
#: ``blocked``, consigne le motif et poursuit l'attente d'une nouvelle autorisation.
TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE = "reprise_etape_desactivee"


def deplacer_fonctionnalite(
    racine: Path,
    fonctionnalite: str,
    cible: Position,
    arcs: frozenset[Arc],
    *,
    raison: str | None = None,
    etapes_activees: frozenset[Position] | None = None,
) -> dict[str, Any]:
    """Primitive de mouvement **journal d'abord** (D24) avec gel D41 — partagée par
    l'activité MoveFolder et le lanceur (correctif §5.1 : mouvement synchrone avant
    l'ouverture du workflow, la garde TOCTOU (e) devient infaillible dans le même cycle).

    Les erreurs du domaine sont levées telles quelles : l'activité MoveFolder les
    classe (§8.1), le lanceur trace le rejet (§6.3). **Idempotente** : dossier déjà à
    la position cible → no-op sans trace (D40 — le rejeu d'activité et le mouvement
    synchrone du lanceur ne doivent jamais entrer en conflit ; ``deplacer_vers`` refuse
    le mouvement vers la position courante, ce refus reste verrouillé par test)."""
    # P1-07 — identité non ambiguë : une collision entre positions refuse le mouvement
    # avant toute trace (FonctionnaliteAmbigueError, sous-classe de MouvementRefuseError).
    source, _ = localiser_unique(racine, fonctionnalite)  # garde-fous §11.3
    if source is cible:
        return {"source": source.value, "cible": cible.value}  # idempotence — aucun mouvement
    if source is Position.BLOCKED:
        # D55/ADR-055 — refus AVANT toute trace de mouvement (D24 : aucun événement
        # « Déplacements de dossiers » pour un rename qui n'aura pas lieu) ; la garde
        # est revérifiée sous verrou dans ``deplacer_vers``, juste avant le rename.
        verifier_reprise_active(cible, etapes_activees)
    ecrivain = EcrivainJournal(racine)
    # Journal d'abord (D24) — charge utile source/cible (convention de rejeu E10.4).
    ecrivain.consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS,
        fonctionnalite,
        source=source.value,
        cible=cible.value,
    )
    # D41/§4.3 — gel : photographie des exigences consignée sous « Transitions »
    # à l'entrée dans analysis (source de la reconstruction §10.2).
    if cible is Position.ANALYSIS:
        contrat = _contrat(racine, source, fonctionnalite)
        ecrivain.consigner(
            CategorieJournal.TRANSITIONS,
            fonctionnalite,
            source=source.value,
            cible=cible.value,
            fige={
                "description": contrat.description,
                "criteres_acceptation": list(contrat.criteres_acceptation or []),
            },
        )
    # §12 — « Livraisons » : l'arc unique vers ``completed`` suit l'approbation
    # humaine de la livraison (§7.4/D30 — verrou D17) ; l'événement précède le
    # mouvement (convention D24), charge utile source/cible.
    if cible is Position.COMPLETED:
        ecrivain.consigner(
            CategorieJournal.LIVRAISONS, fonctionnalite, source=source.value, cible=cible.value
        )
    nouvelle = deplacer_vers(
        racine,
        fonctionnalite,
        cible,
        arcs,
        raison_blocage=raison,
        etapes_activees=etapes_activees,  # D55/ADR-055 — garde de sortie de blocked
    )
    return {"source": source.value, "cible": nouvelle.value}


@activity.defn
async def move_folder(
    slug: str, fonctionnalite: str, cible: str, raison: str | None = None
) -> dict[str, Any]:
    """Primitive de mouvement détenue exclusivement par la SF (§9.3/D21) — **journal
    d'abord** (D24 : aucun mouvement sans trace), puis ``rename`` atomique sous verrou
    projet. L'entrée dans ``analysis`` consigne la photographie gelée (D41/§4.3).
    Idempotente : dossier déjà à la position cible → no-op (rejeu d'activité, ou
    mouvement synchrone déjà effectué par le lanceur — correctif §5.1)."""

    def _impl() -> dict[str, Any]:
        racine = _racine(slug)
        workflow_resolu = resoudre_workflow(_reglages_factory(), slug)  # borne d'étape (§3.5/D20)
        arcs = construire_graphe_effectif(workflow_resolu.etapes_activees, workflow_resolu.arcs)
        try:
            position_cible = Position(cible)
        except ValueError as exc:
            raise ApplicationError(
                f"position cible « {cible} » inconnue (§3.1)", non_retryable=True
            ) from exc
        try:
            return deplacer_fonctionnalite(
                racine,
                fonctionnalite,
                position_cible,
                arcs,
                raison=raison,
                # D55/ADR-055 — configuration effective relue à la borne : la sortie de
                # blocked est refusée si l'étape pré-blocage est désactivée.
                etapes_activees=workflow_resolu.etapes_activees,
            )
        except FonctionnaliteIntrouvableError as exc:  # disparition sous exécution — technique
            raise ApplicationError(
                "dossier absent — erreur technique (§10.2, rejeu dans l'étape)"
            ) from exc
        except VerrouIndisponibleError as exc:  # contention transitoire — technique, rejeu
            raise ApplicationError(
                "verrou projet indisponible — erreur technique (§8.1)"
            ) from exc
        except RepriseEtapeDesactiveeError as exc:  # D55/ADR-055 — reprise non admise
            raise ApplicationError(
                f"reprise refusée — {exc}",
                type=TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE,
                non_retryable=True,
            ) from exc
        except MouvementRefuseError as exc:  # refus légitime — non rejouable (§8.4, E10.6+)
            raise ApplicationError(f"mouvement refusé : {exc}", non_retryable=True) from exc

    return await asyncio.to_thread(_impl)


# -- RunRecipe -------------------------------------------------------------------


async def _battre_heartbeat(arret: asyncio.Event) -> None:
    """Heartbeat périodique de l'activité — canal d'arrêt §8.5/D53 : Temporal ne
    délivre une demande d'annulation à une activité en cours qu'en réponse à ses
    heartbeats (``heartbeat_timeout`` posé côté workflow). Best effort : jamais
    bloquant ni fatal."""
    while not arret.is_set():
        try:
            if activity.in_activity():
                activity.heartbeat()
        except Exception:  # heartbeat impossible (worker à l'arrêt) — on s'arrête
            return
        try:
            await asyncio.wait_for(arret.wait(), timeout=INTERVALLE_HEARTBEAT_S)
        except TimeoutError:
            continue


async def _demander_arret(etat: dict[str, Any], verrou: threading.Lock) -> None:
    """D53/ADR-053 — déclenche l'arrêt effectif de l'exécution en cours : le handle
    est lu sous verrou (posé par le thread d'exécution juste après le lancement) et
    l'escalade réelle sur le groupe de processus est appliquée (``arreter``)."""
    with verrou:
        etat["arret_demande"] = True
        executeur = etat.get("executeur")
        handle = etat.get("handle")
    if executeur is not None and handle is not None:
        await asyncio.to_thread(executeur.arreter, handle)


async def _confirmer_terminaison(tache: asyncio.Task[dict[str, Any]]) -> None:
    """Attend la fin du thread d'exécution (surveillance résolue, journal écrit,
    escalade consignée) — la terminaison de l'arbre de processus est **confirmée**
    avant tout rejeu (D53/ADR-053). Une annulation supplémentaire est absorbée : la
    confirmation reste due."""
    while not tache.done():
        try:
            await asyncio.shield(tache)
        except asyncio.CancelledError:
            continue
        except BaseException:  # noqa: BLE001 — fin en erreur (échec technique) : absorbée
            break
    with contextlib.suppress(BaseException):
        tache.exception()  # récupère l'exception éventuelle — aucun avertissement


@activity.defn
async def run_recipe(slug: str, fonctionnalite: str, etape: str) -> dict[str, Any]:
    """Cycle de vie complet d'un lancement via le contrat d'exécuteur (§8.1/D43) —
    référence épinglée et critères/mode épinglés au lancement (D29/D30/§7.4), événements
    critiques de démarrage et fin (D25 — aucune exécution sans eux), suivi technique
    ``runs/<run-id>.json`` (§8.2).

    Échec **technique** : ``ApplicationError`` avec rejeu — l'étape entière est rejouée
    (§8.3), aucun état partiel sauvé, interdiction 5 (un retry n'est pas une transition).
    Échec **fonctionnel** : résultat retourné au workflow pour acheminement §8.4
    (correction si l'étape est ``test``, sinon ``blocked``).

    **Arrêt demandé (§8.5/D53)** : le workflow annule cette activité (livrée par
    heartbeat) ; la demande déclenche l'escalade réelle sur le groupe de processus,
    la terminaison est confirmée (le thread d'exécution termine surveillance et
    journalisation) avant que l'annulation ne soit propagée — le workflow rejoue
    ensuite l'étape exactement une fois.

    **Configuration effective en fin de Recipe (P0-04/D56)** : le résultat porte
    ``etapes_activees`` relu à la fin de la Recipe (seule la dernière configuration
    compte, §3.5/D20) — le workflow en déduit si une intention de désactivation reçue
    pendant la Recipe est encore fondée."""

    etat: dict[str, Any] = {"executeur": None, "handle": None, "arret_demande": False}
    verrou = threading.Lock()
    tache_execution = asyncio.create_task(
        asyncio.to_thread(_executer_recipe, slug, fonctionnalite, etape, etat, verrou)
    )
    fin_battement = asyncio.Event()
    battement = asyncio.create_task(_battre_heartbeat(fin_battement))
    try:
        return await asyncio.shield(tache_execution)
    except asyncio.CancelledError:
        # D53 — arrêt demandé : escalade réelle puis confirmation de terminaison.
        await _demander_arret(etat, verrou)
        await _confirmer_terminaison(tache_execution)
        raise
    finally:
        fin_battement.set()
        with contextlib.suppress(BaseException):
            await battement


def _executer_recipe(
    slug: str,
    fonctionnalite: str,
    etape: str,
    etat: dict[str, Any],
    verrou: threading.Lock,
) -> dict[str, Any]:
    """Corps synchrone de ``run_recipe`` — exécuté dans un thread (les attentes de
    processus sont bloquantes). État partagé ``etat`` : voir ``run_recipe``."""
    racine = _racine(slug)
    reglages = _reglages_factory()  # §3.5/D20 — relue à chaque appel
    # D54/ADR-054 — aucune nouvelle exécution avant la fin de la réconciliation des
    # orphelins (§8.5) : garde mémoïsée par racine de projet (sûre au rejeu Temporal).
    try:
        assurer_reconcilie(racine, slug, reglages)
    except ReconciliationBloqueeError as exc:
        raise ApplicationError(
            f"réconciliation des orphelins incomplète — aucune exécution lancée : {exc}"
        ) from exc
    workflow_resolu = resoudre_workflow(reglages, slug)  # épinglage au lancement
    executeur = _executeur_en_service(reglages)  # moteur D38 — factice par défaut
    with verrou:
        etat["executeur"] = executeur
    try:
        etape_pos = Position(etape)
    except ValueError as exc:
        raise ApplicationError(
            f"étape « {etape} » inconnue (§3.1)", non_retryable=True
        ) from exc
    reference = workflow_resolu.recipes.get(etape_pos)
    if not reference:
        raise ApplicationError(
            f"référence de Recipe absente pour l'étape « {etape} » (§6.2) — "
            "configuration incomplète",
            non_retryable=True,
        )
    # E11-F06/ADR-070 pt 4 — exclusion AU LANCEMENT des versions marquées indisponibles
    # (D19) : les exécutions engagées continuent avec leur référence épinglée ; aucune
    # suppression physique n'intervient jamais. Flux illisible → refus faute de preuve
    # (§11 : une erreur de lecture n'est jamais traitée comme « saine »).
    identifiants_recipe = pilote_catalogue.extraire_identifiants(reference)
    if identifiants_recipe is not None:
        disponibilite_recipe = pilote_catalogue.sonder_disponibilite(
            Path(load_settings().storage.recipes_root), *identifiants_recipe
        )
        if disponibilite_recipe is False:
            raise ApplicationError(
                f"recipe « {reference} » marquée indisponible (E11-F06/D19) — nouveau "
                "lancement refusé ; remettre la version à disposition ou choisir une autre version",
                non_retryable=True,
            )
        if disponibilite_recipe is None:
            raise ApplicationError(
                f"disponibilité de « {reference} » indéterminée (flux de publications "
                "illisible) — lancement refusé faute de preuve (§11)",
                non_retryable=True,
            )
    mode = workflow_resolu.modes.get(etape_pos, MODES_PAR_DEFAUT[etape_pos])
    # E11-F05/ADR-067 — instantané immuable du référentiel qualité strict : socle
    # commun + ajouts projet, figé au lancement (D50). Le socle est obligatoire :
    # une défaillance de chargement refuse le lancement explicitement — jamais de
    # repli silencieux ni de référentiel vide (contrainte d'intégration E11).
    try:
        instantane_qualite = pilote_qualite.instantaner(
            etape_pos,
            pilote_qualite.charger_socle(),
            workflow_resolu.controles.get(etape_pos),
        )
    except pilote_qualite.ReferentielRefuseError as exc:
        raise ApplicationError(
            f"référentiel qualité refusé : {exc}", non_retryable=True
        ) from exc
    # D50/ADR-050 — instantané immuable épinglé au début de l'étape : référence,
    # empreinte (best effort), mode, checklist effective et squelette (§7.1/D30).
    contexte = contexte_validation(
        etape_pos,
        recipe_reference=reference,
        empreinte_recipe=_empreinte_recipe(
            reference, Path(load_settings().storage.recipes_root)
        ),
        mode=mode,
        controles=workflow_resolu.controles.get(etape_pos),
        appreciations=workflow_resolu.appreciations.get(etape_pos),
        referentiel=instantane_qualite,
    )
    try:
        position, dossier = localiser(racine, fonctionnalite)  # garde-fous §11.3
    except FonctionnaliteIntrouvableError as exc:  # disparition sous exécution — §10.2
        raise ApplicationError(
            "dossier absent — erreur technique (§10.2, rejeu dans l'étape)"
        ) from exc
    contrat = _contrat(racine, position, fonctionnalite)

    tache = nouvelle_tache(
        projet=slug,
        fonctionnalite=fonctionnalite,
        etape=etape_pos,
        recipe_reference=reference,
        # Critères d'acceptation gelés (§4.3) — épinglés au lancement (D30).
        criteres=list(contrat.criteres_acceptation or []),
        mode=mode,
        executer=executeur.nom,  # identité D38 — version Goose consignée par le réel (§8.2)
        contexte_validation=contexte,
    )
    tache.debut = horodatage_courant()
    _ecrire_run(racine, tache)

    ecrivain = EcrivainJournal(racine)
    # Démarrage critique (D25 — aucune exécution sans lui), tâche sérialisée (§7.4).
    ecrivain.consigner_demarrage_execution(
        tache.run_id, fonctionnalite=fonctionnalite, etape=etape,
        recipe_reference=reference, mode=mode.value,
        empreinte_recipe=contexte.empreinte_recipe,
        controles_validation=contexte.controles,
        appreciations_validation=contexte.appreciations,
        criteres_source=contexte.criteres_source,
    )

    # Cycle de vie réel (E10.7) — bornes C5 épinglées à la source du lanceur
    # (D43) et stock atelier de Recipes pour la résolution D46 ; le factice
    # ignore ces clés supplémentaires (contrat §8.1 inchangé). E11-F04/ADR-066 :
    # destination persistante des journaux techniques, indexée par run_id.
    parametres = {
        "reference": reference,
        "racine_recettes": str(load_settings().storage.recipes_root),
        "borne_execution_s": str(reglages.execution.max_duration_s),
        "grace_period_s": str(reglages.execution.grace_period_s),
        "dossier_logs": str(racine / ".orchestrator" / "logs" / "executions"),
        "run_id": tache.run_id,
    }

    def _sur_metadonnees(meta: dict[str, Any]) -> None:
        """D54/ADR-054 — persistance immédiate du suivi technique §8.2 : la fenêtre
        entre la création du processus et ``runs/<run-id>.json`` est minimale."""
        tache.pid, tache.pgid = meta.get("pid"), meta.get("pgid")
        tache.goose_version = meta.get("goose_version")
        try:
            _ecrire_run(racine, tache)
        except OSError:  # suivi jetable — le journal demeure la mémoire de référence
            logger.exception("écriture du suivi technique impossible (runs/<run-id>.json)")

    try:
        handle = executeur.lancer(
            reference, dossier, parametres, sur_metadonnees=_sur_metadonnees
        )
    except ErreurExecution as exc:  # échec d'amorçage classé §8.1 — aucun processus
        resultat = ResultatExecution(succes=False, nature=exc.nature, motif=exc.motif)
    else:
        with verrou:
            etat["handle"] = handle
            arret_deja_demande = bool(etat.get("arret_demande"))
        lecteur = getattr(executeur, "metadonnees", None)  # §8.2 — suivi technique
        if callable(lecteur):
            meta = lecteur(handle) or {}
            if meta and tache.pid is None:  # exécuteurs sans callback (factices, espions)
                tache.pid, tache.pgid = meta.get("pid"), meta.get("pgid")
                tache.goose_version = meta.get("goose_version")
                _ecrire_run(racine, tache)
        if arret_deja_demande:
            # D53 — annulation reçue avant la publication du handle : le thread
            # d'exécution applique lui-même l'escalade (aucun processus orphelin).
            executeur.arreter(handle)
        resultat = executeur.surveiller(handle)  # borné — C5 (max_duration_s + escalade)
        with verrou:
            etat["handle"] = None

    tache.fin = horodatage_courant()
    if resultat.succes:
        issue = TypeFinExecution.NORMALE
    elif resultat.forcee:  # §8.5/D25/D53 — escalade d'arrêt appliquée
        issue = TypeFinExecution.FORCEE
    else:
        issue = TypeFinExecution.ANORMALE
    tache.type_terminaison = issue.value
    _ecrire_run(racine, tache)  # suivi technique mis à jour — jetable (§8.2)
    # D25/D53 — l'événement critique de fin porte le motif (crans d'escalade compris).
    ecrivain.consigner_fin_execution(
        tache.run_id, issue, fonctionnalite=fonctionnalite, motif=resultat.motif
    )
    ecrivain.consigner(
        CategorieJournal.RESULTATS_RECETTES,
        fonctionnalite,
        run_id=tache.run_id,
        etape=etape,
        succes=resultat.succes,
        motif=resultat.motif,
    )

    if not resultat.succes and resultat.nature == NATURE_TECHNIQUE:
        # Erreur technique (§8.1) — rejeu de l'étape entière (§8.3), aucun état
        # partiel sauvé ; la borne n'est pas un comptateur de tentatives (§8.2).
        raise ApplicationError(f"échec technique de la Recipe : {resultat.motif}")
    # P0-04/D56 — configuration effective relue **à la fin de la Recipe** (§3.5/D20) :
    # l'intention de désactivation est une notification de changement, pas une
    # décision irréversible — seule la dernière configuration compte (toutes les
    # modifications intermédiaires sont réduites à cet instantané).
    etapes_activees_fin = sorted(
        etape_active.value
        for etape_active in resoudre_workflow(_reglages_factory(), slug).etapes_activees
    )
    return {
        "run_id": tache.run_id,
        "succes": resultat.succes,
        "nature": resultat.nature,
        "motif": resultat.motif,
        # D50/ADR-050 — contexte épinglé transporté par le workflow (durable dans
        # l'historique Temporal) et transmis tel quel à validate_step.
        "contexte": contexte.model_dump(mode="json"),
        # D56/ADR-056 — instantané de fin de Recipe : étapes actives dans la
        # configuration effective (le workflow décide du blocage D21 sur cette base).
        "etapes_activees": etapes_activees_fin,
    }


# -- ValidateStep ------------------------------------------------------------------


@activity.defn
async def validate_step(
    slug: str,
    fonctionnalite: str,
    etape: str,
    succes_recipe: bool,
    contexte: dict[str, Any],
) -> dict[str, Any]:
    """Validation d'une étape (§7.1/D51, ADR-051) — contrôles **jamais délégués à
    Goose** (« celui qui exécute le travail ne juge pas son résultat »).

    **Contexte épinglé (D50/ADR-050)** : ``contexte`` est l'instantané immuable produit
    par ``run_recipe`` au début de l'étape — mode, contrôles, appréciations, source de
    la checklist et drapeaux du squelette ne sont plus relus dans la configuration ici.
    Seul le **graphe effectif** est rechargé à la borne (§3.5/D20) pour le routage : une
    modification de configuration faite pendant la Recipe s'applique à l'étape suivante.

    **Critères évalués critère par critère (D51/ADR-051)** :

    - le **plancher** §3.1 (Recipe conclue + marqueur ``livrable.md`` présent) conditionne
      le verdict global mais ne rend **aucun** critère satisfait ;
    - chaque **contrôle déterministe** épinglé est évalué sur des faits observables
      (filesystem, contrat gelé) → ``passed`` / ``failed`` / ``not_applicable`` avec
      preuve ou motif ;
    - chaque **dimension d'appréciation** épinglée vaut ``requires_human`` — jamais
      ``passed`` par la machine ; elle est recueillie à la porte humaine (mode
      humain/mixte, §7.2) et affichée à l'interface.

    Retourne le mode épinglé (le workflow attend les signaux humains pour ``humain`` et
    ``mixte``, matrice §7.2 — l'ancre humaine de ``delivery`` est non supprimable, D30)."""

    def _impl() -> dict[str, Any]:
        racine = _racine(slug)
        try:
            etape_pos = Position(etape)
        except ValueError as exc:
            raise ApplicationError(
                f"étape « {etape} » inconnue (§3.1)", non_retryable=True
            ) from exc
        try:
            ctx = ContexteValidation.model_validate(contexte)
        except ValidationError as exc:
            raise ApplicationError(
                "contexte de validation absent ou non conforme (D50/ADR-050)",
                non_retryable=True,
            ) from exc
        if ctx.etape is not etape_pos:
            raise ApplicationError(
                f"contexte de validation de « {ctx.etape.value} » incompatible avec "
                f"l'étape « {etape} » (D50/ADR-050)",
                non_retryable=True,
            )

        livrable = chemin_position(racine, etape_pos) / fonctionnalite / LIVRABLE_MARQUEUR
        dossier = livrable.parent

        # 1. Plancher §3.1 — Recipe conclue + marqueur livrable présent (fait observable).
        #    Le plancher ne rend AUCUN critère satisfait : chaque contrôle est évalué
        #    pour lui-même (D51, audit P1-04).
        plancher_ok = bool(succes_recipe) and livrable.is_file() and not livrable.is_symlink()

        # 2. Contrôles — E11-F05/ADR-067 : si le contexte porte l'instantané figé
        #    au lancement, ses entrées sont évaluées telles quelles (le référentiel
        #    n'est PAS rechargé ici : une modification pendant le run est sans effet
        #    sur ce verdict — REC-015) ; sinon chemin E10 exact (migration douce).
        if ctx.referentiel is not None:
            verdicts = pilote_qualite.evaluer_instantane(
                ctx.referentiel,
                dossier,
                recipe_reference=ctx.recipe_reference,
                empreinte_recipe=ctx.empreinte_recipe,
            )
        else:
            verdicts = evaluer_controles(etape_pos, ctx.controles, dossier)

        # 3. Dimensions d'appréciation épinglées — toujours requires_human, jamais
        #    passed (canal humain E10 ≡ « awaiting_human » du vocabulaire E11).
        for index, libelle in enumerate(ctx.appreciations, start=1):
            verdicts.append(
                VerdictCritere(
                    id=f"appreciation:{index}",
                    nature="appreciation",
                    libelle=libelle,
                    verdict="requires_human",
                )
            )

        # Porte §9.5 (E11) — obligatoire + (échec OU non exécuté) + politique non
        # informative ⇒ progression interdite ; chemin legacy E10 inchangé sinon.
        porte = (
            pilote_qualite.porte_progression(verdicts, ctx.referentiel)
            if ctx.referentiel is not None
            else None
        )
        echecs = [
            v for v in verdicts if v.nature == "controle" and v.verdict == "failed"
        ]
        bloquant = porte.bloquant if porte is not None else bool(echecs)
        appreciations_en_automatique = (
            bool(ctx.appreciations) and ctx.mode is ModeValidation.AUTOMATIQUE
        )
        deterministe = plancher_ok and not bloquant and not appreciations_en_automatique

        motif_echec: str | None = None
        if not plancher_ok:
            motif_echec = (
                "plancher §3.1 non tenu : Recipe en échec"
                if not succes_recipe
                else "plancher §3.1 non tenu : marqueur livrable absent"
            )
        elif porte is not None and porte.bloquant:
            prefixe = (
                "intervention humaine requise (§9.5) : "
                if porte.imposer_blocage_humain
                else "contrôles bloquants (§9.5) : "
            )
            motif_echec = prefixe + " ; ".join(porte.motifs_bloquants)
        elif echecs:
            motif_echec = "contrôles en échec : " + " ; ".join(
                f"{v.id} — {v.motif}" if v.motif else v.id for v in echecs
            )
        elif appreciations_en_automatique:
            motif_echec = (
                "appréciations en mode automatique — aucune porte humaine (§7.2, D51)"
            )

        # Seul le graphe de routage est relu à la borne (§3.5/D20) — la nouvelle
        # configuration s'applique à l'étape suivante (D50/ADR-050).
        workflow_resolu = resoudre_workflow(_reglages_factory(), slug)
        graphe = construire_graphe_effectif(
            workflow_resolu.etapes_activees, workflow_resolu.arcs
        )
        # D49/ADR-049 (P1-02) — règle de routage unique et pure (features/graph.py) :
        # test concluant → successeur effectif hors correction ; test non concluant →
        # correction si l'arc effectif existe, sinon blocked (§8.4) ; delivery → None
        # (ancre humaine D17, completed géré par le workflow). Jamais de codage en dur.
        prochaine: Position | None = prochaine_etape(etape_pos, deterministe, graphe)
        if porte is not None and porte.bloquant and porte.imposer_blocage_humain:
            # §9.5 — intervention_humaine / non_corrigeable_automatiquement : blocage
            # imposé indépendamment du graphe effectif (pas de boucle de correction
            # automatique ; le déblocage relève de l'intervention humaine, §8.4).
            prochaine = None

        criteres_json = [verdict.model_dump(mode="json") for verdict in verdicts]
        donnees: dict[str, Any] = {
            "etape": etape,
            "mode": ctx.mode.value,
            "deterministe_valide": deterministe,
            "criteres": criteres_json,
            "criteres_source": ctx.criteres_source,
            "recipe_reference": ctx.recipe_reference,
            "empreinte_recipe": ctx.empreinte_recipe,
        }
        if echecs:
            donnees["controles_en_echec"] = [v.id for v in echecs]
        if ctx.referentiel is not None:
            # E11-F05 — traçabilité du snapshot évalué (REC-015) et des échecs
            # informatifs tracés sans bloquer (§9.5, politique « informatif »).
            donnees["referentiel_empreinte"] = ctx.referentiel.empreinte_socle
            if porte is not None and porte.informatifs:
                donnees["controles_informatifs"] = list(porte.informatifs)
        if motif_echec is not None:
            donnees["motif_echec"] = motif_echec
        EcrivainJournal(racine).consigner(
            CategorieJournal.RESULTATS_VALIDATIONS, fonctionnalite, **donnees
        )
        return {
            "mode": ctx.mode.value,
            "deterministe_valide": deterministe,
            "prochaine_etape": prochaine.value if prochaine is not None else None,
            "criteres": criteres_json,  # verdicts structurés — interface E10.10 (D51)
            "criteres_source": ctx.criteres_source,
            "requires_human": any(
                verdict.verdict == "requires_human" for verdict in verdicts
            ),
        }

    return await asyncio.to_thread(_impl)


# -- RestoreMisplacedFolder / ReconstructFeature (catalogue D39 pt 4 — complétude) ----


@activity.defn
async def restore_misplaced_folder(slug: str, fonctionnalite: str, cible: str) -> dict[str, Any]:
    """§10.1/§11.1 — remise en place tracée (identité établie par la trace du journal,
    scanner) ;Abstention sinon — jamais de mouvement arbitraire. Enveloppes du chemin
    d'intégrité exécuté par le lanceur sous verrou (primitives §9.3)."""

    def _impl() -> dict[str, Any]:
        racine = _racine(slug)
        try:
            cible_pos = Position(cible)
        except ValueError as exc:
            raise ApplicationError(
                f"position cible « {cible} » inconnue (§3.1)", non_retryable=True
            ) from exc
        try:
            remise_en_place(racine, fonctionnalite, cible_pos)
        except ExecutionEnCoursError as exc:  # P1-08 — retryable : borne sûre attendue (§8.5)
            raise ApplicationError(f"remise en place différée : {exc}") from exc
        except (MouvementRefuseError, FonctionnaliteIntrouvableError) as exc:
            raise ApplicationError(f"remise en place refusée : {exc}", non_retryable=True) from exc
        return {"cible": cible}

    return await asyncio.to_thread(_impl)


@activity.defn
async def reconstruct_feature(
    slug: str, fonctionnalite: str, cible: str | None = None
) -> dict[str, Any]:
    """§10.2/§11.2 (D24) — reconstruction du squelette depuis le journal, sans invention
    de contenu ; régime non-électible jusqu'à complétion humaine (§4.2)."""

    def _impl() -> dict[str, Any]:
        racine = _racine(slug)
        cible_pos: Position | None = None
        if cible is not None:
            try:
                cible_pos = Position(cible)
            except ValueError as exc:
                raise ApplicationError(
                    f"position cible « {cible} » inconnue (§3.1)", non_retryable=True
                ) from exc
        else:  # sans cible fournie — la dernière trace du journal fait foi (D24)
            cible_pos = traces_positions(EcrivainJournal(racine).lire_evenements()).get(
                fonctionnalite
            )
        ok, motif = reconstruire(racine, fonctionnalite, cible_pos)
        if not ok:
            raise ApplicationError(f"reconstruction impossible : {motif}", non_retryable=True)
        return {"motif": motif}

    return await asyncio.to_thread(_impl)
