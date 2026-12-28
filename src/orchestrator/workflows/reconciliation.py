"""Réconciliation au redémarrage — processus Goose orphelins (§8.5/D25, D43 pt 6).

D54/ADR-054 (audit P0-02) : au démarrage du service et **avant toute nouvelle
exécution**, chaque run démarré sans événement de fin au journal est rapproché de la
réalité du système de processus. Séquence sûre :

1. **lecture stricte du journal** (``EcrivainJournal.lire_evenements``) et
   rapprochement démarrage/fin (``executions_sans_termine``) ;
2. lecture validée de ``runs/<run-id>.json`` (``ExecutionTask``) — la mémoire
   indépendante demeure le journal, ``runs/`` n'est qu'un suivi technique (§8.2) ;
3. **inspection du groupe de processus** (``ps`` — injectable pour les tests Tier 1) :
   présence de membres, identité du leader contrôlée par **garde horodatage**
   (démarrage dans la fenêtre ``debut ± tolérance``) et cohérence ``pgid`` — jamais
   de signal sur un PID potentiellement réutilisé (§8.2/D43) ;
4. **décision** :
   - inspection réussie, groupe absent → processus déjà terminé → clôture (aucun
     signal) — une inspection impossible n'est jamais assimilée à un groupe absent
     (P0-R1, amendement ADR-054) ;
   - leader identifié, ou descendants orphelins du groupe → **escalade complète**
     (SIGTERM → grâce bornée → SIGKILL) puis confirmation que le groupe est vide
     (descendants compris), clôture ``forcée`` + crans consignés ;
   - leader vivant mais hors fenêtre d'identité (PID réutilisé par un processus sans
     rapport) → **aucun signal OS**, clôture + constat de signalement ;
   - identité non établie (``pid``/``pgid`` absents, ``runs`` absent ou illisible,
     journal corrompu, inspection des processus impossible — P0-R1) → **blocage sûr** :
     constat D31 persistant, run laissé ouvert,
     aucun signal arbitraire — aucune nouvelle Recipe n'est lancée tant que la
     condition n'est pas levée (``ReconciliationBloqueeError``).

Les constats de réconciliation (clé ``reconciliation:<run-id>``) sont résolus par la
réconciliation elle-même à la clôture du run : le balayage du scanner ne les balaie
pas (``PREFIXE_CONSTAT_RECONCILIATION``).
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from orchestrator.config import FactorySettings, resoudre_bornes
from orchestrator.errors import CorruptProjectDataError, StorageError
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import (
    CategorieJournal,
    TypeFinExecution,
    horodatage_courant,
)
from orchestrator.scanner.balayage import PREFIXE_CONSTAT_RECONCILIATION
from orchestrator.workflows.taches import ExecutionTask, ecrire_suivi_run

logger = logging.getLogger(__name__)

#: Tolérance de la garde horodatage (§8.2/D43) — le processus est lancé juste après
#: la consignation de ``debut`` ; un démarrage hors de cette fenêtre signale une
#: réutilisation de PID (le signal OS est alors proscrit).
TOLERANCE_HORODATAGE_S = 120

#: Attente bornée après SIGKILL — identique à l'exécuteur réel (§8.5).
_ATTENTE_SIGKILL_S = 15

#: Pas de sondage de l'inspection du groupe pendant la grâce.
_PAS_SONDAGE_S = 0.1


class ReconciliationBloqueeError(RuntimeError):
    """Réconciliation incomplète — identité de processus non établie (D54) : aucune
    nouvelle exécution n'est autorisée, aucun signal OS arbitraire n'est émis."""


class ErreurInspectionProcessus(RuntimeError):
    """Inspection du système de processus impossible — ``ps`` inexécutable, délai
    dépassé, code retour non nul ou sortie inexploitable (P0-R1, amendement
    ADR-054). L'absence d'un groupe n'est jamais présumée sur cette voie : l'appelant
    convertit l'échec en blocage sûr."""


