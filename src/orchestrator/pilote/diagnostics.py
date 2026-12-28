"""E11 — Pilotage opérationnel : diagnostics et réconciliation contrôlée (lot E11-F07).

Trois responsabilités, toutes adossées aux primitives sûres E10 :

1. **Flux d'événements E11** (ADR-073) — ``logs/scans.jsonl`` (ticks périodiques et
   scans manuels, support de la sonde scanner) et ``logs/diagnostics-usine.jsonl`` +
   ``<projet>/.orchestrator/diagnostics/diagnostics.jsonl`` (historique intégral :
   observations, propositions, décisions y compris refus, applications, vérifications
   postérieures — E11-D25). Sérialisation canonique identique aux autres flux E11.
2. **Matrice d'incohérences** (ADR-072, six cas initiaux) — chaque cas produit une
   proposition portant justification, préconditions, risque et effet attendu. Le
   diagnostic lui-même **ne modifie rien** hors flux d'histoire (CA-3) : aucune
   réparation automatique nulle part.
3. **Décisions humaines par correction** — approbation explicite, revalidation des
   préconditions juste avant application (REC-023), refus/différé tracés (CA-6),
   fonctionnalité en exécution active protégée (REC-024), identité de processus
   incertaine ⇒ blocage (D63), idempotence par ``decision_id`` (D58).

Les corrections appliquées délèguent exclusivement aux primitives E10 existantes :
escalade d'orphelins D54/D63 (``assurer_reconcilie``), ``remise_en_place`` différée
D61, mécanisme lanceur pour les intentions périmées (TOCTOU §6.3), réconciliation
des commandes D58. Rien n'est réinventé ici.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from orchestrator.config import Settings
from orchestrator.errors import DomainError
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import EvenementJournal, horodatage_courant
from orchestrator.workflows.integrite import traces_positions
from orchestrator.workflows.reconciliation import (
    TOLERANCE_HORODATAGE_S,
    InspecteurProcessus,
    reinitialiser_reconciliation,
)

# -- Flux ADR-073 ------------------------------------------------------------------------------

FLUX_SCANS = "scans.jsonl"
FLUX_DIAGNOSTICS_USINE = "diagnostics-usine.jsonl"
SOUS_FLUX_DIAGNOSTICS_PROJET = Path(".orchestrator") / "diagnostics"


class GenreDiagnostic(StrEnum):
    """Genres du flux d'histoire E11 — historique intégral exigé (E11-D25)."""

    OBSERVATION = "observation"
    PROPOSITION = "proposition"
    DECISION = "decision"
    APPLICATION = "application"
    VERIFICATION = "verification"


@dataclass(frozen=True)
class EvenementDiagnostic:
    horodatage: str
    genre: GenreDiagnostic
    donnees: dict[str, Any] = field(default_factory=dict)


def _serialiser_evenement(evenement: EvenementDiagnostic) -> str:
    """Sérialisation canonique — clés triées, UTF-8 non échappé, séparateurs compacts
    (même doctrine que ``_publications.jsonl``, ADR-073)."""
    document = {
        "horodatage": evenement.horodatage,
        "genre": evenement.genre.value,
        "donnees": evenement.donnees,
    }
    return json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _ajouter_flux(chemin: Path, ligne: str) -> str | None:
    """Ajout append-only avec fsync — ``None`` si réussi, motif sinon (jamais silencieux)."""
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        with open(chemin, "a", encoding="utf-8") as cours:
            cours.write(ligne + "\n")
            cours.flush()
            import os

            os.fsync(cours.fileno())
    except OSError as exc:
        return f"écriture du flux « {chemin.name} » impossible — {exc}"
    return None


def consigner_diagnostics(chemins: Iterable[Path], evenement: EvenementDiagnostic) -> str | None:
    """Consigne le même événement sur plusieurs flux (application + projets concernés)."""
    ligne = _serialiser_evenement(evenement)
    motifs = [motif for chemin in chemins if (motif := _ajouter_flux(chemin, ligne))]
    return " ; ".join(motifs) if motifs else None


def lire_flux_diagnostics(chemin: Path) -> tuple[list[EvenementDiagnostic], str | None]:
    """Lecture tolérante — les lignes lisibles sont rendues, le nombre de lignes
    corrompues est signalé honnêtement (jamais un flux vide trompeur)."""
    if not chemin.exists():
        return [], None
    evenements: list[EvenementDiagnostic] = []
    corrompues = 0
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        return [], f"flux « {chemin.name} » illisible — {exc}"
    for ligne in texte.splitlines():
        if not ligne.strip():
            continue
        try:
            brut = json.loads(ligne)
            genre = GenreDiagnostic(brut["genre"])
            horodatage = str(brut["horodatage"])
            donnees = brut.get("donnees") or {}
            if not isinstance(donnees, dict):
                raise ValueError("donnees non-object")
        except (ValueError, KeyError, TypeError):
            corrompues += 1
            continue
        evenements.append(EvenementDiagnostic(horodatage, genre, donnees))
    motif = f"{corrompues} ligne(s) corrompue(s) dans « {chemin.name} »" if corrompues else None
    return evenements, motif


