"""E11-F07 — Diagnostics techniques et réconciliation contrôlée (tests Tier 1).

Couvre : les six sondes ADR-071 (chaque état sain/dégradé/indisponible/inconnu, avec
la règle absolue « une vérification impossible n'est jamais saine »), l'historisation
best-effort des ticks par la boucle périodique, le scan manuel sans changement de
cadence (REC-021), la matrice d'incohérences ADR-072 (cas 1 à 6), les décisions
humaines explicites par correction avec revalidation REC-023/024, l'idempotence D58,
la CA-3 (un diagnostic sans approbation ne modifie rien hors flux d'histoire), la
CA-6 (refus et différés conservés) et les écrans web.

Déterminisme : aucun serveur Temporal, aucun binaire Goose, aucun signal OS réel —
coutures d'injection (``_ping_temporal``, ``_version_goose_brute``, ``Inspecteur
Processus``, ``workflows_ouverts``) pilotent tous les scénarios.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.config import ModeValidation, Settings, load_settings
from orchestrator.features.positions import Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal
from orchestrator.pilote import diagnostics as diag
from orchestrator.pilote import sante as sa
from orchestrator.pilote.scan_manuel import scan_manuel
from orchestrator.scanner.balayage import verrou_scanner
from orchestrator.workflows.reconciliation import (
    InspecteurProcessus,
    ProcessusVivant,
    reinitialiser_reconciliation,
)
from orchestrator.workflows.taches import (
    ecrire_suivi_run,
    nouvelle_tache,
)

# -- Outillage -----------------------------------------------------------------------------------


def _maintenant_utc(illegal: float = 0.0) -> str:
    return (datetime.now(UTC) - timedelta(seconds=illegal)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _inspecteur(*processus: ProcessusVivant) -> InspecteurProcessus:
    liste = list(processus)
    return InspecteurProcessus(lister=lambda: liste)


def _semencer_run(
    racine: Path,
    *,
    run_id: str = "run-test",
    fonctionnalite: str = "f",
    executer: str = "factice",
    pid: int | None = None,
    pgid: int | None = None,
    debut_illegal_s: float = 300.0,
) -> str:
    """Run ouvert réaliste : événement critique de démarrage + suivi technique."""
    tache = nouvelle_tache(
        projet="demo",
        fonctionnalite=fonctionnalite,
        etape=Position.ANALYSIS,
        recipe_reference="recette-demo@v1",
        criteres=[],
        mode=ModeValidation.AUTOMATIQUE,
        executer=executer,
    )
    updates: dict[str, Any] = {"run_id": run_id, "debut": _maintenant_utc(debut_illegal_s)}
    if pid is not None:
        updates["pid"] = pid
    if pgid is not None:
        updates["pgid"] = pgid
    tache = tache.model_copy(update=updates)
    ecrire_suivi_run(racine, tache)
    EcrivainJournal(racine).consigner_demarrage_execution(
        tache.run_id, fonctionnalite=fonctionnalite
    )
    return tache.run_id


@pytest.fixture(autouse=True)
def _etat_neutre() -> Iterator[None]:
    reinitialiser_reconciliation()
    sa.vider_cache_sondes()
    yield
    reinitialiser_reconciliation()
    sa.vider_cache_sondes()


@pytest.fixture
def usine_diag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    racine = tmp_path / "projets" / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    for sous in ("journal", "intents/pending", "runs"):
        (racine / ".orchestrator" / sous).mkdir(parents=True, exist_ok=True)
    storage = tmp_path / "storage"
    stock = tmp_path / "stock"
    logs = tmp_path / "logs"
    for dossier in (storage, stock, logs):
        dossier.mkdir()
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(
        yaml.safe_dump(
            {
                "storage": {"projects_root": str(storage), "recipes_root": str(stock)},
                "logging": {"root": str(logs)},
                "factory": {
                    "scan_interval_s": 60,
                    "projets": {"demo": {"root": str(racine)}},
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    app = create_app()
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client,
            reglages=load_settings(),
            racine=racine,
            logs=logs,
            chemin_config=chemin_config,
        )


def _empreinte_arbre(racine: Path, *, sauf_streams: bool = True) -> dict[str, str]:
    """Photographie déterministe d'un arbre — hash par fichier (CA-3)."""
    photographies: dict[str, str] = {}
    for chemin in sorted(racine.rglob("*")):
        if not chemin.is_file():
            continue
        if sauf_streams and ".orchestrator/diagnostics" in str(chemin):
            continue
        photographies[str(chemin.relative_to(racine))] = hashlib.sha256(
            chemin.read_bytes()
        ).hexdigest()
    return photographies


