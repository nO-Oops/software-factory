"""Tests API de bout en bout (jalon E4) — scénarios d'acceptation 1 à 14.

Chaque scénario HTTP du §14 du cahier des charges est vérifié ici via
``TestClient``, ainsi que la non-divulgation d'informations internes
(scénario 14) : aucun chemin du stockage, aucune traceback dans les réponses.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app

PREFIX = "/api/v1"


def creer_projet(client: TestClient, identifiant: str = "alpha") -> dict:
    """Création de référence ; échoue bruyamment si le contrat 201 break."""
    reponse = client.post(
        f"{PREFIX}/projects",
        json={"id": identifiant, "name": f"Projet {identifiant}"},
    )
    assert reponse.status_code == 201, reponse.text
    return reponse.json()


# ---------------------------------------------------------------------------
# Scénario 1 — création valide
# ---------------------------------------------------------------------------


def test_creation_projet_valide(client: TestClient) -> None:
    corps = creer_projet(client, "alpha")
    assert corps["id"] == "alpha"
    assert corps["status"] == "draft"
    assert corps["created_at"].endswith("Z")
    assert corps["metadata"] == {}


@pytest.mark.parametrize("identifiant", ["Alpha", "alpha!", "../evil", "-prefixe", "a_b"])
def test_creation_identifiant_invalide_refusee(client: TestClient, identifiant: str) -> None:
    reponse = client.post(f"{PREFIX}/projects", json={"id": identifiant, "name": "X"})
    assert reponse.status_code == 422
    assert reponse.json()["error"]["code"] == "validation_error"


def test_creation_nom_vide_refusee(client: TestClient) -> None:
    reponse = client.post(f"{PREFIX}/projects", json={"id": "alpha", "name": "   "})
    assert reponse.status_code == 422


def test_creation_champ_inconnu_refuse(client: TestClient) -> None:
    """Décision D7 : les entrées API sont strictes (extra="forbid")."""
    reponse = client.post(
        f"{PREFIX}/projects", json={"id": "alpha", "name": "A", "couleur": "bleu"}
    )
    assert reponse.status_code == 422


# ---------------------------------------------------------------------------
# Scénario 2 — doublon refusé
# ---------------------------------------------------------------------------


def test_creation_identifiant_duplique_refusee(client: TestClient) -> None:
    creer_projet(client, "alpha")
    reponse = client.post(f"{PREFIX}/projects", json={"id": "alpha", "name": "Doublon"})
    assert reponse.status_code == 409
    erreur = reponse.json()["error"]
    assert erreur["code"] == "conflict"
    assert "alpha" in erreur["message"]


# ---------------------------------------------------------------------------
# Scénario 3 — liste et pagination
# ---------------------------------------------------------------------------


def test_liste_tri_and_pagination(client: TestClient) -> None:
    for identifiant in ("alpha", "beta", "gamma"):
        creer_projet(client, identifiant)

    corps = client.get(f"{PREFIX}/projects").json()
    assert corps["total"] == 3
    # Horodatages à la seconde près souvent égaux : départage déterministe par id.
    assert [item["id"] for item in corps["items"]] == ["alpha", "beta", "gamma"]

    page = client.get(f"{PREFIX}/projects", params={"limit": 2, "offset": 1}).json()
    assert page["total"] == 3
    assert [item["id"] for item in page["items"]] == ["beta", "gamma"]


def test_parametres_de_page_hors_limites_refuses(client: TestClient) -> None:
    assert client.get(f"{PREFIX}/projects", params={"limit": 201}).status_code == 422
    assert client.get(f"{PREFIX}/projects", params={"offset": -1}).status_code == 422


# ---------------------------------------------------------------------------
# Scénario 4 — consultation
# ---------------------------------------------------------------------------


def test_consulter_projet_connu(client: TestClient) -> None:
    creer_projet(client, "alpha")
    corps = client.get(f"{PREFIX}/projects/alpha").json()
    assert corps["name"] == "Projet alpha"
    assert corps["status"] == "draft"


def test_consulter_projet_inconnu_404_sans_fuite(client: TestClient, settings) -> None:
    reponse = client.get(f"{PREFIX}/projects/fantome")
    assert reponse.status_code == 404
    assert reponse.json()["error"]["code"] == "not_found"
    assert str(settings.storage.projects_root) not in reponse.text
    assert "Traceback" not in reponse.text


@pytest.mark.parametrize("cas_url", ["pa%20s", "A-B"])
def test_identifiant_malforme_en_url_reste_sobre(client: TestClient, cas_url: str) -> None:
    """Un identifiant hors slug ne provoque qu'un 404, jamais une fuite."""
    reponse = client.get(f"{PREFIX}/projects/{cas_url}")
    assert reponse.status_code == 404
    assert reponse.json()["error"]["code"] == "not_found"