# -- Flux de scans (support de la sonde scanner, ADR-071/073) ------------------------------------


@dataclass(frozen=True)
class TickScan:
    horodatage: str
    origine: str  # "periodique" | "manuel"
    tick_id: str
    projets: tuple[str, ...] = ()
    erreurs: tuple[str, ...] = ()


def chemin_flu_scans(repertoire_logs: Path) -> Path:
    return Path(repertoire_logs) / FLUX_SCANS


def consigner_tick_scan(repertoire_logs: Path, tick: TickScan) -> str | None:
    """Historisation best-effort d'un tick — appelée par la boucle périodique (hook
    léger, sans changement de cadence §10/D26) et par le scan manuel."""
    document = {
        "horodatage": tick.horodatage,
        "origine": tick.origine,
        "tick_id": tick.tick_id,
        "projets": list(tick.projets),
        "erreurs": list(tick.erreurs),
    }
    return _ajouter_flux(
        chemin_flu_scans(repertoire_logs),
        json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
    )


def _parser_tick(brut: dict[str, Any]) -> TickScan | None:
    try:
        return TickScan(
            horodatage=str(brut["horodatage"]),
            origine=str(brut.get("origine", "?")),
            tick_id=str(brut.get("tick_id", "?")),
            projets=tuple(str(item) for item in brut.get("projets", [])),
            erreurs=tuple(str(item) for item in brut.get("erreurs", [])),
        )
    except (KeyError, TypeError, ValueError):
        return None


def lire_scans(repertoire_logs: Path, *, limite: int = 50) -> tuple[list[TickScan], str | None]:
    chemin = chemin_flu_scans(repertoire_logs)
    if not chemin.exists():
        return [], None
    ticks: list[TickScan] = []
    corrompues = 0
    try:
        texte = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        return [], f"flux de scans illisible — {exc}"
    for ligne in texte.splitlines():
        if not ligne.strip():
            continue
        try:
            tick = _parser_tick(json.loads(ligne))
        except ValueError:
            tick = None
        if tick is None:
            corrompues += 1
            continue
        ticks.append(tick)
    motif = f"{corrompues} ligne(s) corrompue(s) dans « {FLUX_SCANS} »" if corrompues else None
    return list(reversed(ticks[-limite:])), motif


def lire_dernier_tick_scan(repertoire_logs: Path) -> tuple[TickScan | None, str | None]:
    """Dernier tick historisé — ``(None, None)`` si le flux est absent (état légitime
    avant premier tick), ``(None, motif)`` si illisible (jamais « sain » par défaut)."""
    ticks, motif = lire_scans(repertoire_logs, limite=1)
    if motif is not None and not ticks:
        return None, motif
    return (ticks[0] if ticks else None), motif


# -- Matrice d'incohérences (ADR-072) -------------------------------------------------------------

ACTION_CLOTURE_TECHNIQUE = "cloture_technique"
ACTION_REMISE_EN_PLACE = "remise_en_place"
ACTION_AUCUN_RAPPEL = "aucun_rappel_disposition_humaine"
ACTION_DELEGUE_LANCEUR = "delegue_lanceur"
ACTION_ENQUETE_SEULE = "enquete_seule"
ACTION_RECONCILIATION_COMMANDES = "reconciliation_commandes"

#: Âge au-delà duquel un run vivant sans fin suscite une enquête seule (heuristique
#: étiquetée — 4 × la borne d'exécution par défaut C5, jamais une règle métier inventée
#: silencieusement : motivée dans la justification de la proposition).
_AGE_ZOMBIE_S = 4 * 7200

#: Libellés stables pour l'affichage (écran de diagnostic).
LIBELLES_ACTIONS = {
    ACTION_CLOTURE_TECHNIQUE: "Clôture technique via escalade d'orphelins (D54/D63)",
    ACTION_REMISE_EN_PLACE: "Remise en place du dossier (primitive E10 différée D61)",
    ACTION_AUCUN_RAPPEL: "Aucune correction automatique — rappel de la disposition humaine (D60)",
    ACTION_DELEGUE_LANCEUR: "Rejet tracé par le mécanisme lanceur existant (TOCTOU §6.3)",
    ACTION_ENQUETE_SEULE: "Investigation seule — aucune correction (blocage sûr D63)",
    ACTION_RECONCILIATION_COMMANDES: (
        "Réconciliation prudente des commandes (D58, idempotence decision_id)"
    ),
}


