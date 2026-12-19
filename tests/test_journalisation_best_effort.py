"""Jalon E8.5 — La journalisation d'audit est « best effort », assumée et tracée.

Décision validée par le propriétaire : un incident d'écriture dans l'historique
ne bloque jamais l'opération métier (ordre manifeste-puis-audit du cadrage
§6.2/§13). Ces tests simulent l'échec d'``append_event`` — y compris un échec
réel (permissions) — et vérifient : l'opération réussit, l'état courant reste
cohérent, l'historique demeure honnêtement incomplet, un WARNING visible
mentionne l'incident sans chemin absolu ni secret, et les exceptions
inattendues (hors ``DomainError``/``OSError``) se propagent.
"""

from __future__ import annotations

import logging
import os

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator.config import Settings
from orchestrator.errors import ProjectArchivedError, StorageError
from orchestrator.filesystem import ProjectRepository
from orchestrator.models import ProjectCreate, ProjectStatus, ProjectUpdate
from orchestrator.services import ProjectService

LOGGER_JOURNAL = "orchestrator.services.project_service"
PREFIX_API = "/api/v1"

_SKIP_SI_ROOT = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0, reason="chmod ignoré pour l'utilisateur root"
)


@pytest.fixture()
def repo(settings: Settings) -> ProjectRepository:
    return ProjectRepository(settings.storage.projects_root)


@pytest.fixture()
def service(repo: ProjectRepository) -> ProjectService:
    return ProjectService(repo)


def _panner_journal(
    monkeypatch: pytest.MonkeyPatch, repo: ProjectRepository, erreur: Exception
) -> None:
    """Simule un incident d'écriture de l'historique sur le repository donné."""

    def explosion(event: object) -> None:
        raise erreur

    monkeypatch.setattr(repo, "append_event", explosion)


def _avertissements_journal(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        message
        for message in caplog.messages
        if "Traçabilité indisponible" in message
    ]


# ---------------------------------------------------------------------------
# Opérations métier : elles réussissent malgré l'incident d'audit
# ---------------------------------------------------------------------------


