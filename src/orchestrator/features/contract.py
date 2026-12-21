"""Contrat du fichier ``feature.yaml`` (§9.4) — sérialisation canonique et gel (D41).

Le contrat est une **liste close de quatre champs** (§9.4, décision D23) : toute
clé inconnue rejette la lecture (décision D7, ``extra="forbid"``). La sérialisation
exacte et le contrôle d'exécution du gel relèvent de la conception technique (décision
D41, validée le 2026-12-21) :

- format canonique : YAML UTF-8, fins de ligne LF, style bloc, Unicode non échappé ;
  **les quatre clés sont toujours écrites**, les valeurs nulles explicitement ``null``
  (pas d'omission de clé — symétrie stricte, diff lisible) ;
- ordre canonique des clés : ``description``, ``criteres_acceptation``,
  ``position_pre_blocage``, ``raison_blocage`` (ordre du tableau §9.4) ;
- gel positionnel (§4.3, D21/D23) : la fenêtre de mutation est dérivée de la position
  physique — mutabilité tant que le dossier siège en ``backlog`` ou ``ready``, figé
  dès l'entrée dans ``analysis`` ; la photographie gelée est consignée au journal par
  l'événement critique de transition d'entrée dans ``analysis`` (E10.3/E10.4) et sert
  de source « tels qu'au gel » à la reconstruction (§11.2, D24).

Les invariants de nullité du §9.4 dépendent de la position physique (contexte hors
fichier) : ils sont évalués par :func:`verifier_invariants`, jamais dans le modèle.
"""

from __future__ import annotations

import yaml
from pydantic import BaseModel, ConfigDict, Field

from orchestrator.features.positions import Position


class FeatureYaml(BaseModel):
    """Informations structurées d'une fonctionnalité — contrat clos du §9.4 (D23).

    Nullités (§9.4) : ``description`` et ``criteres_acceptation`` sont nullables
    jusqu'à l'admission dans ``ready`` (non nulles et non vides dès cette position —
    évalué par :mod:`orchestrator.features.admission`) ; ``position_pre_blocage`` est
    nulle hors ``blocked`` (écrite avant tout mouvement vers ``blocked``, D21) ;
    ``raison_blocage`` est facultative (motif de refus §7.3 ou échec fonctionnel
    §8.4, au choix de l'acteur à l'origine du blocage).

    Exclusions motivées (§9.4) : identifiant (nom du dossier), identité d'acteur
    (D16), état persistant supplémentaire (D17), compteur de tentatives (§8.2),
    valeurs calculées, références de Recipes (D29 — tracées aux journaux),
    informations d'orchestration (§6.2/D35 — structure ``ExecutionTask``).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    description: str | None = Field(default=None, max_length=20_000)
    criteres_acceptation: list[str] | None = Field(default=None, max_length=200)
    position_pre_blocage: Position | None = Field(default=None)
    raison_blocage: str | None = Field(default=None, max_length=2_000)


#: Positions où la fenêtre de mutation des exigences est ouverte (§4.3, D41) :
#: mutabilité tant que le dossier siège en ``backlog`` ou ``ready``, figé dès
#: l'entrée dans ``analysis`` (positions d'exécution, terminales et ``blocked``
#: hors fenêtre — une fonctionnalité bloquée a nécessairement franchi l'admission).
POSITIONS_FENETRE_MUTATION: frozenset[Position] = frozenset({Position.BACKLOG, Position.READY})


def fenetre_mutation_ouverte(position: Position) -> bool:
    """§4.3/D41 — la description et les critères sont-ils encore modifiables ?"""
    return position in POSITIONS_FENETRE_MUTATION


def verifier_invariants(document: FeatureYaml, position: Position) -> list[str]:
    """Invariants de nullité du §9.4 — motifs de violation (liste vide si conforme).

    Hors ``blocked`` : ``position_pre_blocage`` et ``raison_blocage`` sont nulles —
    les métadonnées ne contredisent jamais la position physique (§9.2). En
    ``blocked`` : la position pré-blocage est portée par les métadonnées (D21) et
    doit être présente ; ``raison_blocage`` reste facultative (§9.4).
    """
    motifs: list[str] = []
    if position is Position.BLOCKED:
        if document.position_pre_blocage is None:
            motifs.append("position pré-blocage manquante en blocked (invariant D21)")
    else:
        if document.position_pre_blocage is not None:
            motifs.append("position_pre_blocage non nulle hors blocked (§9.4)")
        if document.raison_blocage is not None:
            motifs.append("raison_blocage non nulle hors blocked (§9.4)")
    return motifs


def serialiser(document: FeatureYaml) -> str:
    """Sérialisation canonique (D41) — quatre clés toujours écrites, ordre fixe.

    YAML UTF-8, style bloc, Unicode non échappé ; les valeurs nulles sont écrites
    explicitement ``null``. L'ordre des clés suit l'ordre de déclaration du modèle
    (tableau §9.4) : ``sort_keys=False`` préserve cet ordre à la sérialisation.
    """
    donnees = document.model_dump(mode="json")  # Position → valeur texte ; None préservé
    texte: str = yaml.safe_dump(
        donnees,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )
    return texte


def decharger(texte: str) -> FeatureYaml:
    """Lecture stricte — clés inconnues refusées (D7/D23), erreurs propagées.

    Lève :class:`yaml.YAMLError` sur YAML invalide et
    :class:`~pydantic.ValidationError` (dérivée de ``ValueError``) sur contrat non
    conforme ; l'appelant (admission §4.2, scanner E10.4) traduit ces erreurs en
    motifs de refus journalisables (« Refus et motifs », §12). Un fichier vide ou
    ``null`` n'est pas un contrat valide : la stricte lecture exige une carte.
    """
    brut = yaml.safe_load(texte) if texte.strip() else None
    return FeatureYaml.model_validate(brut)