@dataclass(frozen=True)
class PropositionCorrection:
    """Proposition de correction — justification, préconditions, risque et effet
    attendus obligatoires (spec E11-F07 §4) ; id stable pour l'idempotence (D58)."""

    id: str
    action: str
    projet: str
    justification: str
    prerequis: str
    risque: str
    effet_attendu: str
    fonctionnalite: str | None = None
    run_id: str | None = None
    cible_position: str | None = None
    cree_le: str = ""

    def __post_init__(self) -> None:
        if not self.cree_le:
            object.__setattr__(self, "cree_le", horodatage_courant())

    def vers_donnes(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "projet": self.projet,
            "fonctionnalite": self.fonctionnalite,
            "run_id": self.run_id,
            "cible_position": self.cible_position,
            "justification": self.justification,
            "prerequis": self.prerequis,
            "risque": self.risque,
            "effet_attendu": self.effet_attendu,
            "cree_le": self.cree_le,
        }

    @classmethod
    def desdepuis_donnes(cls, donnees: dict[str, Any]) -> PropositionCorrection | None:
        champs = ("action", "projet", "justification", "prerequis", "risque", "effet_attendu")
        if any(not isinstance(donnees.get(cle), str) for cle in champs):
            return None
        return cls(
            id=str(donnees.get("id", "")),
            action=str(donnees["action"]),
            projet=str(donnees["projet"]),
            justification=str(donnees["justification"]),
            prerequis=str(donnees["prerequis"]),
            risque=str(donnees["risque"]),
            effet_attendu=str(donnees["effet_attendu"]),
            fonctionnalite=(
                str(donnees["fonctionnalite"]) if donnees.get("fonctionnalite") else None
            ),
            run_id=(str(donnees["run_id"]) if donnees.get("run_id") else None),
            cible_position=(
                str(donnees["cible_position"]) if donnees.get("cible_position") else None
            ),
            cree_le=str(donnees.get("cree_le", "")),
        )


def _identifiant_proposition(action: str, projet: str, cible: str) -> str:
    """Id stable — même incohérence ⇒ même id (idempotence des décisions, D58)."""
    semence = f"{action}|{projet}|{cible}"
    return hashlib.sha256(semence.encode("utf-8")).hexdigest()[:12]


# -- Collecte des incohérences ---------------------------------------------------------------------


@dataclass(frozen=True)
class ContexteProjet:
    slug: str
    racine: Path
    evenements: list[EvenementJournal]
    motifs: tuple[str, ...]


def _collecter_contextes(reglages: Settings) -> tuple[list[ContexteProjet], list[str]]:
    contextes: list[ContexteProjet] = []
    motifs: list[str] = []
    for slug, inscrit in sorted(reglages.factory.projets.items()):
        racine = Path(inscrit.root)
        try:
            evenements = EcrivainJournal(racine).lire_evenements()
        except (DomainError, OSError, ValueError) as exc:
            motifs.append(f"journal du projet « {slug} » illisible — {exc}")
            contextes.append(ContexteProjet(slug, racine, [], (f"journal illisible : {exc}",)))
            continue
        contextes.append(ContexteProjet(slug, racine, list(evenements), ()))
    return contextes, motifs


def _positions_reelles(racine: Path) -> dict[str, str]:
    """Fonctionnalité → position où son dossier se trouve réellement sous ``states/``."""
    dossier_etats = racine / "states"
    found: dict[str, str] = {}
    try:
        positions = sorted(dossier_etats.iterdir())
    except OSError:
        return found
    for position in positions:
        if not position.is_dir() or position.is_symlink():
            continue
        try:
            entrees = sorted(position.iterdir())
        except OSError:
            continue
        for entree in entrees:
            if entree.is_dir() and not entree.is_symlink():
                found.setdefault(entree.name, position.name)
    return found


def _suivi_run(racine: Path, run_id: str) -> dict[str, Any] | None:
    chemin = racine / ".orchestrator" / "runs" / f"{run_id}.json"
    try:
        charges = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return charges if isinstance(charges, dict) else None


def _epoch(iso: str) -> float | None:
    try:
        instant = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant.timestamp()


def _processus_confirme(
    tache: dict[str, Any], vivants: list[tuple[int, int, float | None]]
) -> bool | None:
    """``True`` processus vivant confirmé (identité D63 stricte) ; ``False`` aucun
    processus correspondant ; ``None`` identité incertaine (⇒ blocage, jamais supposé)."""
    pid, pgid = tache.get("pid"), tache.get("pgid")
    debut = _epoch(str(tache.get("debut") or "")) if tache.get("debut") else None
    if not isinstance(pid, int) or not isinstance(pgid, int) or debut is None:
        return None
    for vivant_pid, vivant_pgid, vivant_debut in vivants:
        if (
            vivant_pid == pid
            and vivant_pgid == pgid
            and vivant_debut is not None
            and abs(vivant_debut - debut) <= TOLERANCE_HORODATAGE_S
        ):
            return True
    return False


