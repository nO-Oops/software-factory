"""Entité fonctionnalité (§4) — la position physique est l'état métier (§9.2).

Une fonctionnalité est un **dossier unique** dans l'arborescence de workflow (§9.1) :
son nom est son identifiant unique au sein du projet (§4.1, principe 3), jamais
redondé dans les métadonnées (contrat clos §9.4, D23). Sa position métier **est** sa
position physique (§9.2, décision D17) : aucune colonne d'état nulle part — les
verdicts (admission §4.2, validité de nom §4.1) se recalculent, ils ne se stockent
pas (doctrine D27).

L'entité est un porteur minuscule et immuable : la validité du nom n'est pas
présumée (un nom invalide est « toléré mais constaté » dans ``backlog``, §4.1 — le
contrôle relève des modules :mod:`~orchestrator.features.names` et
:mod:`~orchestrator.features.admission`, pas du modèle). Le renommage est interdit ;
les octets physiques ne sont jamais réécrits (D28).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from orchestrator.features.positions import Position


@dataclass(frozen=True)
class Feature:
    """Fonctionnalité : nom de dossier (identifiant) + position dérivée du chemin."""

    nom: str
    position: Position


def position_depuis_chemin(chemin: Path) -> Position | None:
    """Position dérivée du nom du répertoire parent (§9.2) — ``None`` si inconnue.

    Le chemin attendu est celui d'un dossier de fonctionnalité ; son parent doit
    porter l'un des douze noms de position du catalogue (§3.1). Un dossier déposé
    hors de l'arborescence connue (déplacement manuel, arborescence inattendue)
    n'est pas une position : le constat relève du scanner (E10.4, §10/§11).
    """
    try:
        return Position(chemin.parent.name)
    except ValueError:
        return None


def construire_feature(dossier: Path) -> Feature | None:
    """Entité depuis un dossier de fonctionnalité — ``None`` si position inconnue."""
    position = position_depuis_chemin(dossier)
    if position is None:
        return None
    return Feature(nom=dossier.name, position=position)
