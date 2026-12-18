"""Modèles Pydantic du domaine « projet » (jalon E1).

Règles clés (cahier des charges V1, §5) :

- ``id`` : slug stable ``^[a-z0-9]+(?:-[a-z0-9]+)*$``, au plus 64 caractères,
  immuable après création (décision D6) ;
- ``name`` : obligatoire, non vide après suppression des espaces ;
- ``status`` : énumération contrôlée ; les transitions sont validées ici et
  appliquées par le service métier (jamais par l'interface) ;
- ``metadata`` : carte plate ``str -> str | list[str]`` bornée (décision D9),
  sans secrets ni structures imbriquées ;
- toutes les dates sont exprimées en UTC (suffixe ``Z`` à la sérialisation) ;
- champs inconnus refusés partout (décision D7, ``extra="forbid"``).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated
from uuid import uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_serializer,
    field_validator,
    model_validator,
)

from orchestrator.errors import InvalidTransitionError

# ---------------------------------------------------------------------------
# Contraintes de forme (alias réutilisables)
# ---------------------------------------------------------------------------

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
_METADATA_KEY_PATTERN = r"^[A-Za-z][A-Za-z0-9_.-]*$"

MAX_ID_LENGTH = 64
MAX_NAME_LENGTH = 200
MAX_DESCRIPTION_LENGTH = 2000
MAX_SUMMARY_LENGTH = 500
MAX_ACTOR_LENGTH = 100
MAX_METADATA_KEYS = 32
MAX_METADATA_STRING_LENGTH = 500
MAX_METADATA_LIST_ITEMS = 32

ProjectId = Annotated[str, StringConstraints(pattern=SLUG_PATTERN, max_length=MAX_ID_LENGTH)]
ProjectName = Annotated[str, StringConstraints(max_length=MAX_NAME_LENGTH)]
ProjectDescription = Annotated[str, StringConstraints(max_length=MAX_DESCRIPTION_LENGTH)]
SummaryText = Annotated[str, StringConstraints(max_length=MAX_SUMMARY_LENGTH)]
ActorName = Annotated[str, StringConstraints(max_length=MAX_ACTOR_LENGTH)]
MetadataKey = Annotated[str, StringConstraints(pattern=_METADATA_KEY_PATTERN, max_length=64)]
MetadataScalar = Annotated[str, StringConstraints(max_length=MAX_METADATA_STRING_LENGTH)]
MetadataValue = MetadataScalar | list[MetadataScalar]
ProjectMetadataMap = dict[MetadataKey, MetadataValue]

_METADATA_KEY_RE = re.compile(_METADATA_KEY_PATTERN)


def utc_now() -> datetime:
    """Horodatage UTC courant, arrondi à la seconde (source unique des dates)."""
    return datetime.now(UTC).replace(microsecond=0)


def _clean_non_empty(value: str, label: str) -> str:
    """Normalise une chaîne obligatoire : suppression des espaces + rejet si vide."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{label} est obligatoire et ne peut pas être vide.")
    return cleaned


# ---------------------------------------------------------------------------
# Cycle de vie : statuts et machine à états
# ---------------------------------------------------------------------------


class ProjectStatus(StrEnum):
    """Statuts du cycle de vie d'un projet (cahier des charges §4)."""

    DRAFT = "draft"
    ACTIVE = "active"
    BLOCKED = "blocked"
    ARCHIVED = "archived"


ALLOWED_TRANSITIONS: dict[ProjectStatus, frozenset[ProjectStatus]] = {
    ProjectStatus.DRAFT: frozenset({ProjectStatus.ACTIVE, ProjectStatus.ARCHIVED}),
    ProjectStatus.ACTIVE: frozenset({ProjectStatus.BLOCKED, ProjectStatus.ARCHIVED}),
    ProjectStatus.BLOCKED: frozenset({ProjectStatus.ACTIVE, ProjectStatus.ARCHIVED}),
    # Décision D1 : aucune restauration depuis « archived » en V1 (état terminal).
    ProjectStatus.ARCHIVED: frozenset(),
}


def can_transition(source: ProjectStatus, target: ProjectStatus) -> bool:
    """Retourne ``True`` si la transition demandée est autorisée."""
    return target in ALLOWED_TRANSITIONS[source]


def assert_transition_allowed(source: ProjectStatus, target: ProjectStatus) -> None:
    """Lève :exc:`~orchestrator.errors.InvalidTransitionError` si la transition est interdite."""
    if not can_transition(source, target):
        raise InvalidTransitionError(source.value, target.value)


# ---------------------------------------------------------------------------
# Modèle central : l'état complet d'un projet (tel que persisté dans project.yaml)
# ---------------------------------------------------------------------------


class _StrictModel(BaseModel):
    """Base commune : champs inconnus refusés (décision D7)."""

    model_config = ConfigDict(extra="forbid")


