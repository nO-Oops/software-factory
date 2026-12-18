"""Tests de la couche service (jalon E3).

Chaque test branche un vrai ``ProjectService`` sur un ``ProjectRepository``
réel installé dans ``tmp_path`` : la chaîne complète service → repository →
filesystem est exercée, conformément aux scénarios d'acceptation 1 à 11 du
cahier des charges V1.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path

import pytest

from orchestrator.errors import (
    CorruptProjectDataError,
    DuplicateProjectError,
    InvalidTransitionError,
    ProjectNotFoundError,
    StorageError,
)
from orchestrator.filesystem import ProjectRepository
from orchestrator.models import (
    ProjectCreate,
    ProjectEventType,
    ProjectStatus,
    ProjectUpdate,
)
from orchestrator.services import ProjectService


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    return tmp_path / "projects"


@pytest.fixture()
def repo(root: Path) -> ProjectRepository:
    return ProjectRepository(root)


@pytest.fixture()
def service(repo: ProjectRepository) -> ProjectService:
    return ProjectService(repo)


def amener_a(service: ProjectService, statut: ProjectStatus) -> None:
    """Amène le projet « alpha » (créé en draft) au statut demandé."""
    chemins: dict[ProjectStatus, tuple[ProjectStatus, ...]] = {
        ProjectStatus.DRAFT: (),
        ProjectStatus.ACTIVE: (ProjectStatus.ACTIVE,),
        ProjectStatus.BLOCKED: (ProjectStatus.ACTIVE, ProjectStatus.BLOCKED),
        ProjectStatus.ARCHIVED: (ProjectStatus.ARCHIVED,),
    }
    for etape in chemins[statut]:
        service.change_status("alpha", etape)


# ---------------------------------------------------------------------------
# Création et consultation (scénarios 1, 2, 4)
# ---------------------------------------------------------------------------


def test_creation_valide_persiste_un_projet_draft(service: ProjectService, repo) -> None:
    """Scénario 1 : créer un projet valide."""
    projet = service.create(
        ProjectCreate(id="alpha", name="Alpha", description="Premier projet")
    )
    assert projet.status is ProjectStatus.DRAFT
    assert projet.created_at == projet.updated_at

    relu = repo.get("alpha")
    assert relu.name == "Alpha"
    assert relu.description == "Premier projet"
    assert relu.metadata == {}


def test_identifiant_deja_utilis_est_refuse(service: ProjectService, repo) -> None:
    """Scénario 2 : refuser un identifiant déjà existant, premier projet intact."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    avant = repo.get("alpha")

    with pytest.raises(DuplicateProjectError):
        service.create(ProjectCreate(id="alpha", name="Autre nom"))

    apres = repo.get("alpha")
    assert apres.updated_at == avant.updated_at
    assert apres.name == "Alpha"


def test_consulter_un_projet_inconnu_leve_introuvable(service: ProjectService) -> None:
    """Scénario 4 (négatif) : consultation d'un identifiant inexistant."""
    with pytest.raises(ProjectNotFoundError):
        service.get("fantome")


def test_liste_ordonnee_de_la_plus_recente_a_la_plus_ancienne(
    service: ProjectService, repo
) -> None:
    """Scénario 3 : lister les projets, tri par mise à jour décroissante."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    service.create(ProjectCreate(id="beta", name="Beta"))
    beta = repo.get("beta")
    # Granularité seconde du modèle : on force un écart d'horodatage net.
    beta.updated_at = beta.updated_at + timedelta(seconds=5)
    repo.update(beta)

    assert [projet.id for projet in service.list_projects()] == ["beta", "alpha"]


def test_ex_aequo_d_horodatage_departage_par_identifiant(service: ProjectService) -> None:
    """À horodatage égal, l'ordre reste déterministe (départage par id)."""
    service.create(ProjectCreate(id="zeta", name="Zeta"))
    service.create(ProjectCreate(id="alpha", name="Alpha"))

    assert [projet.id for projet in service.list_projects()] == ["alpha", "zeta"]


# ---------------------------------------------------------------------------
# Modification (scénarios 5, 6)
# ---------------------------------------------------------------------------


