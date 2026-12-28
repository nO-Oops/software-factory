"""E11-F03 — Actions opérationnelles : dialogues de confirmation et idempotence.

Tests déterministes Tier 1 — aucun serveur Temporal, aucun binaire Goose réel : le
lanceur est injecté (``app.state.usine_lanceur``), les signaux sont enregistrés, la
configuration pointe un projet temporaire via ``SOFTWARE_FACTORY_CONFIG`` (§10/D26).
Couverture : CA-2 (dialogues détaillés), REC-006 (approbation livrée et tracée),
REC-007 (signal périmé / porte fermée refusés sans effet), REC-008 (double clic ou
retry = un seul effet), REC-009 (arrêt = escalade tracée honnêtement), plus la
politique d'asymétrie documentée des jetons (issues transitoires non consommatrices,
cf. ``pilote/jetons.py``). Les gardes métier testées ici restent celles d'E10
(D52/D58/D53/D55/D22) — revalidation à la consommation, jamais sur parole du jeton.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.positions import Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.pilote import jetons as pilote_jetons


class FauxLanceurUsine:  # LanceurTemporal déterministe — enregistre signaux et portes
    def __init__(self, *, workflow_ouvert: bool = False) -> None:
        self.workflow_ouvert = workflow_ouvert
        self.panne_signal = False  # Temporal injoignable simulé (P1-09/D58)
        self.signaux: list[tuple[str, str, str, dict[str, str]]] = []
        self.workflows_ouverts_par_slug: dict[str, list[str]] = {}
        self.portes: dict[tuple[str, str], dict[str, str]] = {}

    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        self.signaux.append((slug, nom, signal_name, payload))
        if self.panne_signal:
            raise RuntimeError("Temporal injoignable (panne simulée)")
        return self.workflow_ouvert

    async def porte_humaine(self, slug: str, nom: str) -> dict[str, str] | None:
        porte = self.portes.get((slug, nom))
        return dict(porte) if porte is not None else None

    async def workflows_ouverts(self, slug: str) -> list[str]:
        return list(self.workflows_ouverts_par_slug.get(slug, []))


def _ouvrir_porte(
    usine: SimpleNamespace,
    nom: str,
    etape: Position = Position.ANALYSIS,
    *,
    run_id: str = "run-1",
    mode: str = "humain",
) -> str:
    """Ouvre une porte humaine déterministe (D52/ADR-052) et retourne son gate_id."""
    identifiant = f"{etape.value}#{run_id}"
    usine.lanceur.portes[("demo", nom)] = {
        "id": identifiant,
        "etape": etape.value,
        "run_id": run_id,
        "mode": mode,
    }
    usine.lanceur.workflow_ouvert = True
    return identifiant


def _deposer(racine: Path, nom: str, position: Position, *, contrat: bool = True) -> None:
    dossier = racine / "states" / str(position) / nom
    dossier.mkdir(parents=True)
    if contrat:
        (dossier / "feature.yaml").write_text(
            serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])),
            encoding="utf-8",
        )


@pytest.fixture
def usine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    racine = tmp_path / "projet-demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    storage = tmp_path / "storage"
    storage.mkdir()
    logs = tmp_path / "logs"  # journal global hermétisé (D44 pt 8/D46 — sinon fuite au dépôt)
    configuration = {
        "storage": {"projects_root": str(storage)},
        "logging": {"root": str(logs)},
        "factory": {"scan_interval_s": 60, "projets": {"demo": {"root": str(racine)}}},
    }
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(yaml.safe_dump(configuration), encoding="utf-8")
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    app = create_app()  # load_settings() lit la configuration temporaire (source unique)
    lanceur = FauxLanceurUsine()
    app.state.usine_lanceur = lanceur  # injection — aucun serveur Temporal dans les tests
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client,
            racine=racine,
            lanceur=lanceur,
            chemin_config=chemin_config,
            logs=logs,
        )


# -- Helpers ----------------------------------------------------------------------------------

_JETON_RE = re.compile(r'name="commande_id" value="([^"]+)"')


def _jeton_de_la_page(corps: str) -> str:
    """Jeton caché du dialogue de confirmation — flux réaliste (§6.7 : ouvert puis rejoué)."""
    match = _JETON_RE.search(corps)
    assert match is not None, "aucun jeton d'idempotence caché dans la page"
    return match.group(1)


def _lignes_registre(usine: SimpleNamespace) -> list[dict[str, Any]]:
    """Entrées brutes du registre append-only des jetons (vide si jamais écrit)."""
    chemin = pilote_jetons.chemin_jetons(usine.racine)
    if not chemin.exists():
        return []
    brutes = chemin.read_text(encoding="utf-8").splitlines()
    return [json.loads(ligne) for ligne in brutes if ligne.strip()]


def _commandes_emises(usine: SimpleNamespace) -> list[dict[str, Any]]:
    """Décisions humaines consignées au journal (événement porteur de ``decision``)."""
    return [
        evenement.donnees
        for evenement in EcrivainJournal(usine.racine).lire_evenements()
        if evenement.donnees.get("decision")
    ]


def _accuses(usine: SimpleNamespace, statut: str) -> list[dict[str, Any]]:
    """Accusés de livraison d'un statut donné (événements distincts des commandes)."""
    return [
        evenement.donnees
        for evenement in EcrivainJournal(usine.racine).lire_evenements()
        if evenement.donnees.get("livraison") == statut and "decision" not in evenement.donnees
    ]


