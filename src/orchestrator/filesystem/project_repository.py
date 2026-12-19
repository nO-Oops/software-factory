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
- durcissement E8.1 : chaque accès passe par des descripteurs de répertoire
  ouverts avec ``O_NOFOLLOW`` ; les chemins sont parcourus composante par
  composante depuis la racine (``dir_fd``/``openat``), si bien qu'un lien
  symbolique sur n'importe quel maillon — répertoire projet, ``project.yaml``,
  ``.orchestrator``, ``history``, ``events.jsonl``, ``<id>.lock`` — provoque
  ``ELOOP``, traduit en ``UnsafePathError``. Aucune lecture ni écriture ne
  peut ainsi franchir la racine par un lien ;
- limite résiduelle documentée : un acteur disposant déjà des droits
  d'écriture sur le stockage peut tenter des substitutions pendant une
  fenêtre très courte
  (TOCTOU) ; ``O_NOFOLLOW`` et le verrou applicatif réduisent mais
  n'éliminent pas ce risque. Support POSIX uniquement (``fcntl``, ``dir_fd``),
  cohérent avec la cible V1 ;
- aucune donnée sensible ni chemin interne dans les messages d'erreur.

Convention de verrouillage : les méthodes mutantes (``save_new``, ``update``,
``append_event``) ne prennent PAS elles-mêmes le verrou ; la couche service
(enveloppe chaque opération lire-modifier-écrire dans ``locked(...)``). Cela
couvre la fenêtre complète de cohérence, pas seulement l'écriture finale.
"""

from __future__ import annotations

import errno
import fcntl
import json
import logging
import os
import re
import shutil
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn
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

#: Drapeaux « répertoire sans suivi de lien » (durcissement E8.1). ``getattr``
#: défensif : les deux drapeaux existent sur POSIX (cible V1), absents ailleurs.
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIR_OPEN_FLAGS = os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW
#: Taille de bloc utilisée pour les lectures/écritures par descripteur.
_IO_CHUNK_BYTES = 65536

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

    def _open_root_fd(self) -> int:
        """Descripteur de la racine, ouvert sans suivi de lien (E8.1).

        Fermeture à la charge de l'appelant. Si la racine elle-même avait été
        remplacée par un lien depuis l'initialisation, ``ELOOP`` remonte en
        ``StorageError`` : panne d'infrastructure bruyante plutôt que repli
        silencieux.
        """
        try:
            return os.open(str(self._root), _DIR_OPEN_FLAGS)
        except OSError as exc:
            raise StorageError(f"Racine de stockage inaccessible ({exc.strerror}).") from exc

    @staticmethod
    def _raise_on_link_anomaly(exc: OSError, contexte: str) -> NoReturn:
        """Traduit une anomalie d'ouverture de chemin en erreur métier explicite.

        ``ELOOP`` (maillon lié) et ``ENOTDIR`` (maillon non-répertoire) deviennent
        des ``UnsafePathError`` ; tout autre ``OSError`` un ``StorageError``.
        """
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise UnsafePathError(
                f"Chemin refusé pour {contexte!r} (lien symbolique ou entrée non-répertoire)."
            ) from exc
        raise StorageError(f"Accès au stockage impossible ({exc.strerror}).") from exc

    @contextmanager
    def _project_dir_fd(self, project_id: str) -> Iterator[tuple[int, int]]:
        """Descripteurs ``(racine, projet)`` validés sans jamais suivre un lien.

        ``ProjectNotFoundError`` si le répertoire manque, ``UnsafePathError`` si
        un maillon du chemin est lié (E8.1). Les deux descripteurs sont fermés
        à la sortie du contexte.
        """
        self._validate_id(project_id)
        root_fd = self._open_root_fd()
        try:
            try:
                project_fd = os.open(project_id, _DIR_OPEN_FLAGS, dir_fd=root_fd)
            except FileNotFoundError:
                raise ProjectNotFoundError(project_id) from None
            except OSError as exc:
                self._raise_on_link_anomaly(exc, project_id)
            try:
                yield root_fd, project_fd
            finally:
                os.close(project_fd)
        finally:
            os.close(root_fd)

    def _ensure_subdir(self, name: str, parent_fd: int) -> int:
        """Ouvre ou crée ``name`` sous ``parent_fd``, sans jamais suivre un lien.

        Retourne un descripteur de répertoire (fermeture à la charge de
        l'appelant). Un maillon lié ou non-répertoire lève ``UnsafePathError`` ;
        la création concurrente (``EEXIST``) est revérifiée par la réouverture
        ``O_NOFOLLOW | O_DIRECTORY`` finale.
        """
        try:
            return os.open(name, _DIR_OPEN_FLAGS, dir_fd=parent_fd)
        except FileNotFoundError:
            pass
        except OSError as exc:
            self._raise_on_link_anomaly(exc, name)
        try:
            os.mkdir(name, dir_fd=parent_fd)
        except FileExistsError:
            pass  # création concurrente : la réouverture ci-dessous tranche
        except OSError as exc:
            raise StorageError(f"Création de répertoire impossible ({exc.strerror}).") from exc
        try:
            return os.open(name, _DIR_OPEN_FLAGS, dir_fd=parent_fd)
        except OSError as exc:
            self._raise_on_link_anomaly(exc, name)

    @staticmethod
    def _write_all(descripteur: int, donnees: bytes) -> None:
        """Écriture intégrale : ``os.write`` peut effectuer des écritures partielles."""
        vue = memoryview(donnees)
        while vue:
            ecrit = os.write(descripteur, vue)
            vue = vue[ecrit:]

    @staticmethod
    def _unlink_quietly(nom: str, dir_fd: int) -> None:
        """Suppression silencieuse d'un temporaire orphané (meilleur effort)."""
        with suppress(OSError):
            os.unlink(nom, dir_fd=dir_fd)

    # ------------------------------------------------------------------
    # Verrouillage simple par projet
    # ------------------------------------------------------------------

    @contextmanager
    def locked(self, project_id: str) -> Iterator[None]:
        """Contexte de possession exclusive du verrou d'un projet.

        Attend jusqu'à ``lock_timeout`` secondes ; lève ``StorageError`` sinon.
        Le fichier de verrou vit à la racine (``<id>.lock``) afin de pouvoir
        verrouiller dès la création, avant même que le répertoire n'existe.
        E8.1 : le verrou est ouvert depuis le descripteur de la racine avec
        ``O_NOFOLLOW`` — un ``<id>.lock`` lié est refusé plutôt qu'utilisé
        comme passerelle vers l'extérieur de la racine.
        """
        self._validate_id(project_id)
        root_fd = self._open_root_fd()
        acquired = False
        deadline = time.monotonic() + self._lock_timeout
        try:
            try:
                descriptor = os.open(
                    f"{project_id}.lock",
                    os.O_CREAT | os.O_RDWR | _O_NOFOLLOW,
                    0o644,
                    dir_fd=root_fd,
                )
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise UnsafePathError(
                        f"Lien symbolique refusé pour le verrou {project_id!r}."
                    ) from exc
                raise StorageError(f"Verrou inaccessible ({exc.strerror}).") from exc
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
        finally:
            os.close(root_fd)

    # ------------------------------------------------------------------
    # Lecture / écriture du manifeste
    # ------------------------------------------------------------------

    def _read_manifest(self, project_id: str) -> Project:
        """Lit et valide le manifeste via des descripteurs sans suivi de lien.

        E8.1 : le manifeste est ouvert ``O_NOFOLLOW`` — un ``project.yaml`` lié
        lève ``UnsafePathError`` au lieu d'être lu depuis l'extérieur de la
        racine. La borne de taille est appliquée pendant la lecture (flux),
        sans confiance dans un ``stat`` préalable susceptible de mentir.
        """
        with self._project_dir_fd(project_id) as (_root_fd, project_fd):
            try:
                fichier_fd = os.open(
                    MANIFEST_FILENAME, os.O_RDONLY | _O_NOFOLLOW, dir_fd=project_fd
                )
            except FileNotFoundError:
                raise CorruptProjectDataError(f"{MANIFEST_FILENAME} absent") from None
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise UnsafePathError(
                        f"Lien symbolique refusé pour {MANIFEST_FILENAME!r}."
                    ) from exc
                raise CorruptProjectDataError(f"manifeste illisible ({exc.strerror})") from exc
            morceaux: list[bytes] = []
            total = 0
            try:
                while True:
                    morceau = os.read(fichier_fd, _IO_CHUNK_BYTES)
                    if not morceau:
                        break
                    total += len(morceau)
                    if total > self._max_manifest_bytes:
                        raise CorruptProjectDataError("manifeste trop volumineux")
                    morceaux.append(morceau)
            finally:
                os.close(fichier_fd)
        try:
            raw_text = b"".join(morceaux).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CorruptProjectDataError("manifeste illisible (UnicodeDecodeError)") from exc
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

    @staticmethod
    def _refuser_manifest_lie(directory_fd: int) -> None:
        """Refus explicite si ``project.yaml`` existe déjà sous forme de lien.

        Sans ce contrôle, ``os.replace`` remplacerait le lien par le fichier
        temporaire (``rename`` ne suit pas la destination) : l'écriture
        réussirait et effacerait discrètement la trace de falsification.
        E8.1 : on préfère un refus franc — l'anomalie reste visible pour
        l'opérateur (et signalée par le contrôle d'intégrité).
        """
        try:
            infos = os.stat(MANIFEST_FILENAME, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            return  # création initiale : aucune entrée à contrôler
        if stat.S_ISLNK(infos.st_mode):
            raise UnsafePathError(f"Lien symbolique refusé pour {MANIFEST_FILENAME!r}.")

    def _write_manifest_atomic(self, project: Project) -> None:
        """Écriture atomique : temporaire → fsync → ``os.replace`` → fsync répertoire.

        E8.1 : toutes les opérations utilisent le descripteur du répertoire
        projet (``dir_fd``) avec des noms relatifs ; le remplacement est fait
        par paires de noms dans le même descripteur, jamais par chemins
        absolus susceptibles de traverser un lien. L'atomicité et la
        persistance (fsync fichier puis répertoire) sont préservées.
        """
        payload = project.model_dump(mode="json", exclude_none=True)
        text = yaml.safe_dump(
            payload, sort_keys=False, allow_unicode=True, default_flow_style=False
        )
        temporary = f".{project.id}.{uuid4().hex[:8]}.yaml.tmp"
        with self._project_dir_fd(project.id) as (_root_fd, directory_fd):
            self._refuser_manifest_lie(directory_fd)
            try:
                fichier_fd = os.open(
                    temporary,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW,
                    0o644,
                    dir_fd=directory_fd,
                )
            except OSError as exc:
                raise StorageError(f"Échec d'écriture du manifeste ({exc.strerror}).") from exc
            try:
                self._write_all(fichier_fd, text.encode("utf-8"))
                os.fsync(fichier_fd)
            finally:
                os.close(fichier_fd)
            try:
                os.replace(
                    temporary,
                    MANIFEST_FILENAME,
                    src_dir_fd=directory_fd,
                    dst_dir_fd=directory_fd,
                )
            except OSError as exc:
                self._unlink_quietly(temporary, directory_fd)
                raise StorageError(f"Échec d'écriture du manifeste ({exc.strerror}).") from exc
            # Persistance de l'entrée de répertoire (meilleur effort, non bloquant).
            try:
                os.fsync(directory_fd)
            except OSError:  # pragma: no cover - dépend du système de fichiers
                logger.debug("fsync du répertoire indisponible pour %s", project.id)

    # ------------------------------------------------------------------
    # Opérations publiques
    # ------------------------------------------------------------------

    def exists(self, project_id: str) -> bool:
        """Vrai si un répertoire de projet plausible existe pour cet identifiant.

        E8.1 : l'existence est vérifiée par ouverture ``O_NOFOLLOW`` du
        répertoire ; un projet lié ou malformé vaut simplement ``False``
        (parité avec l'ancien comportement : les ``DomainError`` sont avalées).
        """
        try:
            self._validate_id(project_id)
            root_fd = self._open_root_fd()
            try:
                try:
                    project_fd = os.open(project_id, _DIR_OPEN_FLAGS, dir_fd=root_fd)
                except FileNotFoundError:
                    return False
                except OSError as exc:
                    self._raise_on_link_anomaly(exc, project_id)
                os.close(project_fd)
                return True
            finally:
                os.close(root_fd)
        except DomainError:
            return False

    def get(self, project_id: str) -> Project:
        """Lit un projet ; lève ``ProjectNotFoundError``, ``UnsafePathError`` ou
        ``CorruptProjectDataError``.

        E8.1 : la traversée se fait par descripteurs sans suivi de lien ; le
        diagnostic « manifeste absent » est porté par ``_read_manifest``.
        """
        return self._read_manifest(project_id)

    def save_new(self, project: Project) -> None:
        """Crée le répertoire, le manifeste, le README et l'espace historique.

        Lève ``DuplicateProjectError`` si l'identifiant est déjà pris. En cas
        d'échec en cours de création, le répertoire partiellement écrit est
        supprimé (rollback) pour ne pas laisser de vestige incohérent.

        E8.1 : la création du répertoire est un ``mkdir`` relatif à la racine
        (atomique vis-à-vis des doublons, plus de check-then-act fallacieux) ;
        les écritures internes passent par ``dir_fd`` avec ``O_NOFOLLOW``.
        """
        self._validate_id(project.id)
        root_fd = self._open_root_fd()
        try:
            try:
                os.mkdir(project.id, dir_fd=root_fd)
            except OSError as exc:
                if exc.errno == errno.EEXIST:
                    raise DuplicateProjectError(project.id) from exc
                raise StorageError(
                    f"Création du répertoire impossible ({exc.strerror})."
                ) from exc
            try:
                self._write_manifest_atomic(project)
                readme = _README_TEMPLATE.format(
                    name=project.name,
                    project_id=project.id,
                    created_at=project.created_at.isoformat(),
                ).encode("utf-8")
                with self._project_dir_fd(project.id) as (_root, directory_fd):
                    fichier_fd = os.open(
                        README_FILENAME,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW,
                        0o644,
                        dir_fd=directory_fd,
                    )
                    try:
                        self._write_all(fichier_fd, readme)
                    finally:
                        os.close(fichier_fd)
                with self._project_dir_fd(project.id) as (_root, directory_fd):
                    interne_fd = self._ensure_subdir(INTERNAL_DIRNAME, directory_fd)
                    try:
                        self._ensure_subdir(HISTORY_DIRNAME, interne_fd)
                    finally:
                        os.close(interne_fd)
            except Exception:
                shutil.rmtree(self._root / project.id, ignore_errors=True)
                raise
        finally:
            os.close(root_fd)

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
        """Identifiants plausibles sous la racine (répertoires conformes au slug).

        E8.1 : le balayage se fait depuis le descripteur de la racine et les
        répertoires liés sont exclus d'emblée (``follow_symlinks=False``), en
        plus du filtrage slug habituel.
        """
        root_fd = self._open_root_fd()
        try:
            candidates = [
                entry.name
                for entry in os.scandir(root_fd)
                if not entry.name.startswith(".")
                and entry.is_dir(follow_symlinks=False)
                and _SLUG_RE.fullmatch(entry.name)
            ]
        finally:
            os.close(root_fd)
        return sorted(candidates)

    # ------------------------------------------------------------------
    # Historique d'audit (§13)
    # ------------------------------------------------------------------

    def append_event(self, event: ProjectEvent) -> None:
        """Ajoute un événement en fin de fichier JSONL (append + fsync).

        E8.1 : le projet doit exister ; ``.orchestrator``, ``history`` et
        ``events.jsonl`` sont atteints par des descripteurs ``O_NOFOLLOW``.
        Un répertoire ou fichier lié sur cette chaîne est refusé
        (``UnsafePathError``) au lieu d'écrire hors de la racine.
        """
        self._validate_id(event.project_id)
        ligne = (event.model_dump_json() + "\n").encode("utf-8")
        root_fd = self._open_root_fd()
        descripteurs: list[int] = []
        try:
            try:
                projet_fd = os.open(event.project_id, _DIR_OPEN_FLAGS, dir_fd=root_fd)
            except FileNotFoundError:
                raise ProjectNotFoundError(event.project_id) from None
            except OSError as exc:
                self._raise_on_link_anomaly(exc, event.project_id)
            descripteurs.append(projet_fd)
            base_fd = projet_fd
            for nom in (INTERNAL_DIRNAME, HISTORY_DIRNAME):
                sous_fd = self._ensure_subdir(nom, base_fd)
                descripteurs.append(sous_fd)
                base_fd = sous_fd
            try:
                fichier_fd = os.open(
                    EVENTS_FILENAME,
                    os.O_WRONLY | os.O_APPEND | os.O_CREAT | _O_NOFOLLOW,
                    0o644,
                    dir_fd=base_fd,
                )
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise UnsafePathError(
                        f"Lien symbolique refusé pour {EVENTS_FILENAME!r}."
                    ) from exc
                raise StorageError(f"Historique inaccessible ({exc.strerror}).") from exc
            try:
                self._write_all(fichier_fd, ligne)
                os.fsync(fichier_fd)
            finally:
                os.close(fichier_fd)
        finally:
            for descripteur in reversed(descripteurs):
                os.close(descripteur)

    def read_events(self, project_id: str) -> list[ProjectEvent]:
        """Relit l'historique d'un projet ; les lignes invalides sont ignorées.

        Une chaîne incomplète (projet, ``.orchestrator`` ou ``history`` absent,
        ``events.jsonl`` absent) vaut historique vide — parité avec l'ancien
        comportement. En revanche, un maillon lié est refusé (E8.1) : un état
        falsifié doit être visible, pas masqué par un ``[]`` silencieux.
        """
        self._validate_id(project_id)
        root_fd = self._open_root_fd()
        descripteurs: list[int] = []
        morceaux: list[bytes] = []
        try:
            base_fd = root_fd
            chaine_complete = True
            for nom in (project_id, INTERNAL_DIRNAME, HISTORY_DIRNAME):
                try:
                    fd = os.open(nom, _DIR_OPEN_FLAGS, dir_fd=base_fd)
                except FileNotFoundError:
                    chaine_complete = False
                    break
                except OSError as exc:
                    self._raise_on_link_anomaly(exc, project_id)
                descripteurs.append(fd)
                base_fd = fd
            if chaine_complete:
                try:
                    fichier_fd = os.open(
                        EVENTS_FILENAME, os.O_RDONLY | _O_NOFOLLOW, dir_fd=base_fd
                    )
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    if exc.errno == errno.ELOOP:
                        raise UnsafePathError(
                            f"Lien symbolique refusé pour {EVENTS_FILENAME!r}."
                        ) from exc
                    logger.warning("Historique illisible pour le projet %s", project_id)
                else:
                    try:
                        while True:
                            morceau = os.read(fichier_fd, _IO_CHUNK_BYTES)
                            if not morceau:
                                break
                            morceaux.append(morceau)
                    finally:
                        os.close(fichier_fd)
        finally:
            for descripteur in reversed(descripteurs):
                os.close(descripteur)
        if not morceaux:
            return []
        try:
            contenu = b"".join(morceaux).decode("utf-8")
        except UnicodeDecodeError:
            logger.warning("Historique illisible pour le projet %s", project_id)
            return []
        events: list[ProjectEvent] = []
        for number, line in enumerate(contenu.splitlines(), start=1):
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
    #: Entrées tolérées dans ``.orchestrator`` (E8.6).
    _ALLOWED_INTERNAL_ENTRIES = frozenset({HISTORY_DIRNAME})
    #: Entrées tolérées dans ``history`` (E8.6).
    _ALLOWED_HISTORY_ENTRIES = frozenset({EVENTS_FILENAME})

    def integrity_check(self) -> list[IntegrityIssue]:
        """Contrôle complet du stockage ; n'échoue jamais, agrège les anomalies.

        Couvre : présence du manifeste, lisibilité, taille, validité YAML et
        schéma, cohérence identifiant/répertoire, liens symboliques et entrées
        inattendues — y compris en descendant dans ``.orchestrator`` et
        ``history`` (E8.6). Toute erreur d'accès filesystem est agrégée sous
        forme d'anomalie exploitable (« unreadable_root », « unreadable_project »)
        au lieu de faire planter le contrôle entier ; aucune anomalie n'entraîne
        de suppression automatique.

        Kinds produits : ``symlink_detected``, ``unexpected_entry``,
        ``missing_manifest``, ``missing_history``, ``invalid_yaml``,
        ``invalid_content``, ``unreadable``, ``unreadable_root``,
        ``unreadable_project``.
        """
        issues: list[IntegrityIssue] = []
        try:
            root_fd = self._open_root_fd()
        except StorageError as exc:
            return [IntegrityIssue("(racine)", "unreadable_root", str(exc))]
        try:
            try:
                with os.scandir(root_fd) as flux:
                    noms = sorted(entree.name for entree in flux)
            except OSError as exc:
                return [
                    IntegrityIssue(
                        "(racine)",
                        "unreadable_root",
                        f"listage de la racine impossible ({exc.strerror})",
                    )
                ]
            for name in noms:
                if name.startswith("."):
                    continue
                try:
                    infos = os.stat(name, dir_fd=root_fd, follow_symlinks=False)
                except OSError as exc:
                    issues.append(
                        IntegrityIssue(
                            name, "unreadable_project", f"entrée ininspectable ({exc.strerror})"
                        )
                    )
                    continue
                if stat.S_ISLNK(infos.st_mode):
                    issues.append(
                        IntegrityIssue(name, "symlink_detected", "lien symbolique à la racine")
                    )
                    continue
                if not stat.S_ISDIR(infos.st_mode) or not _SLUG_RE.fullmatch(name):
                    continue  # fichiers de verrou, divers : ignorés par conception
                issues.extend(self._check_project_integrity(name, root_fd))
        finally:
            os.close(root_fd)
        return issues

    def _check_project_integrity(self, project_id: str, root_fd: int) -> list[IntegrityIssue]:
        """Inspecte un projet depuis le descripteur de la racine (E8.1/E8.6).

        Chaque étape (ouverture, listage, manifeste, espace interne) est
        protégée : une erreur d'accès produit une anomalie agrégée et permet
        de continuer le contrôle des autres projets.
        """
        issues: list[IntegrityIssue] = []
        try:
            projet_fd = os.open(project_id, _DIR_OPEN_FLAGS, dir_fd=root_fd)
        except OSError as exc:
            return [
                IntegrityIssue(
                    project_id,
                    "unreadable_project",
                    f"ouverture du répertoire impossible ({exc.strerror})",
                )
            ]
        try:
            try:
                with os.scandir(projet_fd) as flux:
                    enfants = sorted(entree.name for entree in flux)
            except OSError as exc:
                issues.append(
                    IntegrityIssue(
                        project_id,
                        "unreadable_project",
                        f"listage du répertoire projet impossible ({exc.strerror})",
                    )
                )
                return issues
            noms_lies: set[str] = set()
            for nom in enfants:
                try:
                    infos = os.stat(nom, dir_fd=projet_fd, follow_symlinks=False)
                except OSError as exc:
                    issues.append(
                        IntegrityIssue(
                            project_id,
                            "unreadable_project",
                            f"entrée {nom!r} ininspectable ({exc.strerror})",
                        )
                    )
                    continue
                if stat.S_ISLNK(infos.st_mode):
                    noms_lies.add(nom)
                    issues.append(
                        IntegrityIssue(project_id, "symlink_detected", f"entrée liée : {nom}")
                    )
                elif nom not in self._ALLOWED_TOP_LEVEL_ENTRIES:
                    issues.append(
                        IntegrityIssue(
                            project_id, "unexpected_entry", f"entrée inattendue : {nom}"
                        )
                    )
            # Manifeste : présent, de type fichier régulier, puis valide.
            try:
                infos_manifeste = os.stat(
                    MANIFEST_FILENAME, dir_fd=projet_fd, follow_symlinks=False
                )
            except FileNotFoundError:
                issues.append(
                    IntegrityIssue(project_id, "missing_manifest", f"{MANIFEST_FILENAME} absent")
                )
                return issues
            except OSError as exc:
                issues.append(
                    IntegrityIssue(
                        project_id,
                        "unreadable_project",
                        f"manifeste ininspectable ({exc.strerror})",
                    )
                )
                return issues
            manifeste_lie = stat.S_ISLNK(infos_manifeste.st_mode)
            if not manifeste_lie and not stat.S_ISREG(infos_manifeste.st_mode):
                issues.append(
                    IntegrityIssue(
                        project_id,
                        "missing_manifest",
                        f"{MANIFEST_FILENAME} absent ou non-fichier régulier",
                    )
                )
                return issues
            # Espace d'audit interne (E8.6) : descente dans .orchestrator/history,
            # sauf s'il est déjà signalé lié ci-dessus (pas de double signalement).
            if INTERNAL_DIRNAME not in noms_lies:
                issues.extend(self._check_internal_layout(project_id, projet_fd))
            if manifeste_lie:
                return issues  # structure déjà signalée ; pas de contrôle de contenu
            try:
                self._read_manifest(project_id)
            except CorruptProjectDataError as exc:
                detail = str(exc)
                kind = "invalid_yaml" if "YAML" in detail else "invalid_content"
                issues.append(IntegrityIssue(project_id, kind, detail))
            except UnsafePathError as exc:
                # Lien détecté sur le chemin : déjà une anomalie de structure,
                # pas la peine de doubles-signaler le contenu.
                issues.append(IntegrityIssue(project_id, "symlink_detected", str(exc)))
            except DomainError as exc:  # defensif : _read_manifest ne lève que Corrupt…
                issues.append(IntegrityIssue(project_id, "unreadable", str(exc)))
            except OSError as exc:
                issues.append(
                    IntegrityIssue(
                        project_id, "unreadable_project", f"manifeste illisible ({exc.strerror})"
                    )
                )
        finally:
            os.close(projet_fd)
        return issues

    def _check_internal_layout(self, project_id: str, projet_fd: int) -> list[IntegrityIssue]:
        """Descend ``.orchestrator`` puis ``history`` sans jamais suivre un lien.

        Signale : liens symboliques internes, entrées inattendues à chaque
        niveau, et l'absence de l'espace d'audit attendu (``missing_history``).
        Ne supprime rien (exigence E8.6).
        """
        issues: list[IntegrityIssue] = []
        try:
            interne_fd = os.open(INTERNAL_DIRNAME, _DIR_OPEN_FLAGS, dir_fd=projet_fd)
        except FileNotFoundError:
            issues.append(
                IntegrityIssue(
                    project_id,
                    "missing_history",
                    f"{INTERNAL_DIRNAME}/{HISTORY_DIRNAME} absent",
                )
            )
            return issues
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                issues.append(
                    IntegrityIssue(
                        project_id, "symlink_detected", f"entrée liée : {INTERNAL_DIRNAME}"
                    )
                )
            else:
                issues.append(
                    IntegrityIssue(
                        project_id,
                        "unreadable_project",
                        f"{INTERNAL_DIRNAME} non ouvrable ({exc.strerror})",
                    )
                )
            return issues
        try:
            try:
                with os.scandir(interne_fd) as flux:
                    enfants = sorted(entree.name for entree in flux)
            except OSError as exc:
                issues.append(
                    IntegrityIssue(
                        project_id,
                        "unreadable_project",
                        f"listage de {INTERNAL_DIRNAME} impossible ({exc.strerror})",
                    )
                )
                return issues
            noms_lies: set[str] = set()
            for nom in enfants:
                try:
                    infos = os.stat(nom, dir_fd=interne_fd, follow_symlinks=False)
                except OSError as exc:
                    issues.append(
                        IntegrityIssue(
                            project_id,
                            "unreadable_project",
                            f"entrée {nom!r} de {INTERNAL_DIRNAME} ininspectable ({exc.strerror})",
                        )
                    )
                    continue
                if stat.S_ISLNK(infos.st_mode):
                    noms_lies.add(nom)
                    issues.append(
                        IntegrityIssue(
                            project_id,
                            "symlink_detected",
                            f"entrée liée : {INTERNAL_DIRNAME}/{nom}",
                        )
                    )
                elif nom not in self._ALLOWED_INTERNAL_ENTRIES:
                    issues.append(
                        IntegrityIssue(
                            project_id,
                            "unexpected_entry",
                            f"entrée inattendue : {INTERNAL_DIRNAME}/{nom}",
                        )
                    )
            # Descente vers ``history`` seulement si elle n'est pas déjà signalée
            # liée ci-dessus (pas de double signalement).
            if HISTORY_DIRNAME not in noms_lies:
                issues.extend(self._check_history_dir(project_id, interne_fd))
        finally:
            os.close(interne_fd)
        return issues

    def _check_history_dir(self, project_id: str, interne_fd: int) -> list[IntegrityIssue]:
        """Inspecte ``history`` : présence, liens, entrées inattendues (E8.6)."""
        issues: list[IntegrityIssue] = []
        etiquette = f"{INTERNAL_DIRNAME}/{HISTORY_DIRNAME}"
        try:
            history_fd = os.open(HISTORY_DIRNAME, _DIR_OPEN_FLAGS, dir_fd=interne_fd)
        except FileNotFoundError:
            issues.append(
                IntegrityIssue(project_id, "missing_history", f"{etiquette} absent")
            )
            return issues
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                issues.append(
                    IntegrityIssue(project_id, "symlink_detected", f"entrée liée : {etiquette}")
                )
            else:
                issues.append(
                    IntegrityIssue(
                        project_id,
                        "unreadable_project",
                        f"{HISTORY_DIRNAME} non ouvrable ({exc.strerror})",
                    )
                )
            return issues
        try:
            try:
                with os.scandir(history_fd) as flux:
                    fichiers = sorted(entree.name for entree in flux)
            except OSError as exc:
                issues.append(
                    IntegrityIssue(
                        project_id,
                        "unreadable_project",
                        f"listage de {HISTORY_DIRNAME} impossible ({exc.strerror})",
                    )
                )
                return issues
            for nom in fichiers:
                try:
                    infos = os.stat(nom, dir_fd=history_fd, follow_symlinks=False)
                except OSError as exc:
                    issues.append(
                        IntegrityIssue(
                            project_id,
                            "unreadable_project",
                            f"fichier {nom!r} de l'historique ininspectable ({exc.strerror})",
                        )
                    )
                    continue
                if stat.S_ISLNK(infos.st_mode):
                    issues.append(
                        IntegrityIssue(
                            project_id, "symlink_detected", f"entrée liée : {etiquette}/{nom}"
                        )
                    )
                elif nom not in self._ALLOWED_HISTORY_ENTRIES:
                    issues.append(
                        IntegrityIssue(
                            project_id,
                            "unexpected_entry",
                            f"entrée inattendue : {etiquette}/{nom}",
                        )
                    )
        finally:
            os.close(history_fd)
        return issues