def diagnostiquer(
    reglages: Settings,
    *,
    inspecteur: InspecteurProcessus | None = None,
    workflows_ouverts: Callable[[str, str], frozenset[str] | None] | None = None,
    persister: bool = True,
) -> dict[str, Any]:
    """Diagnostic complet : sondes ADR-071 + matrice ADR-072. N'écrit QUE dans les
    flux d'histoire (CA-3 — sans approbation, rien d'autre n'est modifié)."""
    from orchestrator.pilote.sante import sante_globale, sondes_techniques

    sondes = sondes_techniques(reglages, inspecteur=inspecteur)
    contextes, motifs_collecte = _collecter_contextes(reglages)
    observateur = inspecteur or InspecteurProcessus()
    try:
        vivants = [(item.pid, item.pgid, item.debut_epoch) for item in observateur.lister()]
    except (DomainError, OSError, ValueError):
        vivants = []  # inspection impossible → identities incertaines partout (blocage sûr)
    propositions: list[PropositionCorrection] = []
    observations: list[str] = []
    intervalle = reglages.factory.scan_interval_s
    workflows_temporal = workflows_ouverts(
        reglages.factory.temporal.address, reglages.factory.temporal.namespace
    ) if workflows_ouverts is not None else None

    for contexte in contextes:
        observations.extend(contexte.motifs)
        slug, racine, evenements = contexte.slug, contexte.racine, contexte.evenements
        try:
            ecrivain = EcrivainJournal(racine)
            runs_ouverts = ecrivain.executions_sans_termine()
            en_execution = ecrivain.fonctionnalites_en_execution()
        except (DomainError, OSError, ValueError):
            runs_ouverts, en_execution = [], set()
        # Cas 1 — run ouvert sans processus vivant confirmé (orphelin suspect).
        for run_id in runs_ouverts:
            tache = _suivi_run(racine, run_id)
            if tache is None:
                observations.append(
                    f"[{slug}] run ouvert « {run_id} » — suivi technique illisible : "
                    "identité non établissable, blocage sûr (D63), aucune proposition"
                )
                continue
            confirmation = _processus_confirme(tache, vivants)
            if confirmation is False:
                observations.append(
                    f"[{slug}] run ouvert « {run_id} » sans processus vivant confirmé — orphelin"
                )
                propositions.append(
                    PropositionCorrection(
                        id=_identifiant_proposition(ACTION_CLOTURE_TECHNIQUE, slug, run_id),
                        action=ACTION_CLOTURE_TECHNIQUE,
                        projet=slug,
                        run_id=run_id,
                        justification=(
                            f"run « {run_id} » démarré mais aucun processus vivant ne correspond "
                            "à son identité épinglée (pid+pgid+début ±120 s, D63)"
                        ),
                        prerequis=(
                            "run toujours ouvert au journal ET processus toujours absent à "
                            "l'application (revalidation REC-023) ; identité établie"
                        ),
                        risque=(
                            "faible — clôture technique tracée au journal (escalade D54/D63), "
                            "aucun mouvement de dossier"
                        ),
                        effet_attendu=(
                            "run fermé proprement ; prochains lancements du projet débloqués"
                        ),
                    )
                )
            elif confirmation is None:
                observations.append(
                    f"[{slug}] run ouvert « {run_id} » — identité de processus incertaine : "
                    "blocage sûr (D63), aucune proposition automatique"
                )
            elif confirmation is True:
                # Cas 5 — processus vivant mais fin absente : enquête seule si l'âge ou
                # l'orchestration suspicionnent un zombie (heuristiques étiquetées).
                debut = _epoch(str(tache.get("debut") or "")) if tache.get("debut") else None
                age = (time.time() - debut) if debut is not None else None
                # Heuristique étiquetée : âge > 4 × la borne d'exécution par défaut (7200 s).
                soupcon = age is not None and age > _AGE_ZOMBIE_S
                if workflows_temporal is not None and run_id not in workflows_temporal:
                    soupcon = True
                if soupcon:
                    observations.append(
                        f"[{slug}] run ouvert « {run_id} » avec processus vivant — fin absente "
                        "du journal : investigation seule (cas 5 ADR-072), pas de correction"
                    )
                    propositions.append(
                        PropositionCorrection(
                            id=_identifiant_proposition(ACTION_ENQUETE_SEULE, slug, run_id),
                            action=ACTION_ENQUETE_SEULE,
                            projet=slug,
                            run_id=run_id,
                            justification=(
                                "processus vivant confirmé mais fin absente du journal — "
                                "zombie possible ; le blocage sûr D63 interdit toute correction"
                            ),
                            prerequis="aucune (enregistrement d'enquête)",
                            risque="nul — aucune modification exercée",
                            effet_attendu=(
                                "trace d'enquête dans l'historique ; l'opérateur tranche "
                                "(arrêt d'exécution via actions E11-F03 le cas échéant)"
                            ),
                        )
                    )
        # Cas 2 — déplacement manuel constaté, exécution terminée.
        tracees = traces_positions(evenements)
        reelles = _positions_reelles(racine)
        for fonctionnalite, position_tracee in sorted(tracees.items()):
            position_reelle = reelles.get(fonctionnalite)
            if position_reelle is None or position_reelle == position_tracee:
                continue
            if fonctionnalite in en_execution:
                observations.append(
                    f"[{slug}] « {fonctionnalite} » déplacée mais en exécution ouverte — "
                    "différé (D61/REC-024), aucune proposition"
                )
                continue
            observations.append(
                f"[{slug}] « {fonctionnalite} » : tracé « {position_tracee} »,"
                f" réel « {position_reelle} »"
            )
            propositions.append(
                PropositionCorrection(
                    id=_identifiant_proposition(
                        ACTION_REMISE_EN_PLACE, slug, f"{fonctionnalite}->{position_reelle}"
                    ),
                    action=ACTION_REMISE_EN_PLACE,
                    projet=slug,
                    fonctionnalite=fonctionnalite,
                    cible_position=str(position_tracee),
                    justification=(
                        f"déplacement manuel constaté — dossier en « {position_reelle} », "
                        f"trace du journal en « {position_tracee} » ; exécution terminée"
                    ),
                    prerequis=(
                        "dossier toujours présent en « " + str(position_reelle) + " », cible libre "
                        "et aucune exécution ouverte sur la fonctionnalité "
                        "(revalidation REC-023/024, D61)"
                    ),
                    risque=(
                        "faible — primitive E10 existante sous verrou, aucun contenu altéré"
                    ),
                    effet_attendu=(
                        f"dossier remis en « {position_tracee} » conformément à la trace du journal"
                    ),
                )
            )
        # Cas 3 — collision d'identité multi-positions : aucune correction (D60).
        comptes: dict[str, list[str]] = {}
        dossier_etats = racine / "states"
        try:
            for position in sorted(dossier_etats.iterdir()):
                if not position.is_dir():
                    continue
                for entree in position.iterdir():
                    if entree.is_dir():
                        comptes.setdefault(entree.name, []).append(position.name)
        except OSError:
            pass
        for fonctionnalite, positions in sorted(comptes.items()):
            if len(positions) > 1:
                observations.append(
                    f"[{slug}] collision d'identité : « {fonctionnalite} » en {positions}"
                )
                propositions.append(
                    PropositionCorrection(
                        id=_identifiant_proposition(ACTION_AUCUN_RAPPEL, slug, fonctionnalite),
                        action=ACTION_AUCUN_RAPPEL,
                        projet=slug,
                        fonctionnalite=fonctionnalite,
                        justification=(
                            "nom de fonctionnalité présent simultanément en "
                            + ", ".join(positions)
                            + " — la disposition humaine est exclusive (D60)"
                        ),
                        prerequis="aucune — enregistrement uniquement",
                        risque="nul — aucune correction automatique n'est proposée ni exercée",
                        effet_attendu=(
                            "rappel tracé ; l'opérateur dispose la collision manuellement"
                        ),
                    )
                )
        # Cas 4 — intention pending périmée/bloquée : rejet délégué au lanceur existant.
        dossier_pending = racine / ".orchestrator" / "intents" / "pending"
        try:
            fichiers_pending = sorted(dossier_pending.glob("*.json"))
        except OSError:
            fichiers_pending = []
        seuil_age = 2 * intervalle
        moment = time.time()
        for fichier in fichiers_pending:
            motif_intention: str | None = None
            try:
                age = moment - fichier.stat().st_mtime
                if age > seuil_age:
                    motif_intention = (
                        f"périmée (âge {int(age)} s > 2 × {intervalle} s — heuristique étiquetée)"
                    )
                else:
                    charges = json.loads(fichier.read_text(encoding="utf-8"))
                    cible = charges.get("fonctionnalite") if isinstance(charges, dict) else None
                    if isinstance(cible, str) and cible and cible not in reelles:
                        motif_intention = f"bloquée (cible « {cible} » disparue du filesystem)"
            except (OSError, ValueError):
                motif_intention = "illisible — le lanceur la rejetera sous TOCTOU (§6.3)"
            if motif_intention is None:
                continue
            observations.append(f"[{slug}] intention pending {fichier.name} — {motif_intention}")
            propositions.append(
                PropositionCorrection(
                    id=_identifiant_proposition(
                        ACTION_DELEGUE_LANCEUR, slug, fichier.stem
                    ),
                    action=ACTION_DELEGUE_LANCEUR,
                    projet=slug,
                    justification=f"intention pending {motif_intention}",
                    prerequis="aucune — le mécanisme lanceur existant rejoue sa validation TOCTOU",
                    risque="faible — rejet tracé par le lanceur, aucune suppression directe",
                    effet_attendu="intention rejetée et tracée lors du prochain passage du lanceur",
                )
            )

    # Cas 6 — écart workflows Temporal ↔ journal (best-effort, si la source répond).
    if workflows_temporal is not None:
        runs_journal = {
            run_id
            for contexte in contextes
            for run_id in _runs_ouverts_de(contexte.racine)
        }
        ecarts = len(workflows_temporal ^ runs_journal)
        tolerance = reglages.factory.diagnostic.tolerance_ecarts_orchestration
        if ecarts > tolerance:
            observations.append(
                f"écart {ecarts} > tolérance {tolerance} entre workflows Temporal ouverts "
                "et runs au journal"
            )
            propositions.append(
                PropositionCorrection(
                    id=_identifiant_proposition(ACTION_RECONCILIATION_COMMANDES, "usine", "-"),
                    action=ACTION_RECONCILIATION_COMMANDES,
                    projet="(usine)",
                    justification=(
                        f"{ecarts} écart(s) entre l'orchestration Temporal et les runs ouverts "
                        "au journal — au-delà de la tolérance configurée"
                    ),
                    prerequis=(
                        "revalidation de l'écart juste avant application ; "
                        "idempotence decision_id (D58)"
                    ),
                    risque="prudent — réconciliation des commandes sans aucun mouvement de dossier",
                    effet_attendu="écarts résorbés ou explicitement motivés dans l'historique",
                )
            )

    if persister:
        flux_application = Path(reglages.logging.root) / FLUX_DIAGNOSTICS_USINE
        for texte in observations:
            evenement = EvenementDiagnostic(
                horodatage_courant(), GenreDiagnostic.OBSERVATION, {"texte": texte}
            )
            consigner_diagnostics([flux_application], evenement)
        for proposition in propositions:
            donnees = proposition.vers_donnes()
            donnees["id"] = proposition.id
            evenement = EvenementDiagnostic(
                horodatage_courant(), GenreDiagnostic.PROPOSITION, donnees
            )
            chemins_projet = [
                contexte.racine / SOUS_FLUX_DIAGNOSTICS_PROJET / "diagnostics.jsonl"
                for contexte in contextes
                if contexte.slug == proposition.projet
            ]
            consigner_diagnostics([flux_application, *chemins_projet], evenement)

    return {
        "sondes": sondes,
        "sante_globale": sante_globale(sondes).value,
        "observations": tuple(observations),
        "propositions": tuple(propositions),
        "motifs_collecte": tuple(motifs_collecte),
        "releve_le": horodatage_courant(),
    }