@dataclass(frozen=True)
class ProcessusVivant:
    """Ligne de la table des processus — ``debut_epoch`` vaut ``None`` si ``lstart``
    est illisible (l'identité n'est alors jamais présumée établie)."""

    pid: int
    pgid: int
    debut_epoch: float | None
    commande: str = ""


def _lstart_epoch(texte: str) -> float | None:
    """Convertit ``lstart`` (``LC_ALL=C`` — heure locale) en epoch ; ``None`` si
    illisible."""
    try:
        naive = datetime.strptime(texte, "%a %b %d %H:%M:%S %Y")
    except ValueError:
        return None
    return naive.timestamp()


def lister_processus() -> list[ProcessusVivant]:
    """Table des processus POSIX via ``ps`` (lecture seule) — ``pid``, ``pgid``,
    ``lstart``, ``command``.

    P0-R1 (amendement ADR-054) : une inspection impossible n'est jamais assimilée à
    une table vide — ``ErreurInspectionProcessus`` est levée si ``ps`` ne peut pas
    être exécuté, dépasse son délai, sort avec un code non nul, ou renvoie une sortie
    inexploitable (stdout non vide sans aucune ligne analysable). La table vide ne
    signifie « aucun processus vivant » que sur inspection complète réussie.
    """
    try:
        resultat = subprocess.run(  # noqa: S603 — inspection en lecture seule
            ["ps", "-axo", "pid=,pgid=,lstart=,command="],
            capture_output=True,
            text=True,
            timeout=10,
            env={**os.environ, "LC_ALL": "C"},
        )
    except OSError as exc:
        raise ErreurInspectionProcessus(f"ps inexécutable ({exc})") from exc
    except subprocess.TimeoutExpired as exc:
        raise ErreurInspectionProcessus("ps au-delà du délai imparti (10 s)") from exc
    if resultat.returncode != 0:
        raise ErreurInspectionProcessus(
            f"ps en erreur (code retour {resultat.returncode})"
        )
    processus: list[ProcessusVivant] = []
    for ligne in resultat.stdout.splitlines():
        morceaux = ligne.split(None, 7)  # pid pgid + 5 jetons lstart + commande
        if len(morceaux) < 7:
            continue
        try:
            pid, pgid = int(morceaux[0]), int(morceaux[1])
        except ValueError:
            continue
        debut = _lstart_epoch(" ".join(morceaux[2:7]))
        commande = morceaux[7] if len(morceaux) > 7 else ""
        processus.append(
            ProcessusVivant(pid=pid, pgid=pgid, debut_epoch=debut, commande=commande)
        )
    if not processus and resultat.stdout.strip():
        raise ErreurInspectionProcessus(
            "sortie de ps inexploitable — aucune ligne analysable"
        )
    return processus


@dataclass
class InspecteurProcessus:
    """Primitives OS de la réconciliation — injectables pour les tests Tier 1."""

    lister: Callable[[], list[ProcessusVivant]] = lister_processus
    signaler: Callable[[int, int], None] = os.killpg
    dormir: Callable[[float], None] = time.sleep
    horloge: Callable[[], float] = time.monotonic


@dataclass(frozen=True)
class RapportReconciliation:
    """Issue de la réconciliation — ``en_attente`` non vide : blocage sûr (D54)."""

    cloturees: tuple[str, ...] = ()
    neutralisees: tuple[str, ...] = ()
    en_attente: tuple[str, ...] = ()
    constats: tuple[str, ...] = ()

    @property
    def bloque(self) -> bool:
        return bool(self.en_attente)

    def __add__(self, autre: RapportReconciliation) -> RapportReconciliation:
        return RapportReconciliation(
            cloturees=self.cloturees + autre.cloturees,
            neutralisees=self.neutralisees + autre.neutralisees,
            en_attente=self.en_attente + autre.en_attente,
            constats=self.constats + autre.constats,
        )


# -- État de réconciliation par projet (processus) -----------------------------------