# -- Sondes ADR-071 ------------------------------------------------------------------------------


def test_sonde_temporal_deux_etats_via_couture(
    usine_diag: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sa, "_ping_temporal", lambda adresse, delai: (True, "handshake ok"))
    resultat = sa.sonder_temporal(usine_diag.reglages)
    assert resultat.etat is sa.EtatSante.SAIN and "handshake" in (resultat.preuve or "")

    monkeypatch.setattr(sa, "_ping_temporal", lambda adresse, delai: (False, "connexion refusée"))
    resultat = sa.sonder_temporal(usine_diag.reglages)
    assert resultat.etat is sa.EtatSante.INDISPONIBLE and "refusée" in (resultat.motif or "")


def test_ping_temporal_adresse_malformee_sans_reseau() -> None:
    joignable, detail = sa._ping_temporal("pas-une-adresse", 1.0)
    assert joignable is False and "malformée" in detail


@pytest.mark.parametrize(
    "sortie, attente",
    [
        (None, sa.EtatSante.INDISPONIBLE),
        ("goose 1.57.0", sa.EtatSante.SAIN),
        ("1.60.2", sa.EtatSante.SAIN),
        ("1.56.9", sa.EtatSante.DEGRADE),
        ("version incomprise", sa.EtatSante.INCONNU),
    ],
)
def test_sonde_goose_face_au_plancher(
    sortie: str | None, attente: sa.EtatSante, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sa, "_version_goose_brute", lambda: sortie)
    assert sa.sonder_goose().etat is attente


