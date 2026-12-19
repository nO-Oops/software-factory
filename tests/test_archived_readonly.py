"""Jalon E8.2 — Un projet archivé est en lecture seule (matérialise D1).

Couvre : la modification reste libre sur actif et bloqué ; elle est refusée
sur archivé sans toucher au manifeste ni créer d'événement fantôme ; l'API
répond 409 ``project_archived`` ; l'interface ne propose aucune voie d'édition ;
la restauration demeure interdite par la machine à états (contrat existant) ;
la consultation et l'historique restent possibles.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from orchestrator.config import Settings
from orchestrator.errors import ProjectArchivedError
from orchestrator.filesystem import ProjectRepository
from orchestrator.models import ProjectCreate, ProjectStatus, ProjectUpdate
from orchestrator.services import ProjectService

PREFIX_API = "/api/v1"


@pytest.fixture()
def repo(settings: Settings) -> ProjectRepository:
    return ProjectRepository(settings.storage.projects_root)


@pytest.fixture()
def service(repo: ProjectRepository) -> ProjectService:
    return ProjectService(repo)


def _manifeste_brut(settings: Settings, identifiant: str = "alpha") -> bytes:
    return (settings.storage.projects_root / identifiant / "project.yaml").read_bytes()


def _amener_a_archived(service: ProjectService) -> None:
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    service.change_status("alpha", ProjectStatus.ACTIVE)
    service.archive("alpha")


# ---------------------------------------------------------------------------
# Couche service : la règle métier
# ---------------------------------------------------------------------------


def test_modification_projet_actif_fonctionne(service: ProjectService) -> None:
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    service.change_status("alpha", ProjectStatus.ACTIVE)
    maj = service.update("alpha", ProjectUpdate(description="courte"))
    assert maj.description == "courte"


def test_modification_projet_bloque_autorisee_par_regles_existantes(
    service: ProjectService,
) -> None:
    """Seul l'archivage impose la lecture seule ; « bloqué » reste modifiable."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    service.change_status("alpha", ProjectStatus.ACTIVE)
    service.change_status("alpha", ProjectStatus.BLOCKED)
    maj = service.update("alpha", ProjectUpdate(name="Nouveau nom"))
    assert maj.name == "Nouveau nom"


def test_modification_projet_archive_refusee_sans_aucun_effet(
    settings: Settings, service: ProjectService
) -> None:
    _amener_a_archived(service)
    brut_avant = _manifeste_brut(settings)
    projet_avant = service.get("alpha")
    nombre_avant = len(service.history("alpha"))

    with pytest.raises(ProjectArchivedError):
        service.update("alpha", ProjectUpdate(description="tentative piratee"))

    assert _manifeste_brut(settings) == brut_avant  # manifeste intact
    assert len(service.history("alpha")) == nombre_avant  # aucun événement fantôme
    apres = service.get("alpha")
    assert apres.description != "tentative piratee"
    assert apres.updated_at == projet_avant.updated_at


# ---------------------------------------------------------------------------
# Couche API : traduction HTTP
# ---------------------------------------------------------------------------


def test_api_patch_sur_archive_retourne_409_explicite(
    client: TestClient, settings: Settings
) -> None:
    client.post(f"{PREFIX_API}/projects", json={"id": "alpha", "name": "Alpha"})
    client.post(f"{PREFIX_API}/projects/alpha/archive")

    reponse = client.patch(f"{PREFIX_API}/projects/alpha", json={"description": "x"})

    assert reponse.status_code == 409
    erreur = reponse.json()["error"]
    assert erreur["code"] == "project_archived"
    assert erreur["details"]["project_id"] == "alpha"
    assert "lecture seule" in erreur["message"]
    assert str(settings.storage.projects_root) not in reponse.text  # fuite de chemin


def test_api_restauration_toujours_refusee_par_la_machine_a_etats(client: TestClient) -> None:
    """Contrat existant préservé : D1, aucune restauration en V1."""
    client.post(f"{PREFIX_API}/projects", json={"id": "alpha", "name": "Alpha"})
    client.post(f"{PREFIX_API}/projects/alpha/archive")

    reponse = client.post(
        f"{PREFIX_API}/projects/alpha/status", json={"target": "draft"}
    )
    assert reponse.status_code == 409
    assert reponse.json()["error"]["code"] == "invalid_transition"


# ---------------------------------------------------------------------------
# Interface web : aucune voie d'édition proposée
# ---------------------------------------------------------------------------


def _archiver_via_api(client: TestClient) -> None:
    client.post(f"{PREFIX_API}/projects", json={"id": "alpha", "name": "Alpha"})
    client.post(f"{PREFIX_API}/projects/alpha/archive")


def test_web_detail_archive_ne_propose_aucune_edition(client: TestClient) -> None:
    _archiver_via_api(client)
    reponse = client.get("/projets/alpha")
    assert reponse.status_code == 200
    assert "/projets/alpha/modifier" not in reponse.text
    assert ">Modifier<" not in reponse.text
    assert ">Modifier la fiche</a>" not in reponse.text


def test_web_formulaire_modification_archive_repond_409(client: TestClient) -> None:
    _archiver_via_api(client)
    reponse = client.get("/projets/alpha/modifier")
    assert reponse.status_code == 409
    assert "archivé" in reponse.text
    assert "lecture seule" in reponse.text


def test_web_post_modifier_sur_archive_refuse_sans_effet(
    client: TestClient, settings: Settings
) -> None:
    _archiver_via_api(client)
    brut_avant = _manifeste_brut(settings)

    reponse = client.post(
        "/projets/alpha/modifier",
        data={"nom": "Pirate", "description": "x", "metadonnees": ""},
    )

    assert reponse.status_code == 200  # bandeau d'erreur, pas d'écrasement
    assert "archivé" in reponse.text
    assert _manifeste_brut(settings) == brut_avant


def test_lecture_et_historique_restent_possibles_apres_archivage(
    client: TestClient,
) -> None:
    _archiver_via_api(client)
    historique = client.get(f"{PREFIX_API}/projects/alpha/history")
    assert historique.status_code == 200
    assert "project_archived" in [e["type"] for e in historique.json()]
    detail = client.get("/projets/alpha")
    assert detail.status_code == 200
    assert "Historique" in detail.text