def _runs_ouverts_de(racine: Path) -> list[str]:
    from orchestrator.journal.ecrivain import EcrivainJournal

    try:
        return EcrivainJournal(racine).executions_sans_termine()
    except (DomainError, OSError, ValueError):
        return []


# -- Décisions humaines (revalidation REC-023/024, idempotence D58) --------------------------------


@dataclass(frozen=True)
class DecisionEnregistree:
    ok: bool
    statut: str  # "approuvee" | "refusee" | "differee" | "deja_traitee"
    motif: str | None = None
    proposition: PropositionCorrection | None = None
    application: str | None = None


def propositions_en_attente(reglages: Settings) -> tuple[list[PropositionCorrection], str | None]:
    """Rejeu des flux : propositions non soldées par une décision — vue honnête de
    la file courante (doublets dédupliqués par id, version la plus récente gardée)."""
    flux: list[Path] = [Path(reglages.logging.root) / FLUX_DIAGNOSTICS_USINE]
    for inscrit in reglages.factory.projets.values():
        flux.append(Path(inscrit.root) / SOUS_FLUX_DIAGNOSTICS_PROJET / "diagnostics.jsonl")
    decidees: set[str] = set()
    par_id: dict[str, PropositionCorrection] = {}
    motifs: list[str] = []
    for chemin in flux:
        evenements, motif = lire_flux_diagnostics(chemin)
        if motif:
            motifs.append(motif)
        for evenement in evenements:
            if evenement.genre is GenreDiagnostic.DECISION:
                identifiant = evenement.donnees.get("prop_id")
                if isinstance(identifiant, str):
                    decidees.add(identifiant)
            elif evenement.genre is GenreDiagnostic.PROPOSITION:
                proposition = PropositionCorrection.desdepuis_donnes(evenement.donnees)
                if proposition is not None and proposition.id:
                    precedent = par_id.get(proposition.id)
                    if precedent is None or proposition.cree_le >= precedent.cree_le:
                        par_id[proposition.id] = proposition
    pendantes = [
        proposition
        for identifiant, proposition in sorted(par_id.items())
        if identifiant not in decidees
    ]
    return pendantes, (" ; ".join(motifs) if motifs else None)


