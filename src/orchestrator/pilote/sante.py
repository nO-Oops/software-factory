"""E11 — Pilotage opérationnel : sondes de santé des composants (lot E11-F07).

Contrat ADR-071 (arbitrage E11-ARB-07) : six sondes courtes — Temporal, Goose,
scanner, exécutions, filesystem, orchestration — chacune avec sa preuve de « sain » ;
toute vérification impossible vaut ``inconnu``/``indisponible``, **jamais** ``sain``
(glossaire E11 ; contrainte d'intégration n°7 : une erreur de lecture n'est jamais
traitée comme saine). Cache TTL ≈ 5 s reconstructible ; sondes déclenchables à la
demande (E11-D22). Santé technique et état métier restent deux dimensions distinctes
(§4.1 du cadrage) — rien ici ne touche au positionnement filesystem autoritaire.

Chaque sonde expose une couture d'injection (préfixe ``_``) pour les tests Tier 1 :
aucun binaire Goose réel, aucun serveur Temporal réel, aucun signal OS réel n'est
invqué par la suite de tests.
"""

from __future__ import annotations

import re
import shutil
import socket
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from orchestrator.config import Settings
from orchestrator.errors import DomainError
from orchestrator.journal.evenements import horodatage_courant
from orchestrator.workflows.reconciliation import TOLERANCE_HORODATAGE_S, InspecteurProcessus


#: États de santé du glossaire E11 — contrat minimal ADR-071.
class EtatSante(StrEnum):
    SAIN = "sain"
    DEGRADE = "dégradé"
    INDISPONIBLE = "indisponible"
    INCONNU = "inconnu"


#: Gravité croissante — la santé globale est l'état le plus grave relevé (§4.1).
#: ``inconnu`` prime sur ``dégradé`` : on ne sait rien ≠ on sait que ça va moins bien.
_GRAVITE: dict[EtatSante, int] = {
    EtatSante.SAIN: 0,
    EtatSante.DEGRADE: 1,
    EtatSante.INCONNU: 2,
    EtatSante.INDISPONIBLE: 3,
}

#: TTL du cache des sondes (ADR-071 — « mises en cache quelques secondes,
#: reconstructible »). Le cache ne conserve jamais d'effet de bord : Purger() suffit.
TTL_CACHE_S = 5.0

#: Plancher de version Goose (D38) — repris de l'exécuteur réel pour rester aligné.
_PLANCHER_GOOSE = "1.57.0"

_MOTIF_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class SondeResultat:
    """Relevé d'une sonde — preuve de « sain » ou motif honnête d'autre chose."""

    composant: str
    etat: EtatSante
    preuve: str | None = None
    motif: str | None = None
    releve_le: str = ""

    def __post_init__(self) -> None:
        if not self.releve_le:
            object.__setattr__(self, "releve_le", horodatage_courant())


def vider_cache_sondes() -> None:
    """Purge le cache des sondes — elles sont reconstructibles à la demande (D22)."""
    _CACHE_SONDES.clear()


_CACHE_SONDES: dict[str, tuple[float, SondeResultat]] = {}


def _sonde_memoire(cle: str, produire: Callable[[], SondeResultat]) -> SondeResultat:
    maintenant = time.monotonic()
    entree = _CACHE_SONDES.get(cle)
    if entree is not None and maintenant - entree[0] < TTL_CACHE_S:
        return entree[1]
    resultat = produire()
    _CACHE_SONDES[cle] = (maintenant, resultat)
    return resultat


# -- Coutures d'injection (tests Tier 1) -------------------------------------------------------


def _ping_temporal(adresse: str, delai_s: float) -> tuple[bool, str]:
    """Handshake gRPC borné — variante légère : connexion TCP au port annoncé avec
    le délai configuré (``diagnostic.delai_sonde_temporal_s``). Un handshake réussi
    vaut preuve de joignabilité ; toute exception vaut indisponibilité motivée."""
    hote, _, port = adresse.rpartition(":")
    if not hote or not port.isdigit():
        return False, f"adresse Temporal malformée : « {adresse} »"
    try:
        with socket.create_connection((hote, int(port)), timeout=delai_s):
            return True, f"connexion établie vers {adresse} (délai ≤ {delai_s} s)"
    except OSError as exc:
        return False, f"connexion à {adresse} impossible — {exc}"


