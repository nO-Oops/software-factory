"""Jalon E10.5 — tests d'intégration sur le serveur Temporal réel de dev (C1).

Conteneur podman ``temporal`` (docker.io/temporalio/temporal) — ports 7233/8233 ;
marqueur ``temporal`` (pyproject.toml), saut propre si le serveur est injoignable.

Scénarios : ouverture réelle d'un FeatureWorkflow jusqu'à ``completed`` (D17),
exactement-fois natif par identifiant de workflow (§6.3 d / D12 / D39 pt 2),
séquentialité §5.1 + annulation §4.5, refus humain → blocked puis reprise par
signal (§8.4/D21), injection de panne technique (rejeu dans l'étape, §8.3 —
interdiction 5). Worker et lanceur in-process ; configuration temporaire via
``SOFTWARE_FACTORY_CONFIG`` (les activités la relisent à chaque appel, §3.5/D20).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from orchestrator.config import CONFIG_ENV_VAR, Settings, load_settings
from orchestrator.executors.contrat import NATURE_TECHNIQUE, ResultatExecution
from orchestrator.executors.factice import ExecuteurFactice
from orchestrator.features.contract import FeatureYaml, decharger, serialiser
from orchestrator.features.mouvements import FonctionnaliteIntrouvableError, localiser
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.journal.evenements import CategorieJournal
from orchestrator.scanner.intentions import NatureIntention, nouvelle_intention
from orchestrator.workflows import activites
from orchestrator.workflows.lancement import (
    LanceurTemporalReel,
    boucle_lancement,
    consommer_intention,
)
from orchestrator.workflows.taches import DonneesLancement
from orchestrator.workflows.worker import construire_client, construire_worker

ADRESSE_SERVEUR = ("localhost", 7233)


def _serveur_jointable() -> bool:
    try:
        with socket.create_connection(ADRESSE_SERVEUR, timeout=1.0):
            return True
    except OSError:
        return False


pytestmark = [
    pytest.mark.temporal,
    pytest.mark.skipif(
        not _serveur_jointable(),
        reason="serveur Temporal (C1) injoignable — « podman start temporal »",
    ),
]


# -- Aides -----------------------------------------------------------------------------


def _ecrire_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    racine: Path,
    *,
    humains: tuple[Position, ...] = (),
) -> None:
    """Configuration temporaire — tout ``automatique`` sauf ``humains`` ; l'ancre de
    ``delivery`` reste humaine (§7.4/D30 — jamais supprimable). Recipes au format
    D42 ``<bundle>@<libellé>`` ; projet inscrit au registre (D44)."""
    modes = {str(etape): {"mode": "automatique"} for etape in ETAPES_EXECUTION}
    for etape in humains:
        modes[str(etape)] = {"mode": "humain"}
    modes["delivery"] = {"mode": "humain"}  # ancre §7.4/D30
    recipes = {str(etape): "recette-demo@v1" for etape in ETAPES_EXECUTION}
    stock = tmp_path / "stock-recettes"  # D46 — stock atelier hermétyique
    (stock / "recette-demo" / "v1").mkdir(parents=True, exist_ok=True)
    (stock / "recette-demo" / "v1" / "recipe.yaml").write_text(
        'version: "1.0"\ntitle: Démo intégration\nprompt: |\n  Travaille.\n',
        encoding="utf-8",
    )
    configuration = {
        "storage": {"recipes_root": str(stock)},
        "logging": {"root": str(tmp_path / "logs")},  # D46 — traçage global hermétisé
        "factory": {
            "temporal": {  # file dédiée à la simulation — n'intercepte pas un worker réel
                "task_queue": f"software-factory-it-{uuid.uuid4().hex[:8]}"
            },
            "execution": {"max_duration_s": 60, "grace_period_s": 5},
            "workflow": {"recipes": recipes, "validation": modes},
            "projets": {"demo": {"root": str(racine)}},
        },
    }
    chemin = tmp_path / "config.yaml"
    chemin.write_text(yaml.safe_dump(configuration, allow_unicode=True), encoding="utf-8")
    monkeypatch.setenv(CONFIG_ENV_VAR, str(chemin))


@pytest.fixture()
def projet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, str]:
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    _ecrire_configuration(tmp_path, monkeypatch, racine)
    return racine, f"f-{uuid.uuid4().hex[:8]}"  # identifiant de workflow unique par exécution


def _deposer(racine: Path, nom: str) -> None:
    dossier = racine / "states" / "ready" / nom
    dossier.mkdir()
    document = FeatureYaml(description="d", criteres_acceptation=["critère A"])
    (dossier / "feature.yaml").write_text(serialiser(document), encoding="utf-8")


def _intention_election(racine: Path, nom: str) -> Path:
    intention = nouvelle_intention(
        "demo", nom, NatureIntention.ELECTION, position_source="ready", tick_id="tick-integration"
    )
    chemin = racine / ".orchestrator" / "intents" / "pending" / f"{intention.intent_id}.json"
    chemin.write_text(intention.vers_json(), encoding="utf-8")
    return chemin


def _journal(racine: Path) -> list[dict[str, Any]]:
    chemin = racine / ".orchestrator" / "journal" / "events.jsonl"
    if not chemin.exists():
        return []
    lignes = chemin.read_text(encoding="utf-8").splitlines()
    return [json.loads(ligne) for ligne in lignes if ligne.strip()]


def _evenements(racine: Path, categorie: CategorieJournal) -> list[dict[str, Any]]:
    return [e for e in _journal(racine) if e["categorie"] == categorie.value]


def _validations(racine: Path, nom: str) -> list[dict[str, Any]]:
    return [
        e for e in _evenements(racine, CategorieJournal.RESULTATS_VALIDATIONS)
        if e.get("fonctionnalite") == nom
    ]


def _mouvement(racine: Path, source: str, cible: str) -> bool:
    return any(
        e["donnees"].get("source") == source and e["donnees"].get("cible") == cible
        for e in _evenements(racine, CategorieJournal.DEPLACEMENTS_DOSSIERS)
    )


def _position(racine: Path, nom: str) -> Position | None:
    try:
        position, _ = localiser(racine, nom)
    except FonctionnaliteIntrouvableError:
        return None  # dossier absent — condition de poll en cours d'atteinte
    return position


async def _attendre(condition: Callable[[], bool], *, timeout_s: float = 60.0) -> None:
    """Poll jusqu'à la condition — le workflow avance en asynchrone sur le serveur réel."""
    deadline = time.monotonic() + timeout_s
    while not condition():
        if time.monotonic() >= deadline:
            raise AssertionError("condition non atteinte dans le délai — scénario en échec")
        await asyncio.sleep(0.2)