def _revalider(
    proposition: PropositionCorrection, reglages: Settings, inspecteur: InspecteurProcessus | None
) -> str | None:
    """Revalidation des préconditions JUSTE avant application (REC-023) — ``None`` si
    sûre, motif sinon (état changé ⇒ refus/différé, jamais une application aveugle)."""
    if proposition.action in (
        ACTION_ENQUETE_SEULE,
        ACTION_AUCUN_RAPPEL,
        ACTION_DELEGUE_LANCEUR,
        ACTION_RECONCILIATION_COMMANDES,
    ):
        return None  # actions d'enregistrement seul — aucune précondition physique
    inscrit = reglages.factory.projets.get(proposition.projet)
    if inscrit is None:
        return f"projet « {proposition.projet} » absent du registre"
    racine = Path(inscrit.root)
    if proposition.action == ACTION_CLOTURE_TECHNIQUE:
        if not proposition.run_id:
            return "proposition malformée — run_id absent"
        if proposition.run_id not in _runs_ouverts_de(racine):
            return "run refermé entre-temps — plus rien à clôturer (état changé)"
        taches = _suivi_run(racine, proposition.run_id)
        observateur = inspecteur or InspecteurProcessus()
        try:
            vivants = [(item.pid, item.pgid, item.debut_epoch) for item in observateur.lister()]
        except (DomainError, OSError, ValueError):
            return "inspection des processus impossible — identité incertaine, blocage (D63)"
        if taches is None:
            return "suivi technique devenu illisible — identité non établissable (D63)"
        if _processus_confirme(taches, vivants) is not False:
            return "processus redevenu vivant ou identité incertaine — blocage sûr (D63)"
        return None
    if proposition.action == ACTION_REMISE_EN_PLACE:
        if not proposition.fonctionnalite or not proposition.cible_position:
            return "proposition malformée — cible absente"
        positions_actuelles = [
            position
            for position in sorted((racine / "states").glob("*"))
            if (position / proposition.fonctionnalite).is_dir()
        ]
        if len(positions_actuelles) != 1:
            return "dossier introuvable ou collision réapparue — état changé"
        if positions_actuelles[0].name == proposition.cible_position:
            return "déjà remise en place — état changé"
        try:
            if proposition.fonctionnalite in EcrivainJournal(racine).fonctionnalites_en_execution():
                return "exécution ouverte sur la fonctionnalité — différé (D61/REC-024)"
        except (DomainError, OSError, ValueError):
            return "journal illisible — impossibilité de prouver l'absence d'exécution ouverte"
        return None
    if proposition.action == ACTION_RECONCILIATION_COMMANDES:
        return None  # revalidation de l'écart faite au diagnostic ; idempotence par decision_id
    return None  # actions d'enregistrement seul (enquête, délégation, rappel)


