"""Surface web restante — accueil (redirection usine) et statiques vendorisés.

La surface web V1 (liste, création, détail, modification des projets) est supprimée —
décision propriétaire du 23 décembre 2026 (option A). L'API ``/api/v1`` et le domaine V1
(``integrity_check`` §11.3, contrat manifeste D34) sont conservés ; les statiques
vendorisées (tailwind.css compilé localement, crochets app.css, htmx — zéro CDN D3)
restent nécessaires aux écrans de l'usine."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_acueil_redirige_vers_usine(client: TestClient) -> None:
    reponse = client.get("/", follow_redirects=False)

    assert reponse.status_code == 307
    assert reponse.headers["location"] == "/usine"
    assert client.get("/").status_code == 200  # suivi de redirection → tableau usine


def test_statiques_vendorises_sont_servis(client: TestClient) -> None:
    # Tailwind est compilé localement (src/orchestrator/web/tailwind) puis vendorisé —
    # doctrine D3 : aucun CDN, l'usine fonctionne hors-ligne (Tier 3 / E10.11).
    assert client.get("/static/tailwind.css").status_code == 200
    assert client.get("/static/app.css").status_code == 200
    assert client.get("/static/htmx.min.js").status_code == 200


def test_tailwind_vendorise_ne_charge_rien_de_externe(client: TestClient) -> None:
    """D3 — la feuille compilée ne référence aucune ressource distante : ni @import,
    ni url() http(s). Seule la mention de licence en commentaire est tolérée."""
    corps = client.get("/static/tailwind.css").text
    assert "@import" not in corps
    for fragment in ("url(http", 'url("http', "url('http"):
        assert fragment not in corps