class Project(_StrictModel):
    """Projet complet : entrée/sortie API et représentation persistée."""

    id: ProjectId
    name: ProjectName
    description: ProjectDescription | None = None
    status: ProjectStatus = ProjectStatus.DRAFT
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    metadata: ProjectMetadataMap = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _normalize_name(cls, value: str) -> str:
        return _clean_non_empty(value, "Le nom du projet")

    @field_validator("created_at", "updated_at")
    @classmethod
    def _coerce_to_utc(cls, value: datetime) -> datetime:
        """Accepte les dates naïves en les interprétant comme UTC (tolérance à l'ingestion)."""
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @field_validator("metadata")
    @classmethod
    def _check_metadata_limits(cls, value: ProjectMetadataMap) -> ProjectMetadataMap:
        if len(value) > MAX_METADATA_KEYS:
            raise ValueError(
                f"Trop de métadonnées : maximum {MAX_METADATA_KEYS} clés, reçu {len(value)}."
            )
        for key, item in value.items():
            items = item if isinstance(item, list) else [item]
            if isinstance(item, list) and len(items) > MAX_METADATA_LIST_ITEMS:
                raise ValueError(
                    f"Métadonnée {key!r} : liste trop longue "
                    f"(maximum {MAX_METADATA_LIST_ITEMS} éléments)."
                )
        return value

    @field_serializer("created_at", "updated_at")
    def _serialize_datetime(self, value: datetime) -> str:
        return (
            value.astimezone(UTC)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )


# ---------------------------------------------------------------------------
# DTO d'entrée
# ---------------------------------------------------------------------------


class ProjectCreate(_StrictModel):
    """Corps de requête POST /projects (l'identifiant est fourni, décision D6)."""

    id: ProjectId
    name: ProjectName
    description: ProjectDescription | None = None
    metadata: ProjectMetadataMap = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _normalize_name(cls, value: str) -> str:
        return _clean_non_empty(value, "Le nom du projet")

    @field_validator("metadata")
    @classmethod
    def _check_metadata_limits(cls, value: ProjectMetadataMap) -> ProjectMetadataMap:
        return Project._check_metadata_limits(value)


class ProjectUpdate(_StrictModel):
    """Corps de requête PATCH : champ absent = inchangé ; ``description: null`` efface."""

    name: ProjectName | None = None
    description: ProjectDescription | None = None
    metadata: ProjectMetadataMap | None = None

    @model_validator(mode="after")
    def _check_update_payload(self) -> ProjectUpdate:
        if not self.model_fields_set:
            raise ValueError(
                "Mise à jour vide : fournissez au moins un champ parmi "
                "« name », « description », « metadata »."
            )
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError(
                "Le champ « name » ne peut pas être nul ; omettez-le pour le laisser inchangé."
            )
        return self

    @field_validator("name")
    @classmethod
    def _normalize_name_if_provided(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_non_empty(value, "Le nom du projet")

    @field_validator("metadata")
    @classmethod
    def _check_metadata_limits(cls, value: ProjectMetadataMap | None) -> ProjectMetadataMap | None:
        if value is None:
            return None
        return Project._check_metadata_limits(value)


class StatusChangeRequest(_StrictModel):
    """Corps de requête POST /projects/{id}/status."""

    target: ProjectStatus


# ---------------------------------------------------------------------------
# Sorties API
# ---------------------------------------------------------------------------


class ProjectSummary(_StrictModel):
    """Vue allégée utilisée par la liste des projets."""

    # Projection dérivée du modèle complet : tolère les champs supplémentaires
    # (contrairement aux entrées API, qui doivent être strictes — décision D7)
    # et se construit directement depuis une entité `Project` (from_attributes).
    model_config = ConfigDict(extra="ignore", from_attributes=True)

    id: ProjectId
    name: ProjectName
    status: ProjectStatus
    updated_at: datetime

    @field_serializer("updated_at")
    def _serialize_updated_at(self, value: datetime) -> str:
        return (
            value.astimezone(UTC)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )


# ---------------------------------------------------------------------------
# Historique / audit minimal (cahier des charges §13)
# ---------------------------------------------------------------------------


class ProjectEventType(StrEnum):
    """Types d'événements conservés dans l'historique."""

    PROJECT_CREATED = "project_created"
    PROJECT_UPDATED = "project_updated"
    STATUS_CHANGED = "status_changed"
    PROJECT_ARCHIVED = "project_archived"


class ProjectEvent(_StrictModel):
    """Un événement auditable, sérialisé une ligne par ligne en JSONL."""

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    project_id: ProjectId
    type: ProjectEventType
    occurred_at: datetime = Field(default_factory=utc_now)
    actor: ActorName = "system"
    summary: SummaryText

    @field_validator("actor", "summary")
    @classmethod
    def _normalize_texts(cls, value: str) -> str:
        return _clean_non_empty(value, "Champ texte de l'événement")

    @field_validator("occurred_at")
    @classmethod
    def _coerce_to_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    @field_serializer("occurred_at")
    def _serialize_occurred_at(self, value: datetime) -> str:
        return (
            value.astimezone(UTC)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