def test_modifier_la_description(service: ProjectService, repo) -> None:
    """Scénario 5 : modifier la description, sans toucher à created_at."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    cree = repo.get("alpha")

    modifie = service.update("alpha", ProjectUpdate(description="Nouvelle description"))

    assert modifie.description == "Nouvelle description"
    assert modifie.updated_at >= cree.updated_at
    assert modifie.created_at == cree.created_at  # immuable (§5.2)
    derniers = service.history("alpha")
    assert [evenement.type for evenement in derniers][-1] is ProjectEventType.PROJECT_UPDATED
    assert "description" in derniers[-1].summary


def test_description_nulle_efface_la_description(service: ProjectService) -> None:
    """Sémantique PATCH : ``description: null`` efface explicitement."""
    service.create(ProjectCreate(id="alpha", name="Alpha", description="Valeur"))

    modifie = service.update("alpha", ProjectUpdate(description=None))

    assert modifie.description is None


def test_modifier_les_metadonnees(service: ProjectService, repo) -> None:
    """Scénario 6 : modifier les métadonnées, persistées telles quelles."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))

    modifie = service.update(
        "alpha", ProjectUpdate(metadata={"owner": "admin", "tags": ["demo"]})
    )

    assert modifie.metadata == {"owner": "admin", "tags": ["demo"]}
    assert repo.get("alpha").metadata == modifie.metadata
    assert "métadonnées" in service.history("alpha")[-1].summary


def test_patch_sans_changement_effectif_n_ecrit_rien(
    service: ProjectService, repo
) -> None:
    """Un PATCH identique à l'état courant : ni écriture, ni événement."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    avant = repo.get("alpha")
    nombre_avant = len(service.history("alpha"))

    resultat = service.update("alpha", ProjectUpdate(name="Alpha"))

    assert resultat.updated_at == avant.updated_at
    assert len(service.history("alpha")) == nombre_avant


# ---------------------------------------------------------------------------
# Machine à états (scénarios 7, 8) et archivage (scénario 9)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("depart", "cible"),
    [
        (ProjectStatus.DRAFT, ProjectStatus.ACTIVE),
        (ProjectStatus.DRAFT, ProjectStatus.ARCHIVED),
        (ProjectStatus.ACTIVE, ProjectStatus.BLOCKED),
        (ProjectStatus.ACTIVE, ProjectStatus.ARCHIVED),
        (ProjectStatus.BLOCKED, ProjectStatus.ACTIVE),
        (ProjectStatus.BLOCKED, ProjectStatus.ARCHIVED),
    ],
)
def test_transitions_autorises(
    service: ProjectService, depart: ProjectStatus, cible: ProjectStatus
) -> None:
    """Scénario 7 : toutes les transitions du §4 passent, avec le bon événement."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    amener_a(service, depart)
    assert service.get("alpha").status is depart

    resultat = service.change_status("alpha", cible)

    assert resultat.status is cible
    attendu = (
        ProjectEventType.PROJECT_ARCHIVED
        if cible is ProjectStatus.ARCHIVED
        else ProjectEventType.STATUS_CHANGED
    )
    assert service.history("alpha")[-1].type is attendu


@pytest.mark.parametrize(
    ("depart", "interdit"),
    [
        (ProjectStatus.DRAFT, ProjectStatus.BLOCKED),
        (ProjectStatus.DRAFT, ProjectStatus.DRAFT),  # auto-transition interdite
        (ProjectStatus.ACTIVE, ProjectStatus.DRAFT),
        (ProjectStatus.BLOCKED, ProjectStatus.DRAFT),
    ],
)
def test_transitions_interdites_refusees(
    service: ProjectService, repo, depart: ProjectStatus, interdit: ProjectStatus
) -> None:
    """Scénario 8 : transition interdite refusée, état et historique intacts."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    amener_a(service, depart)
    nombre_avant = len(service.history("alpha"))

    with pytest.raises(InvalidTransitionError) as excinfo:
        service.change_status("alpha", interdit)

    assert excinfo.value.source == depart.value
    assert excinfo.value.target == interdit.value
    assert repo.get("alpha").status is depart  # état inchangé
    assert len(service.history("alpha")) == nombre_avant  # pas d'événement fantôme


def test_projet_archive_est_terminal_en_v1(service: ProjectService) -> None:
    """Décision D1 : aucune restauration depuis « archived » en V1."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    service.archive("alpha")

    with pytest.raises(InvalidTransitionError):
        service.change_status("alpha", ProjectStatus.DRAFT)