def test_sonde_scanner_absent_frais_perime_corrompu(
    usine_diag: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Flux absent → inconnu (jamais sain par défaut).
    assert sa.sonder_scanner(usine_diag.reglages).etat is sa.EtatSante.INCONNU
    # Tick frais → sain.
    diag.consigner_tick_scan(
        usine_diag.logs,
        diag.TickScan(_maintenant_utc(), "periodique", "tick-0001", ("demo",)),
    )
    assert sa.sonder_scanner(usine_diag.reglages).etat is sa.EtatSante.SAIN
    # Tick périmé (≥ 2 × intervalle) → dégradé « donnée périmée ».
    usine = usine_diag
    usine.logs.joinpath(diag.FLUX_SCANS).unlink()
    diag.consigner_tick_scan(
        usine.logs,
        diag.TickScan(_maintenant_utc(181), "periodique", "tick-ancien", ("demo",)),
    )
    resultat = sa.sonder_scanner(usine_diag.reglages)
    assert resultat.etat is sa.EtatSante.DEGRADE and "périmée" in (resultat.motif or "")
    # Ligne corrompue annexe + tick frais lu → toujours évalué, motif rendu en précision.
    with open(usine.logs / diag.FLUX_SCANS, "a", encoding="utf-8") as cours:
        cours.write("{ligne cassée\n")
    resultat = sa.sonder_scanner(usine_diag.reglages)
    assert resultat.etat is sa.EtatSante.DEGRADE and "corrompue" in (resultat.motif or "")


def test_sonde_executions_orphelins_et_identites(
    usine_diag: SimpleNamespace,
) -> None:
    reglages = usine_diag.reglages
    # Aucun run ouvert → sain.
    assert sa.sonder_executions(reglages, inspecteur=_inspecteur()).etat is sa.EtatSante.SAIN
    # Run ouvert adossé à un processus vivant confirmé (identité D63 stricte) → sain.
    debut = _maintenant_utc(30)
    epoch = datetime.fromisoformat(debut.replace("Z", "+00:00")).timestamp()
    run_confirme = _semencer_run(
        usine_diag.racine, run_id="run-confirme", pid=4242, pgid=4242, debut_illegal_s=30
    )
    vivant = ProcessusVivant(pid=4242, pgid=4242, debut_epoch=epoch)
    assert (
        sa.sonder_executions(reglages, inspecteur=_inspecteur(vivant)).etat
        is sa.EtatSante.SAIN
    )
    # Run ouvert sans processus → dégradé (orphelin suspect).
    _semencer_run(usine_diag.racine, run_id="run-orphelin", pid=9999, pgid=9999)
    resultat = sa.sonder_executions(reglages, inspecteur=_inspecteur(vivant))
    assert resultat.etat is sa.EtatSante.DEGRADE and "run-orphelin" in (resultat.motif or "")
    # Suivi technique illisible → dégradé honnête (jamais sain).
    casse = usine_diag.racine / ".orchestrator" / "runs" / "run-casse.json"
    casse.write_text("{", encoding="utf-8")
    EcrivainJournal(usine_diag.racine).consigner_demarrage_execution("run-casse")
    resultat = sa.sonder_executions(reglages, inspecteur=_inspecteur())
    assert resultat.etat is sa.EtatSante.DEGRADE and "illisible" in (resultat.motif or "")
    assert run_confirme  # ancre de lecture


def test_sonde_filesystem_collisions_et_racines_mortes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _config(projets: dict[str, dict[str, str]]) -> Settings:
        storage = tmp_path / "storage"
        storage.mkdir(exist_ok=True)
        stock = tmp_path / "stock"
        stock.mkdir(exist_ok=True)
        logs = tmp_path / "logs"
        logs.mkdir(exist_ok=True)
        chemin = tmp_path / "config.yaml"
        chemin.write_text(
            yaml.safe_dump(
                {
                    "storage": {"projects_root": str(storage), "recipes_root": str(stock)},
                    "logging": {"root": str(logs)},
                    "factory": {"scan_interval_s": 60, "projets": projets},
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin))
        return load_settings()

    projet_a = tmp_path / "projet-a"
    projet_a.mkdir()
    reglages = _config({"alpha": {"root": str(projet_a)}})
    assert sa.sonder_filesystem(reglages).etat is sa.EtatSante.SAIN
    # Racine inscrite mais absente → indisponible.
    reglages_absente = _config({"beta": {"root": str(tmp_path / "fantome")}})
    assert sa.sonder_filesystem(reglages_absente).etat is sa.EtatSante.INDISPONIBLE
    # Deux projets partageant la même racine → collision signalée (dégradé).
    reglages_collision = _config(
        {"gamma": {"root": str(projet_a)}, "delta": {"root": str(projet_a)}}
    )
    resultat = sa.sonder_filesystem(reglages_collision)
    assert resultat.etat is sa.EtatSante.DEGRADE and "collision" in (resultat.motif or "")


def test_sonde_orchestration_best_effort(
    usine_diag: SimpleNamespace,
) -> None:
    reglages = usine_diag.reglages
    # Source non interrogée (défaut) → inconnu honnête.
    assert sa.sonder_orchestration(reglages).etat is sa.EtatSante.INCONNU
    # Écart nul sous tolérance → sain.
    assert (
        sa.sonder_orchestration(reglages, workflows_ouverts=lambda a, n: frozenset()).etat
        is sa.EtatSante.SAIN
    )
    # Écart au-delà de la tolérance → dégradé avec détail.
    resultat = sa.sonder_orchestration(
        reglages, workflows_ouverts=lambda a, n: frozenset({"wf-inconnu"})
    )
    assert resultat.etat is sa.EtatSante.DEGRADE and "écart 1" in (resultat.motif or "")
    # Source en panne → inconnu (jamais sain).
    def _panne(adresse: str, namespace: str) -> frozenset[str]:
        raise RuntimeError("query impossible")

    assert sa.sonder_orchestration(reglages, workflows_ouverts=_panne).etat is sa.EtatSante.INCONNU


def test_sante_globale_plus_grave_et_cache_reconstructible(
    usine_diag: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert sa.sante_globale([]) is sa.EtatSante.INCONNU
    melange = [
        sa.SondeResultat("a", sa.EtatSante.SAIN),
        sa.SondeResultat("b", sa.EtatSante.DEGRADE),
        sa.SondeResultat("c", sa.EtatSante.INCONNU),
        sa.SondeResultat("d", sa.EtatSante.INDISPONIBLE),
    ]
    assert sa.sante_globale(melange) is sa.EtatSante.INDISPONIBLE
    assert sa.sante_globale(melange[:3]) is sa.EtatSante.INCONNU
    # Cache TTL (ADR-071) : la deuxième lecture dans la fenêtre ne re-sonde pas —
    # le mémoir vit dans ``sondes_techniques``, pas dans l'appel direct à la sonde.
    appels = []

    def _compteur() -> str | None:
        appels.append(1)
        return "goose 1.57.0"

    monkeypatch.setattr(sa, "_version_goose_brute", _compteur)
    monkeypatch.setattr(sa, "_ping_temporal", lambda adresse, delai: (True, "ok"))
    sa.sondes_techniques(usine_diag.reglages)
    sa.sondes_techniques(usine_diag.reglages)
    assert len(appels) == 1
    sa.vider_cache_sondes()
    sa.sondes_techniques(usine_diag.reglages)
    assert len(appels) == 2


# -- Instrumentation de la boucle et scan manuel --------------------------------------------------


def test_boucle_historise_chaque_tick(usine_diag: SimpleNamespace) -> None:
    from orchestrator.scanner.boucle import boucle_scanner

    async def scenario() -> None:
        arreter = asyncio.Event()
        tache = asyncio.create_task(boucle_scanner(lambda: usine_diag.reglages, arreter))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if diag.chemin_flu_scans(usine_diag.logs).exists():
                break
            await asyncio.sleep(0.02)
        arreter.set()
        await asyncio.wait_for(tache, timeout=5)

    asyncio.run(scenario())
    ticks, motif = diag.lire_scans(usine_diag.logs)
    assert motif is None and ticks
    tick = ticks[0]
    assert tick.origine == "periodique" and tick.tick_id.endswith("-0001")
    assert "demo" in tick.projets


def test_scan_manuel_ajoute_un_passage_sans_toucher_la_cadence(
    usine_diag: SimpleNamespace,
) -> None:
    avant = usine_diag.reglages.factory.scan_interval_s
    resultat = scan_manuel(usine_diag.reglages)
    assert resultat.resultats == (("demo", resultat.resultats[0][1]),)
    assert resultat.resultats[0][1].startswith("balayé")
    assert usine_diag.reglages.factory.scan_interval_s == avant  # REC-021 — cadence intacte
    ticks, _ = diag.lire_scans(usine_diag.logs)
    assert ticks and ticks[0].origine == "manuel" and ticks[0].tick_id.startswith("manuel-")
    # Single-flight (D40) : verrou occupé → passage sauté, honorablement.
    with verrou_scanner(usine_diag.racine):
        resultat_occupe = scan_manuel(usine_diag.reglages)
    assert "sauté" in resultat_occupe.resultats[0][1]


# -- Matrice ADR-072 et décisions humaines --------------------------------------------------------


def test_matrice_orphelin_ca3_diagnostic_ne_modifie_rien(
    usine_diag: SimpleNamespace,
) -> None:
    _semencer_run(usine_diag.racine, run_id="run-orphelin", pid=9999, pgid=9999)
    photographie_avant = _empreinte_arbre(usine_diag.racine)
    rapport = diag.diagnostiquer(
        usine_diag.reglages, inspecteur=_inspecteur(), persister=True
    )
    actions = [proposition.action for proposition in rapport["propositions"]]
    assert diag.ACTION_CLOTURE_TECHNIQUE in actions
    proposition = next(
        item for item in rapport["propositions"]
        if item.action == diag.ACTION_CLOTURE_TECHNIQUE
    )
    # Quatre champs obligatoires renseignés (spec §4).
    assert proposition.justification and proposition.prerequis
    assert proposition.risque and proposition.effet_attendu
    # CA-3 — hors flux d'histoire, RIEN n'est modifié.
    assert _empreinte_arbre(usine_diag.racine) == photographie_avant
    flux = usine_diag.logs / diag.FLUX_DIAGNOSTICS_USINE
    assert flux.exists()  # l'historique intégral est bien alimenté (E11-D25)


def test_approbation_cloture_orphelin_via_prIMITIVE_e10(
    usine_diag: SimpleNamespace,
) -> None:
    run_id = _semencer_run(usine_diag.racine, run_id="run-orphelin", pid=9999, pgid=9999)
    diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())
    pendantes, _ = diag.propositions_en_attente(usine_diag.reglages)
    proposition = next(item for item in pendantes if item.action == diag.ACTION_CLOTURE_TECHNIQUE)

    decision = diag.acter_decision(
        proposition.id, approuver=True, reglages=usine_diag.reglages, inspecteur=_inspecteur()
    )

    assert decision.ok and decision.statut == "approuvee"
    assert "clôture" in (decision.application or "")
    # Vérification postérieure : le run est fermé au journal.
    assert run_id not in EcrivainJournal(usine_diag.racine).executions_sans_termine()
    historique, _ = diag.historique_diagnostics(usine_diag.reglages)
    genres = [evenement.genre for evenement in historique]
    assert diag.GenreDiagnostic.DECISION in genres
    assert diag.GenreDiagnostic.APPLICATION in genres
    assert diag.GenreDiagnostic.VERIFICATION in genres
    assert diag.propositions_en_attente(usine_diag.reglages)[0] == []


def test_revalidation_rec023_run_referme_entre_temps_differe(
    usine_diag: SimpleNamespace,
) -> None:
    from orchestrator.journal.evenements import TypeFinExecution

    run_id = _semencer_run(usine_diag.racine, run_id="run-orphelin", pid=9999, pgid=9999)
    diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())
    pendantes, _ = diag.propositions_en_attente(usine_diag.reglages)
    proposition = next(item for item in pendantes if item.action == diag.ACTION_CLOTURE_TECHNIQUE)
    # Entre-temps, l'orphelin a été réglé ailleurs — la revalidation doit refuser.
    EcrivainJournal(usine_diag.racine).consigner_fin_execution(
        run_id, TypeFinExecution.NORMALE, fonctionnalite="f"
    )

    decision = diag.acter_decision(
        proposition.id, approuver=True, reglages=usine_diag.reglages, inspecteur=_inspecteur()
    )

    assert decision.statut == "differee" and "refermé" in (decision.motif or "")
    # CA-6 — le différé est conservé dans l'historique.
    historique, _ = diag.historique_diagnostics(usine_diag.reglages)
    decisions = [
        evenement for evenement in historique
        if evenement.genre is diag.GenreDiagnostic.DECISION
    ]
    assert decisions and decisions[0].donnees.get("issue") == "differee"


def test_remise_en_place_happy_path_primitive_existante(
    usine_diag: SimpleNamespace,
) -> None:
    # Trace du journal : « analysis » ; réalité filesystem : « ready » — déplacement manuel.
    EcrivainJournal(usine_diag.racine).consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS,
        fonctionnalite="f",
        source="ready",
        cible="analysis",
    )
    from orchestrator.features.contract import FeatureYaml, serialiser

    dossier_reel = usine_diag.racine / "states" / "ready" / "f"
    dossier_reel.mkdir()
    (dossier_reel / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())
    pendantes, _ = diag.propositions_en_attente(usine_diag.reglages)
    proposition = next(item for item in pendantes if item.action == diag.ACTION_REMISE_EN_PLACE)
    assert proposition.cible_position == "analysis"

    decision = diag.acter_decision(
        proposition.id, approuver=True, reglages=usine_diag.reglages
    )

    assert decision.statut == "approuvee"
    assert (usine_diag.racine / "states" / "analysis" / "f").is_dir()
    assert not dossier_reel.exists()
    historique, _ = diag.historique_diagnostics(usine_diag.reglages)
    verification = next(
        evenement for evenement in historique
        if evenement.genre is diag.GenreDiagnostic.VERIFICATION
    )
    assert "vérifiée" in verification.donnees["etat_posterieur"]


