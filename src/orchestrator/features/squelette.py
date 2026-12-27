"""Squelette d'un projet géré (§3.1/D33 — arbre §9.1 amendé ADR-045/046, toujours clos).

L'assistant de création (E10.10) produit l'arbre amendé par la spécification (ADR-045/D45,
ADR-046/D46) : dossier ``states/`` hébergeant les douze positions, espace machine
``.orchestrator/intents/pending``, et le manifeste racine ``project.yaml`` — contrat V1 repris
tel quel (D34, modèle
:class:`~orchestrator.models.project.Project`). Aucun fichier supplémentaire n'est créé à la
racine (§5.1 — l'arbre reste clos ; un fichier supplémentaire y serait signalé par le
contrôle d'intégrité §11). Le dossier parent hébergeant les racines n'est **jamais parcouru**
(D33) : l'usine ne connaît les projets que par son registre de configuration (§5.1)."""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path

import yaml

from orchestrator.features.positions import (
    Position,
    chemin_position,
    repertoire_etats,
)
from orchestrator.models.project import Project


def creer_squelette(
    racine: Path, identifiant: str, nom: str, description: str | None = None
) -> Project:
    """Crée le squelette géré dans ``racine`` — retourne le manifeste persisté.

    Lève :exc:`FileExistsError` si la racine est déjà peuplée (manifeste ou positions —
    aucune réécriture, doctrine write-once) ; ``ValidationError`` pydantic si l'identifiant
    ou le nom ne respectent pas le contrat V1 (D7/D34 — motif honnête remonté par l'appelant)."""
    manifeste = Project(id=identifiant, name=nom, description=description)  # contrat V1 (D34)
    if any(chemin_position(racine, position).is_dir() for position in Position) or (
        racine / "project.yaml"
    ).exists():
        raise FileExistsError("racine déjà peuplée — aucune réécriture (write-once)")
    racine.mkdir(parents=True, exist_ok=True)
    repertoire_etats(racine).mkdir(exist_ok=True)  # positions nestées sous states/ (ADR-045/D45)
    for position in Position:  # arbre §9.1 amendé — dossiers d'étapes sous states/
        chemin_position(racine, position).mkdir(exist_ok=True)
    # Recipes : plus de dépôt projet depuis D46/ADR-046 — stock unique au niveau
    # atelier (``storage.recipes_root``), une seule version disponible pour tous.
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True, exist_ok=True)
    # Manifeste — contrat V1 tel quel (D34), écriture atomique (§11.3).
    texte = yaml.safe_dump(
        manifeste.model_dump(mode="json"), allow_unicode=True, sort_keys=False
    )
    descriptor, temporaire = tempfile.mkstemp(dir=str(racine), suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(texte)
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, racine / "project.yaml")
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporaire)
        raise
    return manifeste