# ---------------------------------------------------------------------------
# Scénarios 5 et 6 — modification
# ---------------------------------------------------------------------------


def test_modifier_la_description(client: TestClient) -> None:
    creer_projet(client, "alpha")
    avant = client.get(f"{PREFIX}/projects/alpha").json()

    reponse = client.patch(f"{PREFIX}/projects/alpha", json={"description": "MAJ"})

    assert reponse.status_code == 200
    apres = reponse.json()
    assert apres["description"] == "MAJ"
    assert apres["created_at"] == avant["created_at"]  # immuable


def test_modifier_les_metadonnees(client: TestClient) -> None:
    creer_projet(client, "alpha")
    reponse = client.patch(
        f"{PREFIX}/projects/alpha", json={"metadata": {"owner": "admin"}}
    )
    assert reponse.status_code == 200
    assert reponse.json()["metadata"] == {"owner": "admin"}


def test_patch_corps_vide_refuse(client: TestClient) -> None:
    creer_projet(client, "alpha")
    assert client.patch(f"{PREFIX}/projects/alpha", json={}).status_code == 422


def test_patch_ne_peut_pas_toucher_le_statut(client: TestClient) -> None:
    """Le statut ne change QUE par /status ou /archive (§7)."""
    creer_projet(client, "alpha")
    reponse = client.patch(f"{PREFIX}/projects/alpha", json={"status": "active"})
    assert reponse.status_code == 422


# ---------------------------------------------------------------------------
# Scénarios 7, 8 et 9 — statuts et archivage
# ---------------------------------------------------------------------------


def test_changement_statut_autorise(client: TestClient) -> None:
    creer_projet(client, "alpha")
    reponse = client.post(f"{PREFIX}/projects/alpha/status", json={"target": "active"})
    assert reponse.status_code == 200
    assert reponse.json()["status"] == "active"


def test_changement_statut_interdit_409(client: TestClient) -> None:
    creer_projet(client, "alpha")
    reponse = client.post(f"{PREFIX}/projects/alpha/status", json={"target": "blocked"})
    assert reponse.status_code == 409
    erreur = reponse.json()["error"]
    assert erreur["code"] == "invalid_transition"
    assert erreur["details"] == {"source": "draft", "target": "blocked"}


def test_cible_statut_inconnue_422(client: TestClient) -> None:
    creer_projet(client, "alpha")
    reponse = client.post(f"{PREFIX}/projects/alpha/status", json={"target": "pause"})
    assert reponse.status_code == 422


def test_archivage_puis_terminal_sans_restauration(client: TestClient) -> None:
    """Scénario 9 + décision D1 : archived est terminal en V1."""
    creer_projet(client, "alpha")
    reponse = client.post(f"{PREFIX}/projects/alpha/archive")
    assert reponse.status_code == 200
    assert reponse.json()["status"] == "archived"

    restauration = client.post(f"{PREFIX}/projects/alpha/status", json={"target": "draft"})
    assert restauration.status_code == 409


# ---------------------------------------------------------------------------
# Scénarios 10 et 11 — persistance et corruption
# ---------------------------------------------------------------------------


def test_redemarrage_visibilise_les_projets(settings) -> None:
    """Scénario 10 : nouvelle application sur la même racine, mêmes données."""
    with TestClient(create_app(settings)) as premier:
        premier.post(f"{PREFIX}/projects", json={"id": "alpha", "name": "Alpha"})

    with TestClient(create_app(settings)) as relance:
        corps = relance.get(f"{PREFIX}/projects").json()

    assert [item["id"] for item in corps["items"]] == ["alpha"]