def test_remise_differee_si_exécution_ouverte_rec024_d61(
    usine_diag: SimpleNamespace,
) -> None:
    EcrivainJournal(usine_diag.racine).consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS,
        fonctionnalite="f",
        source="ready",
        cible="analysis",
    )
    from orchestrator.features.contract import FeatureYaml, serialiser

    dossier_reel = usine_diag.racine / "states" / "ready" / "f"
    dossier_reel.mkdir()
    (dossier_reel / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    _semencer_run(usine_diag.racine, run_id="run-ouvert", fonctionnalite="f")

    rapport = diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())

    actions = [item.action for item in rapport["propositions"]]
    assert diag.ACTION_REMISE_EN_PLACE not in actions  # D61/REC-024 — différé
    assert any("différé" in observation for observation in rapport["observations"])
    assert dossier_reel.is_dir()  # rien n'est déplacé


def test_collision_identite_rappel_seul_d60(usine_diag: SimpleNamespace) -> None:
    for position in ("analysis", "ready"):
        dossier = usine_diag.racine / "states" / position / "dup"
        dossier.mkdir()
    diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())
    pendantes, _ = diag.propositions_en_attente(usine_diag.reglages)
    rappel = next(item for item in pendantes if item.action == diag.ACTION_AUCUN_RAPPEL)
    assert "nul" in rappel.risque

    decision = diag.acter_decision(rappel.id, approuver=True, reglages=usine_diag.reglages)

    assert decision.statut == "approuvee"
    # Aucune correction automatique — les deux dossiers sont intacts (D60).
    assert (usine_diag.racine / "states" / "analysis" / "dup").is_dir()
    assert (usine_diag.racine / "states" / "ready" / "dup").is_dir()


