"""Erreurs métier de la Software Factory V1.

Elles seront traduites en codes HTTP dans la couche API (jalon E4) ; aucune
d'entre elles ne doit jamais remonter brute jusqu'au client, et leurs messages
ne doivent contenir aucun chemin filesystem interne ni trace d'exception.
"""

from __future__ import annotations


class DomainError(Exception):
    """Racine commune des erreurs métier de la Software Factory."""


class ProjectNotFoundError(DomainError):
    """Le projet demandé n'existe pas (ou plus) sous l'identifiant donné."""

    def __init__(self, project_id: str) -> None:
        super().__init__(f"Projet introuvable : {project_id!r}.")
        self.project_id = project_id


class DuplicateProjectError(DomainError):
    """Création refusée : l'identifiant est déjà utilisé par un projet existant."""

    def __init__(self, project_id: str) -> None:
        super().__init__(f"Un projet avec l'identifiant {project_id!r} existe déjà.")
        self.project_id = project_id


class InvalidTransitionError(DomainError):
    """Changement de statut interdit par la machine à états du cycle de vie."""

    def __init__(self, source: str, target: str) -> None:
        super().__init__(f"Transition de statut interdite : {source!r} → {target!r}.")
        self.source = source
        self.target = target


class ProjectArchivedError(DomainError):
    """Tentative de modification d'un projet archivé : l'archivage met la
    fiche en lecture seule en V1 (décision D1, aucune restauration)."""

    def __init__(self, project_id: str) -> None:
        super().__init__(f"Le projet {project_id!r} est archivé : lecture seule.")
        self.project_id = project_id


class CorruptProjectDataError(DomainError):
    """Données projet absentes, illisibles ou hors schéma (YAML invalide)."""

    def __init__(self, detail: str = "") -> None:
        message = "Données projet corrompues ou invalides."
        if detail:
            message = f"{message} ({detail})"
        super().__init__(message)


class StorageError(DomainError):
    """Problème d'écriture ou de lecture filesystem (verrou, disque, permissions)."""


class UnsafePathError(DomainError):
    """Chemin ou identifiant refusé : risque de traversée de répertoire ou de lien
    symbolique pointant hors du répertoire de stockage. Le message ne contient
    jamais de chemin absolu interne."""
