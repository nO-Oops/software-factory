"""Fixtures partagées des tests (E0+)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.config import Settings, StorageSettings


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    """Configuration isolée : racine de stockage dans le répertoire temporaire pytest."""
    return Settings(storage=StorageSettings(projects_root=tmp_path / "projects"))


@pytest.fixture()
def app(settings: Settings) -> FastAPI:
    """Application fraîchement créée, accessible pour monkeypatch ciblé."""
    return create_app(settings)


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    """Client HTTP de test branché sur une application fraîchement créée."""
    with TestClient(app) as test_client:
        yield test_client
