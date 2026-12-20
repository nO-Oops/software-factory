"""Chargement de la configuration applicative (`configuration/application.yaml`).

Les chemins relatifs déclarés dans le YAML sont résolués depuis la racine du
dépôt, afin que l'application se comporte de façon identique quel que soit le
répertoire courant de lancement.
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

#: Racine du dépôt (…/software-factory), déduite de l'emplacement de ce fichier.
REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_CONFIG_PATH = REPO_ROOT / "configuration" / "application.yaml"

#: Variable d'environnement désignant un fichier de configuration alternatif
#: (démonstrations isolées, déploiements) — prioritaire sur le chemin par défaut.
CONFIG_ENV_VAR = "SOFTWARE_FACTORY_CONFIG"


class ConfigurationError(RuntimeError):
    """Configuration ou emplacement de stockage inutilisable (jalon E8.3).

    Levée au démarrage de façon explicite : l'application ne bascule jamais
    silencieusement vers un répertoire de stockage inattendu.
    """


class ServerSettings(BaseModel):
    """Paramètres d'écoute du serveur HTTP (clés inconnues refusées, décision D7)."""

    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = 8000


class StorageSettings(BaseModel):
    """Emplacements sur le filesystem (source de vérité métier).

    Clés inconnues refusées (décision D7) : une frappe comme `storages:` doit bloquer
    le démarrage, jamais rediriger le stockage vers les valeurs par défaut.
    """

    model_config = ConfigDict(extra="forbid")

    projects_root: Path = Path("projects")


class LoggingSettings(BaseModel):
    """Réglages de journalisation (clés inconnues refusées, décision D7)."""

    model_config = ConfigDict(extra="forbid")

    level: str = "INFO"


class Settings(BaseModel):
    """Configuration complète de l'application (clés inconnues refusées,
    décision D7 — rigueur maximale, ala charte des entrées strictes V1).
    """

    model_config = ConfigDict(extra="forbid")

    storage: StorageSettings = Field(default_factory=StorageSettings)
    server: ServerSettings = Field(default_factory=ServerSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    #: Chemin du fichier YAML d'où provient cette configuration (traçabilité).
    config_path: Path | None = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def _ancrer_chemins_sur_le_depot(self) -> Settings:
        """Ancle tout chemin relatif sur la racine du dépôt (jamais le CWD).

        Garantit un comportement identique quel que soit le répertoire courant
        de lancement, y compris pour des ``Settings`` construits à la main
        (tests, incorporation) — exigence E8.3.
        """
        root = self.storage.projects_root
        if not root.is_absolute():
            self.storage.projects_root = (REPO_ROOT / root).resolve()
        return self


def load_settings(config_path: Path | None = None) -> Settings:
    """Charge et valide la configuration depuis un fichier YAML.

    Args:
        config_path: chemin alternatif ; par défaut ``configuration/application.yaml``
            à la racine du dépôt.

    Raises:
        FileNotFoundError: fichier de configuration absent.
        ValueError: contenu YAML invalide (pas une carte, types inattendu,
            clés inconnues — `pydantic.ValidationError` dérive de `ValueError`).
    """
    if config_path is None:
        depuis_lenvironnement = os.environ.get(CONFIG_ENV_VAR)
        if depuis_lenvironnement:
            config_path = Path(depuis_lenvironnement)
    path = (config_path or DEFAULT_CONFIG_PATH).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Fichier de configuration introuvable : {path}")

    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"La configuration doit être une carte YAML : {path}")

    # Le validateur de Settings ancble désormais les chemins relatifs
    # sur la racine du dépôt (E8.3) : plus de résolution dupliquée ici.
    settings = Settings.model_validate(raw)
    settings.config_path = path
    return settings
