"""Tests du point de contrôle /health (jalon E0)."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_retourne_ok(client: TestClient) -> None:
    reponse = client.get("/health")
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["status"] == "ok"
    assert isinstance(corps["version"], str) and corps["version"]


def test_openapi_est_genere(client: TestClient) -> None:
    """L'API doit rester documentée OpenAPI dès le socle (exigence §7 du cahier)."""
    reponse = client.get("/openapi.json")
    assert reponse.status_code == 200
    schema = reponse.json()
    assert schema["info"]["title"] == "Software Factory V2 — usine"  # rebrand option A
    assert "/health" in schema["paths"]