def test_archivage_conserve_toutes_les_donnees(
    service: ProjectService, repo, root: Path
) -> None:
    """Scénario 9 : archiver sans perdre données, README ni historique."""
    service.create(
        ProjectCreate(
            id="alpha",
            name="Alpha",
            description="Important",
            metadata={"owner": "admin"},
        )
    )
    service.change_status("alpha", ProjectStatus.ACTIVE)

    archive = service.archive("alpha")

    assert archive.status is ProjectStatus.ARCHIVED
    relu = repo.get("alpha")
    assert relu.name == "Alpha"
    assert relu.description == "Important"
    assert relu.metadata == {"owner": "admin"}
    assert (root / "alpha" / "README.md").is_file()
    assert [evenement.type for evenement in service.history("alpha")] == [
        ProjectEventType.PROJECT_CREATED,
        ProjectEventType.STATUS_CHANGED,
        ProjectEventType.PROJECT_ARCHIVED,
    ]


def test_archivage_et_statut_emettent_le_meme_evenement(service: ProjectService) -> None:
    """Décision D8 : ``archive`` et ``change_status(ARCHIVED)`` sont équivalents."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))

    projet = service.archive("alpha")

    assert projet.status is ProjectStatus.ARCHIVED
    assert service.history("alpha")[-1].type is ProjectEventType.PROJECT_ARCHIVED


# ---------------------------------------------------------------------------
# Historique d'audit (§13)
# ---------------------------------------------------------------------------


def test_historique_complet_avec_acteur_system(service: ProjectService) -> None:
    """Chaîne créée → modifié → statut → archivé, acteur « system » (D5)."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    service.update("alpha", ProjectUpdate(description="maj"))
    service.change_status("alpha", ProjectStatus.ACTIVE)
    service.archive("alpha")

    evenements = service.history("alpha")

    assert [evenement.type for evenement in evenements] == [
        ProjectEventType.PROJECT_CREATED,
        ProjectEventType.PROJECT_UPDATED,
        ProjectEventType.STATUS_CHANGED,
        ProjectEventType.PROJECT_ARCHIVED,
    ]
    assert all(evenement.actor == "system" for evenement in evenements)
    assert all(evenement.project_id == "alpha" for evenement in evenements)
    assert len({evenement.event_id for evenement in evenements}) == 4


def test_incident_d_audit_ne_casse_pas_l_operation(
    service: ProjectService, repo, monkeypatch: pytest.MonkeyPatch, caplog
) -> None:
    """L'audit est best effort : un disque plein ne doit pas bloquer le métier."""

    def indisponible(*args: object, **kwargs: object) -> None:
        raise StorageError("disque plein simulé")

    service.create(ProjectCreate(id="alpha", name="Alpha"))
    monkeypatch.setattr(repo, "append_event", indisponible)

    with caplog.at_level(logging.WARNING):
        modifie = service.change_status("alpha", ProjectStatus.ACTIVE)

    assert modifie.status is ProjectStatus.ACTIVE
    assert repo.get("alpha").status is ProjectStatus.ACTIVE
    assert any("Traçabilité indisponible" in message for message in caplog.messages)


# ---------------------------------------------------------------------------
# Persistance et intégrité (scénarios 10, 11)
# ---------------------------------------------------------------------------


def test_nouveau_service_sur_meme_racine_retrouve_tout(root: Path) -> None:
    """Scénario 10 : redémarrage implicite — nouvel instance, mêmes données."""
    premier = ProjectService(ProjectRepository(root))
    premier.create(ProjectCreate(id="alpha", name="Alpha"))

    relance = ProjectService(ProjectRepository(root))

    assert [projet.id for projet in relance.list_projects()] == ["alpha"]
    assert relance.get("alpha").status is ProjectStatus.DRAFT


def test_manifeste_corrompu_detecte_et_signale(
    service: ProjectService, root: Path
) -> None:
    """Scénario 11 : YAML invalide → erreur métier à la lecture, anomalie au rapport."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    (root / "alpha" / "project.yaml").write_text("id: [bogue\n", encoding="utf-8")

    with pytest.raises(CorruptProjectDataError):
        service.get("alpha")

    rapport = service.integrity_report()
    assert any(
        anomalie.project_id == "alpha" and anomalie.kind == "invalid_yaml"
        for anomalie in rapport
    )
