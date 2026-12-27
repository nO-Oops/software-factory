"""Jalon E10.2 — Moteur de déplacements contrôlés (spécification 03 §9.3, §11).

Les mouvements de dossiers sont détenus exclusivement par la Software Factory
(§9.3) : Goose ne déplace jamais un dossier, et tout déplacement manuel hors des
arcs définis est une anomalie d'intégrité détectée au tick de scan (§10/§11.1).
Ce module fournit les primitives contrôlées :

- ``verrou_projet`` — verrouillage simple par projet (``fcntl.flock``, doctrine
  V1 : timeout 5 s, sondage 0.05 s) sérialisant les modifications concurrentes ;
- ``deplacer_vers`` — déplacement contrôlé vers une position cible, arc validé
  contre le graphe effectif (§3.6) ou les arcs structurels (décision D14,
  verrou humain ``delivery → completed`` D17, annulation §4.5/D22) ;
- ``revenir_en_backlog`` — remède du §4.2 réservé aux dossiers jamais admis
  (verdict recalculé, doctrine D27) ; « un glisser-déposer manuel vers backlog
  n'est jamais une autorisation » — le retour est une décision explicite.

Garanties (protections V1 §11.3, durcissement E8.1 repris) :

- confinement structurel — les chemins sont construits depuis la racine du
  projet, composante par composante ; tout lien symbolique sur un maillon est
  refusé (``UnsafePathError``), jamais suivi ;
- atomicité — ``os.rename`` au sein du même système de fichiers, sous verrou ;
  les écritures de ``feature.yaml`` passent par fichier temporaire → ``flush`` +
  ``fsync`` → ``os.replace`` (jamais d'état partiel visible) ;
- invariant D21 — la position pré-blocage est écrite **avant** tout mouvement
  vers ``blocked`` ; à la sortie, le dossier quitte d'abord ``blocked`` (la
  position physique redevient la vérité §9.2), puis les champs de blocage sont
  remis à ``null`` (invariant §9.4 hors ``blocked``) ; une interruption entre
  les deux laisse un état détectable et réparable par le scanner, jamais une
  perte d'identité.

Tracé : « l'événement de journal précède tout mouvement de dossier, aucun
mouvement n'existe sans trace » (§12) — la consignation JSONL relève du module
``journal/`` (jalon E10.3) et de la couche d'activités (E10.5, activité
``JournalWrite`` précédant ``MoveFolder``, ADR-039) ; ce moteur est la primitive
filesystem pure, testable sans Temporal ni Goose (contrainte C1).
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import yaml
from pydantic import ValidationError

from orchestrator.errors import DomainError, StorageError, UnsafePathError

from .admission import FICHIER_CONTRAT, evaluer_dossier_ready
from .contract import FeatureYaml, decharger, serialiser, verifier_invariants
from .graph import ORIGINES_BLOCAGE, Arc
from .positions import Position, chemin_position

#: Délai d'attente maximal sur un verrou déjà détenu (doctrine V1).
DEFAULT_LOCK_TIMEOUT_SECONDS = 5.0
#: Intervalle de sondage lors de l'attente d'un verrou (doctrine V1).
_LOCK_POLL_SECONDS = 0.05

#: Drapeaux « fichier sans suivi de lien » (durcissement E8.1). ``getattr``
#: défensif : le drapeau existe sur POSIX (cible V1), absent ailleurs.
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)

_DOSSIER_MACHINE = ".orchestrator"
_FICHIER_VERROU = "projet.lock"


class MouvementRefuseError(DomainError):
    """Déplacement contrôlé refusé par les règles du workflow (§3.6, §4)."""


class RepriseEtapeDesactiveeError(MouvementRefuseError):
    """Sortie de ``blocked`` refusée : l'étape pré-blocage est désactivée dans la
    configuration effective du projet (D55/ADR-055 — garde dérivée de §3.4/D21)."""


def verifier_reprise_active(
    cible: Position, etapes_activees: frozenset[Position] | None
) -> None:
    """D55/ADR-055 — sortie de ``blocked`` vers ``cible`` : lève
    :class:`RepriseEtapeDesactiveeError` si l'étape pré-blocage n'est pas activée dans
    la configuration effective fournie par l'appelant (garde dérivée de §3.4/D21).

    Appelée avant toute trace de mouvement (D24 — aucun événement « Déplacements de
    dossiers » pour un rename qui n'aura pas lieu), puis revérifiée sous verrou dans
    :func:`deplacer_vers` juste avant le rename."""
    if etapes_activees is not None and cible not in etapes_activees:
        raise RepriseEtapeDesactiveeError(
            f"étape pré-blocage « {cible.value} » désactivée dans la configuration "
            "effective — reprise non admise (§3.6, D21)"
        )


class FonctionnaliteIntrouvableError(DomainError):
    """Dossier introuvable dans toute position connue (§10/§11 — détection scanner)."""


class FonctionnaliteAmbigueError(MouvementRefuseError):
    """Identité en collision — le même nom occupe plusieurs positions (§4.1/§9.2,
    P1-07) : le nom de dossier est l'identifiant unique de la fonctionnalité, aucune
    action ni mouvement automatique ; une disposition humaine explicite est requise."""

    def __init__(self, nom: str, positions: list[Position]) -> None:
        self.nom = nom
        self.positions = tuple(positions)
        detail = ", ".join(position.value for position in positions)
        super().__init__(
            f"« {nom} » — identité en collision dans plusieurs positions ({detail}) : "
            "disposition humaine explicite requise (§4.1)"
        )


class ExecutionEnCoursError(DomainError):
    """Réparation d'intégrité différée : une exécution Goose est ouverte pour cette
    fonctionnalité (§8.5/D25, P1-08) — aucun déplacement pendant qu'elle peut écrire
    dans son dossier ; la réparation attend une borne sûre (fin d'exécution)."""


class VerrouIndisponibleError(DomainError):
    """Verrou projet non acquis dans le délai imparti."""


# ---------------------------------------------------------------------------
# Verrouillage par projet (doctrine V1 : flock, timeout 5 s, sondage)
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def verrou_projet(
    racine: Path, *, attente_s: float = DEFAULT_LOCK_TIMEOUT_SECONDS
) -> Iterator[None]:
    """Sérialise les modifications concurrentes d'un projet (``fcntl.flock``).

    Le verrou vit dans l'espace machine ``<racine>/.orchestrator/locks/projet.lock``
    (conception E10). Un lien symbolique sur un maillon est refusé (durcissement
    E8.1) ; la fermeture du descripteur libère le verrou — un crash relâche donc
    automatiquement. La racine doit exister : le moteur ne crée jamais de projet.
    """
    if not racine.is_dir():
        raise StorageError("racine de projet absente — le moteur ne crée jamais une racine")
    machine = racine / _DOSSIER_MACHINE
    if machine.is_symlink():
        raise UnsafePathError("lien symbolique sur l'espace machine — traversée refusée (§11.3)")
    dossier_locks = machine / "locks"
    chemin_verrou = dossier_locks / _FICHIER_VERROU
    if chemin_verrou.is_symlink():
        raise UnsafePathError("lien symbolique sur le verrou projet — traversée refusée (§11.3)")
    dossier_locks.mkdir(parents=True, exist_ok=True)

    try:
        descripteur = os.open(chemin_verrou, os.O_CREAT | os.O_RDWR | _O_NOFOLLOW)
    except OSError as exc:  # ELOOP résiduel, permissions… — jamais de fuite de chemin
        raise StorageError("ouverture du verrou projet impossible") from exc

    deadline = time.monotonic() + attente_s
    try:
        while True:
            try:
                fcntl.flock(descripteur, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise VerrouIndisponibleError(
                        "verrou projet non acquis dans le délai imparti"
                    ) from None
                time.sleep(_LOCK_POLL_SECONDS)
        yield
    finally:
        os.close(descripteur)  # la fermeture libère le flock — crash-safe


# ---------------------------------------------------------------------------
# Localisisation et garde-fous de nom (§11.3 confinement)
# ---------------------------------------------------------------------------


def _valider_nom(nom: str) -> None:
    """Un nom de dossier est une composante simple — jamais un chemin (§11.3)."""
    if not nom or nom in (".", "..") or "/" in nom or "\\" in nom:
        raise UnsafePathError("nom de fonctionnalité invalide pour un déplacement contrôlé")


def positions_du_nom(racine: Path, nom: str) -> list[Position]:
    """Toutes les positions où un dossier du nom existe (ordre de déclaration,
    déterministe) — index global nom → positions (§4.1, P1-07). Les liens
    symboliques sont refusés, jamais suivis (§11.3)."""
    _valider_nom(nom)
    positions: list[Position] = []
    for position in Position:
        dossier_position = chemin_position(racine, position)
        if dossier_position.is_symlink():
            raise UnsafePathError(
                "lien symbolique sur un répertoire de position — traversée refusée (§11.3)"
            )
        chemin = dossier_position / nom
        if chemin.is_symlink():
            raise UnsafePathError("dossier de fonctionnalité lié — traversée refusée (§11.3)")
        if chemin.is_dir():
            positions.append(position)
    return positions


def localiser(racine: Path, nom: str) -> tuple[Position, Path]:
    """Retourne ``(position, chemin)`` du dossier de fonctionnalité.

    Parcourt les répertoires de position connus ; un lien symbolique sur le
    dossier ou son répertoire de position est refusé, jamais suivi (§11.3).
    """
    _valider_nom(nom)
    for position in Position:
        dossier_position = chemin_position(racine, position)
        if dossier_position.is_symlink():
            raise UnsafePathError(
                "lien symbolique sur un répertoire de position — traversée refusée (§11.3)"
            )
        chemin = dossier_position / nom
        if chemin.is_symlink():
            raise UnsafePathError("dossier de fonctionnalité lié — traversée refusée (§11.3)")
        if chemin.is_dir():
            return position, chemin
    raise FonctionnaliteIntrouvableError(f"« {nom} » introuvable dans toute position connue")


def localiser_unique(racine: Path, nom: str) -> tuple[Position, Path]:
    """Localisation sans ambiguïté (P1-07) : lève :class:`FonctionnaliteAmbigueError`
    si le nom existe dans plusieurs positions — le nom est l'identifiant unique de la
    fonctionnalité (§4.1), aucune action ne doit choisir arbitrairement une copie."""
    positions = positions_du_nom(racine, nom)
    if not positions:
        raise FonctionnaliteIntrouvableError(f"« {nom} » introuvable dans toute position connue")
    if len(positions) > 1:
        raise FonctionnaliteAmbigueError(nom, positions)
    position = positions[0]
    return position, chemin_position(racine, position) / nom


def rechercher_dossier(racine: Path, nom: str) -> Path | None:
    """§10.2/§11.2 — investigation d'un dossier connu absent de toute position : le
    rechercher ailleurs dans le projet (lecture seule, D12 — ne mute jamais rien).

    Parcours borné à la racine du projet (D33) : liens symboliques jamais suivis
    (§11.3), espace machine exploré comme le reste (lecture seule — un dossier
    fonctionnalité déposé là est une anomalie à signaler, jamais à déplacer). Ordre
    déterministe (tri) : premier hit gagnant. Retourne ``None`` à l'échec de la
    recherche — ce n'est une suppression présumée qu'à cet échec (§11.2)."""
    _valider_nom(nom)
    for dossier, sous_dossiers, _fichiers in os.walk(racine):
        sous_dossiers.sort()  # déterminisme — premier hit stable (D27)
        if nom in sous_dossiers:
            chemin = Path(dossier) / nom
            if chemin.is_dir() and not chemin.is_symlink():  # §11.3 — jamais suivi
                return chemin
    return None


# ---------------------------------------------------------------------------
# Lecture/écriture atomique du contrat (§11.3 : jamais d'état partiel visible)
# ---------------------------------------------------------------------------


def _lire_contrat(dossier: Path) -> FeatureYaml | None:
    """Lit ``feature.yaml`` ; ``None`` si absent, refus si illisible/non conforme."""
    chemin = dossier / FICHIER_CONTRAT
    if not chemin.exists():
        return None
    try:
        return decharger(chemin.read_text(encoding="utf-8"))
    except (ValidationError, yaml.YAMLError, OSError, UnicodeDecodeError) as exc:
        raise MouvementRefuseError(
            "feature.yaml illisible ou non conforme — mouvement refusé jusqu'à remise en état"
        ) from exc


def _ecrire_contrat(dossier: Path, document: FeatureYaml) -> None:
    """Écrit atomiquement : temporaire → ``flush`` + ``fsync`` → ``os.replace``."""
    descripteur, chemin_tmp = tempfile.mkstemp(dir=dossier, prefix=".feature-", suffix=".tmp")
    try:
        with os.fdopen(descripteur, "w", encoding="utf-8") as flux:
            flux.write(serialiser(document))
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(chemin_tmp, dossier / FICHIER_CONTRAT)
    except OSError:
        with contextlib.suppress(OSError):
            Path(chemin_tmp).unlink(missing_ok=True)
        raise StorageError("écriture atomique de feature.yaml impossible") from None


def _contenu_conserve(document: FeatureYaml) -> tuple[str | None, list[str] | None]:
    """Description et critères conservés tels quels (gel §4.3) — copie défensive."""
    criteres = list(document.criteres_acceptation) if document.criteres_acceptation else None
    return (document.description, criteres)


# ---------------------------------------------------------------------------
# Déplacement contrôlé (primitives détenues exclusivement par la SF, §9.3)
# ---------------------------------------------------------------------------


def deplacer_vers(
    racine: Path,
    nom: str,
    cible: Position,
    arcs: frozenset[Arc],
    *,
    raison_blocage: str | None = None,
    attente_verrou_s: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    correction_integrite: bool = False,
    etapes_activees: frozenset[Position] | None = None,
) -> Position:
    """Déplace le dossier de fonctionnalité vers ``cible`` sous contrôle total.

    Légitimité du mouvement, dans l'ordre :

    - annulation (§4.5/D22) — depuis toute position sauf ``completed`` ;
    - entrée en ``blocked`` — depuis les sept étapes d'exécution (§3.6) ; la
      position pré-blocage est écrite **avant** le mouvement (D21) ;
    - sortie de ``blocked`` — vers la position pré-blocage consignée uniquement,
      champs remis à ``null`` après le mouvement (invariant §9.4) ; l'étape
      pré-blocage doit être **activée dans la configuration effective** fournie par
      l'appelant (``etapes_activees`` — D55/ADR-055) : sinon ``RepriseEtapeDesactiveeError``
      avant tout rename, le dossier reste en ``blocked`` ;
    - ``delivery → completed`` — verrou humain (D17), hors graphe configurable ;
    - ``backlog → ready`` — arc de décision structurel (D14), hors graphe ;
    - tout autre mouvement — l'arc doit exister dans le graphe effectif fourni ;
    - ``correction_integrite`` (E10.5) — remise en place d'intégrité §10.1/§11.1 :
      identité établie par la trace du journal (scanner), aucun arc exigé, tous les
      autres garde-fous maintenus (verrou, liens symboliques §11.3, destination occupée).

    Retourne la nouvelle position physique — seule référence métier (§9.2).
    """
    _valider_nom(nom)
    with verrou_projet(racine, attente_s=attente_verrou_s):
        source, chemin_source = localiser(racine, nom)

        if cible is source:
            raise MouvementRefuseError("aucun mouvement vers la position courante")

        dossier_cible = chemin_position(racine, cible)
        if not dossier_cible.is_dir():
            raise MouvementRefuseError(f"répertoire de position « {cible} » absent du projet")
        chemin_cible = dossier_cible / nom
        if chemin_cible.exists() or chemin_cible.is_symlink():
            raise MouvementRefuseError("destination déjà occupée — aucun écrasement automatique")

        # P1-07 — identité en collision : jamais de choix arbitraire entre copies
        # (le contrôle « destination déjà occupée » ci-dessus garde son message).
        positions = positions_du_nom(racine, nom)
        if len(positions) > 1:
            raise FonctionnaliteAmbigueError(nom, positions)

        contrat_sortant: FeatureYaml | None = (
            None  # sortie de blocked : nullification après le rename
        )

        if cible is Position.CANCELLED:
            if source is Position.COMPLETED:  # §4.5/D22 — terminal, jamais depuis completed
                raise MouvementRefuseError(
                    "une fonctionnalité terminée ne se supprime pas — "
                    "annulation refusée (§4.5)"
                )
        elif cible is Position.BLOCKED:
            if source not in ORIGINES_BLOCAGE:
                raise MouvementRefuseError(
                    f"entrée en blocked depuis « {source} » hors des sept étapes "
                    "d'exécution (§3.6)"
                )
            existant = _lire_contrat(chemin_source) or FeatureYaml()
            description, criteres = _contenu_conserve(existant)
            document_bloque = FeatureYaml(
                description=description,
                criteres_acceptation=criteres,
                position_pre_blocage=source,
                raison_blocage=raison_blocage,
            )
            motifs = verifier_invariants(document_bloque, Position.BLOCKED)
            if motifs:  # défense en profondeur — D21 : écrit avant tout mouvement
                raise MouvementRefuseError(" ; ".join(motifs))
            _ecrire_contrat(chemin_source, document_bloque)
        elif source is Position.BLOCKED:
            contrat = _lire_contrat(chemin_source)
            if contrat is None or contrat.position_pre_blocage is None:
                raise MouvementRefuseError(
                    "dossier blocked sans position pré-blocage consignée — sortie refusée (D21)"
                )
            if cible is not contrat.position_pre_blocage:
                raise MouvementRefuseError(
                    "sortie de blocked uniquement vers la position consignée « "
                    f"{contrat.position_pre_blocage} » (§3.6, D21)"
                )
            # D55/ADR-055 — §3.6 : la position cible doit figurer dans le graphe
            # effectif ; étape désactivée ⇒ reprise non admise, dossier maintenu en
            # blocked (aucun signal arbitraire, aucune sortie) — sous verrou, juste
            # avant le rename.
            verifier_reprise_active(cible, etapes_activees)
            contrat_sortant = contrat  # nullification après le mouvement (position d'abord, §9.2)
        elif cible is Position.COMPLETED:
            if source is not Position.DELIVERY:  # verrou humain D17 — hors graphe configurable
                raise MouvementRefuseError(
                    "delivery → completed est le verrou humain final (D17) — aucun autre arc"
                )
        elif cible is Position.READY and source is Position.BACKLOG:
            pass  # arc de décision structurel (D14) — hors graphe configurable
        elif Arc(source, cible) not in arcs and not correction_integrite:
            raise MouvementRefuseError(
                f"arc « {source} → {cible} » absent du graphe effectif (§3.6) — mouvement refusé"
            )

        os.rename(chemin_source, chemin_cible)  # atomique au sein du même système de fichiers

        if contrat_sortant is not None:
            description, criteres = _contenu_conserve(contrat_sortant)
            document_nettoye = FeatureYaml(
                description=description,
                criteres_acceptation=criteres,
                position_pre_blocage=None,
                raison_blocage=None,
            )
            motifs = verifier_invariants(document_nettoye, cible)
            if motifs:  # invariant §9.4 hors blocked — défense en profondeur
                raise MouvementRefuseError(" ; ".join(motifs))
            _ecrire_contrat(chemin_cible, document_nettoye)

    return cible


def revenir_en_backlog(
    racine: Path, nom: str, *, attente_verrou_s: float = DEFAULT_LOCK_TIMEOUT_SECONDS
) -> None:
    """Remède du §4.2 : retour en ``backlog`` d'un dossier **jamais admis**.

    Décision humaine explicite — « un glisser-déposer manuel vers backlog n'est
    jamais une autorisation » (§4.2) ; le retour n'est pas une transition du
    graphe. Le verdict d'admission est recalculé (doctrine D27, aucun état
    stocké) : un dossier actuellement non admis peut revenir ; un dossier admis
    ne le peut pas — son évolution passe par une nouvelle fonctionnalité (§4.3).
    """
    _valider_nom(nom)
    with verrou_projet(racine, attente_s=attente_verrou_s):
        source, chemin_source = localiser_unique(racine, nom)
        if source is not Position.READY:
            raise MouvementRefuseError(
                "retour en backlog réservé aux dossiers en ready (§4.2) — "
                "ce n'est pas une transition"
            )
        verdict = evaluer_dossier_ready(chemin_source)
        if verdict.admis:
            raise MouvementRefuseError(
                "dossier admis — le retour en backlog est réservé aux dossiers "
                "jamais admis (§4.2)"
            )
        dossier_backlog = chemin_position(racine, Position.BACKLOG)
        if not dossier_backlog.is_dir():
            raise MouvementRefuseError("répertoire backlog absent du projet")
        if (dossier_backlog / nom).exists():
            raise MouvementRefuseError("destination déjà occupée — aucun écrasement automatique")
        os.rename(chemin_source, dossier_backlog / nom)


__all__ = [
    "DEFAULT_LOCK_TIMEOUT_SECONDS",
    "ExecutionEnCoursError",
    "FonctionnaliteAmbigueError",
    "FonctionnaliteIntrouvableError",
    "MouvementRefuseError",
    "VerrouIndisponibleError",
    "deplacer_vers",
    "localiser",
    "localiser_unique",
    "positions_du_nom",
    "revenir_en_backlog",
    "verrou_projet",
]
