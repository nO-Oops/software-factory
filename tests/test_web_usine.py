"""E10.10 — interface web de l'usine : visibilité et décisions humaines (§7.3/§8.4).

Tests déterministes — aucun serveur Temporal : le lanceur est injecté
(``app.state.usine_lanceur``), les signaux sont enregistrés. La configuration pointe
un projet temporaire via ``SOFTWARE_FACTORY_CONFIG`` (les vues relisent à chaque
requête — §10/D26). La surface web V1 est supprimée (option A, 2026-12-23) —
l'accueil redirige vers l'usine.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.positions import Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal


class FauxLanceurUsine:  # LanceurTemporal déterministe — enregistre les signaux
    def __init__(self, *, workflow_ouvert: bool = False) -> None:
        self.workflow_ouvert = workflow_ouvert
        self.signaux: list[tuple[str, str, str, dict[str, str]]] = []

    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        self.signaux.append((slug, nom, signal_name, payload))
        return self.workflow_ouvert


def _deposer(racine: Path, nom: str, position: Position, *, contrat: bool = True) -> None:
    dossier = racine / str(position) / nom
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
        (racine / str(position)).mkdir(parents=True)
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    storage = tmp_path / "storage"
    storage.mkdir()
    configuration = {
        "storage": {"projects_root": str(storage)},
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
            client=client, racine=racine, lanceur=lanceur, chemin_config=chemin_config
        )


# -- Visibilité : positions, motifs de non-admission, constats (§9.1/§4.2/D31) --------------


def test_tableau_positions_motifs_et_constats(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-admise", Position.READY)  # contrat conforme — admis
    _deposer(usine.racine, "f-sans-contrat", Position.READY, contrat=False)  # non admis §4.2
    _deposer(usine.racine, "f-analyse", Position.ANALYSIS)
    EcrivainJournal(usine.racine).consigner_constat(  # D31 — persistant jusqu'à résolution
        "element-inattendu:zebre", message="élément inattendu à la racine"
    )

    corps = usine.client.get("/usine").text

    for nom in ("f-admise", "f-sans-contrat", "f-analyse"):
        assert nom in corps  # fonctionnalités par position (§9.1)
    assert 'class="motifs"' in corps  # motifs de non-admission visibles (§4.2/D27)
    assert "element-inattendu:zebre" in corps  # constats persistants (D31)
    assert 'href="/usine"' in corps  # navigation intégrée aux écrans V1


def test_retour_backlog_propose_seulement_aux_non_admis(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-admise", Position.READY)  # admis — sans objet (§4.2)
    _deposer(usine.racine, "f-sans-contrat", Position.READY, contrat=False)  # non admis

    corps = usine.client.get("/usine").text

    assert corps.count("retour-backlog") == 1  # §4.2/D14 — formulaire réservé aux non-admis


# -- Décisions humaines : approbation / refus (§7.3) -----------------------------------------


def test_approbation_signale(usine: SimpleNamespace) -> None:
    usine.lanceur.workflow_ouvert = True  # porte humaine §7.2 — workflow ouvert
    _deposer(usine.racine, "f", Position.ANALYSIS)

    reponse = usine.client.post("/usine/demo/f/approbation", follow_redirects=False)

    assert reponse.status_code == 303 and "/usine?info=" in reponse.headers["location"]
    assert usine.lanceur.signaux == [("demo", "f", "approbation", {})]  # §7.3 — D16


def test_approbation_consigne_decision_humaine(usine: SimpleNamespace) -> None:
    usine.lanceur.workflow_ouvert = True  # porte humaine §7.2 — workflow ouvert
    _deposer(usine.racine, "f", Position.ANALYSIS)

    reponse = usine.client.post("/usine/demo/f/approbation", follow_redirects=False)

    assert reponse.status_code == 303 and "/usine?info=" in reponse.headers["location"]
    decisions = [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DECISIONS_HUMAINES
    ]
    assert len(decisions) == 1
    # §12 — la décision humaine est consignée ; D16 : aucune identité d'acteur.
    assert decisions[0].donnees == {"decision": "approbation"}


def test_approbation_sans_workflow_ouvert_bandeau_honnete(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)  # lanceur : aucun workflow ouvert

    reponse = usine.client.post("/usine/demo/f/approbation", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert usine.lanceur.signaux  # le signal a été tenté — bandeau « rien à approuver »


def test_refus_journalise_motif_et_signale(usine: SimpleNamespace) -> None:
    usine.lanceur.workflow_ouvert = True
    _deposer(usine.racine, "f", Position.TEST)

    reponse = usine.client.post(
        "/usine/demo/f/refus",
        data={"motif": "suite rouge", "observations": "anomalie A-1"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert usine.lanceur.signaux == [("demo", "f", "refus", {"motif": "suite rouge"})]
    refus = [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.REFUS_ET_MOTIFS
    ]
    assert len(refus) == 1
    assert refus[0].donnees["motif"] == "suite rouge"  # §7.3 — motif consigné
    assert refus[0].donnees["observations"] == "anomalie A-1"  # observations conservées


def test_refus_sans_motif_jamais_signale(usine: SimpleNamespace) -> None:
    usine.lanceur.workflow_ouvert = True
    _deposer(usine.racine, "f", Position.TEST)

    reponse = usine.client.post(
        "/usine/demo/f/refus", data={"motif": "  "}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert usine.lanceur.signaux == []  # §7.3 — motif exigé, rien n'est fait


# -- Reprise autorisée (§8.4) -----------------------------------------------------------------


def test_reprise_autorisation_journal_deblocage(usine: SimpleNamespace) -> None:
    _deposer(  # blocked avec position pré-blocage consignée (D21)
        usine.racine, "f", Position.BLOCKED
    )
    contrat = usine.racine / str(Position.BLOCKED) / "f" / "feature.yaml"
    document = FeatureYaml(
        description="d", criteres_acceptation=["c"], position_pre_blocage=Position.ANALYSIS
    )
    contrat.write_text(serialiser(document), encoding="utf-8")

    reponse = usine.client.post("/usine/demo/f/reprise", follow_redirects=False)

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    deblocages = [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.donnees.get("autorisation") == "deblocage"
    ]
    assert len(deblocages) == 1 and deblocages[0].fonctionnalite == "f"
    # §8.4 — aucune intention n'est émise directement par l'interface : le scanner
    # détecte l'événement au tick suivant.
    assert list((usine.racine / ".orchestrator" / "intents" / "pending").iterdir()) == []


def test_reprise_sans_pre_blocage_refusee(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.BLOCKED)  # contrat sans position pré-blocage

    reponse = usine.client.post("/usine/demo/f/reprise", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert not [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.donnees.get("autorisation") == "deblocage"
    ]  # D21 — aucune autorisation sans position pré-blocage


# -- Arrêt (§8.5) et annulation (§4.5/D22) ----------------------------------------------------


def test_arret_signale(usine: SimpleNamespace) -> None:
    usine.lanceur.workflow_ouvert = True
    _deposer(usine.racine, "f", Position.DEVELOPMENT)

    reponse = usine.client.post("/usine/demo/f/arret", follow_redirects=False)

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert usine.lanceur.signaux == [("demo", "f", "arret", {})]


def test_annulation_workflow_ouvert_signale(usine: SimpleNamespace) -> None:
    usine.lanceur.workflow_ouvert = True
    _deposer(usine.racine, "f", Position.ANALYSIS)

    reponse = usine.client.post("/usine/demo/f/annulation", follow_redirects=False)

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert usine.lanceur.signaux == [("demo", "f", "annulation", {})]
    assert (usine.racine / str(Position.ANALYSIS) / "f").is_dir()  # aucun mouvement direct


def test_annulation_sans_workflow_deplace_directement(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)  # lanceur : aucun workflow ouvert

    reponse = usine.client.post("/usine/demo/f/annulation", follow_redirects=False)

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert (usine.racine / str(Position.CANCELLED) / "f").is_dir()  # §4.5 — mouvement direct
    assert not (usine.racine / str(Position.ANALYSIS) / "f").exists()
    mouvements = [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DEPLACEMENTS_DOSSIERS
    ]
    assert mouvements and mouvements[0].donnees.get("cible") == "cancelled"  # D24 — journal


def test_annulation_completed_refusee(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.COMPLETED)  # terminal — §4.5/D22

    reponse = usine.client.post("/usine/demo/f/annulation", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert (usine.racine / str(Position.COMPLETED) / "f").is_dir()  # jamais supprimé


# -- Retour manuel en backlog (§4.2/D14) -------------------------------------------------------


def test_retour_backlog_intention_emise(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-sans-contrat", Position.READY, contrat=False)  # non admis

    reponse = usine.client.post(
        "/usine/demo/f-sans-contrat/retour-backlog", follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    pending = list((usine.racine / ".orchestrator" / "intents" / "pending").iterdir())
    assert len(pending) == 1
    contenu = json.loads(pending[0].read_text(encoding="utf-8"))
    assert contenu["kind"] == "retour_backlog"  # émise par l'interface — jamais scanner
    assert "ready" in pending[0].read_text(encoding="utf-8")  # position source consignée


def test_retour_backlog_admis_sans_objet(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-admise", Position.READY)  # contrat conforme — admis

    reponse = usine.client.post(
        "/usine/demo/f-admise/retour-backlog", follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert list((usine.racine / ".orchestrator" / "intents" / "pending").iterdir()) == []


# -- Réglage de l'intervalle (§10/D26) et accueil (surface V1 supprimée) ------------------------


def test_reglage_intervalle_ecrit_et_valide(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/reglage-intervalle", data={"intervalle_s": "30"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["scan_interval_s"] == 30  # appliqué au tick suivant


def test_reglage_intervalle_plancher_refuse(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/reglage-intervalle", data={"intervalle_s": "2"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["scan_interval_s"] == 60  # inchangé — plancher §10


def test_acueil_redirige_vers_usine(usine: SimpleNamespace) -> None:
    # Surface web V1 supprimée (option A, 2026-12-23) — l'accueil redirige vers l'usine.
    reponse = usine.client.get("/", follow_redirects=False)

    assert reponse.status_code == 307 and reponse.headers["location"] == "/usine"