def test_intention_pending_perimee_ou_bloquee_delegation_lanceur(
    usine_diag: SimpleNamespace,
) -> None:
    pending = usine_diag.racine / ".orchestrator" / "intents" / "pending"
    perimee = pending / "vieille.json"
    perimee.write_text(json.dumps({"project": "demo"}), encoding="utf-8")
    ancien = time.time() - 10 * 60
    os.utime(perimee, (ancien, ancien))
    bloquee = pending / "fantome.json"
    bloquee.write_text(json.dumps({"fonctionnalite": "absente-du-filesystem"}), encoding="utf-8")

    diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())
    pendantes, _ = diag.propositions_en_attente(usine_diag.reglages)
    delegations = [item for item in pendantes if item.action == diag.ACTION_DELEGUE_LANCEUR]
    justifications = " ".join(item.justification for item in delegations)
    assert len(delegations) == 2
    assert "périmée" in justifications and "bloquée" in justifications

    decision = diag.acter_decision(
        delegations[0].id, approuver=True, reglages=usine_diag.reglages
    )
    assert decision.statut == "approuvee"
    assert perimee.exists()  # rejet délégué au lanceur — aucune suppression directe


def test_zombie_processus_vivant_enquete_seule_cas5(
    usine_diag: SimpleNamespace,
) -> None:
    debut = _maintenant_utc(30)
    epoch = datetime.fromisoformat(debut.replace("Z", "+00:00")).timestamp()
    run_id = _semencer_run(
        usine_diag.racine, run_id="run-zombie", pid=4242, pgid=4242, debut_illegal_s=30
    )
    vivant = ProcessusVivant(pid=4242, pgid=4242, debut_epoch=epoch)

    rapport = diag.diagnostiquer(
        usine_diag.reglages,
        inspecteur=_inspecteur(vivant),
        workflows_ouverts=lambda a, n: frozenset(),  # le run n'y figure pas → suspicion
    )

    enquêtes = [
        item for item in rapport["propositions"] if item.action == diag.ACTION_ENQUETE_SEULE
    ]
    assert len(enquêtes) == 1 and run_id == "run-zombie"
    decision = diag.acter_decision(
        enquêtes[0].id, approuver=True, reglages=usine_diag.reglages
    )
    assert decision.statut == "approuvee"
    assert "enquête" in (decision.application or "").lower()
    # Le run reste ouvert — aucune correction n'a été exercée.
    assert run_id in EcrivainJournal(usine_diag.racine).executions_sans_termine()