def test_echec_de_journal_pendant_la_creation(
    service: ProjectService,
    repo: ProjectRepository,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _panner_journal(monkeypatch, repo, OSError("disque saturé (simulation)"))
    with caplog.at_level(logging.WARNING, logger=LOGGER_JOURNAL):
        projet = service.create(ProjectCreate(id="alpha", name="Alpha"))

    assert projet.id == "alpha"
    assert service.get("alpha").name == "Alpha"  # l'état courant est bien écrit
    assert service.history("alpha") == []  # l'historique reste honnête : vide
    avertissements = _avertissements_journal(caplog)
    assert len(avertissements) == 1
    assert "alpha" in avertissements[0]


def test_echec_de_journal_pendant_la_modification(
    service: ProjectService,
    repo: ProjectRepository,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    nombre_avant = len(service.history("alpha"))  # la création est tracée normalement
    _panner_journal(monkeypatch, repo, OSError("disque saturé (simulation)"))
    with caplog.at_level(logging.WARNING, logger=LOGGER_JOURNAL):
        maj = service.update("alpha", ProjectUpdate(description="texte durable"))

    assert maj.description == "texte durable"
    assert service.get("alpha").description == "texte durable"  # manifeste à jour
    # Seul l'événement manquant : l'historique ne grossit pas, sans fantôme.
    assert len(service.history("alpha")) == nombre_avant
    assert len(_avertissements_journal(caplog)) == 1


def test_echec_de_journal_pendant_le_changement_de_statut(
    service: ProjectService,
    repo: ProjectRepository,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    nombre_avant = len(service.history("alpha"))  # la création est tracée normalement
    _panner_journal(monkeypatch, repo, OSError("disque saturé (simulation)"))
    with caplog.at_level(logging.WARNING, logger=LOGGER_JOURNAL):
        resultat = service.change_status("alpha", ProjectStatus.ACTIVE)

    assert resultat.status is ProjectStatus.ACTIVE
    assert service.get("alpha").status is ProjectStatus.ACTIVE
    # Seul l'événement manquant : l'historique ne grossit pas, sans fantôme.
    assert len(service.history("alpha")) == nombre_avant
    assert len(_avertissements_journal(caplog)) == 1


def test_echec_de_journal_pendant_l_archivage_etat_final_coherent(
    service: ProjectService,
    repo: ProjectRepository,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """L'archivage s'applique même sans trace ; la lecture seule s'impose ensuite."""
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    service.change_status("alpha", ProjectStatus.ACTIVE)
    nombre_avant = len(service.history("alpha"))
    _panner_journal(monkeypatch, repo, OSError("disque saturé (simulation)"))
    with caplog.at_level(logging.WARNING, logger=LOGGER_JOURNAL):
        archive = service.archive("alpha")

    assert archive.status is ProjectStatus.ARCHIVED
    assert service.get("alpha").status is ProjectStatus.ARCHIVED
    assert len(service.history("alpha")) == nombre_avant  # inchangé, sans événement fantôme
    assert len(_avertissements_journal(caplog)) == 1
    with pytest.raises(ProjectArchivedError):
        service.update("alpha", ProjectUpdate(description="trop tard"))


def test_erreur_metier_de_stockage_avallee_egalement(
    service: ProjectService,
    repo: ProjectRepository,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """La branche ``DomainError`` du garde-fou est couverte (``StorageError``)."""
    _panner_journal(monkeypatch, repo, StorageError("Historique inaccessible (quota)."))
    with caplog.at_level(logging.WARNING, logger=LOGGER_JOURNAL):
        projet = service.create(ProjectCreate(id="alpha", name="Alpha"))
    assert projet.id == "alpha"
    assert len(_avertissements_journal(caplog)) == 1


def test_exception_inattendue_se_propage(
    service: ProjectService,
    repo: ProjectRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Frontière documentée : seuls ``DomainError``/``OSError`` sont absorbés.

    Une erreur de programmation (ici ``RuntimeError``) remonte : elle ne doit
    pas être confondue avec un incident d'exploitation. Le projet existe
    physiquement (le manifeste précède l'audit) ; c'est l'appelant qui voit
    l'échec, pas un faux succès silencieux.
    """
    def explosion(event: object) -> None:
        raise RuntimeError("bug de programmation (simulation)")

    monkeypatch.setattr(repo, "append_event", explosion)
    with pytest.raises(RuntimeError):
        service.create(ProjectCreate(id="alpha", name="Alpha"))
    assert service.get("alpha").id == "alpha"


# ---------------------------------------------------------------------------
# Échec réel (permissions) : le journal ne contient aucun chemin absolu
# ---------------------------------------------------------------------------


@_SKIP_SI_ROOT
def test_echec_reel_d_ecriture_historique_sans_fuite_de_chemin(
    service: ProjectService,
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    historique = settings.storage.projects_root / "alpha" / ".orchestrator" / "history"
    nombre_avant = len(service.history("alpha"))
    historique.chmod(0o000)
    try:
        with caplog.at_level(logging.WARNING, logger=LOGGER_JOURNAL):
            service.update("alpha", ProjectUpdate(description="modifiable"))
    finally:
        historique.chmod(0o755)

    assert service.get("alpha").description == "modifiable"
    assert len(service.history("alpha")) == nombre_avant  # événement perdu, assumé
    textes = "\n".join(caplog.messages)
    assert "Traçabilité indisponible" in textes
    assert str(settings.storage.projects_root) not in textes  # aucun chemin absolu
    assert "events.jsonl" not in textes


# ---------------------------------------------------------------------------
# Contrat HTTP : aucune réponse ne prétend qu'un événement a été enregistré
# ---------------------------------------------------------------------------


def test_api_creation_repond_201_meme_si_audit_indisponible(
    client: TestClient,
    app: FastAPI,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    repository: ProjectRepository = app.state.project_service._repository
    _panner_journal(monkeypatch, repository, OSError("disque saturé (simulation)"))
    with caplog.at_level(logging.WARNING, logger=LOGGER_JOURNAL):
        creation = client.post(
            f"{PREFIX_API}/projects", json={"id": "alpha", "name": "Alpha"}
        )
    assert creation.status_code == 201
    assert client.get(f"{PREFIX_API}/projects/alpha").status_code == 200
    historiques = client.get(f"{PREFIX_API}/projects/alpha/history")
    assert historiques.status_code == 200
    assert historiques.json() == []  # la vérité : aucun événement enregistré
    assert len(_avertissements_journal(caplog)) == 1
