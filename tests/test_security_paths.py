"""Jalon E8.1 — Confinement strict du filesystem contre les liens symboliques.

Chaque défaut confirmé en diagnostic (sondes P3/P4/P5) reçoit ici un test de
non-régression : un lien sur ``project.yaml``, ``.orchestrator``, ``history``,
``events.jsonl`` ou ``<id>.lock`` doit être refusé (``UnsafePathError``) sans
aucune lecture ni écriture hors de la racine. Les opérations légitimes doivent
continuer à fonctionner à l'identique (cycle complet, intégrité saine).
"""

from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator.config import Settings
from orchestrator.errors import DuplicateProjectError, StorageError, UnsafePathError
from orchestrator.filesystem import ProjectRepository
from orchestrator.models import Project, ProjectCreate, ProjectEvent, ProjectEventType
from orchestrator.services import ProjectService

PREFIX_API = "/api/v1"
DATE_FIXE = datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)


@pytest.fixture()
def repo(settings: Settings) -> ProjectRepository:
    return ProjectRepository(settings.storage.projects_root)


@pytest.fixture()
def service(repo: ProjectRepository) -> ProjectService:
    return ProjectService(repo)


def _projet(identifiant: str = "alpha") -> Project:
    return Project(
        id=identifiant,
        name=f"Projet {identifiant}",
        created_at=DATE_FIXE,
        updated_at=DATE_FIXE,
    )


def _evenement(identifiant: str = "alpha", summary: str = "événement") -> ProjectEvent:
    return ProjectEvent(
        project_id=identifiant, type=ProjectEventType.PROJECT_UPDATED, summary=summary
    )


# ---------------------------------------------------------------------------
# Liens sur les fichiers et répertoires internes : refus sans fuite hors racine
# ---------------------------------------------------------------------------


