"""§7.1 — squelette des critères de validation pour les sept types de tâche (D30/D44 pt 9).

Structure uniforme pour les sept types : le livrable attendu de l'étape (§3.1), les
contrôles déterministes applicables, les dimensions d'appréciation (le cas échéant —
modes humain/mixte §7.2) et, pour les types concernés (``test``, ``delivery``), le
rattachement aux exigences gelées à l'entrée dans ``analysis`` (§4.3). Le contenu
exhaustif de chaque checklist relève de la configuration globale, sous réserve de
surcharge projet (``ReglesValidation.criteres``, §3.4) — la Software Factory ne le
complète jamais silencieusement (D44 point 9).

**Exécuteur et juge (§7.1)** : les contrôles déterministes sont effectués par les
activités Temporal propriétaires de la Software Factory — jamais confiés à Goose ni
à la Recipe évaluée (« celui qui exécute le travail ne juge pas son résultat »).

**Deux étages (§7.1)** : les critères d'acceptation (par fonctionnalité —
``feature.yaml``, gelés à l'entrée dans ``analysis``, §4.3/D41) et les critères de
validation (par type de tâche — possédés par la Software Factory via ce squelette et
la configuration) sont deux étages distincts : ``test`` et ``delivery`` mesurent les
résultats au regard des exigences gelées ; des critères de validation ne remplacent
jamais des critères d'acceptation, et inversement.

**Sortie de boucle (§7.1/§3.3)** : la sortie de la boucle test↔correction est définie
par les critères de validation de ``test`` — suite verte au regard des exigences gelées
(contrôles déterministes) et aucune anomalie ouverte après interprétation humaine (mode
mixte). Aucun compteur (§8.2) ; la question de la boucle infinie reste parkée (§7.1).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from orchestrator.config import ModeValidation
from orchestrator.features.positions import Position
from orchestrator.workflows.taches import ContexteValidation


@dataclass(frozen=True)
class SqueletteCriteres:
    """Squelette §7.1 — uniforme pour les sept types (structure possédée par la SF ;
    contenu de checklist = configuration, §3.4/D44 pt 9)."""

    livrable_attendu: str
    """Livrable attendu de l'étape (§3.1) — plancher déterministe = marqueur livrable."""

    controles: tuple[str, ...]
    """Contrôles déterministes applicables — jamais délégués à Goose (§7.1)."""

    dimensions: tuple[str, ...]
    """Dimensions d'appréciation (le cas échéant — modes humain/mixte §7.2) ; vides
    pour les types purement automatiques."""

    exigences_gelees: bool
    """Rattachement aux exigences gelées à l'entrée dans ``analysis`` (§4.3) — types
    concernés : ``test``, ``delivery``."""


#: Contrôle déterministe — marqueur livrable de l'étape (§3.1, plancher ; proxy
#: déterministe du Tier 1 — la mesure au regard des exigences gelées reste l'objet
#: de l'appréciation humaine pour les modes mixte/humain §7.2).
CONTROLE_LIVRABLE = "marqueur livrable présent (§3.1 — plancher déterministe)"

#: Contrôle déterministe — les exigences gelées existent et sont lisibles (§4.3) :
#: sans elles, la mesure au regard des critères est impossible pour ``test`` et
#: ``delivery`` (§7.1) — échec fonctionnel (§8.1), routage §8.4, aucun chemin neuf.
CONTROLE_EXIGENCES_GELEES = (
    "exigences gelées existantes et lisibles (§4.3 — mesure impossible sans elles)"
)

