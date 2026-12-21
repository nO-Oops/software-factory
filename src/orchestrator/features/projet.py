"""Lecteur du ``project.yaml`` racine — contrat du manifeste V1 repris tel quel (D34).

La décision D34 fixe : le fichier ``project.yaml`` siège à la racine du projet géré
et décrit le projet lui-même au **contrat du manifeste V1** (décisions D2, D6 à D9 :
identifiant slug immuable, nom, description, statut, horodatages UTC, métadonnées
contrôlées et bornées) — aucune évolution de schéma pour la V2. Le modèle
:class:`~orchestrator.models.project.Project` existant est donc réutilisé sans
altération ; ce module n'ajoute qu'un point d'entrée de lecture depuis une racine
arbitraire (le registre de projets, D44), distinct du parcours V1 ``projects/<id>/``.

Conformément à la doctrine des erreurs métier (:mod:`orchestrator.errors`) : messages
sans chemin filesystem interne, aucune remontée brute d'exception de parsing —
:exc:`CorruptProjectDataError` porte un motif lisible.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from orchestrator.errors import CorruptProjectDataError
from orchestrator.models.project import Project

#: Nom du descripteur de projet à la racine (§9.1, D34).
FICHIER_PROJET = "project.yaml"


def lire_projet(racine: Path) -> Project:
    """Lit et valide le manifeste projet d'une racine V2 — contrat V1 tel quel (D34).

    Lève :exc:`~orchestrator.errors.CorruptProjectDataError` si le fichier est absent,
    illisible, YAML invalide ou non conforme au contrat V1 (clés inconnues refusées,
    décision D7). La racine du projet est le périmètre opérationnel exclusif de
    l'usine (D33) : ce lecteur n'inspecte jamais le dossier parent.
    """
    chemin = racine / FICHIER_PROJET
    if not chemin.is_file():
        raise CorruptProjectDataError(f"{FICHIER_PROJET} absent de la racine du projet")
    try:
        texte = chemin.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CorruptProjectDataError("manifeste illisible") from exc

    try:
        data: Any = yaml.safe_load(texte)
    except yaml.YAMLError as exc:
        raise CorruptProjectDataError("manifeste illisible (YAML invalide)") from exc

    try:
        return Project.model_validate(data)
    except ValidationError as exc:
        erreurs = exc.errors()
        premier = erreurs[0].get("msg", "invalide") if erreurs else "invalide"
        raise CorruptProjectDataError(f"contrat V1 non respecté ({premier})") from exc
