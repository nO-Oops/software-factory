"""Jalon E8.6 — Le contrôle d'intégrité absorbe les erreurs filesystem.

La sonde P7 démontrait un planage brutal (``PermissionError``) sur un
répertoire inaccessible. Le contrôle doit désormais agréger chaque anomalie
— accès refusé, lien interne, espace d'audit manquant, incohérence
d'identifiant — sans jamais lever, ni supprimer le moindre fichier.
"""

from __future__ import annotations

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from orchestrator.config import Settings
from orchestrator.filesystem import ProjectRepository
from orchestrator.models import Project, ProjectEvent, ProjectEventType

DATE_FIXE = datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)

#: Les tests d'inaccessibilité reposent sur chmod : inefficaces si root.
_SKIP_SI_ROOT = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0, reason="chmod ignoré pour l'utilisateur root"
)


@pytest.fixture()
def repo(settings: Settings) -> ProjectRepository:
    return ProjectRepository(settings.storage.projects_root)


def _projet(identifiant: str = "alpha") -> Project:
    return Project(
        id=identifiant,
        name=f"Projet {identifiant}",
        created_at=DATE_FIXE,
        updated_at=DATE_FIXE,
    )


def _evenement(identifiant: str = "alpha") -> ProjectEvent:
    return ProjectEvent(
        project_id=identifiant, type=ProjectEventType.PROJECT_UPDATED, summary="événement"
    )


# ---------------------------------------------------------------------------
# Référentiel sain : aucune anomalie
# ---------------------------------------------------------------------------


def test_magasin_sain_apres_cycle_complet(repo: ProjectRepository) -> None:
    repo.save_new(_projet())
    repo.append_event(_evenement())
    assert repo.integrity_check() == []


# ---------------------------------------------------------------------------
# Erreurs d'accès : agrégées, jamais propagées (sonde P7)
# ---------------------------------------------------------------------------


@_SKIP_SI_ROOT
def test_projet_inaccessible_agrege_sans_planter(
    repo: ProjectRepository, settings: Settings
) -> None:
    """Un répertoire projet chmod 000 produit une anomalie, pas une exception.

    Le balayage continue par ailleurs : l'anomalie d'un projet placé après
    (alphabétiquement) le dossier inaccessible est bien remontée.
    """
    racine = settings.storage.projects_root
    repo.save_new(_projet("aaa-inaccessible"))
    repo.save_new(_projet("zzz-visible"))
    (racine / "zzz-visible" / "notes.txt").write_text("bruit", encoding="utf-8")
    invisible = racine / "aaa-inaccessible"
    invisible.chmod(0o000)
    try:
        anomalies = repo.integrity_check()  # ne doit jamais lever
    finally:
        invisible.chmod(0o755)  # indispensable au nettoyage pytest
    assert any(
        a.project_id == "aaa-inaccessible" and a.kind == "unreadable_project"
        for a in anomalies
    )
    assert any(a.project_id == "zzz-visible" and a.kind == "unexpected_entry" for a in anomalies)


@_SKIP_SI_ROOT
def test_racine_inaccessible_agregee_sans_planter(
    repo: ProjectRepository, settings: Settings
) -> None:
    racine = settings.storage.projects_root
    racine.chmod(0o000)
    try:
        anomalies = repo.integrity_check()  # ne doit jamais lever
    finally:
        racine.chmod(0o755)
    assert anomalies, "une racine inaccessible doit produire une anomalie"
    assert all(a.kind == "unreadable_root" for a in anomalies)
    assert anomalies[0].project_id == "(racine)"


# ---------------------------------------------------------------------------
# Liens internes et espaces d'audit manquants
# ---------------------------------------------------------------------------


def test_orchestrateur_lie_signale_sans_double_anomalie(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    repo.save_new(_projet())
    interne = settings.storage.projects_root / "alpha" / ".orchestrator"
    shutil.rmtree(interne)
    externe = tmp_path / "externe"
    externe.mkdir()
    os.symlink(externe, interne)

    anomalies = repo.integrity_check()
    liens = [a for a in anomalies if a.kind == "symlink_detected"]
    assert len(liens) == 1  # balayage ET descente ne doivent pas doubler
    assert ".orchestrator" in liens[0].detail


def test_events_jsonl_li_detecte_en_descente(
    repo: ProjectRepository, settings: Settings, tmp_path: Path
) -> None:
    repo.save_new(_projet())
    repo.append_event(_evenement())
    fichier = (
        settings.storage.projects_root / "alpha" / ".orchestrator" / "history" / "events.jsonl"
    )
    fichier.unlink()
    os.symlink(tmp_path / "ailleurs.jsonl", fichier)

    anomalies = repo.integrity_check()
    assert any(
        a.kind == "symlink_detected" and "events.jsonl" in a.detail for a in anomalies
    )


def test_espace_audit_complet_absent_signale(repo: ProjectRepository, settings: Settings) -> None:
    repo.save_new(_projet())
    shutil.rmtree(settings.storage.projects_root / "alpha" / ".orchestrator")
    anomalies = repo.integrity_check()
    assert any(a.kind == "missing_history" for a in anomalies)


def test_repertoire_history_absent_signale(repo: ProjectRepository, settings: Settings) -> None:
    repo.save_new(_projet())
    shutil.rmtree(settings.storage.projects_root / "alpha" / ".orchestrator" / "history")
    anomalies = repo.integrity_check()
    assert any(a.kind == "missing_history" for a in anomalies)


# ---------------------------------------------------------------------------
# Cohérence identifiant / répertoire
# ---------------------------------------------------------------------------


def test_manifeste_aux_couleurs_signale_incoherence(
    repo: ProjectRepository, settings: Settings
) -> None:
    dossier = settings.storage.projects_root / "epsilon"
    dossier.mkdir(parents=True)
    (dossier / "project.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "autre",
                "name": "Usurpateur",
                "created_at": DATE_FIXE.isoformat(),
                "updated_at": DATE_FIXE.isoformat(),
            }
        ),
        encoding="utf-8",
    )
    anomalies = repo.integrity_check()
    assert any(a.project_id == "epsilon" and a.kind == "invalid_content" for a in anomalies)


# ---------------------------------------------------------------------------
# Exigence « ne rien supprimer » : deux passes, état figé, résultats stables
# ---------------------------------------------------------------------------


def test_controle_ne_supprime_rien_et_est_stable(
    repo: ProjectRepository, settings: Settings
) -> None:
    racine = settings.storage.projects_root
    repo.save_new(_projet("alpha"))
    (racine / "alpha" / "notes.txt").write_text("bruit", encoding="utf-8")
    (racine / "vide").mkdir()

    instantane = {chemin.relative_to(racine).as_posix() for chemin in racine.rglob("*")}
    premier = repo.integrity_check()
    apres = {chemin.relative_to(racine).as_posix() for chemin in racine.rglob("*")}
    second = repo.integrity_check()

    assert instantane == apres  # aucune suppression, aucune création
    assert premier == second  # rapport reproductible
    kinds = {(a.project_id, a.kind) for a in premier}
    assert ("alpha", "unexpected_entry") in kinds
    assert ("vide", "missing_manifest") in kinds
