"""E10.10 — interface web de l'usine : visibilité et décisions humaines (§7.3/§8.4).

Tests déterministes — aucun serveur Temporal : le lanceur est injecté
(``app.state.usine_lanceur``), les signaux sont enregistrés. La configuration pointe
un projet temporaire via ``SOFTWARE_FACTORY_CONFIG`` (les vues relisent à chaque
requête — §10/D26). La surface web V1 est supprimée (option A, 2026-12-23) —
l'accueil redirige vers l'usine.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.features.contract import FeatureYaml, decharger, serialiser
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal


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


def _decision(usine: SimpleNamespace, decision: str = "approbation") -> dict[str, Any]:
    """Données de la commande humaine consignée ``en_attente`` (P1-09/D58)."""
    for evenement in EcrivainJournal(usine.racine).lire_evenements():
        donnees = evenement.donnees
        if donnees.get("decision") == decision and donnees.get("livraison") == "en_attente":
            return donnees
    raise AssertionError(f"aucune commande « {decision} » consignée")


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
            client=client, racine=racine, lanceur=lanceur, chemin_config=chemin_config,
            logs=logs,
        )


# -- Visibilité : positions, motifs de non-admission, constats (§9.1/§4.2/D31) --------------


def test_tableau_registre_synthese_sans_liste_des_etats(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-admise", Position.READY)  # contrat conforme — admis
    EcrivainJournal(usine.racine).consigner_constat(  # D31 — persistant jusqu'à résolution
        "element-inattendu:zebre", message="élément inattendu à la racine"
    )

    corps = usine.client.get("/usine").text

    assert "demo" in corps  # le projet reste visible au registre
    assert "ready : 1" in corps  # pastille de synthèse — seul l'état peuplé est indiqué
    assert "Liste des états" not in corps  # le détail vit dans l'écran projet
    assert "element-inattendu:zebre" not in corps  # constats détaillés déplacés
    assert 'href="/usine"' in corps  # navigation intégrée aux écrans V1


def test_tableau_repartition_seuls_etats_peuples_indiques(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-ready", Position.READY)
    _deposer(usine.racine, "f-bloquee", Position.BLOCKED)

    corps = usine.client.get("/usine").text

    assert "ready : 1" in corps  # état peuplé — indiqué dans la synthèse
    assert "blocked : 1" in corps
    assert "backlog" not in corps  # état à zéro fonctionnalité — rien
    assert "analysis" not in corps


def test_tableau_projet_sans_fonctionnalite_naffiche_rien(usine: SimpleNamespace) -> None:
    corps = usine.client.get("/usine").text  # fixture : toutes positions vides

    assert "fonctionnalité" not in corps  # nombre à zéro — aucun compteur
    assert "ready" not in corps  # aucune répartition non plus


def test_ecran_projet_positions_motifs_et_constats(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-admise", Position.READY)  # contrat conforme — admis
    _deposer(usine.racine, "f-sans-contrat", Position.READY, contrat=False)  # non admis §4.2
    _deposer(usine.racine, "f-analyse", Position.ANALYSIS)
    EcrivainJournal(usine.racine).consigner_constat(  # D31 — persistant jusqu'à résolution
        "element-inattendu:zebre", message="élément inattendu à la racine"
    )

    corps = usine.client.get("/usine/demo/journal").text

    for nom in ("f-admise", "f-sans-contrat", "f-analyse"):
        assert nom in corps  # fonctionnalités par position (§9.1)
    assert 'class="motifs"' in corps  # motifs de non-admission visibles (§4.2/D27)
    assert "element-inattendu:zebre" in corps  # constats persistants (D31)
    assert "Historique des modifications" in corps  # journal intégré à l'écran projet


def test_retour_backlog_propose_seulement_aux_non_admis(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-admise", Position.READY)  # admis — sans objet (§4.2)
    _deposer(usine.racine, "f-sans-contrat", Position.READY, contrat=False)  # non admis

    corps = usine.client.get("/usine/demo/journal").text  # écran projet — liste des états

    assert corps.count("retour-backlog") == 1  # §4.2/D14 — formulaire réservé aux non-admis


# -- Décisions humaines : approbation / refus (§7.3) -----------------------------------------


def test_approbation_signale(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")  # porte ouverte (D52) — workflow ouvert

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": porte_id}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "/usine/demo/journal?info=" in reponse.headers["location"]
    decision = _decision(usine)
    assert usine.lanceur.signaux == [
        ("demo", "f", "approbation", {"gate_id": porte_id, "decision_id": decision["decision_id"]})
    ]  # §7.3 — D16/D52/D58 : décision rattachée à la porte et identifiée


def test_approbation_consigne_decision_humaine(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": porte_id}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "/usine/demo/journal?info=" in reponse.headers["location"]
    decisions = [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DECISIONS_HUMAINES
    ]
    assert len(decisions) == 2  # P1-09/D58 — décision consignée d'abord, puis accusé
    decision, accuse = decisions
    # §12 — décision humaine consignée avec la référence de porte (D52) ; D16 sans acteur.
    assert decision.donnees["decision"] == "approbation"
    assert decision.donnees["gate_id"] == porte_id
    assert decision.donnees["etape"] == "analysis" and decision.donnees["run_id"] == "run-1"
    assert decision.donnees["livraison"] == "en_attente"  # journal d'abord (D24)
    assert isinstance(decision.donnees["decision_id"], str) and decision.donnees["decision_id"]
    assert accuse.donnees == {
        "decision_id": decision.donnees["decision_id"],
        "livraison": "livree",
    }  # accusé de livraison — même identifiant (P1-09/D58)


def test_approbation_sans_porte_ouverte_refusee_sans_signal_ni_journal(
    usine: SimpleNamespace,
) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)  # aucune porte ouverte (D52)

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": "analysis#ancien"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "aucune porte humaine ouverte" in unquote(reponse.headers["location"])
    assert usine.lanceur.signaux == []  # D52 — aucun signal sans porte correspondante
    assert [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DECISIONS_HUMAINES
    ] == []  # aucune entrée fantôme


def test_approbation_gate_id_divergent_refusee(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)
    _ouvrir_porte(usine, "f", run_id="run-courant")

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": "analysis#run-ancien"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "décision orpheline" in unquote(reponse.headers["location"])
    assert usine.lanceur.signaux == []
    assert [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DECISIONS_HUMAINES
    ] == []


def test_approbation_porte_dune_autre_etape_refusee(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f", etape=Position.DELIVERY, run_id="run-2")

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": porte_id}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "porte ouverte pour l" in message and "delivery" in message
    assert usine.lanceur.signaux == []


def test_approbation_porte_fermee_entre_temps_marquee_non_livree(
    usine: SimpleNamespace,
) -> None:
    """P1-09/D58 — course query/signal : la commande durable est consignée ``en_attente``
    puis accusée ``non_livree`` — jamais annoncée comme livrée ni appliquée."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")
    usine.lanceur.workflow_ouvert = False  # workflow fermé entre la query et le signal

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": porte_id}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "porte fermée entre-temps" in unquote(reponse.headers["location"])
    assert usine.lanceur.signaux  # signal tenté
    livraisons = [
        e.donnees.get("livraison")
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DECISIONS_HUMAINES
    ]
    assert livraisons == ["en_attente", "non_livree"]  # jamais « livree »