def test_ecart_orchestration_cas6_proposition_prudente(
    usine_diag: SimpleNamespace,
) -> None:
    rapport = diag.diagnostiquer(
        usine_diag.reglages,
        inspecteur=_inspecteur(),
        workflows_ouverts=lambda a, n: frozenset({"wf-hors-journal"}),
    )
    écarts = [
        item for item in rapport["propositions"]
        if item.action == diag.ACTION_RECONCILIATION_COMMANDES
    ]
    assert len(écarts) == 1
    decision = diag.acter_decision(
        écarts[0].id, approuver=True, reglages=usine_diag.reglages
    )
    assert decision.statut == "approuvee"  # enregistrement seul — revalidation sans projet
    assert "D58" in (decision.application or "")


def test_refus_trace_idempotence_et_inconnu(usine_diag: SimpleNamespace) -> None:
    _semencer_run(usine_diag.racine, run_id="run-orphelin", pid=9999, pgid=9999)
    diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())
    pendantes, _ = diag.propositions_en_attente(usine_diag.reglages)
    proposition = pendantes[0]

    refus = diag.acter_decision(
        proposition.id, approuver=False, motif="trop risqué", reglages=usine_diag.reglages
    )
    assert refus.ok and refus.statut == "refusee"
    assert diag.propositions_en_attente(usine_diag.reglages)[0] == []
    historique, _ = diag.historique_diagnostics(usine_diag.reglages)
    motifs_refus = [
        evenement.donnees.get("motif") for evenement in historique
        if evenement.genre is diag.GenreDiagnostic.DECISION
    ]
    assert "trop risqué" in motifs_refus  # CA-6 — refus conservé

    seconde = diag.acter_decision(
        proposition.id, approuver=True, reglages=usine_diag.reglages
    )
    assert not seconde.ok and seconde.statut == "deja_traitee"  # idempotence D58
    inconnue = diag.acter_decision("inexistante", approuver=True, reglages=usine_diag.reglages)
    assert inconnue.statut == "deja_traitee"