_VERROU_ETAT = threading.Lock()
_RECONCILIEES: set[str] = set()  # racines résolues ayant achevé leur réconciliation
_VERROUS_PROJETS: dict[str, threading.Lock] = {}


def _cle_racine(racine: Path) -> str:
    try:
        return str(racine.resolve())
    except OSError:
        return str(racine)


def reinitialiser_reconciliation() -> None:
    """Oublie l'état mémoïsé (tests) — la réconciliation sera rejouée au prochain appel."""
    with _VERROU_ETAT:
        _RECONCILIEES.clear()
        _VERROUS_PROJETS.clear()


# -- Primitives ---------------------------------------------------------------


def _debut_epoch(debut: str | None) -> float | None:
    if not debut:
        return None
    try:
        return datetime.fromisoformat(debut.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _identite_verifiee(leader: ProcessusVivant, tache: ExecutionTask) -> bool:
    """Garde horodatage + cohérence du groupe (§8.2/D43) — jamais de signal sur la
    seule foi d'un PID (potentiellement réutilisé)."""
    debut = _debut_epoch(tache.debut)
    if debut is None or leader.debut_epoch is None:
        return False
    if leader.pid != tache.pid or leader.pgid != tache.pgid:
        return False
    return debut - TOLERANCE_HORODATAGE_S <= leader.debut_epoch <= debut + TOLERANCE_HORODATAGE_S


def _membres(inspecteur: InspecteurProcessus, pgid: int) -> list[ProcessusVivant]:
    return [p for p in inspecteur.lister() if p.pgid == pgid]


def _attendre_vide(inspecteur: InspecteurProcessus, pgid: int, delai_s: float) -> bool:
    """Sonde le groupe jusqu'à sa disparition complète — borné par ``delai_s``."""
    limite = inspecteur.horloge() + max(0.0, delai_s)
    while True:
        if not _membres(inspecteur, pgid):
            return True
        if inspecteur.horloge() >= limite:
            return False
        inspecteur.dormir(_PAS_SONDAGE_S)


def _neutraliser_groupe(
    inspecteur: InspecteurProcessus, pgid: int, grace_s: int
) -> tuple[bool, str]:
    """Escalade complète sur le groupe (§8.5) — SIGTERM → grâce bornée → SIGKILL ;
    confirmation par inspection que le groupe est vide (descendants compris)."""
    debut = inspecteur.horloge()
    try:
        inspecteur.signaler(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return True, "SIGTERM au groupe : processus déjà terminé"
    if _attendre_vide(inspecteur, pgid, grace_s):
        return True, f"SIGTERM au groupe — terminaison en {inspecteur.horloge() - debut:.2f} s"
    try:
        inspecteur.signaler(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return True, "SIGTERM sans effet — processus terminé entre les deux crans"
    if _attendre_vide(inspecteur, pgid, _ATTENTE_SIGKILL_S):
        return True, (
            f"SIGTERM sans effet dans la grâce ({grace_s} s) — SIGKILL au groupe, "
            f"terminaison en {inspecteur.horloge() - debut:.2f} s"
        )
    return False, "SIGTERM sans effet puis vivant après SIGKILL : arbitrage propriétaire requis"


# -- Clôture / blocage (journal) --------------------------------------------------


def _constat(ecrivain: EcrivainJournal, cle: str, **donnees: Any) -> bool:
    return ecrivain.consigner_constat(
        cle,
        categorie=CategorieJournal.ERREURS_TECHNIQUES_FONCTIONNELLES,
        **donnees,
    )


def _bloquer(
    ecrivain: EcrivainJournal,
    run_id: str,
    fonctionnalite: str | None,
    motif: str,
    constats: list[str],
) -> str:
    """Blocage sûr (D54) — constat D31 persistant, run laissé ouvert, aucun signal."""
    cle = f"{PREFIXE_CONSTAT_RECONCILIATION}{run_id}"
    try:
        nouveau = _constat(
            ecrivain,
            cle,
            fonctionnalite=fonctionnalite,
            nature="reconciliation",
            run_id=run_id,
            motif=motif,
        )
        if nouveau:
            constats.append(cle)
    except (OSError, StorageError):
        logger.exception("constat de réconciliation impossible pour « %s »", run_id)
    logger.warning("réconciliation bloquée pour la run « %s » : %s", run_id, motif)
    return "en_attente"


def _cloturer(
    ecrivain: EcrivainJournal,
    racine: Path,
    tache: ExecutionTask,
    issue: TypeFinExecution,
    *,
    resolution: str,
    escalade: str | None = None,
) -> None:
    """Clôture technique d'un run orphelin — événement critique de fin + suivi jetable
    + résolution du constat éventuel (D25/D54)."""
    donnees: dict[str, Any] = {"resolution": resolution}
    if tache.pid is not None:
        donnees["pid"] = tache.pid
    if tache.pgid is not None:
        donnees["pgid"] = tache.pgid
    if escalade is not None:
        donnees["escalade"] = escalade
    try:
        ecrivain.consigner_fin_execution(
            tache.run_id, issue, fonctionnalite=tache.fonctionnalite, **donnees
        )
        cle = f"{PREFIXE_CONSTAT_RECONCILIATION}{tache.run_id}"
        if ecrivain.constat_ouvert(cle):
            ecrivain.resoudre_constat(
                cle, categorie=CategorieJournal.ERREURS_TECHNIQUES_FONCTIONNELLES
            )
    except (OSError, StorageError):
        logger.exception("clôture de la run « %s » impossible", tache.run_id)
        return
    tache.fin = horodatage_courant()
    tache.type_terminaison = issue.value
    try:
        ecrire_suivi_run(racine, tache)
    except OSError:  # suivi jetable — le journal fait mémoire
        logger.exception("mise à jour du suivi technique impossible pour « %s »", tache.run_id)


# -- Réconciliation ------------------------------------------------------------------


def _traiter_run(
    ecrivain: EcrivainJournal,
    racine: Path,
    run_id: str,
    fonctionnalite_journal: str | None,
    grace_period_s: int,
    inspecteur: InspecteurProcessus,
    constats: list[str],
) -> str:
    """Réconcilie un run sans événement de fin — retourne ``cloturee``,
    ``neutralisee`` ou ``en_attente`` (blocage sûr, D54 ; inspection impossible
    comprise depuis P0-R1)."""
    chemin_run = racine / ".orchestrator" / "runs" / f"{run_id}.json"
    if chemin_run.is_symlink():
        return _bloquer(
            ecrivain,
            run_id,
            fonctionnalite_journal,
            "suivi runs/<run-id>.json lié par lien symbolique — lecture refusée (§11.3)",
            constats,
        )
    try:
        tache = ExecutionTask.model_validate_json(chemin_run.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _bloquer(
            ecrivain,
            run_id,
            fonctionnalite_journal,
            "fichier runs/<run-id>.json absent — identité du processus non établie",
            constats,
        )
    except (OSError, UnicodeDecodeError, ValidationError, ValueError):
        return _bloquer(
            ecrivain,
            run_id,
            fonctionnalite_journal,
            "fichier runs/<run-id>.json illisible — identité du processus non établie",
            constats,
        )

    if tache.executer != "goose":
        # Exécuteur sans processus (factice) : aucune neutralisation OS possible.
        _cloturer(
            ecrivain,
            racine,
            tache,
            TypeFinExecution.ANORMALE,
            resolution="clôture technique au redémarrage — processus absent "
            "(exécuteur sans processus)",
        )
        return "cloturee"

    if tache.pid is None or tache.pgid is None:
        return _bloquer(
            ecrivain,
            run_id,
            tache.fonctionnalite,
            "métadonnées de processus absentes (pid/pgid non persistés) — identité non "
            "établie ; vérification humaine requise (blocage sûr, aucun signal)",
            constats,
        )

    try:
        return _decider_run_goose(
            ecrivain, racine, run_id, tache, tache.pid, tache.pgid, grace_period_s,
            inspecteur, constats,
        )
    except ErreurInspectionProcessus as exc:
        return _bloquer(
            ecrivain,
            run_id,
            tache.fonctionnalite,
            f"inspection du système de processus impossible ({exc}) — absence de "
            "groupe jamais présumée ; blocage sûr, aucun signal (P0-R1)",
            constats,
        )


def _decider_run_goose(
    ecrivain: EcrivainJournal,
    racine: Path,
    run_id: str,
    tache: ExecutionTask,
    pid: int,
    pgid: int,
    grace_period_s: int,
    inspecteur: InspecteurProcessus,
    constats: list[str],
) -> str:
    """Décision pour une run goose munie de pid/pgid persistés (garde faite par
    l'appelant — d'où les paramètres entiers) ; peut lever ``ErreurInspectionProcessus``
    si l'inspection devient impossible (convertie en blocage sûr, P0-R1)."""
    membres = _membres(inspecteur, pgid)
    if not membres:
        _cloturer(
            ecrivain,
            racine,
            tache,
            TypeFinExecution.ANORMALE,
            resolution="processus déjà terminé — clôture technique",
        )
        return "cloturee"

    leader = next((p for p in membres if p.pid == pid), None)
    if leader is not None:
        if not _identite_verifiee(leader, tache):
            _cloturer(
                ecrivain,
                racine,
                tache,
                TypeFinExecution.ANORMALE,
                resolution="processus disparu — PID réutilisé par un processus sans "
                "rapport (aucun signal envoyé)",
            )
            return "cloturee"
        ok, crans = _neutraliser_groupe(inspecteur, pgid, grace_period_s)
        if not ok:
            return _bloquer(
                ecrivain,
                run_id,
                tache.fonctionnalite,
                f"neutralisation de l'orphelin impossible : {crans}",
                constats,
            )
        _cloturer(
            ecrivain,
            racine,
            tache,
            TypeFinExecution.FORCEE,
            resolution="processus orphelin identifié — neutralisation par escalade complète",
            escalade=crans,
        )
        return "neutralisee"

    # Leader absent mais membres du groupe vivants : descendants orphelins de la
    # session (un groupe ne peut appartenir qu'à ses propres membres ; un pid réutilisé
    # par un processus sans rapport n'est pas dans ce groupe et n'est jamais visé).
    ok, crans = _neutraliser_groupe(inspecteur, pgid, grace_period_s)
    if not ok:
        return _bloquer(
            ecrivain,
            run_id,
            tache.fonctionnalite,
            f"descendants orphelins vivants après escalade : {crans}",
            constats,
        )
    _cloturer(
        ecrivain,
        racine,
        tache,
        TypeFinExecution.FORCEE,
        resolution="descendants orphelins du groupe — neutralisation par escalade complète",
        escalade=crans,
    )
    return "neutralisee"


def reconcilier_racine(
    racine: Path,
    *,
    slug: str = "",
    grace_period_s: int = 60,
    inspecteur: InspecteurProcessus | None = None,
) -> RapportReconciliation:
    """Réconcilie une racine de projet — runs démarrés sans événement de fin au journal
    rapprochés de la table des processus (D54/ADR-054). Aucun signal OS n'est émis sur
    une identité non établie : le run reste ouvert et un constat D31 signale le blocage."""
    if not racine.is_dir():
        return RapportReconciliation()
    inspecteur = inspecteur or InspecteurProcessus()
    try:
        ecrivain = EcrivainJournal(racine)
        evenements = ecrivain.lire_evenements()
    except (CorruptProjectDataError, StorageError) as exc:
        logger.error("réconciliation impossible (projet « %s ») — journal : %s", slug, exc)
        return RapportReconciliation(en_attente=("journal:illisible",))

    demarrages: dict[str, str | None] = {}
    for evenement in evenements:
        if evenement.categorie is not CategorieJournal.DEMARRAGE_FIN_EXECUTIONS:
            continue
        run_id = evenement.donnees.get("run_id")
        if not isinstance(run_id, str):
            continue
        phase = evenement.donnees.get("phase")
        if phase == "demarrage":
            demarrages[run_id] = evenement.fonctionnalite
        elif phase == "fin":
            demarrages.pop(run_id, None)

    cloturees: list[str] = []
    neutralisees: list[str] = []
    en_attente: list[str] = []
    constats: list[str] = []
    for run_id in sorted(demarrages):  # ordre déterministe
        issue = _traiter_run(
            ecrivain,
            racine,
            run_id,
            demarrages[run_id],
            grace_period_s,
            inspecteur,
            constats,
        )
        if issue == "cloturee":
            cloturees.append(run_id)
        elif issue == "neutralisee":
            neutralisees.append(run_id)
        else:
            en_attente.append(run_id)
    return RapportReconciliation(
        cloturees=tuple(cloturees),
        neutralisees=tuple(neutralisees),
        en_attente=tuple(en_attente),
        constats=tuple(constats),
    )


def reconcilier_projets(
    reglages: FactorySettings, *, inspecteur: InspecteurProcessus | None = None
) -> RapportReconciliation:
    """Réconciliation de tous les projets du registre (D44) — exécutée au démarrage du
    service avant le scanner et le lanceur. Les racines réconciliées sans blocage sont
    mémoïsées (aucune nouvelle réconciliation au lancement des Recipes)."""
    rapport = RapportReconciliation()
    for slug, inscrit in sorted(reglages.projets.items()):
        racine = Path(inscrit.root)
        if not racine.is_dir():
            continue
        _max, grace = resoudre_bornes(reglages, slug)
        partiel = reconcilier_racine(
            racine, slug=slug, grace_period_s=grace, inspecteur=inspecteur
        )
        rapport = rapport + partiel
        if not partiel.bloque:
            with _VERROU_ETAT:
                _RECONCILIEES.add(_cle_racine(racine))
    return rapport


def assurer_reconcilie(
    racine: Path,
    slug: str,
    reglages: FactorySettings,
    *,
    inspecteur: InspecteurProcessus | None = None,
) -> RapportReconciliation:
    """Garde « aucune nouvelle Recipe avant la fin de la réconciliation » (D54).

    Mémoïsée par racine (sous verrou — les activités s'exécutent en threads) : la
    première tentative réconcilie, les suivantes sont un no-op si elle a abouti. En
    cas de blocage, ``ReconciliationBloqueeError`` est levée : l'appelant (activité
    ``run_recipe``) refuse de lancer l'exécution ; une tentative ultérieure rejoue la
    réconciliation (résolution humaine possible entre-temps)."""
    cle = _cle_racine(racine)
    with _VERROU_ETAT:
        if cle in _RECONCILIEES:
            return RapportReconciliation()
        verrou = _VERROUS_PROJETS.setdefault(cle, threading.Lock())
    with verrou:
        with _VERROU_ETAT:
            if cle in _RECONCILIEES:
                return RapportReconciliation()
        _max, grace = resoudre_bornes(reglages, slug)
        rapport = reconcilier_racine(
            racine, slug=slug, grace_period_s=grace, inspecteur=inspecteur
        )
        if rapport.bloque:
            raise ReconciliationBloqueeError(
                "runs sans fin non résolus : " + ", ".join(rapport.en_attente)
            )
        with _VERROU_ETAT:
            _RECONCILIEES.add(cle)
        return rapport


__all__ = [
    "PREFIXE_CONSTAT_RECONCILIATION",
    "ErreurInspectionProcessus",
    "InspecteurProcessus",
    "ProcessusVivant",
    "RapportReconciliation",
    "ReconciliationBloqueeError",
    "assurer_reconcilie",
    "lister_processus",
    "reconcilier_projets",
    "reconcilier_racine",
    "reinitialiser_reconciliation",
]
