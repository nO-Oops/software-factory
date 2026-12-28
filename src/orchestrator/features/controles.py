"""Catalogue fermé des contrôles déterministes (§7.1/D51, ADR-051).

Les critères de validation ont deux natures formalisées :

- **contrôle déterministe exécutable** — identifiant d'un catalogue fermé possédé par
  la Software Factory, évalué par une activité propriétaire sur des faits observables
  (filesystem, contrat gelé) ; il ne reçoit jamais le succès de la Recipe comme entrée
  (« celui qui exécute ne juge pas son résultat », §7.1) ;
- **dimension d'appréciation** — libellé libre, verdict toujours ``requires_human``,
  recueilli à la porte humaine (modes humain/mixte §7.2).

Chaque critère produit un :class:`VerdictCritere` : ``passed``, ``failed``,
``not_applicable`` ou ``requires_human``, avec preuve (faits observés) ou motif.
Le catalogue initial formalise les deux contrôles déjà présents dans le squelette
(marqueur livrable, exigences gelées lisibles) — aucun critère métier nouveau n'est
inventé (D51 : contenu et sémantique à valider par le propriétaire).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from orchestrator.executors.factice import LIVRABLE_MARQUEUR
from orchestrator.features.admission import FICHIER_CONTRAT
from orchestrator.features.contract import decharger
from orchestrator.features.positions import Position

NatureCritere = Literal["controle", "appreciation"]
#: États d'un verdict (E11-F05 spec §4) : ``requires_human`` est le vocabulaire E10
#: conservé pour « awaiting_human » (validation humaine en attente) ; ``not_run``
#: (contrôle figé mais non exécuté) est ajouté par E11 — jamais de repli silencieux.
StatutCritere = Literal["passed", "failed", "not_applicable", "requires_human", "not_run"]


class VerdictCritere(BaseModel):
    """Verdict d'un critère de validation (§7.1/D51) — preuve ou motif, jamais nu."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str  # identifiant du contrôle, ou « appreciation:<n> »
    nature: NatureCritere
    libelle: str
    verdict: StatutCritere
    preuve: dict[str, Any] | None = None  # faits observés (contrôles)
    motif: str | None = None  # cause d'un échec / d'un sans objet / d'un non exécuté
    justification: str | None = None  # ARB-04 — exigée pour « not_applicable » autorisé


@dataclass(frozen=True)
class ControleDeterministe:
    """Entrée du catalogue fermé — évaluation sur faits observables uniquement."""

    nom: str
    libelle: str
    etapes_applicables: frozenset[Position]
    evaluer: Callable[[Path], VerdictCritere]


def _verdict_livrable(dossier: Path) -> VerdictCritere:
    livrable = dossier / LIVRABLE_MARQUEUR
    if livrable.is_file() and not livrable.is_symlink():
        try:
            taille = livrable.stat().st_size
        except OSError:  # disparition concurrente — fait observable non établi
            taille = None
        return VerdictCritere(
            id="livrable_present",
            nature="controle",
            libelle=f"marqueur livrable {LIVRABLE_MARQUEUR} présent (§3.1)",
            verdict="passed",
            preuve={"chemin": LIVRABLE_MARQUEUR, "taille": taille},
        )
    return VerdictCritere(
        id="livrable_present",
        nature="controle",
        libelle=f"marqueur livrable {LIVRABLE_MARQUEUR} présent (§3.1)",
        verdict="failed",
        motif=f"marqueur livrable {LIVRABLE_MARQUEUR} absent du dossier de l'étape",
    )


def _verdict_exigences_gelees(dossier: Path) -> VerdictCritere:
    libelle = "exigences gelées existantes et lisibles (§4.3)"
    chemin = dossier / FICHIER_CONTRAT
    try:
        texte = chemin.read_text(encoding="utf-8")
        contrat = decharger(texte)
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValidationError):
        return VerdictCritere(
            id="exigences_gelees_lisibles",
            nature="controle",
            libelle=libelle,
            verdict="failed",
            motif=f"exigences gelées absentes ou illisibles ({FICHIER_CONTRAT}, §4.3)",
        )
    criteres = contrat.criteres_acceptation or []
    if not criteres:
        return VerdictCritere(
            id="exigences_gelees_lisibles",
            nature="controle",
            libelle=libelle,
            verdict="failed",
            motif="exigences gelées vides (§4.3) — mesure impossible",
        )
    empreinte = hashlib.sha256(texte.encode("utf-8")).hexdigest()
    return VerdictCritere(
        id="exigences_gelees_lisibles",
        nature="controle",
        libelle=libelle,
        verdict="passed",
        preuve={
            "criteres_gelees": len(criteres),
            "empreinte_contrat": f"sha256:{empreinte}",
        },
    )


#: Catalogue fermé des contrôles déterministes (§7.1/D51). Tout ajout est une décision
#: propriétaire (contenu et sémantique — audit P1-04) : un contrôle de plus est un
#: moteur d'évaluation dédié, jamais une chaîne libre inventée par la Software Factory.
CONTROLES_DETERMINISTES: dict[str, ControleDeterministe] = {
    "livrable_present": ControleDeterministe(
        nom="livrable_present",
        libelle=f"marqueur livrable {LIVRABLE_MARQUEUR} présent (§3.1)",
        etapes_applicables=frozenset(Position),
        evaluer=_verdict_livrable,
    ),
    "exigences_gelees_lisibles": ControleDeterministe(
        nom="exigences_gelees_lisibles",
        libelle="exigences gelées existantes et lisibles (§4.3)",
        etapes_applicables=frozenset({Position.TEST, Position.DELIVERY}),
        evaluer=_verdict_exigences_gelees,
    ),
}


def evaluer_controle(nom: str, dossier: Path) -> VerdictCritere:
    """Évalue un contrôle déterministe sur le dossier de la fonctionnalité.

    Un identifiant hors catalogue (contexte altéré — défense) ou une exception
    d'évaluation produit un verdict ``failed`` motivé : jamais un crash, jamais un
    ``passed`` par défaut."""
    controle = CONTROLES_DETERMINISTES.get(nom)
    if controle is None:
        return VerdictCritere(
            id=nom,
            nature="controle",
            libelle=nom,
            verdict="failed",
            motif="contrôle inconnu du catalogue (§7.1, D51)",
        )
    try:
        return controle.evaluer(dossier)
    except Exception as exc:  # défense : un contrôle ne fait jamais échouer la validation
        return VerdictCritere(
            id=controle.nom,
            nature="controle",
            libelle=controle.libelle,
            verdict="failed",
            motif=f"évaluation impossible ({type(exc).__name__})",
        )


def evaluer_controles(etape: Position, controles: list[str], dossier: Path) -> list[VerdictCritere]:
    """Évalue la liste épinglée des contrôles d'une étape — un verdict par critère.

    ``etape`` est conservée pour l'extension future de contrôles paramétrés ; les
    contrôles applicables à l'étape sont validés au chargement de la configuration
    (``config.py``, D51)."""
    return [evaluer_controle(nom, dossier) for nom in controles]