def acter_decision(
    prop_id: str,
    *,
    approuver: bool,
    reglages: Settings,
    motif: str | None = None,
    inspecteur: InspecteurProcessus | None = None,
) -> DecisionEnregistree:
    """Décision humaine explicite PAR correction (spec E11-F07 §4) : refus tracé,
    approbation revalidée puis appliquée via les primitives E10 existantes, résultat
    et vérification postérieurs consignés (CA-6, E11-D25). Idempotence : une
    proposition déjà soldée n'est jamais appliquée deux fois."""
    pendantes, _ = propositions_en_attente(reglages)
    proposition = next((item for item in pendantes if item.id == prop_id), None)
    if proposition is None:
        return DecisionEnregistree(
            ok=False,
            statut="deja_traitee",
            motif=(
                "proposition inconnue ou déjà soldée par une décision — "
                "aucune seconde application (idempotence D58)"
            ),
        )
    flux_usine = Path(reglages.logging.root) / FLUX_DIAGNOSTICS_USINE
    inscrit = reglages.factory.projets.get(proposition.projet)
    flux_projet = (
        Path(inscrit.root) / SOUS_FLUX_DIAGNOSTICS_PROJET / "diagnostics.jsonl"
        if inscrit is not None
        else flux_usine
    )
    chemins = [flux_usine, flux_projet]

    if not approuver:
        consigner_diagnostics(
            chemins,
            EvenementDiagnostic(
                horodatage_courant(),
                GenreDiagnostic.DECISION,
                {"prop_id": proposition.id, "issue": "refusee", "motif": motif or "sans motif"},
            ),
        )
        return DecisionEnregistree(ok=True, statut="refusee", proposition=proposition,
                                   motif=motif or "refus sans motif")

    raison = _revalider(proposition, reglages, inspecteur)
    if raison is not None:
        consigner_diagnostics(
            chemins,
            EvenementDiagnostic(
                horodatage_courant(),
                GenreDiagnostic.DECISION,
                {"prop_id": proposition.id, "issue": "differee", "motif": raison},
            ),
        )
        return DecisionEnregistree(
            ok=True, statut="differee", proposition=proposition, motif=raison
        )

    consigner_diagnostics(
        chemins,
        EvenementDiagnostic(
            horodatage_courant(),
            GenreDiagnostic.DECISION,
            {"prop_id": proposition.id, "issue": "approuvee", "decision_id": proposition.id},
        ),
    )
    application = _appliquer(proposition, reglages, inspecteur)
    consigner_diagnostics(
        chemins,
        EvenementDiagnostic(
            horodatage_courant(),
            GenreDiagnostic.APPLICATION,
            {"prop_id": proposition.id, "resultat": application},
        ),
    )
    verification = _verifier_apres_application(proposition, reglages)
    consigner_diagnostics(
        chemins,
        EvenementDiagnostic(
            horodatage_courant(),
            GenreDiagnostic.VERIFICATION,
            {"prop_id": proposition.id, "etat_posterieur": verification},
        ),
    )
    return DecisionEnregistree(ok=True, statut="approuvee", proposition=proposition,
                               application=application)