#: Squelette §7.1 — ensemble clos des sept étapes d'exécution (§3.1). Contenu de
#: checklist : configuration globale (``ReglesValidation.criteres``, §3.4), sous
#: réserve de surcharge projet ; à défaut, cette structure s'applique (critères définis
#: par la Software Factory pour chacun des types).
CRITERES_PAR_TYPE: dict[Position, SqueletteCriteres] = {
    Position.ANALYSIS: SqueletteCriteres(
        livrable_attendu="analyse du besoin et de l'existant (§3.1)",
        controles=(CONTROLE_LIVRABLE,),
        dimensions=("couverture du besoin", "impact sur l'existant"),
        exigences_gelees=False,  # les exigences gelées naissent ici (§4.3/D41) — pas mesurées
    ),
    Position.SPECIFICATIONS: SqueletteCriteres(
        livrable_attendu="production des spécifications (§3.1)",
        controles=(CONTROLE_LIVRABLE,),
        dimensions=("traçabilité aux exigences gelées",),
        exigences_gelees=False,
    ),
    Position.ARCHITECTURE: SqueletteCriteres(
        livrable_attendu="définition de l'architecture (§3.1)",
        controles=(CONTROLE_LIVRABLE,),
        dimensions=("cohérence avec les spécifications",),
        exigences_gelees=False,
    ),
    Position.DEVELOPMENT: SqueletteCriteres(
        livrable_attendu="réalisation de la fonctionnalité (§3.1)",
        controles=(CONTROLE_LIVRABLE,),
        dimensions=(),  # mode automatique par défaut (§7.2) — pas de dimension d'appréciation
        exigences_gelees=False,
    ),
    Position.TEST: SqueletteCriteres(
        livrable_attendu="vérification de la fonctionnalité (§3.1)",
        controles=(CONTROLE_LIVRABLE, CONTROLE_EXIGENCES_GELEES),
        dimensions=(
            "suite verte au regard des exigences gelées",
            "aucune anomalie ouverte après interprétation humaine (mode mixte)",
        ),
        exigences_gelees=True,  # mesure au regard des exigences gelées (§4.3/§7.1)
    ),
    Position.CORRECTION: SqueletteCriteres(
        livrable_attendu="correction des anomalies (§3.1)",
        controles=(CONTROLE_LIVRABLE,),
        dimensions=(),  # mode automatique par défaut (§7.2) — retour obligatoire en test (§3.3)
        exigences_gelees=False,  # la sortie de boucle se mesure côté test (§7.1)
    ),
    Position.DELIVERY: SqueletteCriteres(
        livrable_attendu="préparation et validation de la livraison (§3.1)",
        controles=(CONTROLE_LIVRABLE, CONTROLE_EXIGENCES_GELEES),
        dimensions=(
            "livrabilité au regard des exigences gelées",
            "approbation humaine (§7.4 — ancre non supprimable, D30)",
        ),
        exigences_gelees=True,
    ),
}


def squelette_de(etape: Position) -> SqueletteCriteres:
    """Squelette d'un type de tâche — ensemble clos des sept étapes (§3.1)."""
    return CRITERES_PAR_TYPE[etape]


def criteres_effectifs(etape: Position, configure: list[str] | None) -> list[str]:
    """Checklist effective d'une étape (§7.1/§3.4) — le contenu configuré prime (travail
    du propriétaire, D44 pt 9 : la SF ne le complète jamais silencieusement) ; à défaut,
    la structure du squelette s'applique (critères définis par la Software Factory pour
    chacun des types)."""
    if configure:
        return list(configure)
    squelette = CRITERES_PAR_TYPE[etape]
    return [*squelette.controles, *squelette.dimensions]


def contexte_validation(
    etape: Position,
    *,
    recipe_reference: str,
    empreinte_recipe: str | None,
    mode: ModeValidation,
    configure: list[str] | None,
) -> ContexteValidation:
    """Instantané immuable épinglé au début de l'étape (D50/ADR-050, §7.1/D30) —
    checklist effective, source de la checklist, livrable attendu et drapeau des
    exigences gelées viennent du squelette et de la configuration résolue résolus au
    lancement de la Recipe."""
    squelette = squelette_de(etape)
    source: Literal["configuration", "squelette"] = (
        "configuration" if configure else "squelette"
    )
    return ContexteValidation(
        etape=etape,
        recipe_reference=recipe_reference,
        empreinte_recipe=empreinte_recipe,
        mode=mode,
        criteres=criteres_effectifs(etape, configure),
        criteres_source=source,
        livrable_attendu=squelette.livrable_attendu,
        exigences_gelees_requises=squelette.exigences_gelees,
    )
