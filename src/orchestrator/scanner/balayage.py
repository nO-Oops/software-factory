"""Balayage périodique (E10.4) — détecteur pur (§10/D12).

Le scanner ne mute jamais le filesystem des fonctionnalités : il parcourt, détecte,
consigne les constats persistants (§12/D31) et émet des intentions (C4). Ordre
déterministe en sept passes par projet (D40, conception §6.2) :

1. inventaire de la racine — éléments attendus §9.1/§10 (``states/``,
   ``project.yaml``, ``.orchestrator/`` reconnus — les Recipes vivent désormais au
   stock atelier, D46/ADR-046) ; élément inattendu signalé, jamais supprimé ;
2. listing des dossiers d'étapes → fonctionnalités — validité de nom et jumeaux
   (§4.1/D28, au niveau du répertoire) ;
3. recalcul d'admission des dossiers en ``ready`` (§4.2 — contrat §9.4 strict,
   clés inconnues = refus D7) ; verdicts recalculés jamais stockés (D27) ;
4. cohérence position/graphe — déplacements manuels hors arcs (§11.1), étape
   désactivée occupée → intention ``desactivation_etape`` (§3.5, D21 : le
   consommateur écrit ``position_pre_blocage`` avant tout mouvement) ;
5. détection des suppressions (§11.2 — le journal est la mémoire indépendante, D24) ;
6. détection des reprises autorisées (§8.4 — événements « Reprises »/« Décisions
   humaines » non soldés) ;
7. élection — dossier admis de ``ready``, ordre alphabétique des points de code
   (§5.2), si et seulement si aucune autre fonctionnalité du projet n'occupe une
   étape d'exécution ni ne siège en ``blocked`` (§5.1 et arrêt global §5.3 —
   dérivé du filesystem, aucune lecture d'état Temporal).

Conventions de journal consommées ici (E10.5/E10.8 doivent les respecter) :
- mouvement = événement de catégorie « Déplacements de dossiers » portant en charge
  utile ``source``/``cible`` ; la dernière cible connue donne la position attendue
  (§11.1 — déplacement manuel identifié) ;
- autorisation de débllocage = événement « Reprises » ou « Décisions humaines »
  portant ``autorisation: "deblocage"`` ; soldé par tout événement de mouvement ou
  de transition ultérieur pour la fonctionnalité concernée.

Les constats persistants suivent D31 : consignés une fois, suivis jusqu'à leur
résolution (toute transformation mettant fin au constat — y compris la disparition
de la condition détectée), sans répétition aux ticks. Pas de fenêtre de stabilisation
(§4.2/D27) : l'incomplétude transitoire d'une copie en cours est absorbée par la
revalidation au tick suivant.

Single-flight (D40) : flock non bloquant sur ``.orchestrator/locks/scanner.lock`` —
si le scanner tourne déjà pour un projet, son tick est sauté (« missed tick », sûr
par idempotence §10). Le curseur de journal (``.orchestrator/scanner/curseur.json``)
est un cache recalculable (D40), jamais une vérité concurrente (§11.2).
"""

from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from orchestrator.config import WorkflowResolu
from orchestrator.errors import DomainError, StorageError
from orchestrator.features.admission import FICHIER_CONTRAT, evaluer_admission
from orchestrator.features.contract import FeatureYaml, decharger, verifier_invariants
from orchestrator.features.mouvements import rechercher_dossier
from orchestrator.features.names import detecter_jumeaux, motif_invalidite
from orchestrator.features.positions import (
    DOSSIER_ETATS,
    ETAPES_EXECUTION,
    POSITIONS_ENTREE,
    Position,
    chemin_position,
)
from orchestrator.journal.ecrivain import EcrivainJournal, fonctionnalites_en_execution
from orchestrator.journal.evenements import (
    CategorieJournal,
    EvenementJournal,
    horodatage_courant,
)
from orchestrator.scanner.intentions import (
    Intention,
    NatureIntention,
    emettre,
    nouvelle_intention,
)

