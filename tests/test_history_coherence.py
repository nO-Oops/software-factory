"""Jalon E8.4 — Cohérence de l'API d'historique.

Distingue clairement les quatre situations du tableau de la mission :
projet existant avec événements (200 + événements), projet existant sans
événement (200 + liste vide), projet inexistant (404), projet corrompu ou
identifiant invalide (erreur cohérente avec les règles existantes).
La vérification d'existence vit dans la couche service, pas dans la route.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from orchestrator.config import Settings
from orchestrator.errors import CorruptProjectDataError, ProjectNotFoundError
from orchestrator.filesystem import ProjectRepository
from orchestrator.models import Project
from orchestrator.services import ProjectService

PREFIX = "/api/v1"


@pytest.fixture()
def repo(settings: Settings) -> ProjectRepository:
    return ProjectRepository(settings.storage.projects_root)


@pytest.fixture()
def service(repo: ProjectRepository) -> ProjectService:
    return ProjectService(repo)


def _creer_via_api(client: TestClient, identifiant: str = "alpha") -> None:
    reponse = client.post(
        f"{PREFIX}/projects", json={"id": identifiant, "name": identifiant.title()}
    )
    assert reponse.status_code == 201


def test_projet_existant_avec_evenements_retourne_200(
    client: TestClient, service: ProjectService
) -> None:
    _creer_via_api(client)
    client.patch(f"{PREFIX}/projects/alpha", json={"description": "maj"})
    reponse = client.get(f"{PREFIX}/projects/alpha/history")
    assert reponse.status_code == 200
    evenements = reponse.json()
    assert [event["type"] for event in evenements] == ["project_created", "project_updated"]
    assert len(service.history("alpha")) == 2


def test_projet_existant_sans_evenement_retourne_200_liste_vide(
    client: TestClient, service: ProjectService, repo: ProjectRepository
) -> None:
    """Créé directement par le repository (hors service) : aucun événement."""
    repo.save_new(Project(id="silencieux", name="Silencieux"))
    reponse = client.get(f"{PREFIX}/projects/silencieux/history")
    assert reponse.status_code == 200
    assert reponse.json() == []
    assert service.history("silencieux") == []


def test_projet_inexistant_retourne_404(client: TestClient, service: ProjectService) -> None:
    reponse = client.get(f"{PREFIX}/projects/fantome/history")
    assert reponse.status_code == 404
    assert reponse.json()["error"]["code"] == "not_found"
    with pytest.raises(ProjectNotFoundError):
        service.history("fantome")


def test_projet_corrompu_retourne_422_selon_regles_existantes(
    client: TestClient, service: ProjectService, settings: Settings
) -> None:
    _creer_via_api(client)
    manifeste = settings.storage.projects_root / "alpha" / "project.yaml"
    manifeste.write_text("{ {{{ pas du yaml ::\n", encoding="utf-8")

    reponse = client.get(f"{PREFIX}/projects/alpha/history")
    assert reponse.status_code == 422
    assert reponse.json()["error"]["code"] == "corrupt_data"
    with pytest.raises(CorruptProjectDataError):
        service.history("alpha")


def test_identifiant_invalide_reste_sobre(client: TestClient) -> None:
    reponse = client.get(f"{PREFIX}/projects/Alpha!/history")
    assert reponse.status_code == 404
    corps = reponse.json()["error"]
    assert corps["code"] == "not_found"
    assert "Alpha" not in corps["message"]  # réponse sobre, sans écho de l'entrée