def test_refus_journalise_motif_et_signale(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.TEST)
    porte_id = _ouvrir_porte(usine, "f", etape=Position.TEST, run_id="run-t")

    reponse = usine.client.post(
        "/usine/demo/f/refus",
        data={"motif": "suite rouge", "observations": "anomalie A-1", "gate_id": porte_id},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    refus = [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.REFUS_ET_MOTIFS
    ]
    assert len(refus) == 2  # P1-09/D58 — décision consignée d'abord, puis accusé
    decision, accuse = refus
    assert decision.donnees["motif"] == "suite rouge"  # §7.3 — motif consigné
    assert decision.donnees["observations"] == "anomalie A-1"  # observations conservées
    assert decision.donnees["gate_id"] == porte_id  # D52 — référence de porte
    assert decision.donnees["etape"] == "test" and decision.donnees["run_id"] == "run-t"
    assert decision.donnees["livraison"] == "en_attente"  # journal d'abord (D24)
    assert usine.lanceur.signaux == [
        (
            "demo",
            "f",
            "refus",
            {
                "motif": "suite rouge",
                "gate_id": porte_id,
                "decision_id": decision.donnees["decision_id"],
            },
        )
    ]
    assert accuse.donnees == {
        "decision_id": decision.donnees["decision_id"],
        "livraison": "livree",
    }


def test_refus_sans_porte_ouverte_refuse_sans_signal(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.TEST)  # aucune porte ouverte

    reponse = usine.client.post(
        "/usine/demo/f/refus",
        data={"motif": "suite rouge", "gate_id": "test#run-x"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert usine.lanceur.signaux == []
    assert [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.REFUS_ET_MOTIFS
    ] == []


def test_refus_sans_motif_jamais_signale(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.TEST)
    porte_id = _ouvrir_porte(usine, "f", etape=Position.TEST)

    reponse = usine.client.post(
        "/usine/demo/f/refus", data={"motif": "  ", "gate_id": porte_id},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert usine.lanceur.signaux == []  # §7.3 — motif exigé, rien n'est fait


def test_ecran_projet_boutons_de_porte_seulement_si_porte_ouverte(
    usine: SimpleNamespace,
) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)

    # E11-F03 — les boutons-post directs sont devenus des liens vers le dialogue de
    # confirmation ; la sémantique D52 est inchangée : rien n'est proposé sans porte.
    sans_porte = usine.client.get("/usine/demo/journal").text
    assert "/usine/demo/f/confirmation/approbation" not in sans_porte  # D52 — pas de porte
    assert "/usine/demo/f/confirmation/refus" not in sans_porte
    assert "Aucune porte humaine ouverte" in sans_porte
    assert "/usine/demo/f/confirmation/arret" in sans_porte  # ordre global — toujours proposé

    _ouvrir_porte(usine, "f", mode="mixte")
    avec_porte = usine.client.get("/usine/demo/journal").text
    assert "/usine/demo/f/confirmation/approbation" in avec_porte
    assert "/usine/demo/f/confirmation/refus" in avec_porte
    assert "porte ouverte — analysis" in avec_porte  # pastille d'état (D52)


def test_ecran_projet_porte_dune_autre_etape_non_affichee(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)
    _ouvrir_porte(usine, "f", etape=Position.DELIVERY)  # porte incohérente avec la position

    corps = usine.client.get("/usine/demo/journal").text

    assert 'action="/usine/demo/f/approbation"' not in corps
    assert "Aucune porte humaine ouverte" in corps


# -- Reprise autorisée (§8.4) -----------------------------------------------------------------


def test_reprise_autorisation_journal_deblocage(usine: SimpleNamespace) -> None:
    _deposer(  # blocked avec position pré-blocage consignée (D21)
        usine.racine, "f", Position.BLOCKED
    )
    contrat = usine.racine / "states" / "blocked" / "f" / "feature.yaml"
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


def _configurer_sans_etape(usine: SimpleNamespace, *exclues: Position) -> None:
    """Réécrit la configuration : étapes activées = toutes sauf ``exclues`` (D44)."""
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    configuration["factory"]["projets"]["demo"]["surcharges"] = {
        "enabled_steps": [
            etape.value for etape in ETAPES_EXECUTION if etape not in exclues
        ]
    }
    usine.chemin_config.write_text(yaml.safe_dump(configuration), encoding="utf-8")


def _deposer_bloquee(usine: SimpleNamespace, nom: str, pre_blocage: Position) -> None:
    _deposer(usine.racine, nom, Position.BLOCKED, contrat=False)
    (usine.racine / "states" / "blocked" / nom / "feature.yaml").write_text(
        serialiser(
            FeatureYaml(
                description="d", criteres_acceptation=["c"], position_pre_blocage=pre_blocage
            )
        ),
        encoding="utf-8",
    )


def test_reprise_etape_desactivee_refusee_sans_autorisation(usine: SimpleNamespace) -> None:
    # P0-03/D55/ADR-055 — §3.6/D21 : l'étape pré-blocage est désactivée dans la
    # configuration effective : la route refuse avec un motif clair et ne consigne
    # aucune autorisation (elle n'est pas consommée comme une reprise).
    _deposer_bloquee(usine, "f", Position.ANALYSIS)
    _configurer_sans_etape(usine, Position.ANALYSIS)

    reponse = usine.client.post("/usine/demo/f/reprise", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "désactivée" in message and "analysis" in message
    assert not [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.donnees.get("autorisation") == "deblocage"
    ]
    assert (usine.racine / "states" / "blocked" / "f").is_dir()  # dossier maintenu en blocked


def test_reprise_etape_reactivee_autorisation_consignee(usine: SimpleNamespace) -> None:
    # Miroir : étape active dans la configuration effective → autorisation consignée.
    _deposer_bloquee(usine, "f", Position.ANALYSIS)

    reponse = usine.client.post("/usine/demo/f/reprise", follow_redirects=False)

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.donnees.get("autorisation") == "deblocage"
    ]


def test_carte_bloquee_affiche_motif_et_pre_blocage(usine: SimpleNamespace) -> None:
    # D55/ADR-055 — « afficher un motif clair » : la carte de la fonctionnalité bloquée
    # porte l'étape pré-blocage et la raison du blocage (D21).
    _deposer(usine.racine, "f", Position.BLOCKED, contrat=False)
    (usine.racine / "states" / "blocked" / "f" / "feature.yaml").write_text(
        serialiser(
            FeatureYaml(
                description="d",
                criteres_acceptation=["c"],
                position_pre_blocage=Position.DEVELOPMENT,
                raison_blocage="échec fonctionnel en « development » (§8.4)",
            )
        ),
        encoding="utf-8",
    )

    corps = usine.client.get("/usine/demo/journal").text

    assert "pré-blocage : development" in corps
    assert "échec fonctionnel en « development » (§8.4)" in corps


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
    assert (usine.racine / "states" / "analysis" / "f").is_dir()  # aucun mouvement direct


def test_annulation_sans_workflow_deplace_directement(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)  # lanceur : aucun workflow ouvert

    reponse = usine.client.post("/usine/demo/f/annulation", follow_redirects=False)

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert (usine.racine / "states" / "cancelled" / "f").is_dir()  # §4.5 — mouvement direct
    assert not (usine.racine / "states" / "analysis" / "f").exists()
    mouvements = [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DEPLACEMENTS_DOSSIERS
    ]
    assert mouvements and mouvements[0].donnees.get("cible") == "cancelled"  # D24 — journal


def test_annulation_refusee_identite_en_collision(usine: SimpleNamespace) -> None:
    # P1-07 — deux copies du même nom entre positions : aucune action ni signal sur une
    # copie ambiguë, disposition humaine explicite requise.
    _deposer(usine.racine, "f", Position.READY)
    _deposer(usine.racine, "f", Position.BACKLOG)

    reponse = usine.client.post("/usine/demo/f/annulation", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "collision" in unquote(reponse.headers["location"])
    assert (usine.racine / "states" / "ready" / "f").is_dir()
    assert (usine.racine / "states" / "backlog" / "f").is_dir()
    assert usine.lanceur.signaux == []


def test_annulation_completed_refusee(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.COMPLETED)  # terminal — §4.5/D22

    reponse = usine.client.post("/usine/demo/f/annulation", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert (usine.racine / "states" / "completed" / "f").is_dir()  # jamais supprimé


# -- Retour manuel en backlog (§4.2 — exécution synchrone contrôlée) ---------------------------


def test_retour_backlog_deplace_directement_et_trouve(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-sans-contrat", Position.READY, contrat=False)  # non admis

    reponse = usine.client.post(
        "/usine/demo/f-sans-contrat/retour-backlog", follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert (usine.racine / "states" / "backlog" / "f-sans-contrat").is_dir()  # §4.2 — mouvement
    assert not (usine.racine / "states" / "ready" / "f-sans-contrat").exists()
    mouvements = [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DEPLACEMENTS_DOSSIERS
    ]
    assert mouvements and mouvements[0].donnees.get("cible") == "backlog"  # D24 — journal
    # Plus d'intention asynchrone : le canal Temporal est abandonné pour cette action.
    assert list((usine.racine / ".orchestrator" / "intents" / "pending").iterdir()) == []


def test_retour_backlog_admis_sans_objet(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f-admise", Position.READY)  # contrat conforme — admis

    reponse = usine.client.post(
        "/usine/demo/f-admise/retour-backlog", follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert list((usine.racine / ".orchestrator" / "intents" / "pending").iterdir()) == []


# -- Réglage de l'intervalle (§10/D26) et accueil (surface V1 supprimée) ------------------------


# -- Passage explicite backlog → ready (§4.2/D14) --------------------------------------------


def test_vers_ready_deplace_directement_et_trouve(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.BACKLOG)  # lanceur : aucun workflow ouvert

    reponse = usine.client.post("/usine/demo/f/vers-ready", follow_redirects=False)

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert (usine.racine / "states" / "ready" / "f").is_dir()  # §4.2/D14 — mouvement direct
    assert not (usine.racine / "states" / "backlog" / "f").exists()
    mouvements = [
        e
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DEPLACEMENTS_DOSSIERS
    ]
    assert mouvements and mouvements[0].donnees.get("cible") == "ready"  # D24 — journal


def test_vers_ready_hors_backlog_sans_objet(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)

    reponse = usine.client.post("/usine/demo/f/vers-ready", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert (usine.racine / "states" / "analysis" / "f").is_dir()  # jamais déplacé


def test_vers_ready_propose_seulement_en_backlog(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "dans-backlog", Position.BACKLOG)
    _deposer(usine.racine, "dans-analysis", Position.ANALYSIS)

    corps = usine.client.get("/usine/demo/journal").text

    assert 'action="/usine/demo/dans-backlog/vers-ready"' in corps  # slug complet
    assert corps.count("/vers-ready") == 1  # action primaire réservée aux membres du backlog


# -- Création d'une fonctionnalité depuis l'interface (§4.1/D62 — DOC-02) --------------------


def test_creation_fonctionnalite_creee_en_backlog_et_tracee(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/demo/fonctionnalites", data={"nom": "nouvelle-feature"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    dossier = usine.racine / "states" / "backlog" / "nouvelle-feature"
    assert dossier.is_dir()  # dossier nu — aucun descriptif obligatoire en backlog (§4.1)
    assert not (dossier / "feature.yaml").exists()
    mouvements = [
        e.donnees
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if e.categorie is CategorieJournal.DEPLACEMENTS_DOSSIERS
    ]
    assert mouvements == [{"source": None, "cible": "backlog", "creation": True}]  # D24/D62
    assert list((usine.racine / ".orchestrator" / "intents" / "pending").iterdir()) == []
    assert usine.lanceur.signaux == []  # aucun signal — la création n'ouvre aucun workflow


def test_creation_fonctionnalite_avec_description_ecrit_contrat(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/demo/fonctionnalites",
        data={"nom": "f-desc", "description": "Décrire la chose"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    chemin = usine.racine / "states" / "backlog" / "f-desc" / "feature.yaml"
    contrat = decharger(chemin.read_text(encoding="utf-8"))  # contrat clos §9.4
    assert contrat.description == "Décrire la chose" and contrat.criteres_acceptation is None


def test_creation_fonctionnalite_nom_invalide_refusee(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/demo/fonctionnalites", data={"nom": "nom.invalide"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "nom invalide" in unquote(reponse.headers["location"])  # garde-fou en amont §4.1
    assert list((usine.racine / "states" / "backlog").iterdir()) == []  # aucune écriture
    assert EcrivainJournal(usine.racine).lire_evenements() == []  # aucune trace


def test_creation_fonctionnalite_doublon_refusee(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "Feature", Position.READY)  # déjà porté (casse différente)

    reponse = usine.client.post(
        "/usine/demo/fonctionnalites", data={"nom": "feature"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "unicité" in unquote(reponse.headers["location"])
    assert not (usine.racine / "states" / "backlog" / "feature").exists()


def test_creation_fonctionnalite_projet_absent_refusee(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/inconnu/fonctionnalites", data={"nom": "f"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "registre" in unquote(reponse.headers["location"])


def test_creation_fonctionnalite_formulaire_propose_sur_ecran_projet(
    usine: SimpleNamespace,
) -> None:
    corps = usine.client.get("/usine/demo/journal").text

    assert 'action="/usine/demo/fonctionnalites"' in corps  # slug complet
    assert 'name="nom"' in corps and 'name="description"' in corps
    assert "Créer une fonctionnalité" in corps


def test_ecran_projet_toutes_les_actions_portent_le_slug_complet(usine: SimpleNamespace) -> None:
    """Régression terrain — chaque action de l'écran projet doit porter le slug
    entier : une clé ``projet.slug`` indéfinie rendait vide et produisait une URL
    « //» donc un 404 au clic. E11-F03 : les mutations passent désormais par le
    dialogue de confirmation — les deux familles d'URL sont vérifiées."""
    _deposer(usine.racine, "f-backlog", Position.BACKLOG)
    _deposer(usine.racine, "f-etape", Position.ANALYSIS)
    _ouvrir_porte(usine, "f-etape")  # porte ouverte — le lien d'approbation est rendu

    corps = usine.client.get("/usine/demo/journal").text

    actions = re.findall(r'action="(/usine/[^"]*)"', corps)
    actions += re.findall(r'href="(/usine/[^"]*/confirmation/[^"]*)"', corps)
    assert actions, "aucune action trouvée sur l'écran projet"
    assert all("//" not in a for a in actions), f"URL suspecte (segment vide) : {actions}"
    assert "/usine/demo/f-backlog/vers-ready" in actions  # §4.2/D14
    assert "/usine/demo/f-etape/confirmation/approbation" in actions  # §7.3 via dialogue F03


def test_reglage_intervalle_ecrit_et_valide(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/reglage-intervalle", data={"intervalle_s": "30"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["scan_interval_s"] == 30  # appliqué au tick suivant


def test_reglage_intervalle_consigne_au_journal_global(usine: SimpleNamespace) -> None:
    usine.client.post(
        "/usine/reglage-intervalle", data={"intervalle_s": "30"}, follow_redirects=False
    )

    lignes = (usine.logs / "config-changes.jsonl").read_text(encoding="utf-8").splitlines()
    evenement = json.loads(lignes[-1])
    assert evenement["nature"] == "modification de configuration"
    assert evenement["cle"] == "scan_interval_s"
    assert evenement["avant"] == 60 and evenement["apres"] == 30


def test_reglage_intervalle_verrou_indisponible_refuse(
    usine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§11.3 — édition concurrente sérialisée : verrou déjà tenu → refus honnête."""
    import fcntl
    import hashlib

    from orchestrator.web import usine as module_usine

    monkeypatch.setattr(module_usine, "_ATTENTE_VERROU_CONFIG_S", 0.05)
    cle = hashlib.sha256(
        str(usine.chemin_config.resolve()).encode("utf-8")
    ).hexdigest()[:16]
    verrou = Path(module_usine.tempfile.gettempdir()) / f"software-factory-config-{cle}.lock"
    descripteur = module_usine.os.open(verrou, module_usine.os.O_CREAT | module_usine.os.O_RDWR)
    fcntl.flock(descripteur, fcntl.LOCK_EX)  # verrou tenu par un autre éditeur
    try:
        reponse = usine.client.post(
            "/usine/reglage-intervalle", data={"intervalle_s": "30"}, follow_redirects=False
        )
    finally:
        module_usine.os.close(descripteur)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["scan_interval_s"] == 60  # inchangé — nul ne perd sa maj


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


# -- Suppression d'un projet (§5.1/D44 — corbeille du tableau, confirmation explicite) ----------


def test_tableau_propose_la_corbeille_de_suppression(usine: SimpleNamespace) -> None:
    corps = usine.client.get("/usine").text

    assert 'action="/usine/demo/suppression"' in corps  # corbeille à droite du nom (§5.1/D44)
    assert 'name="confirmation"' in corps  # confirmation explicite par saisie (§12 V1)


def test_suppression_retire_registre_et_donnees(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "f", Position.ANALYSIS)  # contenu existant — tout part

    reponse = usine.client.post(
        "/usine/demo/suppression", data={"confirmation": "demo"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["projets"] == {}  # registre vidé (D44)
    assert not usine.racine.exists()  # données supprimées physiquement (§12 V1 — confirmé)
    assert "/usine/demo/journal" not in usine.client.get("/usine").text  # plus visible


def test_suppression_confirmation_inexacte_refusee(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/demo/suppression", data={"confirmation": "Demo"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert "demo" in configuration["factory"]["projets"]  # registre intact — §12 V1
    assert usine.racine.is_dir()  # données intactes


def test_suppression_projet_absent_du_registre(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/inconnu/suppression", data={"confirmation": "inconnu"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert usine.racine.is_dir()  # rien n'est touché — l'usine connaît ses projets par registre


def test_suppression_preserve_le_reste_de_la_configuration(usine: SimpleNamespace) -> None:
    usine.client.post(
        "/usine/demo/suppression", data={"confirmation": "demo"}, follow_redirects=False
    )

    texte_apres = usine.chemin_config.read_text(encoding="utf-8")
    assert "projects_root" in texte_apres  # reste conservé (édition chirurgicale, §5.1)
    assert "scan_interval_s: 60" in texte_apres
    assert str(usine.racine) not in texte_apres  # entrée du projet retirée


def test_suppression_dernier_projet_registre_replier_valide(usine: SimpleNamespace) -> None:
    reponse = usine.client.post(
        "/usine/demo/suppression", data={"confirmation": "demo"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["projets"] == {}  # replié en `{}` — nullité refusée (D7)
    assert usine.client.get("/usine").status_code == 200  # l'usine continue de fonctionner


def test_suppression_racine_non_projet_donnees_conservees(usine: SimpleNamespace) -> None:
    root_orphelin = usine.racine.parent / "racine-orpheline"
    root_orphelin.mkdir()  # dossier nu — ni manifeste (D34) ni positions (§9.1)
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    configuration["factory"]["projets"]["orphelin"] = {"root": str(root_orphelin)}
    usine.chemin_config.write_text(yaml.safe_dump(configuration), encoding="utf-8")

    reponse = usine.client.post(
        "/usine/orphelin/suppression", data={"confirmation": "orphelin"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert root_orphelin.is_dir()  # garde anti-erreur de registre — données conservées
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert "orphelin" not in configuration["factory"]["projets"]  # retiré du registre
    assert "demo" in configuration["factory"]["projets"]  # voisin intact (chirurgical)


def test_suppression_entree_obsolete_racine_deja_absente(usine: SimpleNamespace) -> None:
    shutil.rmtree(usine.racine)  # racine manquante — entrée en erreur sur le tableau
    corps = usine.client.get("/usine").text

    assert "racine manquante" in corps  # entrée obsolète visible (D44)
    assert 'action="/usine/demo/suppression"' in corps  # corbeille proposée aussi ici

    reponse = usine.client.post(
        "/usine/demo/suppression", data={"confirmation": "demo"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["projets"] == {}  # nettoyage effectif du registre


def test_suppression_consigne_avant_suppression_physique(usine: SimpleNamespace) -> None:
    """D44 pt 8 — le retrait est consigné au journal global avant toute suppression."""
    reponse = usine.client.post(
        "/usine/demo/suppression", data={"confirmation": "demo"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    lignes = (usine.logs / "config-changes.jsonl").read_text(encoding="utf-8").splitlines()
    evenement = json.loads(lignes[-1])
    assert evenement["nature"] == "suppression de projet"
    assert evenement["projet"] == "demo"
    assert evenement["suppression_physique"] is True
    assert not usine.racine.exists()  # suppression physique effectuée après la trace


def test_suppression_refusee_si_workflows_ouverts(usine: SimpleNamespace) -> None:
    """D39 pt 2 — un projet avec des workflows Temporal ouverts n'est pas supprimé."""
    usine.lanceur.workflows_ouverts_par_slug["demo"] = ["demo::f-en-cours"]

    reponse = usine.client.post(
        "/usine/demo/suppression", data={"confirmation": "demo"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert "demo" in configuration["factory"]["projets"]  # registre intact
    assert usine.racine.is_dir()  # données intactes
    assert not (usine.logs / "config-changes.jsonl").exists()  # rien tenté, rien consigné


def test_ecran_projet_affiche_les_verdicts_de_validation_d51(usine: SimpleNamespace) -> None:
    """D51/ADR-051 — la porte humaine affiche les verdicts critère par critère de
    l'étape courante (contrôles exécutés + appréciations à recueillir), sans JavaScript."""
    _deposer(usine.racine, "f-test", Position.TEST)
    ecrivain = EcrivainJournal(usine.racine)
    ecrivain.consigner(  # validation d'une étape précédente — ne doit pas s'afficher ici
        CategorieJournal.RESULTATS_VALIDATIONS, "f-test", etape="analysis",
        criteres=[{
            "id": "livrable_present", "nature": "controle",
            "libelle": "ancien critère d'analyse", "verdict": "passed",
        }],
    )
    ecrivain.consigner(
        CategorieJournal.RESULTATS_VALIDATIONS, "f-test", etape="test", mode="mixte",
        criteres=[
            {
                "id": "livrable_present", "nature": "controle",
                "libelle": "marqueur livrable livrable.md présent (§3.1)",
                "verdict": "passed", "preuve": {"chemin": "livrable.md", "taille": 3},
            },
            {
                "id": "exigences_gelees_lisibles", "nature": "controle",
                "libelle": "exigences gelées existantes et lisibles (§4.3)",
                "verdict": "failed", "motif": "exigences gelées vides (§4.3)",
            },
            {
                "id": "appreciation:1", "nature": "appreciation",
                "libelle": "suite verte au regard des exigences gelées",
                "verdict": "requires_human",
            },
        ],
    )

    corps = usine.client.get("/usine/demo/journal").text

    assert "Critères de validation" in corps
    assert "marqueur livrable livrable.md présent (§3.1)" in corps
    assert "réussi" in corps and "chemin=livrable.md" in corps  # preuve affichée
    assert "échoué" in corps and "exigences gelées vides (§4.3)" in corps  # motif affiché
    assert "appréciation humaine requise" in corps  # dimension requires_human
    assert "suite verte au regard des exigences gelées" in corps
    assert "ancien critère d'analyse" not in corps  # filtré sur l'étape courante


def test_suppression_sans_trace_au_journal_conserve_les_donnees(
    usine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Jamais de ``rmtree`` sans trace : journal global en échec → données conservées."""
    from orchestrator.web import usine as module_usine

    monkeypatch.setattr(
        module_usine, "_consigner_configuration", lambda payload: "journal global inaccessible"
    )

    reponse = usine.client.post(
        "/usine/demo/suppression", data={"confirmation": "demo"}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert usine.racine.is_dir()  # suppression physique refusée sans trace
    configuration = yaml.safe_load(usine.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["projets"] == {}  # retrait du registre effectif


# -- P1-09/D58 — commandes humaines durables : journal d'abord, accusé, réconciliation --


def _rendre_journal_inaccessible(racine: Path, tmp_path: Path) -> None:
    """Journal lié par lien symbolique — lecture/écriture refusées (§11.3)."""
    dossier = racine / ".orchestrator" / "journal"
    dossier.mkdir(parents=True, exist_ok=True)
    cible = tmp_path / "ailleurs.jsonl"
    cible.write_text("", encoding="utf-8")
    (dossier / "events.jsonl").symlink_to(cible)


def _livraisons(usine: SimpleNamespace, categorie: CategorieJournal | None = None) -> list[Any]:
    return [
        e.donnees["livraison"]
        for e in EcrivainJournal(usine.racine).lire_evenements()
        if "livraison" in e.donnees and (categorie is None or e.categorie is categorie)
    ]


def test_approbation_journal_inaccessible_aucun_signal(
    usine: SimpleNamespace, tmp_path: Path
) -> None:
    """P1-09/D58 — journal d'abord (D24) : si la décision ne peut être consignée, aucun
    signal n'est émis et le bandeau le dit explicitement."""
    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")
    _rendre_journal_inaccessible(usine.racine, tmp_path)

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": porte_id}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "non consignée" in message and "aucun signal émis" in message
    assert usine.lanceur.signaux == []  # aucune livraison sans trace durable


def test_refus_journal_inaccessible_aucun_signal(
    usine: SimpleNamespace, tmp_path: Path
) -> None:
    """P1-09/D58 — un refus non consignable n'est ni annoncé ni signalé."""
    _deposer(usine.racine, "f", Position.TEST)
    porte_id = _ouvrir_porte(usine, "f", etape=Position.TEST, run_id="run-t")
    _rendre_journal_inaccessible(usine.racine, tmp_path)

    reponse = usine.client.post(
        "/usine/demo/f/refus",
        data={"motif": "suite rouge", "gate_id": porte_id},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "non refusée" in message and "aucun signal émis" in message
    assert usine.lanceur.signaux == []


def test_reprise_journal_inaccessible_aucune_annonce(
    usine: SimpleNamespace, tmp_path: Path
) -> None:
    """P1-09/D58 — l'autorisation de reprise est une commande durable : si son écriture
    échoue, la route ne l'annonce pas comme autorisée."""
    _deposer(usine.racine, "f", Position.BLOCKED)
    contrat = usine.racine / "states" / "blocked" / "f" / "feature.yaml"
    contrat.write_text(
        serialiser(
            FeatureYaml(
                description="d", criteres_acceptation=["c"], position_pre_blocage=Position.ANALYSIS
            )
        ),
        encoding="utf-8",
    )
    _rendre_journal_inaccessible(usine.racine, tmp_path)

    reponse = usine.client.post("/usine/demo/f/reprise", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "non consignée" in message and "non autorisée" in message


def test_approbation_temporal_injoignable_reste_en_attente_puis_reconciliee(
    usine: SimpleNamespace,
) -> None:
    """P1-09/D58 — Temporal injoignable : la décision est consignée ``en_attente`` (pas
    annoncée comme livrée) ; la réconciliation du lanceur la livre et l'accuse."""
    from orchestrator.workflows.commandes import commandes_en_attente, reconcilier_commandes

    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")
    usine.lanceur.panne_signal = True

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": porte_id}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "consignée" in message and "encore livrée" in message
    decision = _decision(usine)
    assert _livraisons(usine) == ["en_attente"]
    assert [c.decision_id for c in commandes_en_attente(usine.racine)] == [
        decision["decision_id"]
    ]

    usine.lanceur.panne_signal = False  # Temporal revenu (redémarrage)
    resultats = asyncio.run(reconcilier_commandes(usine.racine, "demo", usine.lanceur))

    assert [r.statut for r in resultats] == ["livree"]
    assert commandes_en_attente(usine.racine) == []
    assert usine.lanceur.signaux[-1] == (
        "demo",
        "f",
        "approbation",
        {"gate_id": porte_id, "decision_id": decision["decision_id"]},
    )
    assert _livraisons(usine) == ["en_attente", "livree"]


def test_refus_temporal_injoignable_reste_en_attente_puis_reconciliee(
    usine: SimpleNamespace,
) -> None:
    """P1-09/D58 — même protocole pour le refus (catégorie « Refus et motifs »)."""
    from orchestrator.workflows.commandes import commandes_en_attente, reconcilier_commandes

    _deposer(usine.racine, "f", Position.TEST)
    porte_id = _ouvrir_porte(usine, "f", etape=Position.TEST, run_id="run-t")
    usine.lanceur.panne_signal = True

    reponse = usine.client.post(
        "/usine/demo/f/refus",
        data={"motif": "suite rouge", "gate_id": porte_id},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert "encore livré" in unquote(reponse.headers["location"])
    decision = _decision(usine, "refus")
    assert _livraisons(usine) == ["en_attente"]

    usine.lanceur.panne_signal = False
    resultats = asyncio.run(reconcilier_commandes(usine.racine, "demo", usine.lanceur))

    assert [r.statut for r in resultats] == ["livree"]
    assert commandes_en_attente(usine.racine) == []
    assert usine.lanceur.signaux[-1] == (
        "demo",
        "f",
        "refus",
        {"motif": "suite rouge", "gate_id": porte_id, "decision_id": decision["decision_id"]},
    )
    assert _livraisons(usine, CategorieJournal.REFUS_ET_MOTIFS) == ["en_attente", "livree"]


def test_approbation_accuse_non_consigne_bandeau_honnete_puis_reconcilie(
    usine: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1-09/D58 — signal livré mais accusé non consigné : la route n'annonce pas un
    succès ; la commande reste ``en_attente`` et la réconciliation achève l'accusé
    (rejeu idempotent du même ``decision_id``)."""
    from orchestrator.errors import StorageError
    from orchestrator.workflows import commandes as module_commandes

    _deposer(usine.racine, "f", Position.ANALYSIS)
    porte_id = _ouvrir_porte(usine, "f")
    vrai = module_commandes.consigner_accuse
    appels = {"n": 0}

    def accuse_defaillant(
        racine: Path, commande: Any, statut: str, **kwargs: Any
    ) -> None:
        appels["n"] += 1
        if appels["n"] == 1:
            raise StorageError("journal momentanément indisponible (simulation)")
        vrai(racine, commande, statut, **kwargs)

    monkeypatch.setattr(module_commandes, "consigner_accuse", accuse_defaillant)

    reponse = usine.client.post(
        "/usine/demo/f/approbation", data={"gate_id": porte_id}, follow_redirects=False
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "consignée" in message and "accusé non consigné" in message
    decision = _decision(usine)
    assert _livraisons(usine) == ["en_attente"]  # pas d'accusé livré

    resultats = asyncio.run(
        module_commandes.reconcilier_commandes(usine.racine, "demo", usine.lanceur)
    )

    assert [r.statut for r in resultats] == ["livree"]
    assert _livraisons(usine) == ["en_attente", "livree"]
    assert len(usine.lanceur.signaux) == 2  # rejeu du même decision_id (idempotence)
    assert {s[3]["decision_id"] for s in usine.lanceur.signaux} == {decision["decision_id"]}
