"""Lecteur du ``project.yaml`` racine — contrat du manifeste V1 repris tel quel (D34).

La décision D34 fixe : le fichier ``project.yaml`` siège à la racine du projet géré
et décrit le projet lui-même au **contrat du manifeste V1** (décisions D2, D6 à D9 :
identifiant slug immuable, nom, description, statut, horodatages UTC, métadonnées
contrôlées et bornées) — aucune évolution de schéma pour la V2. Le modèle
:class:`~orchestrator.models.project.Project` existant est donc réutilisé sans
altération ; ce module ajoute un point d'entrée de lecture depuis une racine
arbitraire (le registre de projets, D44), distinct du parcours V1 ``projects/<id>/``,
et — depuis E10.11 — le point d'entrée d'édition du manifeste (§3.1/D34 : nom,
description ; identifiant, statut et date de création immuables — D7).

Conformément à la doctrine des erreurs métier (:mod:`orchestrator.errors`) : messages
sans chemin filesystem interne, aucune remontée brute d'exception de parsing —
:exc:`CorruptProjectDataError` porte un motif lisible.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from orchestrator.errors import CorruptProjectDataError
from orchestrator.models.project import Project, utc_now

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


def modifier_projet(
    racine: Path, nom: str | None = None, description: str | None = None
) -> tuple[Project, list[str]]:
    """§3.1/D34 — édite le manifeste racine d'un projet géré (nom, description).

    Contrat V1 repris tel quel : champ absent = inchangé ; ``description`` vidée
    efface la description (sémantique PATCH, D7). ``id``, ``status`` et
    ``created_at`` ne sont jamais modifiables par cette voie. Sans changement
    effectif, aucune écriture ni événement n'est émis (doctrine V1). Écriture
    atomique (§11.3 — mkstemp + fsync + replace), même format que la création
    du squelette (D34). Retourne le manifeste et la liste des champs modifiés.

    Lève :exc:`~orchestrator.errors.CorruptProjectDataError` si le manifeste est
    absent ou invalide, ou si la modification viole le contrat V1 (nom vide par
    exemple) — aucune écriture dans ce cas. L'écriture elle-même peut lever
    :exc:`OSError` (motif honnête, rien de partiel sur disque).
    """
    manifeste = lire_projet(racine)  # lecture stricte — contrat V1 (D34/D7)
    modifies: list[str] = []
    if nom is not None and nom != manifeste.name:
        manifeste.name = nom
        modifies.append("nom")
    if description is not None and description != (manifeste.description or ""):
        manifeste.description = description or None  # chaîne vide — efface (sémantique V1)
        modifies.append("description")
    if not modifies:  # sans changement effectif — aucune écriture, aucun événement
        return manifeste, []
    manifeste.updated_at = utc_now()
    try:  # re-contrôle intégral du contrat avant toute écriture (D7)
        valide = Project.model_validate(manifeste.model_dump())
    except ValidationError as exc:
        erreurs = exc.errors()
        premier = str(erreurs[0].get("msg", "invalide")) if erreurs else "invalide"
        motif = f"modification rejetée par le contrat V1 ({premier})"
        raise CorruptProjectDataError(motif) from exc
    texte = yaml.safe_dump(valide.model_dump(mode="json"), allow_unicode=True, sort_keys=False)
    descriptor, temporaire = tempfile.mkstemp(dir=str(racine), suffix=".tmp")
    try:  # écriture atomique (§11.3) — même motif que la création du squelette
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(texte)
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, racine / FICHIER_PROJET)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporaire)
        raise
    return valide, modifies