_DOSSIER_MACHINE = ".orchestrator"


class VerrouScannerOccupeError(DomainError):
    """Scanner déjà en cours pour ce projet — « missed tick » (single-flight D40)."""


@dataclass(frozen=True)
class Detection:
    """Une détection consignée ce tick — clé de constat D31, fonctionnalité, message."""

    cle: str
    fonctionnalite: str | None
    message: str


@dataclass(frozen=True)
class RapportBalayage:
    """Rapport d'un balayage — constats consignés, intentions créées, résolutions."""

    tick_id: str
    constats: tuple[Detection, ...] = ()  # nouveaux constats D31 (dédupliqués)
    intentions: tuple[Intention, ...] = ()  # C4 — créées (déduplication par couple)
    constats_resolus: tuple[str, ...] = ()  # clés D31 mises fin ce tick


# ---------------------------------------------------------------------------
# Verrou single-flight (D40) et curseur de journal (cache recalculable)
# ---------------------------------------------------------------------------


def _verifier_espace_machine(racine: Path) -> None:
    """Confinement §11.3/E8.1 : l'espace machine n'est jamais traversé par lien."""
    if (racine / _DOSSIER_MACHINE).is_symlink():
        raise StorageError("espace machine traversé par lien symbolique — balayage refusé (§11.3)")


