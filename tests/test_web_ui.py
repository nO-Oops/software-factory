"""Tests de l'interface Web HTMX/Jinja2 (jalon E6).

Vérifient les trois écrans du §8, la soumission native des formulaires
(POST → 303), l'échange de fragment pour les mutations de statut, la sobriété
des pages d'erreur et le cloisonnement vis-à-vis de l'API JSON.
"""

from __future__ import annotations

import html

from fastapi.testclient import TestClient

PREFIX_API = "/api/v1"


def creer_projet_api(client: TestClient, identifiant: str = "alpha") -> dict:
    """Crée un projet via l'API JSON (helper de mise en scène)."""
    reponse = client.post(
        f"{PREFIX_API}/projects", json={"id": identifiant, "name": f"Projet {identifiant}"}
    )
    assert reponse.status_code == 201, reponse.text
    return reponse.json()


# ---------------------------------------------------------------------------
# Écran 1 — accueil / liste
# ---------------------------------------------------------------------------


def test_accueil_sans_projetaffiche_un_message_explicite(client: TestClient) -> None:
    reponse = client.get("/")
    assert reponse.status_code == 200
    assert "text/html" in reponse.headers["content-type"]
    assert "Aucun projet" in reponse.text


def test_assets_statiques_servis_et_referencees(client: TestClient) -> None:
    css = client.get("/static/app.css")
    js = client.get("/static/htmx.min.js")
    assert css.status_code == 200
    assert js.status_code == 200
    assert len(js.content) > 40_000  # htmx vendorisé complet, pas un CDN

    accueil = client.get("/").text
    assert 'href="/static/app.css"' in accueil
    assert 'src="/static/htmx.min.js"' in accueil


def test_liste_ordonee_des_projets_avec_liens(client: TestClient) -> None:
    for identifiant in ("gamma", "alpha", "beta"):
        creer_projet_api(client, identifiant)

    texte = client.get("/").text
    identifiers = ("alpha", "beta", "gamma")
    positions = [texte.index(f'/projets/{identifiant}"') for identifiant in identifiers]
    assert positions == sorted(positions)  # ordre déterministe : id croissant à date égale
    assert "3 projet(s)" in texte
    assert "Projet gamma" in texte


# ---------------------------------------------------------------------------
# Écran 3a — création par formulaire natif
# ---------------------------------------------------------------------------


def test_creation_formulaire_natif_redirige_vers_le_detail(client: TestClient) -> None:
    reponse = client.post(
        "/projets/nouveau",
        data={
            "id_projet": "alpha",
            "nom": "Projet alpha",
            "description": "Premier projet",
            "metadonnees": '{"owner": "admin"}',
        },
        follow_redirects=False,
    )
    assert reponse.status_code == 303
    assert reponse.headers["location"].startswith("/projets/alpha?info=")

    detail = client.get(reponse.headers["location"])
    assert detail.status_code == 200
    assert "Projet alpha" in detail.text
    assert "badge-draft" in detail.text

    # Persistance vérifiée côté source de vérité (API JSON), pas seulement HTML.
    projet = client.get(f"{PREFIX_API}/projects/alpha").json()
    assert projet["metadata"] == {"owner": "admin"}


def test_creation_en_double_affiche_un_bandeau_sans_perdre_la_saisie(
    client: TestClient,
) -> None:
    creer_projet_api(client, "alpha")

    reponse = client.post(
        "/projets/nouveau",
        data={"id_projet": "alpha", "nom": "Doublon", "description": "", "metadonnees": ""},
    )
    assert reponse.status_code == 200  # échec => re-jeu du formulaire, pas de redirection
    assert "existe déjà" in reponse.text
    assert 'value="alpha"' in reponse.text  # saisie conservée pour correction


def test_creation_avec_metadonnees_json_invalides_est_refusee(client: TestClient) -> None:
    reponse = client.post(
        "/projets/nouveau",
        data={"id_projet": "alpha", "nom": "Alpha", "description": "", "metadonnees": "{oops"},
    )
    assert reponse.status_code == 200
    assert "JSON invalide" in reponse.text
    assert client.get(f"{PREFIX_API}/projects/alpha").status_code == 404


# ---------------------------------------------------------------------------
# Écran 2 — détail + mutation de statut en fragment HTMX
# ---------------------------------------------------------------------------


def test_mutation_de_statut_htmx_renvoye_le_fragment_seul(client: TestClient) -> None:
    creer_projet_api(client, "alpha")

    reponse = client.post("/projets/alpha/statut", data={"cible": "active"})
    assert reponse.status_code == 200
    corps = reponse.text.lstrip()
    assert corps.startswith('<div id="zone-carte"')  # fragment, pas une page complète
    assert "<html" not in reponse.text
    assert "badge-active" in reponse.text
    assert "Statut actualisé" in reponse.text

    # Le changement est bien persisté côté service.
    assert client.get(f"{PREFIX_API}/projects/alpha").json()["status"] == "active"


def test_transition_interdite_renvoie_une_carte_inchangee_avec_erreur(
    client: TestClient,
) -> None:
    creer_projet_api(client, "alpha")
    client.post(f"{PREFIX_API}/projects/alpha/archive")

    reponse = client.post("/projets/alpha/statut", data={"cible": "draft"})
    assert reponse.status_code == 200
    assert "interdite" in reponse.text  # règle appliquée par le service, affichée proprement
    assert "badge-archived" in reponse.text
    assert client.get(f"{PREFIX_API}/projects/alpha").json()["status"] == "archived"


def test_detail_introuvable_repond_404_sobre(client: TestClient) -> None:
    reponse = client.get("/projets/inexistant")
    assert reponse.status_code == 404
    texte = html.unescape(reponse.text)  # Jinja échappe les apostrophes (&#39;)
    assert "n'existe pas" in texte
    assert "Traceback" not in texte
    racine = str(client.app.state.settings.storage.projects_root)
    assert racine not in texte  # aucun chemin interne divulgué


# ---------------------------------------------------------------------------
# Écran 3b — modification
# ---------------------------------------------------------------------------


def test_formulaire_de_modification_prealplit_les_champs(client: TestClient) -> None:
    creer_projet_api(client, "alpha")

    texte = client.get("/projets/alpha/modifier").text
    assert 'value="Projet alpha"' in texte
    assert "L'identifiant ne se modifie pas." in texte


def test_modification_enregistree_et_tracee_dans_l_historique(client: TestClient) -> None:
    creer_projet_api(client, "alpha")

    reponse = client.post(
        "/projets/alpha/modifier",
        data={"nom": "Nouveau nom", "description": "Description revue", "metadonnees": "{}"},
        follow_redirects=False,
    )
    assert reponse.status_code == 303
    assert reponse.headers["location"].startswith("/projets/alpha?info=")

    detail = client.get("/projets/alpha")
    assert "Nouveau nom" in detail.text
    assert "Description revue" in detail.text

    evenements = [e["type"] for e in client.get(f"{PREFIX_API}/projects/alpha/history").json()]
    assert evenements == ["project_created", "project_updated"]


# ---------------------------------------------------------------------------
# Cloisonnement API / Web
# ---------------------------------------------------------------------------


def test_echanges_html_absents_du_schema_openapi(client: TestClient) -> None:
    chemins = client.get("/openapi.json").json()["paths"]
    assert f"{PREFIX_API}/projects" in chemins
    for chemin_html in ("/", "/projets/nouveau", "/projets/{project_id}", "/static/app.css"):
        assert chemin_html not in chemins
