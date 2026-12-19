"""Couche service de la Software Factory V1 (jalon E3).

``ProjectService`` concentre les règles métier : création sans écrasement,
modification partielle, machine à états du cycle de vie, archivage et
historique d'audit minimal. Toute opération lire-modifier-écrire est protégée
par le verrou du projet fourni par le repository, et chaque événement important
est tracé en « best effort » : un incident d'audit ne doit jamais altérer ni
bloquer l'état courant du projet (ordre d'écriture fixé au cadrage, §6.2).

Aucune route HTTP ni rendu ici : le service est indépendant de FastAPI et se
teste directement (scénarios d'acceptation 1 à 11 du cahier des charges).
"""

from __future__ import annotations

import logging

from orchestrator.errors import DomainError, ProjectArchivedError
from orchestrator.filesystem import IntegrityIssue, ProjectRepository
from orchestrator.models import (
    Project,
    ProjectCreate,
    ProjectEvent,
    ProjectEventType,
    ProjectStatus,
    ProjectUpdate,
    assert_transition_allowed,
    utc_now,
)

logger = logging.getLogger(__name__)


class ProjectService:
    """Règles métier de gestion des projets, au-dessus du repository filesystem."""

    def __init__(self, repository: ProjectRepository) -> None:
        self._repository = repository

    # -- Lecture ---------------------------------------------------------------

    def get(self, project_id: str) -> Project:
        """Retourne le projet ; ``ProjectNotFoundError`` si absent.

        Lève aussi ``CorruptProjectDataError`` si le manifeste est illisible
        ou hors schéma : la lecture valide toujours les données (§5.2).
        """
        return self._repository.get(project_id)

    def list_projects(self) -> list[Project]:
        """Projets lisibles, du plus récemment modifié au plus ancien.

        Les horodatages étant arrondis à la seconde, l'identifiant sert de
        critère de départage : l'ordre obtenu est déterministe et indépendant
        de l'arborescence filesystem sous-jacente.
        """
        projets = self._repository.list_projects()
        projets.sort(key=lambda projet: projet.id)  # départage déterministe…
        projets.sort(key=lambda projet: projet.updated_at, reverse=True)  # tri principal stable
        return projets

    def history(self, project_id: str) -> list[ProjectEvent]:
        """Historique d'audit du projet, du plus ancien au plus récent.

        Le projet doit exister (E8.4) : ``ProjectNotFoundError`` sinon, ce qui
        distingue clairement un projet absent d'un projet existant dont
        l'historique est vide (alors ``[]``). Un projet corrompu lève
        ``CorruptProjectDataError``, conformément aux règles existantes.
        """
        self._repository.get(project_id)
        return self._repository.read_events(project_id)

    def integrity_report(self) -> list[IntegrityIssue]:
        """Anomalies agrégées du stockage ; n'échoue jamais (fonctionnalité F7)."""
        return self._repository.integrity_check()

    # -- Écriture ----------------------------------------------------------------

    def create(self, donnees: ProjectCreate) -> Project:
        """Crée un projet en statut ``draft`` ; refuse un identifiant déjà pris.

        Scénarios d'acceptation 1 et 2. La vérification d'unicité et la pose
        du manifeste ont lieu sous le verrou du projet : deux créations
        concurrentes du même identifiant ne peuvent pas écraser le premier.
        """
        projet = Project(
            id=donnees.id,
            name=donnees.name,
            description=donnees.description,
            metadata=donnees.metadata,
        )
        with self._repository.locked(projet.id):
            # Lève DuplicateProjectError ; rollback interne en cas d'échec partiel.
            self._repository.save_new(projet)
            self._tracer(
                projet,
                ProjectEventType.PROJECT_CREATED,
                f"Projet {projet.id!r} créé (statut « {projet.status.value} »).",
            )
        return projet

    def update(self, project_id: str, modifications: ProjectUpdate) -> Project:
        """Applique un PATCH sur nom, description et métadonnées.

        Champ absent = inchangé ; ``description: null`` efface la description ;
        ``metadata: null`` la réinitialise. Les champs ``id``, ``status`` et
        ``created_at`` ne sont jamais modifiables par cette voie (hors schéma
        du modèle, décision D7). Sans changement effectif, aucune écriture ni
        événement n'est émis. Scénarios d'acceptation 5, 6 et 8 (logique).
        Un projet ``archived`` est refusé par ``ProjectArchivedError`` (E8.2) :
        l'archivage met la fiche en lecture seule (décision D1).
        """
        with self._repository.locked(project_id):
            projet = self._repository.get(project_id)

            if projet.status is ProjectStatus.ARCHIVED:
                # E8.2 : archivé = lecture seule en V1 (D1). Le refus intervient
                # sous verrou, avant toute mutation : ni manifeste, ni événement.
                raise ProjectArchivedError(project_id)

            champs = modifications.model_fields_set
            modifies: list[str] = []

            if "name" in champs:
                nouveau_nom = modifications.name
                # Le validateur du modèle garantit « name » non nul quand présent.
                if nouveau_nom is not None and nouveau_nom != projet.name:
                    projet.name = nouveau_nom
                    modifies.append("nom")

            if "description" in champs:
                nouvelle_description = modifications.description
                if nouvelle_description != projet.description:
                    projet.description = nouvelle_description
                    modifies.append("description")

            if "metadata" in champs:
                nouvelles_metadonnees = (
                    modifications.metadata if modifications.metadata is not None else {}
                )
                if nouvelles_metadonnees != projet.metadata:
                    projet.metadata = nouvelles_metadonnees
                    modifies.append("métadonnées")

            if not modifies:
                return projet

            projet.updated_at = utc_now()
            self._repository.update(projet)
            detail = ", ".join(modifies)
            self._tracer(
                projet,
                ProjectEventType.PROJECT_UPDATED,
                f"Champs modifiés : {detail}.",
            )
            return projet

    def change_status(self, project_id: str, cible: ProjectStatus) -> Project:
        """Transitionne le statut selon la machine à états (scénarios 7 et 8).

        Lève ``InvalidTransitionError`` si la transition est interdite : la
        règle vit ici, jamais dans l'interface (§4 du cahier). Un projet
        ``archived`` est terminal en V1 (décision D1).
        """
        with self._repository.locked(project_id):
            projet = self._repository.get(project_id)
            origine = projet.status
            assert_transition_allowed(origine, cible)

            projet.status = cible
            projet.updated_at = utc_now()
            self._repository.update(projet)

            if cible is ProjectStatus.ARCHIVED:
                resume = f"Projet archivé (depuis « {origine.value} ») ; données conservées."
                type_evenement = ProjectEventType.PROJECT_ARCHIVED
            else:
                resume = f"Statut modifié : « {origine.value} » → « {cible.value} »."
                type_evenement = ProjectEventType.STATUS_CHANGED
            self._tracer(projet, type_evenement, resume)
            return projet

    def archive(self, project_id: str) -> Project:
        """Façade d'archivage : même règle unique que ``change_status`` (D8).

        L'archivage ne déplace pas le répertoire et ne supprime aucune donnée
        (scénario d'acceptation 9).
        """
        return self.change_status(project_id, ProjectStatus.ARCHIVED)

    # -- Interne -------------------------------------------------------------------

    def _tracer(
        self, projet: Project, type_evenement: ProjectEventType, resume: str
    ) -> None:
        """Journalise un événement d'audit en « best effort ».

        Un échec d'écriture de l'historique (disque, verrou) est journalisé
        mais ne remonte jamais : l'état courant du projet prime sur l'audit.
        Les résumés ne contiennent aucune valeur sensible, uniquement des
        noms de champs et de statuts (§13 du cahier).
        """
        evenement = ProjectEvent(project_id=projet.id, type=type_evenement, summary=resume)
        try:
            self._repository.append_event(evenement)
        except (DomainError, OSError) as exc:
            logger.warning(
                "Traçabilité indisponible pour le projet %s (%s) : %s",
                projet.id,
                type_evenement.value,
                exc,
            )
