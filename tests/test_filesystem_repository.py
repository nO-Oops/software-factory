"""Tests d'intégration du repository filesystem (jalon E2).

Couvre les scénarios d'acceptation du cahier des charges §14 :
doublon refusé (2), YAML invalide géré proprement (11), traversée de
répertoire/symlinks bloqués (12), écriture sans fichier partiel (13),
persistance après « redémarrage » (10, au niveau repository).
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from orchestrator.errors import (
    CorruptProjectDataError,
    DuplicateProjectError,
    ProjectNotFoundError,
    StorageError,
    UnsafePathError,
)
from orchestrator.filesystem.project_repository import (
    INTERNAL_DIRNAME,
    MANIFEST_FILENAME,
    README_FILENAME,
    IntegrityIssue,
    ProjectRepository,
)
from orchestrator.models.project import Project, ProjectEvent, ProjectEventType

DATE_FIXE = datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)


def construire_projet(project_id: str = "projet-alpha", **surcharge: Any) -> Project:
    donnees: dict[str, Any] = {
        "id": project_id,
        "name": f"Projet {project_id}",
        "created_at": DATE_FIXE,
        "updated_at": DATE_FIXE,
    }
    donnees.update(surcharge)
    return Project(**donnees)


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    return tmp_path / "projects"


@pytest.fixture()
def repo(root: Path) -> ProjectRepository:
    return ProjectRepository(root)


# ---------------------------------------------------------------------------
# Création et round-trip
# ---------------------------------------------------------------------------


def test_save_new_cree_les_artefacts_attendus(repo: ProjectRepository, root: Path) -> None:
    projet = construire_projet()
    repo.save_new(projet)
    repertoire = root / "projet-alpha"
    assert (repertoire / MANIFEST_FILENAME).is_file()
    assert (repertoire / README_FILENAME).is_file()
    assert (repertoire / INTERNAL_DIRNAME / "history").is_dir()


def test_round_trip_creation_lecture(repo: ProjectRepository) -> None:
    projet = construire_projet(description="Premier projet", metadata={"owner": "admin"})
    repo.save_new(projet)
    assert repo.get("projet-alpha") == projet


def test_manifeste_yaml_lisible_et_norme(repo: ProjectRepository, root: Path) -> None:
    repo.save_new(construire_projet())
    brut = yaml.safe_load((root / "projet-alpha" / MANIFEST_FILENAME).read_text(encoding="utf-8"))
    assert set(brut) == {"id", "name", "status", "created_at", "updated_at", "metadata"}
    assert brut["status"] == "draft"
    assert brut["created_at"].endswith("Z")
    assert "description" not in brut  # valeur None non persistée


def test_redemarrage_retrouve_les_projets(repo: ProjectRepository, root: Path) -> None:
    """Scénario 10 : une nouvelle instance sur la même racine retrouve tout."""
    repo.save_new(construire_projet("alpha"))
    repo.save_new(construire_projet("beta", status="active"))
    relance = ProjectRepository(root)
    assert sorted(p.id for p in relance.list_projects()) == ["alpha", "beta"]


def test_save_new_doublon_refuse(repo: ProjectRepository) -> None:
    """Scénario 2."""
    repo.save_new(construire_projet("alpha"))
    with pytest.raises(DuplicateProjectError):
        repo.save_new(construire_projet("alpha", name="Autre"))


def test_get_inconnu_leve_introuvable(repo: ProjectRepository) -> None:
    with pytest.raises(ProjectNotFoundError):
        repo.get("fantome")


def test_update_persiste_sans_toucher_created_at(repo: ProjectRepository) -> None:
    projet = construire_projet("alpha")
    repo.save_new(projet)
    modifie = projet.model_copy(update={"name": "Nouveau nom", "updated_at": DATE_FIXE})
    repo.update(modifie)
    relu = repo.get("alpha")
    assert relu.name == "Nouveau nom"
    assert relu.created_at == DATE_FIXE


def test_update_projet_absent_leve_introuvable(repo: ProjectRepository) -> None:
    with pytest.raises(ProjectNotFoundError):
        repo.update(construire_projet("fantome"))


# ---------------------------------------------------------------------------
# Atomicité et corruption
# ---------------------------------------------------------------------------


def test_echec_de_replace_ne_laisse_aucun_fichier_partiel(
    repo: ProjectRepository, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scénario 13 : panne pendant l'écriture → état précédent intact, pas de résidu."""
    repo.save_new(construire_projet("alpha"))
    manifeste = root / "alpha" / MANIFEST_FILENAME
    avant = manifeste.read_text(encoding="utf-8")

    def panne(*args: Any, **kwargs: Any) -> None:
        raise OSError("panne simulée")

    monkeypatch.setattr("orchestrator.filesystem.project_repository.os.replace", panne)
    with pytest.raises(StorageError):
        repo.update(construire_projet("alpha", name="Jamais écrit"))
    assert manifeste.read_text(encoding="utf-8") == avant
    residus = [p for p in (root / "alpha").iterdir() if ".tmp." in p.name]
    assert residus == []


def test_yaml_corrompu_lev_e_erreur_metier(repo: ProjectRepository, root: Path) -> None:
    """Scénario 11."""
    repo.save_new(construire_projet("alpha"))
    (root / "alpha" / MANIFEST_FILENAME).write_text("!!!pas::du:[yaml\n", encoding="utf-8")
    with pytest.raises(CorruptProjectDataError):
        repo.get("alpha")