def test_flux_diagnostics_corrompu_tolere_honnetement(
    usine_diag: SimpleNamespace,
) -> None:
    _semencer_run(usine_diag.racine, run_id="run-orphelin", pid=9999, pgid=9999)
    diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())
    flux = usine_diag.logs / diag.FLUX_DIAGNOSTICS_USINE
    with open(flux, "a", encoding="utf-8") as cours:
        cours.write("{ligne corrompue\n")
    historique, motif = diag.historique_diagnostics(usine_diag.reglages)
    assert motif is not None and "corrompue" in motif
    assert historique  # les lignes lisibles restent rendues
    pendantes, motif_file = diag.propositions_en_attente(usine_diag.reglages)
    assert pendantes and motif_file is not None


def test_double_diagnostic_deduplique_la_file(
    usine_diag: SimpleNamespace,
) -> None:
    _semencer_run(usine_diag.racine, run_id="run-orphelin", pid=9999, pgid=9999)
    diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())
    diag.diagnostiquer(usine_diag.reglages, inspecteur=_inspecteur())
    pendantes, _ = diag.propositions_en_attente(usine_diag.reglages)
    identifiants = [item.id for item in pendantes]
    assert len(identifiants) == len(set(identifiants)) == 1


# -- Écrans web -----------------------------------------------------------------------------------


