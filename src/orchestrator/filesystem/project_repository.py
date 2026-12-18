"""Repository filesystem des projets (jalon E2).

Principes appliqués (cahier des charges §6) :

- le filesystem est la source de vérité : ``projects/<id>/project.yaml`` ;
- écritures atomiques : fichier temporaire → ``flush`` + ``fsync`` →
  ``os.replace`` (jamais d'état partiel visible) ;
- verrouillage simple par projet (``fcntl.flock`` sur ``<racine>/<id>.lock``)
  pour sérialiser les modifications concurrentes ;
- confinement strict : tout identifiant est validé contre le motif slug et le
  répertoire résolu doit rester dans la racine ; les liens symboliques sont
  refusés (anti-traversée de répertoire) ;
- aucune donnée sensible ni chemin interne dans les messages d'erreur.

Convention de verrouillage : les méthodes mutantes (``save_new``, ``update``,
``append_event``) ne prennent PAS elles-mêmes le verrou ; la couche service
(enveloppe chaque opération lire-modifier-écrire dans ``locked(...)``). Cela
couvre la fenêtre complète de cohérence, pas seulement l'écriture finale.
"""

from __future__ import annotations

import fcntl
import json
import logging
import os
import re
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml
from pydantic import ValidationError

from orchestrator.errors import (
    CorruptProjectDataError,
    DomainError,
    DuplicateProjectError,
    ProjectNotFoundError,
    StorageError,
    UnsafePathError,
)
from orchestrator.models.project import SLUG_PATTERN, Project, ProjectEvent

logger = logging.getLogger(__name__)

#: Nom du manifeste métier (seule source de vérité des données projet).
MANIFEST_FILENAME = "project.yaml"
#: Répertoire interne (historique d'audit, verrous éventuels futurs).
INTERNAL_DIRNAME = ".orchestrator"
HISTORY_DIRNAME = "history"
EVENTS_FILENAME = "events.jsonl"
README_FILENAME = "README.md"

#: Plafond de taille du manifeste YAML (protection contre les « bombes »).
MAX_MANIFEST_BYTES = 1 * 1024 * 1024  # 1 Mio
#: Délai d'attente maximal sur un verrou déjà détenu.
DEFAULT_LOCK_TIMEOUT_SECONDS = 5.0
#: Intervalle de sondage lors de l'attente d'un verrou.
_LOCK_POLL_SECONDS = 0.05

_SLUG_RE = re.compile(SLUG_PATTERN)

_README_TEMPLATE = """# {name}

- Identifiant technique : `{project_id}`
- Créé le : {created_at}

> Ce fichier est documentaire. La source de vérité métier est
> `project.yaml` à côté de celui-ci ; ne pas y copier de données métier.
"""


@dataclass(frozen=True)
class IntegrityIssue:
    """Anomalie détectée par le contrôle d'intégrité (fonctionnalité F7).

    Attributes:
        project_id: identifiant du projet concerné (ou ``(racine)`` pour une
            anomalie globale).
        kind: catégorie courte et stable (« missing_manifest », …) exploitable
            par les tests et, plus tard, par l'API/CLI.
        detail: description sans chemin filesystem absolu ni secret.
    """

    project_id: str
    kind: str
    detail: str