def test_schema_invalide_rejete_proprement(repo: ProjectRepository, root: Path) -> None:
    repo.save_new(construire_projet("alpha"))
    (root / "alpha" / MANIFEST_FILENAME).write_text(
        yaml.safe_dump({"id": "alpha", "name": "A", "status": "inconnu"}), encoding="utf-8"
    )
    with pytest.raises(CorruptProjectDataError, match="schéma"):
        repo.get("alpha")


def test_balayage_ignore_les_projets_corrompus(
    repo: ProjectRepository, root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    repo.save_new(construire_projet("bon"))
    repo.save_new(construire_projet("mauvais"))
    (root / "mauvais" / MANIFEST_FILENAME).write_text("{oops", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="orchestrator.filesystem.project_repository"):
        projets = repo.list_projects()
    assert [p.id for p in projets] == ["bon"]
    assert any("mauvais" in message for message in caplog.messages)


def test_manifest_absent_signale(repo: ProjectRepository, root: Path) -> None:
    (root / "vide").mkdir(parents=True)
    with pytest.raises(CorruptProjectDataError, match="absent"):
        repo.get("vide")


def test_manifest_trop_volumineux_refuse(tmp_path: Path, root: Path) -> None:
    repo = ProjectRepository(root, max_manifest_bytes=32)
    repo.save_new(construire_projet("alpha"))
    with pytest.raises(CorruptProjectDataError, match="volumineux"):
        repo.get("alpha")


# ---------------------------------------------------------------------------
# Confinement des chemins (scénario 12)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("identifiant", ["../echappe", "a/b", "..", "-prefixe", "ALPHA", ""])
def test_identifiants_non_slug_refuses(repo: ProjectRepository, identifiant: str) -> None:
    with pytest.raises(UnsafePathError):
        repo.get(identifiant)


def test_symlink_vers_exterieur_refuse(repo: ProjectRepository, root: Path, tmp_path: Path) -> None:
    exterior = tmp_path / "exterieur"
    exterior.mkdir()
    (exterior / MANIFEST_FILENAME).write_text("id: piege\n", encoding="utf-8")
    os.symlink(exterior, root / "piege")
    with pytest.raises(UnsafePathError):
        repo.get("piege")
    kinds = {(issue.project_id, issue.kind) for issue in repo.integrity_check()}
    assert ("piege", "symlink_detected") in kinds


def test_exists_sur_identifiant_malfarme_est_faux(repo: ProjectRepository) -> None:
    assert repo.exists("../x") is False


# ---------------------------------------------------------------------------
# Verrouillage
# ---------------------------------------------------------------------------


def test_verrou_exclusif_entre_instances(root: Path) -> None:
    repo_a = ProjectRepository(root)
    repo_b = ProjectRepository(root, lock_timeout=0.3)
    echecs: list[BaseException] = []

    def tentative() -> None:
        try:
            with repo_b.locked("projet-x"):
                pass
        except BaseException as exc:  # noqa: BLE001 - capturé pour assertion
            echecs.append(exc)

    with repo_a.locked("projet-x"):
        fil = threading.Thread(target=tentative)
        fil.start()
        fil.join(timeout=5)
        assert not fil.is_alive()
        assert len(echecs) == 1 and isinstance(echecs[0], StorageError)

    # Une fois le verrou libéré, l'accès redevient possible.
    with repo_b.locked("projet-x"):
        pass


# ---------------------------------------------------------------------------
# Historique d'audit
# ---------------------------------------------------------------------------


def test_append_and_read_events(repo: ProjectRepository) -> None:
    repo.save_new(construire_projet("alpha"))
    premier = ProjectEvent(
        project_id="alpha", type=ProjectEventType.PROJECT_CREATED, summary="Créé"
    )
    second = ProjectEvent(
        project_id="alpha", type=ProjectEventType.STATUS_CHANGED, summary="Actif"
    )
    repo.append_event(premier)
    repo.append_event(second)
    lus = repo.read_events("alpha")
    assert [evenement.summary for evenement in lus] == ["Créé", "Actif"]
    assert repo.read_events("autre") == []


def test_read_events_projet_sans_historique(repo: ProjectRepository) -> None:
    repo.save_new(construire_projet("alpha"))
    assert repo.read_events("alpha") == []


def test_append_event_projet_absent(repo: ProjectRepository) -> None:
    evenement = ProjectEvent(
        project_id="fantome", type=ProjectEventType.PROJECT_CREATED, summary="x"
    )
    with pytest.raises(ProjectNotFoundError):
        repo.append_event(evenement)


# ---------------------------------------------------------------------------
# Contrôle d'intégrité (F7)
# ---------------------------------------------------------------------------


def test_integrity_sain_apres_creation(repo: ProjectRepository) -> None:
    repo.save_new(construire_projet("alpha"))
    assert repo.integrity_check() == []


def test_integrity_detecte_entree_inattendue(repo: ProjectRepository, root: Path) -> None:
    repo.save_new(construire_projet("alpha"))
    (root / "alpha" / "notes.txt").write_text("bruit", encoding="utf-8")
    issues = repo.integrity_check()
    assert any(issue.kind == "unexpected_entry" and issue.project_id == "alpha" for issue in issues)


def test_integrity_agrege_sans_lever(repo: ProjectRepository, root: Path) -> None:
    (root / "casse").mkdir(parents=True)
    (root / "lié").symlink_to(root)  # nom non slug : ignoré du balayage métier
    issues = repo.integrity_check()
    assert any(issue.kind == "missing_manifest" and issue.project_id == "casse" for issue in issues)
    assert all(isinstance(issue, IntegrityIssue) for issue in issues)