@contextmanager
def verrou_scanner(racine: Path) -> Iterator[None]:
    """Flock non bloquant sur ``.orchestrator/locks/scanner.lock`` (D40).

    Verrou déjà pris → :class:`VerrouScannerOccupeError` : le tick est sauté
    (« missed tick »), sûr par idempotence (§10). Fermeture crash-safe : le noyau
    relâche le verrou à la mort du processus.
    """
    _verifier_espace_machine(racine)
    locks = racine / _DOSSIER_MACHINE / "locks"
    try:
        locks.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StorageError("dossier de verrous non créable") from exc
    chemin = locks / "scanner.lock"
    if chemin.is_symlink():
        raise StorageError("verrou scanner lié par lien symbolique — refusé (§11.3)")
    descripteur = os.open(chemin, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(descripteur, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        os.close(descripteur)
        raise VerrouScannerOccupeError(
            "scanner déjà en cours pour ce projet — missed tick (D40)"
        ) from exc
    try:
        yield
    finally:
        fcntl.flock(descripteur, fcntl.LOCK_UN)
        os.close(descripteur)


def lire_curseur(racine: Path) -> dict[str, object] | None:
    """Curseur de journal — cache recalculable (D40), jamais une vérité concurrente."""
    chemin = racine / _DOSSIER_MACHINE / "scanner" / "curseur.json"
    if not chemin.is_file():
        return None
    try:
        brut = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # cache illisible → recomputation depuis le début (§11.2)
    return brut if isinstance(brut, dict) else None


def _ecrire_curseur(racine: Path, octets: int, tick_id: str) -> None:
    dossier = racine / _DOSSIER_MACHINE / "scanner"
    dossier.mkdir(parents=True, exist_ok=True)
    contenu = json.dumps({"octets": octets, "tick_id": tick_id}, ensure_ascii=False)
    (dossier / "curseur.json").write_text(contenu + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Constats — catégories §12 (ensemble clos, D31 point 5) et écriture
# ---------------------------------------------------------------------------

_PREFIXES_REFUS = (
    "nom-invalide:",
    "jumeaux:",
    "collision-identite:",  # P1-07 — identité en collision entre positions, disposition humaine
    "non-admis:",
    "reprise-etape-desactivee:",  # D55/ADR-055 — reprise non admise, motif au journal
)
_PREFIXES_DEPLACEMENTS = ("deplacement-manuel:",)

#: Constats de la réconciliation au redémarrage (D54/ADR-054) : posés et résolus par
#: la réconciliation elle-même (``workflows/reconciliation.py``) — le balayage ne les
#: résout jamais (la condition n'est pas détectée par le scanner).
PREFIXE_CONSTAT_RECONCILIATION = "reconciliation:"


def _categorie_constat(cle: str) -> CategorieJournal:
    """Catégorie §12 d'un constat — aucune catégorie ni criticité nouvelle (D31)."""
    if cle.startswith(_PREFIXES_REFUS):
        return CategorieJournal.REFUS_ET_MOTIFS
    if cle.startswith(_PREFIXES_DEPLACEMENTS):
        return CategorieJournal.DEPLACEMENTS_DOSSIERS
    return CategorieJournal.ERREURS_TECHNIQUES_FONCTIONNELLES


# ---------------------------------------------------------------------------
# Replay du journal — mémoire indépendante (D24) et conventions ci-dessus
# ---------------------------------------------------------------------------


def _traces_deplacements(journal: list[EvenementJournal]) -> dict[str, Position]:
    """Dernière position connue par fonctionnalité — cible du dernier événement de
    déplacement (« Déplacements de dossiers », charge utile ``source``/``cible``)."""
    traces: dict[str, Position] = {}
    for evenement in journal:  # ordre append-only — la dernière cible l'emporte
        if evenement.categorie is not CategorieJournal.DEPLACEMENTS_DOSSIERS:
            continue
        cible = evenement.donnees.get("cible")
        if evenement.fonctionnalite is None or not isinstance(cible, str):
            continue
        try:
            traces[evenement.fonctionnalite] = Position(cible)
        except ValueError:
            continue  # cible inconnue — trace non exploitable (anomalie d'intégrité)
    return traces


def _deblocages_non_soldes(journal: list[EvenementJournal]) -> set[str]:
    """Fonctionnalités dont l'autorisation de débllocage n'est pas soldée (§8.4 —
    sortie unique de ``blocked`` sous autorisation humaine explicite).

    Convention : événement « Reprises » ou « Décisions humaines » portant
    ``autorisation: "deblocage"`` ; soldé par tout événement de mouvement ou de
    transition ultérieur pour la même fonctionnalité. L'E10.8 (approbation humaine)
    consigne cette autorisation au débllocage.
    """
    autorisations: dict[str, int] = {}
    soldes: dict[str, int] = {}
    for indice, evenement in enumerate(journal):
        nom = evenement.fonctionnalite
        if nom is None:
            continue
        categories = (CategorieJournal.REPRISES, CategorieJournal.DECISIONS_HUMAINES)
        if (
            evenement.categorie in categories
            and evenement.donnees.get("autorisation") == "deblocage"
        ):
            autorisations[nom] = indice
        elif evenement.categorie in (
            CategorieJournal.DEPLACEMENTS_DOSSIERS,
            CategorieJournal.TRANSITIONS,
        ):
            soldes[nom] = indice
    return {nom for nom, indice in autorisations.items() if soldes.get(nom, -1) < indice}


def _lire_contrat(chemin_dossier: Path) -> tuple[FeatureYaml | None, str | None]:
    """Lecture de ``feature.yaml`` — ``(document, motif d'échec de lecture)``.

    Lecture stricte §9.4/D7 : YAML invalide et clés inconnues sont des motifs
    journalisables, jamais des exceptions propagées (miroir de l'admission §4.2).
    """
    chemin = chemin_dossier / FICHIER_CONTRAT
    if not chemin.is_file():
        return None, None  # absent — l'admission (§4.2) et les invariants tranchent
    try:
        texte = chemin.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None, "illisible"
    try:
        return decharger(texte), None
    except yaml.YAMLError:
        return None, "YAML invalide"
    except ValidationError as exc:
        erreurs = exc.errors()
        premier = erreurs[0].get("msg", "invalide") if erreurs else "invalide"
        return None, f"contrat §9.4 non respecté ({premier})"


# ---------------------------------------------------------------------------
# Balayage — sept passes déterministes (D40, conception §6.2)
# ---------------------------------------------------------------------------


def balayer_projet(
    racine: Path, projet_id: str, workflow: WorkflowResolu, *, tick_id: str | None = None
) -> RapportBalayage:
    """Un balayage complet d'un projet — détecteur pur (§10/D12).

    Ne mute que l'espace machine : intentions ``pending/`` (C4), constats (§12/D31)
    et curseur de journal (D40). Le filesystem des fonctionnalités est intact —
    tout traitement relève du lanceur Temporal (E10.5), seul lanceur (D12).
    """
    if tick_id is None:
        tick_id = horodatage_courant()
    _verifier_espace_machine(racine)
    ecrivain = EcrivainJournal(racine)  # StorageError si racine absente
    journal = ecrivain.lire_evenements()

    constats_actifs: dict[str, Detection] = {}
    intentions_emises: list[Intention] = []

    def constater(cle: str, fonctionnalite: str | None, message: str) -> None:
        constats_actifs[cle] = Detection(cle=cle, fonctionnalite=fonctionnalite, message=message)

    collisions: dict[str, list[Position]] = {}

    def emettre_intention(intention: Intention) -> None:
        if intention.feature in collisions:
            return  # P1-07 — identité en collision : aucune intention pour ce nom
        if emettre(racine, intention):  # déduplication par couple (D40) — une seule fois
            intentions_emises.append(intention)

    traces = _traces_deplacements(journal)
    connus_journal = {e.fonctionnalite for e in journal if e.fonctionnalite is not None}
    # P1-08 — exécutions Goose ouvertes (démarrage sans fin au journal) : la réparation
    # d'un déplacement manuel est différée tant qu'une Recipe peut écrire dans le dossier.
    executions_ouvertes = fonctionnalites_en_execution(journal)

    # -- Passe 1 : inventaire de la racine (§9.1/§10 — signalé, jamais supprimé)
    attendus = {  # racine allégée : positions sous states/ (ADR-045) ; les Recipes
        # appartiennent au stock atelier (ADR-046/D46) — plus attendues dans un projet
        DOSSIER_ETATS,
        "project.yaml",
        _DOSSIER_MACHINE,
    }
    for entree in sorted(racine.iterdir(), key=lambda e: e.name):
        if entree.name not in attendus:
            constater(
                f"element-inattendu:{entree.name}",
                None,
                "élément inattendu à la racine (§9.1) — signalé, jamais supprimé",
            )

    # -- Passe 2 : listing des dossiers d'étapes → fonctionnalités (§4.1/D28)
    dossiers_par_position: dict[Position, list[tuple[str, Path]]] = {}
    jumeaux_par_position: dict[Position, frozenset[str]] = {}
    noms_vus: set[str] = set()  # toute entrée listée — pour la passe 5 (suppressions)
    for position in Position:  # ordre de déclaration — déterministe
        dossier_position = chemin_position(racine, position)
        dossiers_par_position[position] = []
        jumeaux_par_position[position] = frozenset()
        if dossier_position.is_symlink():
            constater(
                f"lien-symbolique:{position.value}",
                None,
                "répertoire d'étape lié par lien symbolique — refusé, jamais suivi (§11.3)",
            )
            continue
        if not dossier_position.is_dir():
            continue  # répertoire absent — hors détection (signalé à la création du projet)
        noms: list[str] = []
        for entree in sorted(dossier_position.iterdir(), key=lambda e: e.name):
            noms_vus.add(entree.name)
            if entree.is_symlink():
                constater(
                    f"lien-symbolique:{position.value}/{entree.name}",
                    None,
                    "lien symbolique dans un répertoire d'étape — refusé, jamais suivi (§11.3)",
                )
            elif entree.is_file():
                constater(
                    f"fichier-en-position:{position.value}/{entree.name}",
                    None,
                    "fichier dans un répertoire d'étape (§9.1) — signalé, jamais supprimé",
                )
            else:
                noms.append(entree.name)
        groupes = [groupe for groupe in detecter_jumeaux(noms) if len(groupe) > 1]
        jumeaux = frozenset(nom for groupe in groupes for nom in groupe)
        jumeaux_par_position[position] = jumeaux
        dossiers_par_position[position] = [(nom, dossier_position / nom) for nom in noms]
        for nom in noms:
            motif = motif_invalidite(nom)
            if motif is not None:
                constater(
                    f"nom-invalide:{position.value}/{nom}",
                    nom,
                    f"nom de dossier invalide (§4.1/D28) : {motif}",
                )
            if nom in jumeaux:
                constater(
                    f"jumeaux:{position.value}/{nom}",
                    nom,
                    "nom équivalent à celui d'un autre dossier du même répertoire (§4.1) — "
                    "disposition humaine requise",
                )

    # P1-07 — index global nom → positions : le nom de dossier est l'identifiant unique
    # de la fonctionnalité (§4.1/§9.2) ; une même identité dans plusieurs positions est
    # une collision globale — constat, aucune intention, aucun mouvement automatique.
    positions_par_nom: dict[str, list[Position]] = {}
    for position in Position:
        for nom, _ in dossiers_par_position[position]:
            positions_par_nom.setdefault(nom, []).append(position)
    for nom in sorted(positions_par_nom):
        positions = positions_par_nom[nom]
        if len(positions) > 1:
            collisions[nom] = positions
            constater(
                f"collision-identite:{nom}",
                nom,
                "identité en collision — nom présent dans plusieurs positions (§4.1/§9.2) : "
                + ", ".join(position.value for position in positions)
                + " — aucune intention ni mouvement automatique ; disposition humaine "
                "explicite requise",
            )

    # -- Passe 3 : admission recalculée des dossiers en ready (§4.2/D7, D27)
    candidats_election: list[str] = []
    for nom, chemin in dossiers_par_position[Position.READY]:
        document, motif_lecture = _lire_contrat(chemin)
        verdict = evaluer_admission(
            nom, document, motif_lecture, est_jumeau=nom in jumeaux_par_position[Position.READY]
        )
        if not verdict.admis:
            motifs = "; ".join(verdict.motifs)
            constater(
                f"non-admis:{nom}", nom, f"dossier en ``ready`` non admis (§4.2/D27) : {motifs}"
            )  # §15 — ni électible, ni perdu : il attend une disposition humaine
        elif nom not in collisions:  # P1-07 — jamais élue en cas de collision d'identité
            candidats_election.append(nom)

    # -- Passe 4 : cohérence position/graphe (§3.5, invariants §9.4, §11.1)
    for position in Position:  # ordre de déclaration — déterministe
        for nom, chemin in dossiers_par_position[position]:
            document, motif_lecture = _lire_contrat(chemin)
            if position in ETAPES_EXECUTION:
                if document is None:
                    constater(
                        f"contrat-invalide:{nom}",
                        nom,
                        "feature.yaml absent ou illisible en position d'exécution (§9.4) : "
                        f"{motif_lecture or 'absent'}",
                    )
                else:
                    motifs_inv = verifier_invariants(document, position)
                    if motifs_inv:
                        constater(
                            f"invariant-contrat:{nom}",
                            nom,
                            f"invariant §9.4 violé : {motifs_inv[0]}",
                        )
            elif document is not None:
                motifs_inv = verifier_invariants(document, position)
                if motifs_inv:  # positions d'entrée et structurelles — nullités §9.4
                    constater(
                        f"invariant-contrat:{nom}", nom, f"invariant §9.4 violé : {motifs_inv[0]}"
                    )

            # §3.5 — étape désactivée occupée → intention ``blocked`` (D21 : le
            # consommateur écrit position_pre_blocage avant tout mouvement, après
            # terminaison normale d'une Recipe en cours).
            if position in ETAPES_EXECUTION and position not in workflow.etapes_activees:
                emettre_intention(
                    nouvelle_intention(
                        projet_id,
                        nom,
                        NatureIntention.DESACTIVATION_ETAPE,
                        position_source=position.value,
                        position_cible=Position.BLOCKED.value,
                        tick_id=tick_id,
                    )
                )

            # §11.1 — déplacements manuels hors arcs : les positions non d'entrée
            # exigent une cohérence avec la trace du journal. Identifié (trace) →
            # remise en place ; non identifié → abstention, jamais de mouvement
            # arbitraire (§11.1). Les positions d'entrée sont légitimes sans trace
            # (dépôt manuel §4.1, dépôt direct en ready §4.2/§15).
            if position not in POSITIONS_ENTREE:
                attendu = traces.get(nom)
                if attendu is None:
                    constater(
                        f"deplacement-manuel:{nom}",
                        nom,
                        f"dossier en ``{position.value}`` sans trace au journal (§11.1) — "
                        "identité non établie : jamais de mouvement arbitraire",
                    )
                elif attendu != position:
                    if nom in executions_ouvertes:
                        # P1-08 — une Recipe Goose ouverte peut encore écrire dans le
                        # dossier (elle ne détient pas le verrou de mouvement) : la
                        # réparation est différée jusqu'à une borne sûre (fin d'exécution,
                        # consignée au journal). Le constat demeure visible.
                        constater(
                            f"deplacement-manuel:{nom}",
                            nom,
                            "déplacement manuel hors arcs (§11.1/§3.6) : le journal dit "
                            f"``{attendu.value}``, trouvé en ``{position.value}`` — "
                            "réparation différée : exécution Goose en cours (§8.5)",
                        )
                        continue
                    constater(
                        f"deplacement-manuel:{nom}",
                        nom,
                        "déplacement manuel hors arcs (§11.1/§3.6) : le journal dit "
                        f"``{attendu.value}``, trouvé en ``{position.value}``",
                    )
                    emettre_intention(
                        nouvelle_intention(
                            projet_id,
                            nom,
                            NatureIntention.REMISE_EN_PLACE,
                            position_source=position.value,
                            position_cible=attendu.value,
                            tick_id=tick_id,
                        )
                    )

    # -- Passe 5 : suppressions (§11.2 — le journal est la mémoire indépendante, D24)
    for nom in sorted(connus_journal - noms_vus):
        derniere = traces.get(nom)
        # §10.2 — investigation d'abord : un dossier connu absent des positions est
        # recherché ailleurs avant d'être présumé supprimé (§11.2). Trouvé → déplacement
        # manuel hors positions : §10.1 prime — aucune reconstruction (duplication),
        # disposition humaine (§9.1). Rien n'est jamais supprimé automatiquement (§11).
        present = rechercher_dossier(racine, nom)
        if present is not None:
            relative = present.relative_to(racine)
            constat = (
                f"dossier connu présent en « {relative} » hors positions — investigation "
                "§10.1 prime : aucune reconstruction (duplication évitée) ; disposition "
                "humaine (§9.1)"
            )
            constater(f"investigation-hors-positions:{nom}", nom, constat)
            continue
        constater(
            f"dossier-manquant:{nom}",
            nom,
            "dossier connu absent (§11.2) — reconstruction depuis le journal (D24), "
            "sans invention de contenu",
        )
        emettre_intention(
            nouvelle_intention(
                projet_id,
                nom,
                NatureIntention.RECONSTRUCTION,
                position_source=None,  # dossier absent — position constatée nulle (§6.3)
                position_cible=derniere.value if derniere is not None else None,
                tick_id=tick_id,
            )
        )

    # -- Passe 6 : reprises autorisées (§8.4 — événements de journal non soldés)
    deblocages = _deblocages_non_soldes(journal)
    bloques = dict(dossiers_par_position[Position.BLOCKED])
    for nom in sorted(deblocages & bloques.keys()):  # autorité filesystem : encore en blocked
        document, _ = _lire_contrat(bloques[nom])
        if document is None or document.position_pre_blocage is None:
            continue  # invariants §9.4 déjà constatés (passe 4) — pas de reprise sans position
        if document.position_pre_blocage not in workflow.etapes_activees:
            # D55/ADR-055 (§3.6/D21) — étape pré-blocage désactivée : reprise non admise,
            # aucune intention n'est émise ; l'autorisation reste non soldée et la
            # reprise sera émise à la réactivation de l'étape. Le motif est affiché
            # (constat persistant D31, résolu automatiquement à la réactivation).
            constater(
                f"reprise-etape-desactivee:{nom}",
                nom,
                "autorisation de reprise en attente — étape pré-blocage "
                f"« {document.position_pre_blocage.value} » désactivée dans la "
                "configuration effective : reprise non admise (§3.6/D21), "
                "dossier maintenu en blocked",
            )
            continue
        emettre_intention(
            nouvelle_intention(
                projet_id,
                nom,
                NatureIntention.REPRISE_BLOQUEE,
                position_source=Position.BLOCKED.value,
                position_cible=str(document.position_pre_blocage),
                tick_id=tick_id,
            )
        )

    # -- Passe 7 : élection (§§5.1–5.2 — gardes dérivées du filesystem, §5.3)
    etape_occupee = any(dossiers_par_position[position] for position in ETAPES_EXECUTION)
    arret_global = bool(dossiers_par_position[Position.BLOCKED])  # §5.3 — arrêt global
    if candidats_election and not etape_occupee and not arret_global:
        for nom in sorted(candidats_election):  # ordre alphabétique des points de code (§5.2)
            emettre_intention(
                nouvelle_intention(
                    projet_id,
                    nom,
                    NatureIntention.ELECTION,
                    position_source=Position.READY.value,
                    # cible nulle : le consommateur dérive la première étape du graphe
                    # effectif à la consommation (validation D40 — décision D20)
                    position_cible=None,
                    tick_id=tick_id,
                )
            )

    # -- Constats : écriture une fois jusqu'à résolution (D31), puis résolutions
    constats_nouveaux: list[Detection] = []
    for cle in sorted(constats_actifs):  # ordre déterministe
        detection = constats_actifs[cle]
        if ecrivain.consigner_constat(
            cle,
            fonctionnalite=detection.fonctionnalite,
            categorie=_categorie_constat(cle),
            message=detection.message,  # visibilité interface (E10.10) — replay D31 inchangé
        ):
            constats_nouveaux.append(detection)
    constats_resolus: list[str] = []
    for cle in ecrivain.constats_ouverts():  # replay recalculable — le curseur reste un cache
        if cle.startswith(PREFIXE_CONSTAT_RECONCILIATION):
            continue  # D54 — constat de réconciliation : résolu par la réconciliation
        if cle not in constats_actifs and ecrivain.resoudre_constat(
            cle, categorie=_categorie_constat(cle)
        ):
            constats_resolus.append(cle)

    _ecrire_curseur(racine, ecrivain.taille_octets(), tick_id)
    return RapportBalayage(
        tick_id=tick_id,
        constats=tuple(constats_nouveaux),
        intentions=tuple(intentions_emises),
        constats_resolus=tuple(constats_resolus),
    )


def balayer_si_libre(
    racine: Path, projet_id: str, workflow: WorkflowResolu, *, tick_id: str | None = None
) -> RapportBalayage | None:
    """Single-flight (D40) : verrou non bloquant — ``None`` si le scanner tourne déjà
    pour ce projet (tick sauté, « missed tick », sûr par idempotence §10)."""
    try:
        with verrou_scanner(racine):
            return balayer_projet(racine, projet_id, workflow, tick_id=tick_id)
    except VerrouScannerOccupeError:
        return None