async def _attendre_porte(
    handle: Any, etape: str | None = None, *, timeout_s: float = 60.0
) -> dict[str, str]:
    """Attend la porte humaine ouverte (query ``porte_humaine``, D52/ADR-052)."""
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            porte = await handle.query("porte_humaine")
        except Exception:  # workflow pas encore prêt ou fermé — on repolle
            porte = None
        if isinstance(porte, dict) and porte.get("id") and (
            etape is None or porte.get("etape") == etape
        ):
            return porte
        if time.monotonic() >= deadline:
            raise AssertionError(f"porte humaine non ouverte dans le délai (etape={etape})")
        await asyncio.sleep(0.2)


# -- Chaîne complète jusqu'à completed (C1 réel + ancre humaine delivery, D17) -----------


def test_election_chaine_complete_jusqu_a_completed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    racine, nom = projet
    _deposer(racine, nom)
    chemin = _intention_election(racine, nom)

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        try:
            # Étape 1 — consommation sans worker : le mouvement synchrone du lanceur (§5.1)
            # est observable, et la phase 1 du workflow le retrouvera idempotente (D40).
            resultat = await consommer_intention(
                chemin, load_settings(), LanceurTemporalReel(client)
            )
            assert resultat.statut == "consomme" and resultat.workflow_id == identifiant
            assert _position(racine, nom) is Position.ANALYSIS  # ready → analysis synchrone
            gels = [
                e for e in _evenements(racine, CategorieJournal.TRANSITIONS)
                if "fige" in e.get("donnees", {})
            ]
            assert len(gels) == 1 and gels[0]["donnees"]["fige"] == {
                "description": "d",
                "criteres_acceptation": ["critère A"],
            }  # D41 — photographie gelée consignée par le lanceur
            assert (chemin.parent.parent / "consumed" / chemin.name).is_file()  # rename atomique
            # Étape 2 — worker : chaîne jusqu'à la porte humaine de delivery, puis
            # approbation → completed (D17 — le mouvement précède la clôture).
            async with construire_worker(client):
                handle = client.get_workflow_handle(identifiant)
                await _attendre(
                    lambda: (racine / "states" / "delivery" / nom).is_dir()
                    and any(
                        e["donnees"].get("etape") == "delivery" for e in _validations(racine, nom)
                    )
                )
                porte = await _attendre_porte(handle, "delivery")  # D52 — identité de porte
                await handle.signal(
                    "approbation", {"gate_id": porte["id"]}
                )  # §7.4 — porte humaine de delivery
                await _attendre(lambda: (racine / "states" / "completed" / nom).is_dir())
                assert await handle.result() == "completed"  # D17 — clôture du workflow
            recettes = _evenements(racine, CategorieJournal.RESULTATS_RECETTES)
            assert len(recettes) == 6 and all(r["donnees"]["succes"] for r in recettes)
            # analysis..delivery — six Recipes, toutes conclues (chaîne §3.6)
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- Exactement-fois natif par identifiant de workflow (§6.3 d / D12 / D39 pt 2) ---------