def test_ecran_diagnostics_complet(usine_diag: SimpleNamespace) -> None:
    corps = usine_diag.client.get("/usine/diagnostics").text
    assert "Diagnostics techniques" in corps
    for composant in ("Temporal", "Goose", "Scanner", "Exécutions", "Filesystem", "Orchestration"):
        assert composant in corps
    assert "Santé des composants" in corps
    assert 'href="/usine/diagnostics"' in corps  # navigation
    assert "Aucune proposition en attente" in corps or "Propositions de correction" in corps


def test_ecran_diagnostics_affiche_une_proposition_seedee(
    usine_diag: SimpleNamespace,
) -> None:
    _semencer_run(usine_diag.racine, run_id="run-orphelin", pid=9999, pgid=9999)
    # Échappement HTML natif de Jinja (apostrophes rendues en &#39;) — décodé pour l'assertion.
    corps = html.unescape(usine_diag.client.get("/usine/diagnostics").text)
    assert "Clôture technique via escalade d'orphelins" in corps
    assert "Justification :" in corps and "Préconditions :" in corps
    assert "Risque :" in corps and "Effet attendu :" in corps
    assert "Approuver et appliquer" in corps and "Refuser" in corps


def test_scan_manuel_web(usine_diag: SimpleNamespace) -> None:
    reponse = usine_diag.client.post("/usine/diagnostics/scan", follow_redirects=False)
    assert reponse.status_code == 303 and reponse.headers["location"].startswith(
        "/usine/diagnostics?info="
    )
    ticks, _ = diag.lire_scans(usine_diag.logs)
    assert ticks and ticks[0].origine == "manuel"


def test_decisions_web_approuver_et_refuser(usine_diag: SimpleNamespace) -> None:
    _semencer_run(usine_diag.racine, run_id="run-orphelin", pid=9999, pgid=9999)
    usine_diag.client.get("/usine/diagnostics")  # persiste la proposition
    pendantes, _ = diag.propositions_en_attente(usine_diag.reglages)
    prop_id = pendantes[0].id

    reponse = usine_diag.client.post(
        f"/usine/diagnostics/propositions/{prop_id}/approuver", follow_redirects=False
    )
    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert "run-orphelin" not in EcrivainJournal(usine_diag.racine).executions_sans_termine()

    _semencer_run(usine_diag.racine, run_id="run-deuxieme", pid=8888, pgid=8888)
    usine_diag.client.get("/usine/diagnostics")
    pendantes, _ = diag.propositions_en_attente(usine_diag.reglages)
    deuxieme = next(item.id for item in pendantes if item.run_id != "run-orphelin")
    refus = usine_diag.client.post(
        f"/usine/diagnostics/propositions/{deuxieme}/refuser",
        data={"motif": "non"},
        follow_redirects=False,
    )
    assert refus.status_code == 303 and "info=" in refus.headers["location"]

    inconnue = usine_diag.client.post(
        "/usine/diagnostics/propositions/inexistante/approuver", follow_redirects=False
    )
    assert inconnue.status_code == 303 and "erreur=" in inconnue.headers["location"]