# -- CA-2 : dialogues de confirmation détaillés -------------------------------------------------

#: Préparation cohérente par action : position déposée et porte ouverte le cas échéant.
_PREPARATIONS: dict[str, tuple[Position, bool]] = {
    "approbation": (Position.ANALYSIS, True),
    "refus": (Position.TEST, True),
    "arret": (Position.ANALYSIS, False),
    "reprise": (Position.BLOCKED, False),
    "annulation": (Position.READY, False),
}

#: Fragments métier attendus dans la liste des conséquences (doctrine reformattée, F03).
_CONSEQUENCES_ATTENDUES: dict[str, tuple[str, ...]] = {
    "approbation": ("decision_id", "P1-09"),
    "refus": ("blocked", "pré-blocage"),
    "arret": ("SIGTERM", "SIGKILL"),
    "reprise": ("position de pré-blocage",),
    "annulation": ("cancelled/",),
}


@pytest.mark.parametrize("action", sorted(_PREPARATIONS))
def test_dialogue_confirmation_ca2_complet(usine: SimpleNamespace, action: str) -> None:
    """CA-2 — projet, fonctionnalité, position, conséquences et jeton caché ; le
    formulaire vise la route POST E10 existante (aucune nouvelle route métier)."""
    position, avec_porte = _PREPARATIONS[action]
    _deposer(usine.racine, "f", position)
    if avec_porte:
        _ouvrir_porte(usine, "f", etape=position)

    corps = usine.client.get(f"/usine/demo/f/confirmation/{action}").text

    assert "Confirmer" in corps  # formulaire natif — zéro JavaScript (D3)
    assert f'/usine/demo/f/{action}' in corps  # route_post — gardes E10 inchangées
    assert "« demo »" in corps and "« f »" in corps  # projet et fonctionnalité
    assert f"<code>{position.value}</code>" in corps  # position actuelle
    for fragment in _CONSEQUENCES_ATTENDUES[action]:
        assert fragment in corps  # conséquences annoncées avant engagement
    jeton = _jeton_de_la_page(corps)
    assert len(jeton) == 36  # uuid4 — §6.7/D07
    assert jeton[:8] in corps  # jeton tronqué affiché (traçabilité opérateur)
    if avec_porte:
        assert f'value="{position.value}#run-1"' in corps  # gate_id caché (D52)


def test_dialogue_refus_motif_obligatoire_et_observations(usine: SimpleNamespace) -> None:
    """§7.3 — le refus exige un motif : zone obligatoire + observations conservées."""
    _deposer(usine.racine, "f", Position.TEST)
    _ouvrir_porte(usine, "f", etape=Position.TEST)

    corps = usine.client.get("/usine/demo/f/confirmation/refus").text

    assert 'name="motif" required' in corps  # motif exigé (formulaire + serveur)
    assert 'name="observations"' in corps  # observations facultatives conservées


def test_dialogue_annulation_motif_recommande_facultatif(usine: SimpleNamespace) -> None:
    """§4 du cadrage F03 — l'annulation demande un motif *recommandé*, jamais imposé."""
    _deposer(usine.racine, "f", Position.READY)

    corps = usine.client.get("/usine/demo/f/confirmation/annulation").text

    assert "Motif (recommandé)" in corps
    assert 'name="motif" rows="2"' in corps  # présent mais sans `required`
    assert "irréversible" in corps  # conséquence assumée (§4.5/D22)