def test_exactly_fois_identifiant_de_workflow_unique(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ecrire_configuration(tmp_path, monkeypatch, tmp_path / "demo")  # file isolée

    async def scenario() -> None:
        client = await construire_client()
        nom = f"f-{uuid.uuid4().hex[:8]}"  # identifiant unique par exécution
        identifiant = f"demo::{nom}"
        lanceur = LanceurTemporalReel(client)
        entree = DonneesLancement(
            slug="demo",
            fonctionnalite=nom,
            position_initiale=Position.READY,
            prochaine_etape=Position.ANALYSIS,
            tick_id="tick-integration",
            borne_execution_s=65,
        )
        try:
            assert await lanceur.demarrer(entree) == identifiant  # première ouverture
            # Politique ALLOW_DUPLICATE_FAILED_ONLY : refus tant que le workflow est ouvert —
            # WorkflowAlreadyStartedError capturé par le lanceur (§6.3 d, sémantique D39).
            assert await lanceur.demarrer(entree) is None  # exactement-fois natif
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- Séquentialité §5.1 + annulation §4.5 (correctif : une élection par cycle) -----------


def test_sequentialite_une_election_a_la_fois_puis_levee(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    racine, _ = projet
    nom_a = f"alpha-{uuid.uuid4().hex[:8]}"
    nom_z = f"zebre-{uuid.uuid4().hex[:8]}"  # « alpha-… » < « zebre-… » — §5.2
    _deposer(racine, nom_a)
    _deposer(racine, nom_z)
    chemin_a = _intention_election(racine, nom_a)
    chemin_z = _intention_election(racine, nom_z)

    async def scenario() -> None:
        client = await construire_client()
        identifiant_a = f"demo::{nom_a}"
        identifiant_z = f"demo::{nom_z}"  # démarré au cycle 2 — aussi à solder (§8.5)
        try:
            async with construire_worker(client):
                # Cycle 1 — seule alpha est consommée (ordre alphabétique §5.2) ; zebre
                # attend pending, sans bruit de rejet (§5.1 — étape occupée).
                arreter = asyncio.Event()

                def obtenir_reglages() -> Settings:
                    arreter.set()  # un seul cycle — arrêt gracieux §8.5
                    return load_settings()

                await boucle_lancement(obtenir_reglages, arreter, LanceurTemporalReel(client))
                assert (chemin_a.parent.parent / "consumed" / chemin_a.name).is_file()
                assert chemin_z.is_file()  # attend pending — trace du scanner conservée (D40)
                assert _position(racine, nom_a) is not Position.READY  # §5.1 — mouvement synchrone
                assert _position(racine, nom_z) is Position.READY  # non élue — séquentialité
                # Une seule élection consommée dans le cycle : seul alpha a quitté ready (§5.2)
                sorties_ready = [
                    e for e in _evenements(racine, CategorieJournal.DEPLACEMENTS_DOSSIERS)
                    if e["donnees"].get("source") == "ready"
                ]
                assert len(sorties_ready) == 1
                assert sorties_ready[0]["donnees"]["cible"] == "analysis"
                # Annulation §4.5/D22 — alpha sort du workflow, l'étape est libérée
                await client.get_workflow_handle(identifiant_a).signal("annulation", {})
                await _attendre(lambda: (racine / "states" / "cancelled" / nom_a).is_dir())
                # Cycle 2 — projet libéré : l'élection pending de zebre est consommée
                arreter_z = asyncio.Event()

                def obtenir_reglages_z() -> Settings:
                    arreter_z.set()  # un seul cycle — projet libéré §5.1
                    return load_settings()

                await boucle_lancement(obtenir_reglages_z, arreter_z, LanceurTemporalReel(client))
                assert (chemin_z.parent.parent / "consumed" / chemin_z.name).is_file()
                assert _position(racine, nom_z) is not Position.READY  # mue vers sa première étape
        finally:
            for identifiant in (identifiant_a, identifiant_z):  # hygiène serveur — jamais bloquant
                with contextlib.suppress(Exception):
                    await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- Refus humain → blocked puis reprise par signal (§8.4/D21) ---------------------------


def test_refus_humain_bloque_puis_reprise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    racine, nom = projet
    _ecrire_configuration(tmp_path, monkeypatch, racine, humains=(Position.ANALYSIS,))
    _deposer(racine, nom)
    chemin = _intention_election(racine, nom)

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        try:
            async with construire_worker(client):
                handle = client.get_workflow_handle(identifiant)  # valide avant ouverture
                resultat = await consommer_intention(
                    chemin, load_settings(), LanceurTemporalReel(client)
                )
                assert resultat.statut == "consomme" and _position(racine, nom) is Position.ANALYSIS
                # Porte humaine en analysis — refus (§7.4/D21) → blocked, pré-blocage consigné
                await _attendre(lambda: len(_validations(racine, nom)) >= 1)
                porte_refus = await _attendre_porte(handle, "analysis")
                await handle.signal(
                    "refus", {"motif": "résultat insuffisant", "gate_id": porte_refus["id"]}
                )
                await _attendre(lambda: (racine / "states" / "blocked" / nom).is_dir())
                document = decharger(
                    (
                        racine / "states" / "blocked" / nom / "feature.yaml"
                    ).read_text(encoding="utf-8")
                )
                assert document.position_pre_blocage is Position.ANALYSIS  # D21 — avant mouvement
                # Reprise (§8.4) — intention REPRISE_BLOQUEE : signal au workflow ouvert
                intention = nouvelle_intention(
                    "demo", nom, NatureIntention.REPRISE_BLOQUEE, position_source="blocked",
                    tick_id="tick-integration",
                )
                pending = racine / ".orchestrator" / "intents" / "pending"
                chemin_reprise = pending / f"{intention.intent_id}.json"
                chemin_reprise.write_text(intention.vers_json(), encoding="utf-8")
                resultat = await consommer_intention(
                    chemin_reprise, load_settings(), LanceurTemporalReel(client)
                )
                assert resultat.statut == "consomme"  # signal délivré — attente durable réveillée
                await _attendre(lambda: (racine / "states" / "analysis" / nom).is_dir())
                # Seconde porte — l'approbation relance la chaîne vers specifications (§3.6).
                # Le contrat n'est lu qu'à ce stade : la nullification du pré-blocage (D21)
                # suit le rename de quelques millisecondes — poll sur la seconde validation.
                await _attendre(lambda: len(_validations(racine, nom)) >= 2)
                document = decharger(
                    (
                        racine / "states" / "analysis" / nom / "feature.yaml"
                    ).read_text(encoding="utf-8")
                )
                assert document.position_pre_blocage is None  # nullifié après rename (D21)
                porte_reprise = await _attendre_porte(handle, "analysis")
                assert porte_reprise["id"] != porte_refus["id"]  # nouveau run → nouvelle porte
                await handle.signal("approbation", {"gate_id": porte_reprise["id"]})
                # Critère fondé sur le journal — la chaîne automatique peut avoir déjà avancé
                await _attendre(lambda: _mouvement(racine, "analysis", "specifications"))
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


def test_approbation_orpheline_sans_effet_puis_porte_reelle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    """P1-05/D52 — une approbation reçue pendant une Recipe (gate_id orphelin) ne satisfait
    pas la porte de delivery ouverte plus tard : elle est consignée rejetée et la porte
    reste en attente jusqu'à la décision portant son identifiant."""
    racine, nom = projet
    _deposer(racine, nom)
    chemin = _intention_election(racine, nom)

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        try:
            async with construire_worker(client):
                handle = client.get_workflow_handle(identifiant)
                resultat = await consommer_intention(
                    chemin, load_settings(), LanceurTemporalReel(client)
                )
                assert resultat.statut == "consomme"
                await handle.signal("approbation", {"gate_id": "analysis#orphelin"})
                porte = await _attendre_porte(handle, "delivery")
                await asyncio.sleep(0.5)  # l'approbation orpheline ne doit pas clôturer
                assert (racine / "states" / "delivery" / nom).is_dir()
                assert await handle.query("porte_humaine") == porte  # porte toujours ouverte
                rejets = [
                    e for e in _evenements(racine, CategorieJournal.DECISIONS_HUMAINES)
                    if e["donnees"].get("decision") == "approbation_rejetee"
                ]
                assert rejets and rejets[0]["donnees"]["gate_id"] == "analysis#orphelin"
                await handle.signal("approbation", {"gate_id": porte["id"]})
                await _attendre(lambda: (racine / "states" / "completed" / nom).is_dir())
                assert await handle.result() == "completed"
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- Injection de panne technique — rejeu dans l'étape (§8.3, interdiction 5) -------------


class _ExecuteurEnPanne:
    """Premier ``surveiller`` en échec **technique**, puis succès — rejeu de l'étape
    entière (§8.3, interdiction 5 : un retry technique n'est pas une transition)."""

    nom = "factice-panne"

    def __init__(self) -> None:
        self._factice = ExecuteurFactice()
        self._appels = 0

    def lancer(
        self,
        reference: str,
        dossier_fonctionnalite: Path,
        parametres: dict[str, str],
        sur_metadonnees: Any = None,
    ) -> str:
        return self._factice.lancer(
            reference, dossier_fonctionnalite, parametres, sur_metadonnees
        )

    def surveiller(self, handle: str) -> ResultatExecution:
        self._appels += 1
        if self._appels == 1:
            return ResultatExecution(
                succes=False, nature=NATURE_TECHNIQUE, motif="panne injectée (test d'intégration)"
            )
        return self._factice.surveiller(handle)  # rejeu concluant — livrable écrit

    def arreter(self, handle: str) -> None:
        self._factice.arreter(handle)


def test_injection_panache_technique_rejeu_dans_l_etape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    racine, nom = projet
    _deposer(racine, nom)
    chemin = _intention_election(racine, nom)
    monkeypatch.setattr(activites, "EXECUTEUR", _ExecuteurEnPanne())  # point de bascule E10.7

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        try:
            async with construire_worker(client):
                await consommer_intention(
                    chemin, load_settings(), LanceurTemporalReel(client)
                )
                # Rejeu technique dans l'étape — puis la chaîne continue vers specifications (§3.6)
                await _attendre(
                    lambda: _mouvement(racine, "analysis", "specifications"), timeout_s=90.0
                )  # rejeu technique — intervalle initial de 1 s (§8.3)
            demarrages = [
                e for e in _evenements(racine, CategorieJournal.DEMARRAGE_FIN_EXECUTIONS)
                if e.get("fonctionnalite") == nom
                and e["donnees"].get("phase") == "demarrage"
                and e["donnees"].get("etape") == "analysis"
            ]
            assert len(demarrages) == 2  # première tentative en échec, seconde conclue (§8.3)
            recettes = [
                e for e in _evenements(racine, CategorieJournal.RESULTATS_RECETTES)
                if e.get("fonctionnalite") == nom and e["donnees"].get("etape") == "analysis"
            ]
            assert [r["donnees"]["succes"] for r in recettes] == [False, True]  # panne → succès
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())