def test_manifeste_lie_refuse_en_lecture_et_en_ecriture(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    """Sonde P3 : un ``project.yaml`` lié ne sert plus de passerelle."""
    repo.save_new(_projet())
    cible = tmp_path / "cible_externe.yaml"
    cible.write_text("id: pirate\nname: Pilotage a distance\n", encoding="utf-8")
    manifeste = settings.storage.projects_root / "alpha" / "project.yaml"
    manifeste.unlink()
    os.symlink(cible, manifeste)

    with pytest.raises(UnsafePathError):
        repo.get("alpha")
    # L'écriture refuse également : le lien n'est ni suivi ni effacé en silence.
    with pytest.raises(UnsafePathError):
        repo.update(_projet())
    assert cible.read_text(encoding="utf-8").startswith("id: pirate")
    assert manifeste.is_symlink()  # la falsification reste visible pour l'opérateur


def test_repertoire_projet_lie_refuse(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    """Parité avec le scénario 12 existant, au niveau du cycle complet."""
    exterieur = tmp_path / "exterieur"
    exterieur.mkdir()
    os.symlink(exterieur, settings.storage.projects_root / "piege")
    with pytest.raises(UnsafePathError):
        repo.get("piege")
    assert repo.exists("piege") is False


def test_orchestrateur_lie_empeche_ecrire_hors_racine(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    """Sonde P5 : ``.orchestrator`` lié ne redirige pas l'historique au-delà."""
    repo.save_new(_projet())
    interne = settings.storage.projects_root / "alpha" / ".orchestrator"
    shutil.rmtree(interne)
    externe = tmp_path / "externe-dir"
    externe.mkdir()
    os.symlink(externe, interne)

    with pytest.raises(UnsafePathError):
        repo.append_event(_evenement())
    assert list(externe.iterdir()) == []  # rien n'est écrit hors racine


def test_history_lie_empeche_ecrire_hors_racine(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    repo.save_new(_projet())
    historique = settings.storage.projects_root / "alpha" / ".orchestrator" / "history"
    shutil.rmtree(historique)
    externe = tmp_path / "externe-history"
    externe.mkdir()
    os.symlink(externe, historique)

    with pytest.raises(UnsafePathError):
        repo.append_event(_evenement())
    assert list(externe.iterdir()) == []


def test_events_jsonl_lie_refuse_sans_rien_ajouter_a_l_exterieur(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    """Sonde P4 : ``events.jsonl`` lié est refusé, la cible externe reste intacte."""
    repo.save_new(_projet())
    repo.append_event(_evenement(summary="légitime"))  # crée le vrai fichier
    history_dir = settings.storage.projects_root / "alpha" / ".orchestrator" / "history"
    fichier = history_dir / "events.jsonl"
    externe = tmp_path / "externe.jsonl"
    externe.write_text("CONTENU-INTACT\n", encoding="utf-8")
    fichier.unlink()  # l'attaquant remplace le fichier par un lien
    os.symlink(externe, fichier)

    with pytest.raises(UnsafePathError):
        repo.append_event(_evenement(summary="tentative"))
    assert externe.read_text(encoding="utf-8") == "CONTENU-INTACT\n"
    assert fichier.is_symlink()  # le lien subsiste, visible pour l'opérateur


def test_verrou_lie_refuse_sans_creer_sa_cible(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    """Le fichier ``<id>.lock`` lié est refusé avant tout verrouillage."""
    cible = tmp_path / "verrou-externe"
    os.symlink(cible, settings.storage.projects_root / "gamma.lock")
    with pytest.raises(UnsafePathError), repo.locked("gamma"):
        pytest.fail("le contexte de verrouillage ne devrait jamais s'ouvrir")
    assert not cible.exists()


def test_racine_remplacee_par_un_lien_est_refusee_bruyamment(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    """Si la racine elle-même devient un lien, l'accès échoue fort (panne visible)."""
    vraie_racine = settings.storage.projects_root
    deplacee = tmp_path / "racine-reelle"
    vraie_racine.rename(deplacee)
    os.symlink(deplacee, vraie_racine)
    with pytest.raises(StorageError):
        repo.list_projects()


# ---------------------------------------------------------------------------
# Traversée : refus franc, aucun vestige créé
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("identifiant", ["../pirate", "a/b", "..", "", "ALPHA"])
def test_acces_bruts_traversal_refuses(
    repo: ProjectRepository, settings: Settings, identifiant: str
) -> None:
    """Défense en profondeur : même hors modèle Pydantic, les accès sont refusés."""
    with pytest.raises(UnsafePathError):
        repo.get(identifiant)
    with pytest.raises(UnsafePathError), repo.locked(identifiant):
        pass
    assert repo.exists(identifiant) is False
    assert list(settings.storage.projects_root.iterdir()) == []


def test_save_new_sur_nom_deja_lie_est_un_doublon(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    externe = tmp_path / "occupe"
    externe.mkdir()
    os.symlink(externe, settings.storage.projects_root / "beta")
    with pytest.raises(DuplicateProjectError):
        repo.save_new(_projet("beta"))
    assert list(externe.iterdir()) == []


# ---------------------------------------------------------------------------
# Non-régression : les opérations légitimes restent identiques
# ---------------------------------------------------------------------------


def test_cycle_complet_inchange_apres_durcissement(repo: ProjectRepository) -> None:
    repo.save_new(_projet())
    assert repo.exists("alpha") is True
    projet = repo.get("alpha")
    assert projet.id == "alpha"
    repo.update(projet.model_copy(update={"description": "maj durcie"}))
    assert repo.get("alpha").description == "maj durcie"
    repo.append_event(_evenement(summary="un"))
    repo.append_event(_evenement(summary="deux"))
    assert [evenement.summary for evenement in repo.read_events("alpha")] == ["un", "deux"]
    assert [projet.id for projet in repo.list_projects()] == ["alpha"]
    assert repo.integrity_check() == []


def test_read_events_chaine_interne_absente_vaut_liste_vide(
    repo: ProjectRepository, settings: Settings
) -> None:
    """Parité : un espace historique encore absent vaut liste vide, pas erreur."""
    repo.save_new(_projet())
    shutil.rmtree(settings.storage.projects_root / "alpha" / ".orchestrator")
    assert repo.read_events("alpha") == []


def test_read_events_espace_interne_lie_est_refuse(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    repo.save_new(_projet())
    historique = settings.storage.projects_root / "alpha" / ".orchestrator" / "history"
    shutil.rmtree(historique)
    os.symlink(tmp_path / "ailleurs", historique)
    with pytest.raises(UnsafePathError):
        repo.read_events("alpha")


# ---------------------------------------------------------------------------
# Contrat HTTP : un projet falsifié répond 404 sobre, sans écho du chemin
# ---------------------------------------------------------------------------


def test_api_projet_manifeste_lie_repond_404_sobre(
    client: TestClient, app: FastAPI, settings: Settings, tmp_path: Path
) -> None:
    service = app.state.project_service
    service.create(ProjectCreate(id="alpha", name="Alpha"))
    manifeste = settings.storage.projects_root / "alpha" / "project.yaml"
    secretaire = tmp_path / "secret.yaml"
    secretaire.write_text("motdepasse: cache\n", encoding="utf-8")
    manifeste.unlink()
    os.symlink(secretaire, manifeste)

    reponse = client.get(f"{PREFIX_API}/projects/alpha")
    assert reponse.status_code == 404
    corps = reponse.text
    assert "secret.yaml" not in corps
    assert "motdepasse" not in corps
    assert str(settings.storage.projects_root) not in corps
    assert client.get(f"{PREFIX_API}/projects/alpha/history").status_code == 404
    patch = client.patch(f"{PREFIX_API}/projects/alpha", json={"description": "x"})
    assert patch.status_code == 404