@pytest.mark.parametrize("action", ["arret", "reprise"])
def test_dialogue_arret_et_reprise_sans_zone_motif(usine: SimpleNamespace, action: str) -> None:
    """Ni l'arrêt ni la reprise ne collectent de motif — pas de champ inutile."""
    position = _PREPARATIONS[action][0]
    _deposer(usine.racine, "f", position)

    corps = usine.client.get(f"/usine/demo/f/confirmation/{action}").text

    assert 'name="motif"' not in corps
    attendu = "SIGTERM" if action == "arret" else "tick suivant"
    assert attendu in corps  # conséquence propre à chaque action


def test_dialogue_approbation_sans_porte_avertit_sans_formulaire(usine: SimpleNamespace) -> None:
    """Honnêteté préalable — sans porte ouverte au relevé, aucune décision n'est proposée
    (le serveur la refuserait sans effet, D52) : avertissement, pas de formulaire."""
    _deposer(usine.racine, "f", Position.ANALYSIS)  # aucune porte ouverte

    corps = usine.client.get("/usine/demo/f/confirmation/approbation").text

    assert "Aucune porte humaine ouverte" in corps
    assert 'name="commande_id"' not in corps  # pas de jeton gaspillé hors formulaire


def test_confirmation_action_inconnue_refusee(usine: SimpleNamespace) -> None:
    """Ensemble clos F03 — toute autre action est refusée franchement, sans rendu."""
    _deposer(usine.racine, "f", Position.READY)

    reponse = usine.client.get("/usine/demo/f/confirmation/suppression", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "inconnue" in message and "ensemble clos" in message


def test_confirmation_projet_absent_refusee(usine: SimpleNamespace) -> None:
    """D44 — un slug hors registre ne reçoit jamais de dialogue."""
    reponse = usine.client.get("/usine/inconnu/f/confirmation/arret", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "absent du registre" in unquote(reponse.headers["location"])


def test_confirmation_fonctionnalite_introuvable_refusee(usine: SimpleNamespace) -> None:
    """§10.2 — une fonctionnalité introuvable dans toute position connue est signalée."""
    reponse = usine.client.get(
        "/usine/demo/fantome/confirmation/arret", follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "introuvable" in unquote(reponse.headers["location"])


def test_confirmation_regenerere_le_jeton_a_chaque_visite(usine: SimpleNamespace) -> None:
    """Chaque visite du dialogue régénère un jeton — un jeton bloqué ne piège jamais
    l'opérateur (pire cas récupérable, cf. docstring de ``pilote/jetons.py``)."""
    _deposer(usine.racine, "f", Position.READY)

    premier = _jeton_de_la_page(usine.client.get("/usine/demo/f/confirmation/annulation").text)
    second = _jeton_de_la_page(usine.client.get("/usine/demo/f/confirmation/annulation").text)

    assert premier != second
    assert len(premier) == 36 and len(second) == 36


# -- REC-006 : approbation livrée et tracée ------------------------------------------------------


def test_rec006_approbation_delivree_et_tracee(usine: SimpleNamespace) -> None:
    """REC-006 — succès annoncé seulement après consignation durable ET livraison accusée ;
    le jeton terminal est consigné au registre append-only."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")
    jeton = _jeton_de_la_page(usine.client.get("/usine/demo/f/confirmation/approbation").text)

    reponse = usine.client.post(
        "/usine/demo/f/approbation",
        data={"gate_id": porte_id, "commande_id": jeton},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "approuvé" in message and "livrée" in message
    decision_id = _commandes_emises(usine)[0]["decision_id"]
    assert usine.lanceur.signaux == [
        ("demo", "f", "approbation", {"gate_id": porte_id, "decision_id": decision_id})
    ]
    accuses = _accuses(usine, "livree")
    assert len(accuses) == 1  # accusé de livraison sous le même decision_id (D58)
    assert accuses[0]["decision_id"] == _commandes_emises(usine)[0]["decision_id"]
    entrees = _lignes_registre(usine)
    assert len(entrees) == 1
    assert entrees[0]["action"] == "approbation" and entrees[0]["erreur"] is False
    assert entrees[0]["commande_id"] == jeton and entrees[0]["horodatage"]


# -- REC-007 : signal périmé ou porte fermée — refus sans effet ----------------------------------


def test_rec007_porte_fermee_refusee_sans_effet(usine: SimpleNamespace) -> None:
    """REC-007 — la porte fermée entre-temps : revalidation à la consommation, refus
    expliqué, rien consigné ni émis ; le refus métier est terminal (jeton consumé)."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")
    jeton = _jeton_de_la_page(usine.client.get("/usine/demo/f/confirmation/approbation").text)
    del usine.lanceur.portes[("demo", "f")]  # porte fermée avant la consommation

    reponse = usine.client.post(
        "/usine/demo/f/approbation",
        data={"gate_id": porte_id, "commande_id": jeton},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "aucune porte humaine ouverte" in unquote(reponse.headers["location"])
    assert _commandes_emises(usine) == [] and usine.lanceur.signaux == []
    assert len(_lignes_registre(usine)) == 1  # issue terminale consignée

    rejeu = usine.client.post(
        "/usine/demo/f/approbation",
        data={"gate_id": porte_id, "commande_id": jeton},
        follow_redirects=False,
    )
    assert rejeu.headers["location"] == reponse.headers["location"]  # même accusé rejoué
    assert _commandes_emises(usine) == [] and usine.lanceur.signaux == []


def test_rec007_gate_divergent_refuse_comme_signal_perime(usine: SimpleNamespace) -> None:
    """REC-007 — un ``gate_id`` qui ne correspond pas à la porte ouverte est un signal
    périmé : refus motivé (D52), aucune trace de décision, aucun signal."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    _ouvrir_porte(usine, "f")  # porte attendue : analysis#run-1

    reponse = usine.client.post(
        "/usine/demo/f/approbation",
        data={"gate_id": "gate-perime", "commande_id": "jeton-perime"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "orpheline" in unquote(reponse.headers["location"])
    assert _commandes_emises(usine) == [] and usine.lanceur.signaux == []


def test_porte_fermee_entre_verification_et_livraison_marquee_non_livree(
    usine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scénario 1 du cadrage — porte fermée entre la vérification et la livraison
    (§6.3 d) : décision marquée « non livrée » au journal, annonce honnête, jeton
    terminal consumé (ce n'est pas une issue transitoire)."""

    async def faux_signaler(
        slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        usine.lanceur.signaux.append((slug, nom, signal_name, payload))
        return False  # plus de workflow ouvert au moment de la livraison

    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")
    monkeypatch.setattr(usine.lanceur, "signaler", faux_signaler)

    reponse = usine.client.post(
        "/usine/demo/f/approbation",
        data={"gate_id": porte_id, "commande_id": "jeton-course"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "fermée entre-temps" in message and "non livrée" in message
    assert len(_commandes_emises(usine)) == 1
    assert len(_accuses(usine, "non_livree")) == 1  # accusé définitif au journal
    entrees = _lignes_registre(usine)
    assert len(entrees) == 1 and entrees[0]["erreur"] is True


# -- REC-008 : double clic / retry — un seul effet métier ----------------------------------------


def test_rec008_double_envi_avec_memme_jeton_un_seul_effet(usine: SimpleNamespace) -> None:
    """REC-008 — flux réaliste : ouverture du dialogue (jeton), premier envoi réussi,
    retry du même jeton → même accusé rejoué, second effet nul (registre append-only)."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")
    jeton = _jeton_de_la_page(usine.client.get("/usine/demo/f/confirmation/approbation").text)

    premier = usine.client.post(
        "/usine/demo/f/approbation",
        data={"gate_id": porte_id, "commande_id": jeton},
        follow_redirects=False,
    )
    second = usine.client.post(
        "/usine/demo/f/approbation",
        data={"gate_id": porte_id, "commande_id": jeton},
        follow_redirects=False,
    )

    assert premier.status_code == 303 and "info=" in premier.headers["location"]
    assert second.headers["location"] == premier.headers["location"]  # même accusé
    assert len(usine.lanceur.signaux) == 1  # un seul signal émis
    assert len(_commandes_emises(usine)) == 1  # une seule décision consignée
    assert len(_lignes_registre(usine)) == 1  # une seule entrée au registre


def test_rec008_retry_apres_issue_transitoire_reussit_sans_perdre_le_jeton(
    usine: SimpleNamespace,
) -> None:
    """Issue transitoire (Temporal injoignable) : le jeton n'est PAS consumé — la
    réconciliation P1-09 prend le relais et un nouvel essai reste possible ; une fois
    l'issue terminale obtenue, le rejeu retrouve exactement le même bandeau."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    usine.lanceur.workflow_ouvert = True
    usine.lanceur.panne_signal = True
    jeton = _jeton_de_la_page(usine.client.get("/usine/demo/f/confirmation/arret").text)

    transitoire = usine.client.post(
        "/usine/demo/f/arret", data={"commande_id": jeton}, follow_redirects=False
    )

    assert transitoire.status_code == 303 and "erreur=" in transitoire.headers["location"]
    assert "Temporal injoignable" in unquote(transitoire.headers["location"])
    assert not pilote_jetons.chemin_jetons(usine.racine).exists()  # jeton non consumé

    usine.lanceur.panne_signal = False  # Temporal revenu
    usine.lanceur.signaux.clear()  # l'essai en panne avait tenté le signal
    reel = usine.client.post(
        "/usine/demo/f/arret", data={"commande_id": jeton}, follow_redirects=False
    )

    assert reel.status_code == 303 and "info=" in reel.headers["location"]
    assert len(usine.lanceur.signaux) == 1
    entrees = _lignes_registre(usine)
    assert len(entrees) == 1 and entrees[0]["erreur"] is False  # issue terminale enfin tracée

    rejeu = usine.client.post(
        "/usine/demo/f/arret", data={"commande_id": jeton}, follow_redirects=False
    )
    assert rejeu.headers["location"] == reel.headers["location"]  # même accusé rejoué
    assert len(usine.lanceur.signaux) == 1  # toujours un seul effet


# -- REC-009 : arrêt — escalade réelle tracée honnêtement -----------------------------------------


def test_rec009_arret_signale_et_escalade_annoncee(usine: SimpleNamespace) -> None:
    """REC-009 — l'arrêt émet bien le signal ``arret`` (payload vide) et le bandeau
    décrit l'escalade réelle (§8.5/D53 : SIGTERM puis SIGKILL, étape rejouée). La
    terminaison effective du processus Goose relève du protocole E10 (exécuteur) ;
    Tier 1 vérifie le contrat UI et l'émission du signal."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    usine.lanceur.workflow_ouvert = True

    reponse = usine.client.post(
        "/usine/demo/f/arret", data={"commande_id": "jeton-arret"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "SIGTERM" in message and "SIGKILL" in message and "rejouée" in message
    assert usine.lanceur.signaux == [("demo", "f", "arret", {})]
    entrees = _lignes_registre(usine)
    assert len(entrees) == 1 and entrees[0]["action"] == "arret"


def test_arret_sans_workflow_ouvert_refus_terminal_rejouable(usine: SimpleNamespace) -> None:
    """Rien à arrêter (§6.3 d) — refus expliqué et terminal : le jeton est consumé,
    le rejeu retrouve le même bandeau, aucun signal n'est émis."""
    _deposer(usine.racine, "f", Position.ANALYSIS)  # workflow fermé (défaut du faux lanceur)

    reponse = usine.client.post(
        "/usine/demo/f/arret", data={"commande_id": "jeton-vide"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "rien à arrêter" in unquote(reponse.headers["location"])
    assert len(_lignes_registre(usine)) == 1  # issue terminale consignée
    usine.lanceur.signaux.clear()  # la tentative en échec est tracée par le faux lanceur

    rejeu = usine.client.post(
        "/usine/demo/f/arret", data={"commande_id": "jeton-vide"}, follow_redirects=False
    )
    assert rejeu.headers["location"] == reponse.headers["location"]  # même accusé rejoué
    assert usine.lanceur.signaux == []  # rejeu : aucun nouvel essai, second effet nul


# -- Motifs : obligation (refus) et tracé recommandé (annulation) ---------------------------------


def test_refus_sans_motif_refuse_sans_effet(usine: SimpleNamespace) -> None:
    """§7.3 — motif vide : refus franc, rien consigné ni émis ; rejet métier terminal
    (le jeton est consumé, le rejeu retrouve le même bandeau)."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")

    reponse = usine.client.post(
        "/usine/demo/f/refus",
        data={"motif": "   ", "gate_id": porte_id, "commande_id": "jeton-sans-motif"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "sans motif" in unquote(reponse.headers["location"])
    assert _commandes_emises(usine) == [] and usine.lanceur.signaux == []
    assert len(_lignes_registre(usine)) == 1
    rejeu = usine.client.post(
        "/usine/demo/f/refus",
        data={"motif": "   ", "gate_id": porte_id, "commande_id": "jeton-sans-motif"},
        follow_redirects=False,
    )
    assert rejeu.headers["location"] == reponse.headers["location"]


def test_refus_sans_champ_motif_renvoie_une_erreur_validation(
    usine: SimpleNamespace,
) -> None:
    """Le champ ``motif`` est requis côté serveur (``Form(...)``) — un oubli de
    formulaire produit une erreur de validation franche, jamais un refus muet."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")

    reponse = usine.client.post(
        "/usine/demo/f/refus", data={"gate_id": porte_id}, follow_redirects=False
    )

    assert reponse.status_code == 422


def test_annulation_motivee_trace_le_motif_recommande(usine: SimpleNamespace) -> None:
    """§4 du cadrage F03 — le motif recommandé d'une annulation est tracé durablement
    dans le registre des jetons ; l'effet métier E10 (§4.5/D22) reste inchangé."""
    _deposer(usine.racine, "f", Position.READY)  # aucun workflow ouvert — mouvement direct

    reponse = usine.client.post(
        "/usine/demo/f/annulation",
        data={"motif": "doublon de f-v2", "commande_id": "jeton-annulation"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert "annulée" in unquote(reponse.headers["location"])
    assert (usine.racine / "states" / "cancelled" / "f").is_dir()  # déplacement effectif
    assert not (usine.racine / "states" / "ready" / "f").exists()
    entrees = _lignes_registre(usine)
    assert len(entrees) == 1
    assert entrees[0]["motif"] == "doublon de f-v2"  # motif recommandé tracé


# -- Non-régression E10 et honnêteté du registre --------------------------------------------------


def test_post_direct_sans_jeton_toujours_valide(usine: SimpleNamespace) -> None:
    """Les POST E10 sans ``commande_id`` suivent le comportement d'origine — le jeton
    est optionnel côté serveur ; aucun registre n'est créé sans jeton."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": porte_id}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert len(usine.lanceur.signaux) == 1
    assert not pilote_jetons.chemin_jetons(usine.racine).exists()


def test_registre_append_only_et_serialisation_canonique(usine: SimpleNamespace) -> None:
    """Deux issues terminales successives : chaque ligne est un JSON canonique
    (clés triées, ASCII échappé, séparateurs compacts) et la première écriture n'est
    jamais altérée par la seconde — append-only pur, jamais de fichier d'état."""
    _deposer(usine.racine, "f", Position.ANALYSIS)

    premier = usine.client.post(
        "/usine/demo/f/arret", data={"commande_id": "jeton-un"}, follow_redirects=False
    )
    assert "info=" in premier.headers["location"] or "erreur=" in premier.headers["location"]
    chemin = pilote_jetons.chemin_jetons(usine.racine)
    lignes_initiales = chemin.read_text(encoding="utf-8").splitlines()
    assert len(lignes_initiales) == 1

    usine.lanceur.workflow_ouvert = True  # second scénario : arrêt réellement délivré
    second = usine.client.post(
        "/usine/demo/f/arret", data={"commande_id": "jeton-deux"}, follow_redirects=False
    )
    assert "info=" in second.headers["location"]

    finales = chemin.read_text(encoding="utf-8").splitlines()
    assert len(finales) == 2
    assert finales[0] == lignes_initiales[0]  # append-only — rien réécrit
    for brute in finales:
        attendu = json.dumps(
            json.loads(brute), sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        assert brute == attendu  # sérialisation canonique (esprit ADR-073)
    entrees = _lignes_registre(usine)
    assert [entree["commande_id"] for entree in entrees] == ["jeton-un", "jeton-deux"]
    attends = {
        "commande_id", "action", "projet", "fonctionnalite", "message", "erreur", "horodatage",
    }
    for entree in entrees:
        assert attends <= set(entree)  # champs minimaux du registre