class ProjectRepository:
    """Accès filesystem aux projets : lecture, écriture atomique, verrous, intégrité."""

    def __init__(
        self,
        projects_root: Path,
        *,
        max_manifest_bytes: int = MAX_MANIFEST_BYTES,
        lock_timeout: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
    ) -> None:
        self._root = Path(projects_root)
        self._root.mkdir(parents=True, exist_ok=True)
        self._root = self._root.resolve()
        self._max_manifest_bytes = max_manifest_bytes
        self._lock_timeout = lock_timeout

    # ------------------------------------------------------------------
    # Chemins sécurisés
    # ------------------------------------------------------------------

    def _validate_id(self, project_id: str) -> None:
        """Refuse tout identifiant qui n'est pas un slug strict (défense en profondeur)."""
        if not isinstance(project_id, str) or not _SLUG_RE.fullmatch(project_id):
            raise UnsafePathError(f"Identifiant de projet non autorisé : {project_id!r}.")

    def _project_dir(self, project_id: str) -> Path:
        """Répertoire du projet, garanti à l'intérieur de la racine et non lié."""
        self._validate_id(project_id)
        candidate = self._root / project_id
        if candidate.is_symlink():
            raise UnsafePathError(f"Lien symbolique refusé pour le projet {project_id!r}.")
        resolved = candidate.resolve()
        if resolved != self._root / project_id:
            raise UnsafePathError(f"Chemin hors du répertoire de stockage pour {project_id!r}.")
        return candidate

    def _manifest_path(self, project_id: str) -> Path:
        return self._project_dir(project_id) / MANIFEST_FILENAME

    def _history_dir(self, project_id: str) -> Path:
        return self._project_dir(project_id) / INTERNAL_DIRNAME / HISTORY_DIRNAME

    def _lock_path(self, project_id: str) -> Path:
        self._validate_id(project_id)
        return self._root / f"{project_id}.lock"

    # ------------------------------------------------------------------
    # Verrouillage simple par projet
    # ------------------------------------------------------------------

    @contextmanager
    def locked(self, project_id: str) -> Iterator[None]:
        """Contexte de possession exclusive du verrou d'un projet.

        Attend jusqu'à ``lock_timeout`` secondes ; lève ``StorageError`` sinon.
        Le fichier de verrou vit à la racine (``<id>.lock``) afin de pouvoir
        verrouiller dès la création, avant même que le répertoire n'existe.
        """
        lock_path = self._lock_path(project_id)
        descriptor = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
        acquired = False
        deadline = time.monotonic() + self._lock_timeout
        try:
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise StorageError(
                            "Opération annulée : un autre traitement occupe "
                            f"le projet {project_id!r}."
                        ) from None
                    time.sleep(_LOCK_POLL_SECONDS)
            yield
        finally:
            if acquired:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
                finally:
                    os.close(descriptor)
            else:
                os.close(descriptor)

    # ------------------------------------------------------------------
    # Lecture / écriture du manifeste
    # ------------------------------------------------------------------

    def _read_manifest(self, project_id: str) -> Project:
        manifest = self._manifest_path(project_id)
        try:
            size = manifest.stat().st_size
        except OSError as exc:
            raise CorruptProjectDataError(f"manifeste illisible ({exc.strerror})") from exc
        if size > self._max_manifest_bytes:
            raise CorruptProjectDataError("manifeste trop volumineux")
        try:
            raw_text = manifest.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise CorruptProjectDataError(f"manifeste illisible ({type(exc).__name__})") from exc
        try:
            data: Any = yaml.safe_load(raw_text)
        except yaml.YAMLError:
            raise CorruptProjectDataError("YAML invalide") from None
        if not isinstance(data, dict):
            raise CorruptProjectDataError("une carte YAML est attendue")
        try:
            project = Project.model_validate(data)
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ())) or "manifeste"
            raise CorruptProjectDataError(f"schéma non respecté ({location})") from exc
        if project.id != project_id:
            raise CorruptProjectDataError("incohérence entre l'identifiant et le répertoire")
        return project

    def _write_manifest_atomic(self, project: Project) -> None:
        """Écriture atomique : temporaire → fsync → os.replace → fsync du répertoire."""
        directory = self._project_dir(project.id)
        payload = project.model_dump(mode="json", exclude_none=True)
        text = yaml.safe_dump(
            payload, sort_keys=False, allow_unicode=True, default_flow_style=False
        )
        temporary = directory / f".{project.id}.{uuid4().hex[:8]}.yaml.tmp"
        try:
            with open(temporary, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, directory / MANIFEST_FILENAME)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise StorageError(f"Échec d'écriture du manifeste ({exc.strerror}).") from exc
        # Persistance de l'entrée de répertoire (meilleure effort, non bloquant).
        try:
            directory_fd = os.open(str(directory), os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:  # pragma: no cover - dépend du système de fichiers
            logger.debug("fsync du répertoire indisponible pour %s", project.id)

    # ------------------------------------------------------------------
    # Opérations publiques
    # ------------------------------------------------------------------

    def exists(self, project_id: str) -> bool:
        """Vrai si un répertoire de projet plausible existe pour cet identifiant."""
        try:
            directory = self._project_dir(project_id)
        except DomainError:
            return False
        return directory.is_dir()

    def get(self, project_id: str) -> Project:
        """Lit un projet ; lève ``ProjectNotFoundError`` ou ``CorruptProjectDataError``."""
        directory = self._project_dir(project_id)
        if not directory.is_dir():
            raise ProjectNotFoundError(project_id)
        if not (directory / MANIFEST_FILENAME).is_file():
            raise CorruptProjectDataError(f"{MANIFEST_FILENAME} absent")
        return self._read_manifest(project_id)

    def save_new(self, project: Project) -> None:
        """Crée le répertoire, le manifeste, le README et l'espace historique.

        Lève ``DuplicateProjectError`` si l'identifiant est déjà pris. En cas
        d'échec en cours de création, le répertoire partiellement écrit est
        supprimé (rollback) pour ne pas laisser de vestige incohérent.
        """
        self._validate_id(project.id)
        directory = self._root / project.id
        if directory.exists() or directory.is_symlink():
            raise DuplicateProjectError(project.id)
        directory.mkdir()
        try:
            self._write_manifest_atomic(project)
            (directory / README_FILENAME).write_text(
                _README_TEMPLATE.format(
                    name=project.name,
                    project_id=project.id,
                    created_at=project.created_at.isoformat(),
                ),
                encoding="utf-8",
            )
            self._history_dir(project.id).mkdir(parents=True)
        except Exception:
            shutil.rmtree(directory, ignore_errors=True)
            raise

    def update(self, project: Project) -> None:
        """Remplace le manifeste d'un projet existant (atomiquement)."""
        if not self.exists(project.id):
            raise ProjectNotFoundError(project.id)
        self._write_manifest_atomic(project)

    def list_projects(self) -> list[Project]:
        """Balaye la racine et retourne les projets lisibles.

        Les entrées corrompues sont ignorées (journalisées en avertissement)
        plutôt que de faire échouer tout le balayage — exigence §5.3/§14 du
        cahier des charges. Le tri métier appartient à la couche service.
        """
        projects: list[Project] = []
        for project_id in self.iter_candidate_ids():
            try:
                projects.append(self.get(project_id))
            except DomainError as exc:
                logger.warning(
                    "Projet ignoré lors du balayage : %s (%s)", project_id, type(exc).__name__
                )
        return projects

    def iter_candidate_ids(self) -> list[str]:
        """Identifiants plausibles sous la racine (répertoires conformes au slug)."""
        if not self._root.is_dir():  # pragma: no cover - garanti par __init__
            return []
        candidates = [
            entry.name
            for entry in self._root.iterdir()
            if entry.is_dir() and not entry.name.startswith(".") and _SLUG_RE.fullmatch(entry.name)
        ]
        return sorted(candidates)

    # ------------------------------------------------------------------
    # Historique d'audit (§13)
    # ------------------------------------------------------------------

    def append_event(self, event: ProjectEvent) -> None:
        """Ajoute un événement en fin de fichier JSONL (append + fsync)."""
        if not self.exists(event.project_id):
            raise ProjectNotFoundError(event.project_id)
        history = self._history_dir(event.project_id)
        history.mkdir(parents=True, exist_ok=True)
        try:
            with open(history / EVENTS_FILENAME, "a", encoding="utf-8") as handle:
                handle.write(event.model_dump_json())
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            raise StorageError(f"Échec d'écriture de l'historique ({exc.strerror}).") from exc

    def read_events(self, project_id: str) -> list[ProjectEvent]:
        """Relit l'historique d'un projet ; les lignes invalides sont ignorées."""
        events_file = self._history_dir(project_id) / EVENTS_FILENAME
        if not events_file.is_file():
            return []
        events: list[ProjectEvent] = []
        try:
            lines = events_file.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            logger.warning("Historique illisible pour le projet %s", project_id)
            return []
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                events.append(ProjectEvent.model_validate(json.loads(line)))
            except (json.JSONDecodeError, ValidationError):
                logger.warning(
                    "Ligne d'historique invalide ignorée : projet=%s ligne=%d", project_id, number
                )
        return events

    # ------------------------------------------------------------------
    # Contrôle d'intégrité (F7)
    # ------------------------------------------------------------------

    _ALLOWED_TOP_LEVEL_ENTRIES = frozenset({MANIFEST_FILENAME, README_FILENAME, INTERNAL_DIRNAME})

    def integrity_check(self) -> list[IntegrityIssue]:
        """Contrôle complet du stockage ; n'échoue jamais, agrège les anomalies.

        Couvre : présence du manifeste, lisibilité, taille, validité YAML et
        schéma, cohérence identifiant/répertoire, liens symboliques et entrées
        inattendues à la racine d'un projet.
        """
        issues: list[IntegrityIssue] = []
        for entry in sorted(self._root.iterdir()):
            if entry.name.startswith("."):
                continue
            if entry.is_symlink():
                issues.append(
                    IntegrityIssue(entry.name, "symlink_detected", "lien symbolique à la racine")
                )
                continue
            if not entry.is_dir() or not _SLUG_RE.fullmatch(entry.name):
                continue  # fichiers de verrou, divers : ignorés par conception
            project_id = entry.name
            issues.extend(self._check_project_integrity(project_id, entry))
        return issues

    def _check_project_integrity(self, project_id: str, directory: Path) -> list[IntegrityIssue]:
        issues: list[IntegrityIssue] = []
        for child in sorted(directory.iterdir()):
            if child.is_symlink():
                issues.append(
                    IntegrityIssue(project_id, "symlink_detected", f"entrée liée : {child.name}")
                )
            elif child.name not in self._ALLOWED_TOP_LEVEL_ENTRIES:
                issues.append(
                    IntegrityIssue(
                        project_id, "unexpected_entry", f"entrée inattendue : {child.name}"
                    )
                )
        manifest = directory / MANIFEST_FILENAME
        if not manifest.is_file():
            issues.append(
                IntegrityIssue(project_id, "missing_manifest", f"{MANIFEST_FILENAME} absent")
            )
            return issues
        try:
            self._read_manifest(project_id)
        except CorruptProjectDataError as exc:
            detail = str(exc)
            kind = "invalid_yaml" if "YAML" in detail else "invalid_content"
            issues.append(IntegrityIssue(project_id, kind, detail))
        except DomainError as exc:  # defensif : _read_manifest ne lève que Corrupt…
            issues.append(IntegrityIssue(project_id, "unreadable", str(exc)))
        return issues
