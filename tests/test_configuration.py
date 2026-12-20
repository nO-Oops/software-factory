"""Jalon E8.3 — Chargement fiable de la configuration.

Vérifie que le démarrage est prévisible : configuration valide → démarrage ;
configuration invalide, absente ou stockage inaccessible → erreur explicite ;
aucun fallback silencieux vers un répertoire de stockage imprévisible ;
injection de paramètres préservée pour les tests et l'incorporation.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.config import (
    CONFIG_ENV_VAR,
    REPO_ROOT,
    ConfigurationError,
    Settings,
    StorageSettings,
    load_settings,
)

CONFIG_VALIDE = """\
storage:
  projects_root: {racine}
server:
  host: 127.0.0.1
  port: 8123
logging:
  level: INFO
"""


def _ecrire_config(tmp_path: Path, contenu: str) -> Path:
    chemin = tmp_path / "application.yaml"
    chemin.write_text(contenu, encoding="utf-8")
    return chemin


# ---------------------------------------------------------------------------
# Démarrage nominal et injection
# ---------------------------------------------------------------------------


def test_configuration_valide_demarre_normalement(tmp_path: Path) -> None:
    racine = tmp_path / "projets-config"
    chemin = _ecrire_config(tmp_path, CONFIG_VALIDE.format(racine=racine))
    reglages = load_settings(chemin)
    assert reglages.storage.projects_root == racine.resolve()
    with TestClient(create_app(reglages)) as client:
        assert client.get("/health").status_code == 200


def test_injection_de_paramettes_fonctionne(tmp_path: Path) -> None:
    """`create_app(settings)` reste le point d'injection des tests (E8.3)."""
    reglages = Settings(storage=StorageSettings(projects_root=tmp_path / "injecte"))
    with TestClient(create_app(reglages)) as client:
        assert client.get("/health").status_code == 200
    assert (tmp_path / "injecte").is_dir()


def test_variable_denvironnement_prioritaire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chemin = _ecrire_config(tmp_path, CONFIG_VALIDE.format(racine=tmp_path / "projets-env"))
    monkeypatch.setenv(CONFIG_ENV_VAR, str(chemin))
    reglages = load_settings()
    assert reglages.config_path == chemin.resolve()


# ---------------------------------------------------------------------------
# Chemins : plus aucune dépendance au répertoire courant
# ---------------------------------------------------------------------------


def test_chemin_relatif_ancle_sur_le_depot_non_sur_le_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # CWD hostile : le résultat ne doit pas en dépendre
    reglages = Settings()
    attendu = (REPO_ROOT / "projects").resolve()
    assert reglages.storage.projects_root == attendu
    assert reglages.storage.projects_root.is_absolute()


def test_chemin_relief_dans_yaml_ancle_sur_le_depot(tmp_path: Path) -> None:
    chemin = _ecrire_config(tmp_path, CONFIG_VALIDE.format(racine="projets-relatifs-demo"))
    reglages = load_settings(chemin)
    assert reglages.storage.projects_root == (REPO_ROOT / "projets-relatifs-demo").resolve()


# ---------------------------------------------------------------------------
# Échecs explicites : jamais de bascule silencieuse
# ---------------------------------------------------------------------------


def test_fichier_de_configuration_absent_echec_explicite(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_settings(tmp_path / "absent.yaml")


@pytest.mark.parametrize(
    "contenu",
    [
        "- pas\n- une carte YAML\n",  # liste au lieu d'une carte
        "storage:\n  projects_root: 42\n",  # type inattendu
    ],
    ids=["liste-au-lieu-de-carte", "type-inattendu"],
)
def test_configuration_invalide_erreur_explicite(tmp_path: Path, contenu: str) -> None:
    chemin = _ecrire_config(tmp_path, contenu)
    with pytest.raises(ValueError):
        load_settings(chemin)


@pytest.mark.parametrize(
    "contenu",
    [
        "storages:\n  projects_root: foo\n",  # clé racine inconnue (frappe fréquente)
        "server:\n  ports: 9999\n",            # clé imbriquée inconnue
        "logging:\n  verbosity: DEBUG\n",      # clé imbriquée inconnue (variante)
    ],
    ids=["cle-racine-inconnue", "cle-imbriquee-server", "cle-imbriquee-logging"],
)
def test_cles_inconnues_rejetees_expliciment(tmp_path: Path, contenu: str) -> None:
    """Une configuration « non reconnue » doit échouer franchement (README, E8.3).

    Des clés inconnues ne doivent jamais être ignorées au profit des valeurs par
    défaut : une frappe (`storages:`) ne doit pas rediriger le stockage vers un
    autre répertoire sans signe avant. Doctrine D7 — entrées strictes à tous les
    étages (`pydantic.ValidationError` dérive de `ValueError`).
    """
    chemin = _ecrire_config(tmp_path, contenu)
    with pytest.raises(ValueError) as excinfo:
        load_settings(chemin)
    assert "Extra inputs are not permitted" in str(excinfo.value)


def test_stockage_inaccessible_erreur_explicite(tmp_path: Path) -> None:
    """Un emplacement de stockage impossible bloque le démarrage (E8.3)."""
    occupation = tmp_path / "un-fichier-occupé"
    occupation.write_text("", encoding="utf-8")
    reglages = Settings(storage=StorageSettings(projects_root=occupation))
    with pytest.raises(ConfigurationError):
        create_app(reglages)


def test_aucun_fallback_silencieux_import_bloque(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Importer le point d'entrée ASGI avec une config invalide doit échouer.

    Avant E8.3, un `except Exception` masquait l'erreur et démarrait sur des
    réglages par défaut dépendants du répertoire courant.
    """
    monkeypatch.delenv(CONFIG_ENV_VAR, raising=False)
    environ = dict(os.environ, SOFTWARE_FACTORY_CONFIG=str(tmp_path / "inexistant.yaml"))
    resultat = subprocess.run(
        [sys.executable, "-c", "import orchestrator.api.main"],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
        env=environ,
        timeout=60,
    )
    assert resultat.returncode != 0
    assert "FileNotFoundError" in resultat.stderr or "configuration" in resultat.stderr.lower()
    # Aucun répertoire de stockage ne doit avoir été créé sous le CWD improvisé.
    assert not (tmp_path / "projects").exists()
