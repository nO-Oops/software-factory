"""Positions du workflow V2 (spécification 03 §3.1) — fondation de domaine E10.1.

Les douze positions du workflow : les neuf étapes standard du catalogue, l'état
terminal ``completed`` (§4.4), la position de suspension ``blocked`` (§3.6,
décision D21) et l'état terminal ``cancelled`` (§4.5, décision D22). Les valeurs
de l'énumération sont les noms physiques des répertoires (§9.1) : la position
métier d'une fonctionnalité EST sa position physique (§9.2, décision D17).

Classification retenue en conception (décision D44, validée le 2026-12-21) :

- ``completed``, ``blocked`` et ``cancelled`` sont des nœuds **structurels** :
  gérés par le code, jamais présents dans la configuration ;
- ``backlog`` et ``ready`` sont des positions d'entrée **structurelles** :
  l'arrivée dans le workflow n'est pas un arc (§3.6 « Entrées ») ; l'activation
  ou la désactivation porte sur les sept étapes d'exécution uniquement.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path


class Position(StrEnum):
    """Les douze positions du workflow V2 (§3.1) — valeurs = noms de répertoires."""

    BACKLOG = "backlog"
    READY = "ready"
    ANALYSIS = "analysis"
    SPECIFICATIONS = "specifications"
    ARCHITECTURE = "architecture"
    DEVELOPMENT = "development"
    TEST = "test"
    CORRECTION = "correction"
    DELIVERY = "delivery"
    COMPLETED = "completed"  # terminal (§4.4) — nœud structurel (D44)
    BLOCKED = "blocked"  # suspension (§3.6, D21) — nœud structurel (D44)
    CANCELLED = "cancelled"  # terminal (§4.5, D22) — nœud structurel (D44)


#: Dossier unique regroupant les douze répertoires de positions à la racine d'un projet
#: géré (décision D45, ADR-045 — amendement du dessin §9.1/D33 : racine allégée). Les
#: noms physiques des positions restent ceux du catalogue (§3.1) : la position métier
#: d'une fonctionnalité EST toujours le nom du répertoire qui la porte (§9.2/D17).
DOSSIER_ETATS = "states"


def repertoire_etats(racine: Path) -> Path:
    """Répertoire contenant les douze dossiers de positions d'un projet géré."""
    return racine / DOSSIER_ETATS


def chemin_position(racine: Path, position: Position) -> Path:
    """Chemin du dossier de ``position`` — ``<racine>/states/<position>`` (ADR-045)."""
    return racine / DOSSIER_ETATS / str(position)


#: Les sept étapes d'exécution soumises à activation/désactivation (§3.4).
#: ``backlog`` et ``ready`` sont des positions d'entrée structurelles, hors
#: activation (D44) ; les nœuds structurels ne sont pas des étapes d'exécution.
ETAPES_EXECUTION: tuple[Position, ...] = (
    Position.ANALYSIS,
    Position.SPECIFICATIONS,
    Position.ARCHITECTURE,
    Position.DEVELOPMENT,
    Position.TEST,
    Position.CORRECTION,
    Position.DELIVERY,
)

#: Nœuds structurels — jamais présents dans la configuration (D44).
POSITIONS_STRUCTURELLES: frozenset[Position] = frozenset(
    {Position.COMPLETED, Position.BLOCKED, Position.CANCELLED}
)

#: Positions d'entrée — l'arrivée dans le workflow n'est pas un arc (§3.6).
POSITIONS_ENTREE: frozenset[Position] = frozenset({Position.BACKLOG, Position.READY})

#: Chaîne d'exécution linéaire pour la compression des sauts (§3.6) : une étape
#: désactivée est sautée et ses voisines sont reliées directement ; des
#: désactivations consécutives compriment la chaîne. ``correction`` est une
#: embranchement de ``test`` (boucle §3.3) : elle ne participe ni au saut linéaire
#: ni à la compression — ses arcs ne survivent que si ses deux extrémités sont
#: activées (sous-graphe induit). ``ready`` sert d'ancre gauche permanente
#: (jamais désactivée, D44) pour la compression côté entrée.
CHAINE_EXECUTION: tuple[Position, ...] = (
    Position.ANALYSIS,
    Position.SPECIFICATIONS,
    Position.ARCHITECTURE,
    Position.DEVELOPMENT,
    Position.TEST,
    Position.DELIVERY,
)

#: Chaîne complète de compression : ``ready`` en ancre gauche (jamais désactivée).
CHAINE_COMPRESSION: tuple[Position, ...] = (Position.READY, *CHAINE_EXECUTION)