def _version_goose_brute() -> str | None:
    """Sortie de ``goose --version`` — ``None`` si le binaire est absent ou la
    sortie illisible (jamais de version supposée)."""
    executable = shutil.which("goose")
    if executable is None:
        return None
    try:
        termine = subprocess.run(  # noqa: S603 — binaire fixé par PATH, arguments constants
            [executable, "--version"], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if termine.returncode != 0:
        return None
    return (termine.stdout or termine.stderr or "").strip()


def _workflows_ouverts_temporal(adresse: str, namespace: str) -> frozenset[str] | None:
    """Comparaison best-effort workflows ouverts ↔ journal (ADR-071, ligne 6).

    Couture par défaut : requête non effectuée dans ce contexte (``None``) — la sonde
    d'orchestration rend alors ``inconnu`` honnêtement plutôt qu'un écart supposé.
    Le déploiement réel branchera une query Temporal (extensible par ADR)."""
    return None


# -- Les six sondes (ADR-071) -------------------------------------------------------------------


def sonder_temporal(reglages: Settings) -> SondeResultat:
    delai = reglages.factory.diagnostic.delai_sonde_temporal_s
    joignable, detail = _ping_temporal(reglages.factory.temporal.address, float(delai))
    if joignable:
        return SondeResultat("Temporal", EtatSante.SAIN, preuve=detail)
    return SondeResultat("Temporal", EtatSante.INDISPONIBLE, motif=detail)


def sonder_goose() -> SondeResultat:
    brute = _version_goose_brute()
    if brute is None:
        return SondeResultat(
            "Goose",
            EtatSante.INDISPONIBLE,
            motif="binaire introuvable ou « goose --version » inexploitable (D38)",
        )
    correspondance = _MOTIF_VERSION.search(brute)
    if correspondance is None:
        return SondeResultat(
            "Goose", EtatSante.INCONNU, motif=f"version illisible : « {brute[:60]} »"
        )
    effective = tuple(int(partie) for partie in correspondance.groups())
    plancher = tuple(int(partie) for partie in _PLANCHER_GOOSE.split("."))
    if effective >= plancher:
        return SondeResultat(
            "Goose", EtatSante.SAIN, preuve=f"goose {brute[:40]} ≥ plancher {_PLANCHER_GOOSE}"
        )
    return SondeResultat(
        "Goose",
        EtatSante.DEGRADE,
        motif=f"goose {effective} sous le plancher {_PLANCHER_GOOSE} (D38) — exécutions refusées",
    )


def sonder_scanner(reglages: Settings, *, maintenant: datetime | None = None) -> SondeResultat:
    """Dernier tick historisé (``logs/scans.jsonl``, ADR-073) face à l'échéance
    attendue : récent (< 2 × intervalle) ⇒ sain ; périmé ⇒ dégradé (« donnée périmée »,
    glossaire) ; fichier absent/illisible ⇒ inconnu — jamais sain par défaut."""
    from orchestrator.pilote.diagnostics import lire_dernier_tick_scan

    intervalle = reglages.factory.scan_interval_s
    seuil = 2 * intervalle
    tick, motif = lire_dernier_tick_scan(reglages.logging.root)
    if tick is None:
        return SondeResultat(
            "Scanner",
            EtatSante.INCONNU,
            motif=motif
            or (
                "aucun tick historisé dans logs/scans.jsonl — service arrêté ou "
                "instrumentation absente"
            ),
        )
    age = _age_secondes(tick.horodatage, maintenant)
    precision = f" ({motif})" if motif else ""
    if age is None:
        return SondeResultat("Scanner", EtatSante.INCONNU, motif="horodatage du tick illisible")
    if age <= seuil:
        return SondeResultat(
            "Scanner",
            EtatSante.SAIN,
            preuve=(
                f"dernier tick il y a {int(age)} s (< 2 × {intervalle} s){precision}"
            ),
        )
    return SondeResultat(
        "Scanner",
        EtatSante.DEGRADE,
        motif=(
            f"donnée périmée — dernier tick il y a {int(age)} s ≥ 2 × {intervalle} s "
            f"(cadence périodique probablement interrompue){precision}"
        ),
    )


def _age_secondes(horodatage: str, maintenant: datetime | None) -> float | None:
    try:
        instant = datetime.fromisoformat(horodatage.replace("Z", "+00:00"))
    except ValueError:
        return None
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    reference = maintenant or datetime.now(UTC)
    return (reference - instant).total_seconds()


def sonder_executions(
    reglages: Settings, *, inspecteur: InspecteurProcessus | None = None
) -> SondeResultat:
    """Runs ouverts (journal) confrontés aux processus vivants (D54/D63) — aucun run
    ouvert orphelin/anormal ⇒ sain ; orphelins suspects ⇒ dégradé (la réconciliation
    E11-F07 propose la clôture supervisée) ; journal illisible ⇒ inconnu."""
    from orchestrator.journal.ecrivain import EcrivainJournal

    observateur = inspecteur or InspecteurProcessus()
    # ``debut_epoch`` peut valoir None (lstart illisible) — l'identité n'est alors
    # jamais présumée établie (D63), le processus reste compté comme vivant.
    vivants: list[tuple[int, int, float | None]] = []
    try:
        for processus in observateur.lister():
            vivants.append((processus.pid, processus.pgid, processus.debut_epoch))
    except Exception as exc:  # noqa: BLE001 — inspection impossible → jamais « sain » (§11)
        return SondeResultat(
            "Exécutions", EtatSante.INCONNU, motif=f"inspection des processus impossible — {exc}"
        )
    orphelins: list[str] = []
    ouverts_total = 0
    motifs_lecture: list[str] = []
    for slug, inscrit in sorted(reglages.factory.projets.items()):
        try:
            ecrivain = EcrivainJournal(Path(inscrit.root))
            runs_ouverts = ecrivain.executions_sans_termine()
        except (DomainError, OSError, ValueError) as exc:
            motifs_lecture.append(f"{slug} : {exc}")
            continue
        ouverts_total += len(runs_ouverts)
        for run_id in runs_ouverts:
            tache = _lire_suivi_run(inscrit.root, run_id)
            if tache is None:
                orphelins.append(f"{slug}/{run_id} (suivi technique illisible)")
                continue
            pid = tache.get("pid")
            pgid = tache.get("pgid")
            debut = _epoch_debut(str(tache.get("debut") or ""))
            if not isinstance(pid, int) or not isinstance(pgid, int):
                orphelins.append(f"{slug}/{run_id} (identité de processus non établie)")
                continue
            # Identité stricte (D63) : pid + pgid concordants ET dates de début
            # connues des deux côtés, à ±TOLERANCE_HORODATAGE_S près. Une identité
            # incertaine n'est jamais présumée établie.
            confirme = debut is not None and any(
                vivant_pid == pid
                and vivant_pgid == pgid
                and vivant_debut is not None
                and abs(vivant_debut - debut) <= TOLERANCE_HORODATAGE_S
                for vivant_pid, vivant_pgid, vivant_debut in vivants
            )
            if not confirme:
                orphelins.append(f"{slug}/{run_id} (pid {pid} sans processus vivant confirmé)")
    if motifs_lecture and not orphelins and ouverts_total == 0:
        return SondeResultat(
            "Exécutions",
            EtatSante.INCONNU,
            motif="journaux illisibles — " + " ; ".join(motifs_lecture),
        )
    if orphelins:
        return SondeResultat(
            "Exécutions",
            EtatSante.DEGRADE,
            motif=(
                f"{len(orphelins)} run(s) ouvert(s) anormal(aux) : " + " ; ".join(orphelins[:5])
            ),
        )
    return SondeResultat(
        "Exécutions",
        EtatSante.SAIN,
        preuve=(
            f"{ouverts_total} run(s) ouvert(s), chacun adossé à un processus vivant confirmé"
            if ouverts_total
            else "aucun run ouvert"
        ),
    )


def _lire_suivi_run(racine: Path, run_id: str) -> dict[str, object] | None:
    import json

    chemin = Path(racine) / ".orchestrator" / "runs" / f"{run_id}.json"
    try:
        charges = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return charges if isinstance(charges, dict) else None


def _epoch_debut(debut_iso: str) -> float | None:
    try:
        instant = datetime.fromisoformat(debut_iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant.timestamp()


def sonder_filesystem(reglages: Settings) -> SondeResultat:
    """Listing + stat des racines inscrites au registre (lecture seule) — racines
    lisibles ⇒ sain ; collisions signalées ⇒ dégradé ; racine morte ⇒ indisponible."""
    racines: dict[str, Path] = {"projects_root": reglages.storage.projects_root}
    if reglages.storage.recipes_root is not None:
        racines["recipes_root"] = reglages.storage.recipes_root
    vues: dict[Path, str] = {}
    manquantes: list[str] = []
    mortes: list[str] = []
    for nom, chemin in racines.items():
        try:
            next(chemin.iterdir(), None)  # dossier existant mais possiblement vide — lisible
        except FileNotFoundError:
            manquantes.append(nom)
            continue
        except OSError as exc:
            mortes.append(f"{nom} ({exc})")
            continue
        vues.setdefault(chemin.resolve(), nom)
    for slug, inscrit in sorted(reglages.factory.projets.items()):
        chemin = Path(inscrit.root)
        try:
            next(chemin.iterdir(), None)  # dossier vide mais existant — lisible
        except FileNotFoundError:
            manquantes.append(f"projet {slug}")
            continue
        except OSError as exc:
            mortes.append(f"projet {slug} ({exc})")
            continue
        resolu = chemin.resolve()
        if resolu in vues:
            mortes.append(f"collision de racine : projet {slug} partage « {vues[resolu]} »")
        else:
            vues[resolu] = f"projet {slug}"
    if mortes:
        return SondeResultat(
            "Filesystem", EtatSante.DEGRADE, motif=" ; ".join(mortes[:5])
        )
    if manquantes:
        return SondeResultat(
            "Filesystem",
            EtatSante.INDISPONIBLE,
            motif="racine(s) inscrite(s) mais absente(s) : " + ", ".join(manquantes[:5]),
        )
    return SondeResultat(
        "Filesystem", EtatSante.SAIN, preuve=f"{len(vues)} racine(s) lisibles, aucune collision"
    )


def sonder_orchestration(
    reglages: Settings,
    *,
    workflows_ouverts: Callable[[str, str], frozenset[str] | None] | None = None,
) -> SondeResultat:
    """Comparaison best-effort workflows Temporal ouverts ↔ runs ouverts au journal ;
    écarts ≤ ``diagnostic.tolerance_ecarts_orchestration`` ⇒ sain, au-delà ⇒ dégradé
    avec détail. Source injoignable ⇒ inconnu (jamais sain)."""
    requete = workflows_ouverts or _workflows_ouverts_temporal
    adresse = reglages.factory.temporal.address
    namespace = reglages.factory.temporal.namespace
    try:
        ouverts = requete(adresse, namespace)
    except Exception as exc:  # noqa: BLE001 — source injoignable → inconnu, jamais « sain »
        return SondeResultat(
            "Orchestration", EtatSante.INCONNU, motif=f"requête Temporal impossible — {exc}"
        )
    if ouverts is None:
        return SondeResultat(
            "Orchestration",
            EtatSante.INCONNU,
            motif=(
                "requête de workflows ouverts non effectuée dans ce contexte — "
                "comparaison best-effort non disponible"
            ),
        )
    runs_journal = _runs_ouverts_journal(reglages)
    ecarts = len(ouverts ^ set(runs_journal))
    tolerance = reglages.factory.diagnostic.tolerance_ecarts_orchestration
    if ecarts <= tolerance:
        return SondeResultat(
            "Orchestration",
            EtatSante.SAIN,
            preuve=(
                f"{len(ouverts)} workflow(s) Temporal ↔ {len(runs_journal)} run(s) au journal "
                f"(écart {ecarts} ≤ {tolerance})"
            ),
        )
    return SondeResultat(
        "Orchestration",
        EtatSante.DEGRADE,
        motif=(
            f"écart {ecarts} > tolérance {tolerance} entre workflows Temporal ouverts "
            f"({len(ouverts)}) et runs ouverts au journal ({len(runs_journal)})"
        ),
    )


def _runs_ouverts_journal(reglages: Settings) -> list[str]:
    from orchestrator.journal.ecrivain import EcrivainJournal

    runs: list[str] = []
    for _slug, inscrit in sorted(reglages.factory.projets.items()):
        try:
            runs.extend(EcrivainJournal(Path(inscrit.root)).executions_sans_termine())
        except (DomainError, OSError, ValueError):
            continue  # source illisible → contribution neutre (détail côté sonde exécutions)
    return runs


def sondes_techniques(
    reglages: Settings, *, inspecteur: InspecteurProcessus | None = None
) -> list[SondeResultat]:
    """Les six sondes ADR-071 dans l'ordre stable — chaque sonde est isolée : une
    panne interne devient ``inconnu`` motivé, jamais une exception qui casse l'écran."""
    productions: list[tuple[str, Callable[[], SondeResultat]]] = [
        ("Temporal", lambda: _memo("temporal", lambda: sonder_temporal(reglages))),
        ("Goose", lambda: _memo("goose", sonder_goose)),
        ("Scanner", lambda: _memo("scanner", lambda: sonder_scanner(reglages))),
        (
            "Exécutions",
            lambda: _memo("executions", lambda: sonder_executions(reglages, inspecteur=inspecteur)),
        ),
        ("Filesystem", lambda: _memo("filesystem", lambda: sonder_filesystem(reglages))),
        (
            "Orchestration",
            lambda: _memo("orchestration", lambda: sonder_orchestration(reglages)),
        ),
    ]
    resultats: list[SondeResultat] = []
    for _nom, produire in productions:
        try:
            resultats.append(produire())
        except Exception as exc:  # filet ultime — l'écran de santé ne casse jamais
            resultats.append(
                SondeResultat(_nom, EtatSante.INCONNU, motif=f"sonde en panne — {exc}")
            )
    return resultats


def _memo(cle: str, produire: Callable[[], SondeResultat]) -> SondeResultat:
    return _sonde_memoire(cle, produire)


def sante_globale(sondes: list[SondeResultat]) -> EtatSante:
    """État global = plus grave des états composés (règle glossaire/ADR-071)."""
    if not sondes:
        return EtatSante.INCONNU
    return max((sonde.etat for sonde in sondes), key=lambda etat: _GRAVITE[etat])