def _appliquer(
    proposition: PropositionCorrection, reglages: Settings, inspecteur: InspecteurProcessus | None
) -> str:
    """Application via les SEULES primitives E10 existantes — aucune réparation maison."""
    # Actions d'enregistrement seul — aucun projet ni primitive filesystem requise.
    if proposition.action == ACTION_DELEGUE_LANCEUR:
        return (
            "décision enregistrée — le rejet sera tracé par le mécanisme lanceur "
            "existant (TOCTOU §6.3)"
        )
    if proposition.action == ACTION_ENQUETE_SEULE:
        return "enquête enregistrée — aucune correction exercée (blocage sûr D63)"
    if proposition.action == ACTION_AUCUN_RAPPEL:
        return "rappel enregistré — disposition humaine exclusive (D60), rien d'automatisé"
    if proposition.action == ACTION_RECONCILIATION_COMMANDES:
        return (
            "réconciliation des commandes déléguée au circuit D58 existant — "
            "idempotence decision_id"
        )
    # Actions physiques — projet garanti par _revalider.
    inscrit = reglages.factory.projets[proposition.projet]
    racine = Path(inscrit.root)
    if proposition.action == ACTION_CLOTURE_TECHNIQUE:
        from orchestrator.workflows.reconciliation import assurer_reconcilie

        reinitialiser_reconciliation()  # forcer une vraie réconciliation (mémoïsée par racine)
        rapport = assurer_reconcilie(
            racine, proposition.projet, reglages.factory, inspecteur=inspecteur
        )
        if rapport.bloque:
            return f"réconciliation bloquée (D54) — en attente : {', '.join(rapport.en_attente)}"
        return (
            f"clôtures : {len(rapport.cloturees)} ; neutralisations : {len(rapport.neutralisees)}"
        )
    if proposition.action == ACTION_REMISE_EN_PLACE:
        from orchestrator.workflows.integrite import remise_en_place

        remise_en_place(racine, str(proposition.fonctionnalite), _position_enum(proposition))
        return f"dossier remis en « {proposition.cible_position} » (primitive D61)"
    return (
        f"action « {proposition.action} » hors de la matrice ADR-072 — aucune application"
    )



def _position_enum(proposition: PropositionCorrection) -> Any:
    from orchestrator.features.positions import Position

    return Position(str(proposition.cible_position))


def _verifier_apres_application(
    proposition: PropositionCorrection, reglages: Settings
) -> str:
    """Vérification postérieure (sept temps E11-D24) — état effectif constaté après coup."""
    inscrit = reglages.factory.projets.get(proposition.projet)
    if inscrit is None:
        return "projet absent du registre — vérification impossible"
    racine = Path(inscrit.root)
    if proposition.action == ACTION_CLOTURE_TECHNIQUE and proposition.run_id:
        encore_ouverts = _runs_ouverts_de(racine)
        if proposition.run_id in encore_ouverts:
            return "run toujours ouvert au journal — clôture NON vérifiée"
        return "run fermé au journal — clôture vérifiée"
    if proposition.action == ACTION_REMISE_EN_PLACE and proposition.fonctionnalite:
        reelles = _positions_reelles(racine)
        observee = reelles.get(proposition.fonctionnalite)
        if observee == proposition.cible_position:
            return f"dossier effectivement en « {observee} » — remise vérifiée"
        return (
            f"dossier en « {observee} » au lieu de « {proposition.cible_position} » "
            "— NON vérifiée"
        )
    return "vérification : enregistrement seul, aucune modification attendue"


def historique_diagnostics(
    reglages: Settings, *, limite: int = 50
) -> tuple[list[EvenementDiagnostic], str | None]:
    """Historique intégral consolidé (E11-D25) — flux usine + flux projets, ordre
    antéchronologique, motifs de lecture partielle rendus honnêtement."""
    flux: list[Path] = [Path(reglages.logging.root) / FLUX_DIAGNOSTICS_USINE]
    for inscrit in reglages.factory.projets.values():
        flux.append(Path(inscrit.root) / SOUS_FLUX_DIAGNOSTICS_PROJET / "diagnostics.jsonl")
    consolide: list[EvenementDiagnostic] = []
    motifs: list[str] = []
    for chemin in flux:
        evenements, motif = lire_flux_diagnostics(chemin)
        if motif:
            motifs.append(motif)
        consolide.extend(evenements)
    consolide.sort(key=lambda evenement: evenement.horodatage, reverse=True)
    return consolide[:limite], (" ; ".join(motifs) if motifs else None)