def test_integrite_propre_puis_anomalie_signalee(client: TestClient, settings) -> None:
    """Scénario 11 + F7 : YAML corrompu → 422 à la lecture, anomalie au rapport."""
    creer_projet(client, "alpha")
    assert client.get(f"{PREFIX}/integrity").json() == []

    manifeste = settings.storage.projects_root / "alpha" / "project.yaml"
    manifeste.write_text("id: [bogue\n", encoding="utf-8")

    anomalies = client.get(f"{PREFIX}/integrity").json()
    assert any(
        item["project_id"] == "alpha" and item["kind"] == "invalid_yaml"
        for item in anomalies
    )
    assert client.get(f"{PREFIX}/projects/alpha").status_code == 422


# ---------------------------------------------------------------------------
# Historique d'audit (§13)
# ---------------------------------------------------------------------------


def test_historique_expose_les_evenements_importants(client: TestClient) -> None:
    creer_projet(client, "alpha")
    client.patch(f"{PREFIX}/projects/alpha", json={"description": "maj"})
    client.post(f"{PREFIX}/projects/alpha/archive")

    evenements = client.get(f"{PREFIX}/projects/alpha/history").json()
    assert [eventement["type"] for eventement in evenements] == [
        "project_created",
        "project_updated",
        "project_archived",
    ]
    assert all(eventement["actor"] == "system" for eventement in evenements)

    limitee = client.get(f"{PREFIX}/projects/alpha/history", params={"limit": 1}).json()
    assert len(limitee) == 1
    assert limitee[0]["type"] == "project_archived"


# ---------------------------------------------------------------------------
# Scénario 14 — aucune divulgation interne
# ---------------------------------------------------------------------------


def test_exception_imprevue_repond_par_un_500_generic(app, monkeypatch: pytest.MonkeyPatch) -> None:
    def explosion(*args: object, **kwargs: object) -> None:
        raise RuntimeError("détail interne sensible")

    monkeypatch.setattr(app.state.project_service, "get", explosion)

    with TestClient(app, raise_server_exceptions=False) as client:
        reponse = client.get(f"{PREFIX}/projects/alpha")

    assert reponse.status_code == 500
    assert reponse.json()["error"]["code"] == "internal_error"
    assert "sensible" not in reponse.text
    assert "Traceback" not in reponse.text


def test_aucune_reponse_derreur_ne_divulgue_le_stockage(client: TestClient, settings) -> None:
    creer_projet(client, "alpha")
    racine = str(settings.storage.projects_root)
    appels = [
        client.get(f"{PREFIX}/projects/inconnu"),
        client.post(f"{PREFIX}/projects", json={"id": "alpha", "name": "Doublon"}),
        client.post(f"{PREFIX}/projects/alpha/status", json={"target": "draft"}),
        client.patch(f"{PREFIX}/projects/alpha", json={"nom": "x"}),
        client.get(f"{PREFIX}/projects/pa%20s"),
    ]
    for reponse in appels:
        assert racine not in reponse.text
        assert "Traceback" not in reponse.text
        assert ".venv" not in reponse.text


# ---------------------------------------------------------------------------
# Contrat OpenAPI (§7)
# ---------------------------------------------------------------------------


def test_openapi_documente_toutes_les_routes(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    chemins = schema["paths"]
    attendus = {
        f"{PREFIX}/projects": {"post", "get"},
        f"{PREFIX}/projects/{{project_id}}": {"get", "patch"},
        f"{PREFIX}/projects/{{project_id}}/status": {"post"},
        f"{PREFIX}/projects/{{project_id}}/archive": {"post"},
        f"{PREFIX}/projects/{{project_id}}/history": {"get"},
        f"{PREFIX}/integrity": {"get"},
    }
    for chemin, methodes in attendus.items():
        assert chemin in chemins, f"route manquante : {chemin}"
        assert methodes <= set(chemins[chemin]), f"méthodes manquantes : {methodes}"
