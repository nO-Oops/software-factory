"""Jalon E10.6 — reprise par position (§8) sur le serveur Temporal réel de dev (C1).

Table du §8.4 cellule par cellule, avec injection de pannes comme l'exige le jalon :
échec fonctionnel → ``blocked`` + chaîne de reprise complète (canal de détection §8.4 :
événement de journal → passe 6 du scanner → intention ``REPRISE_BLOQUEE`` → lanceur
TOCTOU → signal/redémarrage défensif), boucle de correction obligatoire (§3.3/§7.2 —
une suite rouge passe en ``correction`` **sans porte humaine**), circuit de reprise de
``delivery`` (§8.4/D17 — la reprise regagne ``delivery``, l'approbation mène à
``completed``), refus en ``test`` → ``blocked`` (§7.3 — arbitrage documenté contre la
lecture littérale de la table), remplacement des livrables + conservation du journal
(§8.3), absence de comptateur métier (§8.2 — deux cycles complets dans une seule
exécution de workflow), blocage global jusqu'à complétion (§5.3/§8.4 — séquentialité
de la fonctionnalité jadis bloquée).

Conteneur ``temporal`` (podman) — marqueur ``temporal``, saut propre si le serveur est
injoignable. Même pattern que ``test_temporal_integration.py`` (E10.5)."""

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
from temporalio.client import Client

from orchestrator.config import CONFIG_ENV_VAR, Settings, load_settings, resoudre_workflow
from orchestrator.executors.contrat import NATURE_FONCTIONNELLE, ResultatExecution
from orchestrator.executors.factice import LIVRABLE_MARQUEUR, ExecuteurFactice
from orchestrator.features.contract import FeatureYaml, decharger, serialiser
from orchestrator.features.mouvements import FonctionnaliteIntrouvableError, localiser
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal
from orchestrator.scanner.balayage import balayer_si_libre
from orchestrator.scanner.intentions import Intention, NatureIntention
from orchestrator.workflows import activites
from orchestrator.workflows.lancement import LanceurTemporalReel, boucle_lancement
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


# -- Aides (même pattern que test_temporal_integration.py — E10.5) ----------------------


def _ecrire_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    racine: Path,
    *,
    humains: tuple[Position, ...] = (),
    mixtes: tuple[Position, ...] = (),
) -> None:
    """Configuration temporaire — tout ``automatique`` sauf ``humains``/``mixtes`` ;
    l'ancre de ``delivery`` reste humaine (§7.4/D30 — jamais supprimable). Recipes au
    format D42 ``<bundle>@<libellé>`` ; projet inscrit au registre (D44)."""
    modes = {str(etape): {"mode": "automatique"} for etape in ETAPES_EXECUTION}
    for etape in mixtes:
        modes[str(etape)] = {"mode": "mixte"}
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


def _autorisation_deblocage(racine: Path, nom: str) -> None:
    """§8.4 canal de détection — l'autorisation humaine est enregistrée comme
    événement de journal (D16 : sans identité d'acteur). L'interface qui l'écrit est
    E10.8/E10.10 ; ici on la simule pour exercer la chaîne complète (passe 6 →
    intention → lanceur)."""
    EcrivainJournal(racine).consigner(
        CategorieJournal.DECISIONS_HUMAINES, nom, autorisation="deblocage"
    )


def _tick(racine: Path) -> list[Intention]:
    """Un tick du scanner (D40 single-flight) — les intentions émises (§6.2)."""
    reglages = load_settings()
    workflow_resolu = resoudre_workflow(reglages.factory, "demo")
    rapport = balayer_si_libre(
        racine, "demo", workflow_resolu, tick_id=f"tick-e106-{uuid.uuid4().hex[:8]}"
    )
    assert rapport is not None  # single-flight — pas de scanner concurrent en test
    return list(rapport.intentions)


async def _un_cycle(client: Client) -> None:
    """Un cycle du lanceur (D12) — l'événement d'arrêt est posé à la première lecture
    de configuration (§8.5). Le worker est porté par le scénario : les activités ont
    besoin d'un poller pendant toute la durée des assertions."""
    arreter = asyncio.Event()

    def obtenir_reglages() -> Settings:
        arreter.set()  # un seul cycle — arrêt gracieux §8.5
        return load_settings()

    await boucle_lancement(obtenir_reglages, arreter, LanceurTemporalReel(client))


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


def _validation_pour(racine: Path, nom: str, etape: Position) -> bool:
    """Vrai dès qu'une validation déterministe a été consignée pour l'étape donnée."""
    return any(
        e["donnees"].get("etape") == etape.value for e in _validations(racine, nom)
    )


def _nb_validations(racine: Path, nom: str, etape: Position) -> int:
    return len(
        [e for e in _validations(racine, nom) if e["donnees"].get("etape") == etape.value]
    )


def _deplacements(racine: Path, nom: str) -> list[tuple[str, str]]:
    """Séquence exacte des mouvements consignés (D24 — journal d'abord : l'événement
    précède le rename, le poll sur le journal est donc sans condition de course).

    Les constats « déplacement manuel » (§11.1/D31 — payload ``constat`` sans
    source/cible) partagent la catégorie : écartés, seuls les mouvements réels comptent."""
    return [
        (e["donnees"]["source"], e["donnees"]["cible"])
        for e in _evenements(racine, CategorieJournal.DEPLACEMENTS_DOSSIERS)
        if e.get("fonctionnalite") == nom and "source" in e["donnees"]
    ]


def _position(racine: Path, nom: str) -> Position | None:
    try:
        position, _ = localiser(racine, nom)
    except FonctionnaliteIntrouvableError:
        return None  # dossier absent — condition de poll en cours d'atteinte
    return position


def _contrat_bloque(racine: Path, nom: str) -> FeatureYaml:
    return decharger(
        (racine / "states" / "blocked" / nom / "feature.yaml").read_text(encoding="utf-8")
    )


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


async def _decision(
    client: Any, identifiant: str, signal_name: str, *, motif: str | None = None
) -> None:
    """Signale une décision humaine avec le ``gate_id`` de la porte ouverte (D52)."""
    handle = client.get_workflow_handle(identifiant)
    porte = await _attendre_porte(handle)
    payload: dict[str, str] = {"gate_id": porte["id"]}
    if motif is not None:
        payload["motif"] = motif
    await handle.signal(signal_name, payload)


class _ExecuteurEchecCible:
    """Exécuteur factice déterministe — échecs **fonctionnels** ciblés (§8.1) et
    livrables versionnés (§8.3).

    ``cibles`` : position → nombre d'échecs fonctionnels à injecter dans cette étape.
    Au-delà du quota (et pour les autres étapes), délègue à ``ExecuteurFactice`` ;
    le succès sur une étape cible écrit un livrable versionné (``v1``, ``v2``, …) —
    le remplacement §8.3 est ainsi observable sur le serveur réel."""

    nom = "factice-echec-cible"  # identité D38 — comme le factice, sans version Goose

    def __init__(self, cibles: dict[str, int]) -> None:
        self._restants = dict(cibles)
        self._factice = ExecuteurFactice()
        self._dossier: Path | None = None
        self._succes_cible = 0

    def lancer(
        self,
        reference: str,
        dossier_fonctionnalite: Path,
        parametres: dict[str, str],
        sur_metadonnees: Any = None,
    ) -> str:
        self._dossier = dossier_fonctionnalite  # la position se lit au chemin du dossier
        return self._factice.lancer(
            reference, dossier_fonctionnalite, parametres, sur_metadonnees
        )

    def surveiller(self, handle: str) -> ResultatExecution:
        dossier = self._dossier
        if dossier is not None and dossier.parent.name in self._restants:
            position = dossier.parent.name
            if self._restants[position] > 0:
                self._restants[position] -= 1
                return ResultatExecution(
                    succes=False,
                    nature=NATURE_FONCTIONNELLE,  # §8.1 — échec fonctionnel (pas technique)
                    motif="échec fonctionnel injecté (test E10.6)",
                )
            self._succes_cible += 1
            # §8.3 — le nouveau livrable remplace le précédent (même chemin, pas de
            # versionnage actif) ; les journaux d'exécution restent conservés (§12).
            (dossier / LIVRABLE_MARQUEUR).write_text(
                f"# Livrable v{self._succes_cible}\n", encoding="utf-8"
            )
            return ResultatExecution(succes=True)
        return self._factice.surveiller(handle)

    def arreter(self, handle: str) -> None:
        self._factice.arreter(handle)


# -- Cellule `analysis` — échec fonctionnel + chaîne de reprise complète -----------------


def test_echec_fonctionnel_analysis_bloque_puis_reprise_chaine_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    # §8.4 cellule `analysis` + canal de détection complet (§8.4) : échec fonctionnel
    # → ``blocked`` (position pré-blocage D21) → autorisation de l'interface → passe 6
    # du scanner → intention ``REPRISE_BLOQUEE`` → lanceur (TOCTOU + journal « Reprises »
    # §8.4) → signal de reprise → retour en ``analysis`` + rejeu complet de l'étape
    # (§8.3) → chaîne jusqu'à ``completed`` (D17).
    racine, nom = projet
    _deposer(racine, nom)
    monkeypatch.setattr(activites, "EXECUTEUR", _ExecuteurEchecCible({"analysis": 1}))

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        try:
            async with construire_worker(client):  # worker vivant pour tout le scénario
                assert NatureIntention.ELECTION in [i.kind for i in _tick(racine)]
                await _un_cycle(client)  # cycle 1 — élection (mouvement synchrone §5.1)
                # §7.2 — analysis rouge : le routage précède la porte humaine, aucune
                # relance automatique → blocked avec position pré-blocage (§8.4/D21).
                await _attendre(lambda: (racine / "states" / "blocked" / nom).is_dir())
                contrat = _contrat_bloque(racine, nom)
                assert contrat.position_pre_blocage is Position.ANALYSIS  # D21 — avant mouvement
                assert contrat.raison_blocage and "§8.4" in contrat.raison_blocage
                assert ("ready", "analysis") in _deplacements(racine, nom)  # élection synchrone
                assert ("analysis", "blocked") in _deplacements(racine, nom)  # mouvement D21
                # Canal de détection — autorisation de l'interface (simulée ; E10.8/E10.10).
                _autorisation_deblocage(racine, nom)
                assert NatureIntention.REPRISE_BLOQUEE in [i.kind for i in _tick(racine)]
                await _un_cycle(client)  # cycle 2 — signal de reprise (workflow ouvert)
                # §8.4 traçabilité + retour vers la position consignée, rejeu complet
                # (§8.3) — condition sur le journal (D24, sans course : `analysis/` est
                # transitoire sous le factice instantané).
                await _attendre(lambda: ("blocked", "analysis") in _deplacements(racine, nom))
                reprises = _evenements(racine, CategorieJournal.REPRISES)
                assert len(reprises) == 1 and reprises[0]["donnees"]["nature"] == "deblocage"
                # La chaîne reprend — porte de delivery (ancre humaine D30), puis approbation.
                await _attendre(lambda: _validation_pour(racine, nom, Position.DELIVERY))
                await _decision(client, identifiant, "approbation")
                await _attendre(lambda: (racine / "states" / "completed" / nom).is_dir())
                assert await client.get_workflow_handle(identifiant).result() == "completed"  # D17
                recettes = [
                    e["donnees"]["succes"]
                    for e in _evenements(racine, CategorieJournal.RESULTATS_RECETTES)
                    if e["donnees"].get("etape") == "analysis"
                ]
                assert recettes == [False, True]  # rejeu de l'étape — journaux conservés (§8.3)
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- Cellule `test` — boucle de correction obligatoire, sans porte humaine (§3.3/§7.2) --


def test_boucle_correction_obligatoire_sans_porte_humaine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    # §3.3/§7.2 — suite rouge en ``test`` (mode mixte, matrice par défaut) : l'échec
    # fonctionnel passe en ``correction`` **sans porte humaine** (« mixte : contrôles
    # automatiques précèdent l'approbation humaine » — le routage précède la porte) ;
    # après correction, retour obligatoire en ``test`` ; aucun chemin direct test →
    # delivery tant que la suite est rouge. Sur suite verte, la porte mixte s'ouvre
    # (§7.2 — contrôles automatiques puis approbation humaine). Séquence exacte
    # vérifiée jusqu'à completed.
    racine, nom = projet
    _ecrire_configuration(tmp_path, monkeypatch, racine, mixtes=(Position.TEST,))
    _deposer(racine, nom)
    monkeypatch.setattr(activites, "EXECUTEUR", _ExecuteurEchecCible({"test": 1}))

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        try:
            async with construire_worker(client):
                assert NatureIntention.ELECTION in [i.kind for i in _tick(racine)]
                await _un_cycle(client)
                # Suite rouge → correction (chemin désigné §3.3 — ni blocked, ni porte).
                await _attendre(lambda: ("test", "correction") in _deplacements(racine, nom))
                # Correction conclue → retour obligatoire en test (§3.3 — jamais delivery).
                await _attendre(lambda: ("correction", "test") in _deplacements(racine, nom))
                # Second passage en test (suite verte) — porte mixte (§7.2 : contrôles
                # automatiques **précèdent** l'approbation humaine ; sur résultat valide la
                # porte s'ouvre). Approbation en test, puis ancre humaine de delivery.
                await _attendre(lambda: _nb_validations(racine, nom, Position.TEST) >= 2)
                await _decision(client, identifiant, "approbation")
                await _attendre(lambda: _validation_pour(racine, nom, Position.DELIVERY))
                await _decision(client, identifiant, "approbation")
                await _attendre(lambda: (racine / "states" / "completed" / nom).is_dir())
                assert await client.get_workflow_handle(identifiant).result() == "completed"
                # Séquence exacte — boucle une seule fois, retour obligatoire respecté.
                assert _deplacements(racine, nom) == [
                    ("ready", "analysis"),  # élection (mouvement synchrone §5.1)
                    ("analysis", "specifications"),  # chaîne nominale (§3.2)
                    ("specifications", "architecture"),
                    ("architecture", "development"),
                    ("development", "test"),
                    ("test", "correction"),  # §3.3 — chemin désigné (sans porte humaine)
                    ("correction", "test"),  # §3.3 — retour obligatoire en test
                    ("test", "delivery"),  # seulement après la suite verte
                    ("delivery", "completed"),  # D17 — le mouvement précède la clôture
                ]
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- Cellule `correction` — échec fonctionnel → blocked, puis reprise obligatoire ------


def test_echec_fonctionnel_correction_bloque_puis_reprise_obligatoire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    # §8.4 cellule `correction` : échec fonctionnel en correction → ``blocked`` (pas
    # de boucle vers test — « aucune relance automatique d'une étape en échec
    # fonctionnel ») ; reprise autorisée → retour en ``correction``, rejeu de l'étape,
    # puis retour OBLIGATOIRE en ``test`` (§3.3). Position pré-blocage = correction (D21).
    racine, nom = projet
    _deposer(racine, nom)
    monkeypatch.setattr(
        activites, "EXECUTEUR", _ExecuteurEchecCible({"test": 1, "correction": 1})
    )

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        try:
            async with construire_worker(client):
                assert NatureIntention.ELECTION in [i.kind for i in _tick(racine)]
                await _un_cycle(client)
                # Suite rouge → correction ; rouge en correction (§8.4 hors test) → blocked.
                await _attendre(lambda: (racine / "states" / "blocked" / nom).is_dir())
                contrat = _contrat_bloque(racine, nom)
                assert contrat.position_pre_blocage is Position.CORRECTION  # D21 — ligne de table
                assert ("test", "correction") in _deplacements(racine, nom)  # §3.3 d'abord
                # §8.4 — pas de boucle correction → test sans autorisation humaine.
                assert ("correction", "blocked") in _deplacements(racine, nom)
                # Autorisation → passe 6 → intention → lanceur (signal — workflow ouvert).
                _autorisation_deblocage(racine, nom)
                assert NatureIntention.REPRISE_BLOQUEE in [i.kind for i in _tick(racine)]
                await _un_cycle(client)
                # Retour en correction, rejeu (vert), puis retour obligatoire en test (§3.3).
                await _attendre(lambda: ("correction", "test") in _deplacements(racine, nom))
                await _attendre(lambda: _validation_pour(racine, nom, Position.DELIVERY))
                await _decision(client, identifiant, "approbation")
                await _attendre(lambda: (racine / "states" / "completed" / nom).is_dir())
                assert await client.get_workflow_handle(identifiant).result() == "completed"
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- Cellule `delivery` — circuit de reprise : l'approbation mène à completed (D17) -----


def test_circuit_reprise_delivery_approbation_puis_completed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    # §8.4 cellule `delivery` : refus humain à la porte de delivery → ``blocked``
    # (position pré-blocage = delivery) ; reprise autorisée → retour en ``delivery``,
    # le circuit d'approbation reprend (pas completed directement — colonne 2 de la
    # table) ; approbation → ``MoveFolder(completed)`` précède la clôture (D17/§7.4).
    racine, nom = projet  # config défaut : tout automatique sauf delivery (ancre humaine)
    _deposer(racine, nom)

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        try:
            async with construire_worker(client):
                assert NatureIntention.ELECTION in [i.kind for i in _tick(racine)]
                await _un_cycle(client)
                # Chaîne jusqu'à la porte de delivery (ancre humaine D30), puis refus (§7.3).
                await _attendre(lambda: _validation_pour(racine, nom, Position.DELIVERY))
                await _decision(client, identifiant, "refus", motif="refus humain (§7.3)")
                await _attendre(lambda: (racine / "states" / "blocked" / nom).is_dir())
                contrat = _contrat_bloque(racine, nom)
                assert contrat.position_pre_blocage is Position.DELIVERY  # ligne de table delivery
                # Autorisation → reprise : retour en DELIVERY — le circuit reprend.
                _autorisation_deblocage(racine, nom)
                assert NatureIntention.REPRISE_BLOQUEE in [i.kind for i in _tick(racine)]
                await _un_cycle(client)
                await _attendre(lambda: (racine / "states" / "delivery" / nom).is_dir())
                assert ("blocked", "delivery") in _deplacements(racine, nom)  # D21 — inverse
                # La porte rouvre — approbation → completed (D17 : le mouvement précède).
                await _decision(client, identifiant, "approbation")
                await _attendre(lambda: (racine / "states" / "completed" / nom).is_dir())
                assert await client.get_workflow_handle(identifiant).result() == "completed"
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- Cellule `test` (refus) — arbitrage §7.3 + remplacement des livrables (§8.3) --------


def test_refus_en_test_bloque_arbitrage_73_et_livrables_remplaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    # §8.4 cellule `test` — arbitrage documenté : le refus humain à la porte de test
    # conduit à ``blocked`` (§7.3 universel + §8.4 « nature des interruptions » : le
    # refus conduit au mouvement vers blocked ; le chemin désigné correction de la
    # table concerne l'échec fonctionnel — « aucune reprise automatique » §7.3).
    # Reprise → retour en ``test`` (position pré-blocage — colonne 2 de la table).
    # §8.3 : les nouveaux livrables remplacent les précédents (même chemin, pas de
    # versionnage actif) ; les journaux d'exécution restent conservés.
    racine, nom = projet
    _ecrire_configuration(tmp_path, monkeypatch, racine, mixtes=(Position.TEST,))  # porte en test
    _deposer(racine, nom)
    monkeypatch.setattr(activites, "EXECUTEUR", _ExecuteurEchecCible({"test": 0}))
    # ^ zéro échec : la Recipe de test réussit — livrable versionné (v1, puis v2).

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        livrable = racine / "states" / "test" / nom / LIVRABLE_MARQUEUR
        try:
            async with construire_worker(client):
                assert NatureIntention.ELECTION in [i.kind for i in _tick(racine)]
                await _un_cycle(client)
                # Suite verte en test (porte mixte — §7.2 : contrôles précèdent l'approbation).
                await _attendre(lambda: _validation_pour(racine, nom, Position.TEST))
                assert livrable.read_text(encoding="utf-8") == "# Livrable v1\n"  # v1 initial
                await _decision(client, identifiant, "refus", motif="refus humain (§7.3)")  # §7.3
                await _attendre(lambda: (racine / "states" / "blocked" / nom).is_dir())
                contrat = _contrat_bloque(racine, nom)
                # Arbitrage §7.3 — la position consignée est test, pas correction.
                assert contrat.position_pre_blocage is Position.TEST
                # Reprise autorisée → retour en test (colonne 2), rejeu de l'étape.
                _autorisation_deblocage(racine, nom)
                assert NatureIntention.REPRISE_BLOQUEE in [i.kind for i in _tick(racine)]
                await _un_cycle(client)
                # §8.3 — nouveau livrable remplace le précédent (v2 au même chemin).
                await _attendre(lambda: _nb_validations(racine, nom, Position.TEST) >= 2)
                assert livrable.read_text(encoding="utf-8") == "# Livrable v2\n"  # remplacé
                assert _nb_validations(racine, nom, Position.TEST) == 2  # journaux conservés (§8.3)
                # La porte rouvre — approbation → delivery (ancre humaine), puis completed.
                await _decision(client, identifiant, "approbation")  # porte
                await _attendre(lambda: _validation_pour(racine, nom, Position.DELIVERY))
                await _decision(client, identifiant, "approbation")  # ancre
                await _attendre(lambda: (racine / "states" / "completed" / nom).is_dir())
                assert await client.get_workflow_handle(identifiant).result() == "completed"
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- §8.2 — absence de comptateur : deux cycles complets dans une seule exécution --------


def test_absence_de_comptateur_deux_cycles_echec_bloque_reprise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    # §8.2 — aucun comptateur métier de tentatives : deux cycles complets échec →
    # blocked → reprise dans une seule exécution de workflow (signaux réutilisés ;
    # D21 — tout signal antérieur au blocage est périmé), puis chaîne jusqu'à
    # ``completed``. La borne n'est pas un compteur mais l'autorisation humaine à
    # chaque cycle (§8.4 — sortie unique sous autorisation explicite).
    racine, nom = projet
    _deposer(racine, nom)
    monkeypatch.setattr(activites, "EXECUTEUR", _ExecuteurEchecCible({"analysis": 2}))

    async def scenario() -> None:
        client = await construire_client()
        identifiant = f"demo::{nom}"
        try:
            async with construire_worker(client):
                assert NatureIntention.ELECTION in [i.kind for i in _tick(racine)]
                await _un_cycle(client)  # cycle 1 — élection ; analysis rouge → blocked (#1)
                await _attendre(lambda: (racine / "states" / "blocked" / nom).is_dir())
                # Autorisation 1 → reprise → rejeu… encore rouge (second échec injecté).
                _autorisation_deblocage(racine, nom)
                assert NatureIntention.REPRISE_BLOQUEE in [i.kind for i in _tick(racine)]
                await _un_cycle(client)  # cycle 2 — signal de reprise (workflow ouvert)
                await _attendre(
                    lambda: _deplacements(racine, nom).count(("analysis", "blocked")) >= 2
                )
                # D21 — la péremption des signaux précède le mouvement vers blocked
                # (``_bloquer_et_attendre``) : le signal du second cycle, émis après ce
                # mouvement, ne peut plus être avalé par la fenêtre d'entrée dans l'attente.
                # Autorisation 2 → reprise → rejeu vert (quota épuisé).
                _autorisation_deblocage(racine, nom)
                assert NatureIntention.REPRISE_BLOQUEE in [i.kind for i in _tick(racine)]
                await _un_cycle(client)  # cycle 3 — second signal de reprise (même workflow)
                await _attendre(lambda: _validation_pour(racine, nom, Position.DELIVERY))
                await _decision(client, identifiant, "approbation")
                await _attendre(lambda: (racine / "states" / "completed" / nom).is_dir())
                assert await client.get_workflow_handle(identifiant).result() == "completed"
                # Séquence exacte — deux cycles complets, aucun comptateur nulle part (§8.2).
                assert _deplacements(racine, nom) == [
                    ("ready", "analysis"),  # élection (mouvement synchrone §5.1)
                    ("analysis", "blocked"),  # cycle 1 — analysis rouge (§8.4)
                    ("blocked", "analysis"),  # reprise 1 (mouvement inverse D21)
                    ("analysis", "blocked"),  # cycle 2 — toujours rouge (pas de compteur §8.2)
                    ("blocked", "analysis"),  # reprise 2 (mouvement inverse D21)
                    ("analysis", "specifications"),  # rejeu vert — la chaîne reprend (§3.2)
                    ("specifications", "architecture"),
                    ("architecture", "development"),
                    ("development", "test"),
                    ("test", "delivery"),  # suite verte (§3.3)
                    ("delivery", "completed"),  # D17 — le mouvement précède la clôture
                ]
        finally:
            with contextlib.suppress(Exception):  # hygiène serveur — jamais bloquant
                await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())


# -- §5.3/§8.4 — blocage global : la file du projet ne reprend qu'après complétion ------


def test_blocage_global_jusqu_a_completion_puis_election(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, projet: tuple[Path, str]
) -> None:
    # §5.3/§8.4 « blocage global » — une fonctionnalité en ``blocked`` arrête le projet
    # (aucune élection) ; la reprise autorisée mène à ``completed`` ; ce n'est qu'alors
    # que la file du projet reprend : « la séquentialité (§5.1) s'applique à la
    # fonctionnalité jadis bloquée jusqu'à son arrivée dans completed ». Voie du
    # redémarrage défensif (aucun workflow ouvert — historique perdu, §8.4).
    racine, nom_f = projet  # f — bloquée à la main (position pré-blocage analysis)
    nom_g = f"g-{uuid.uuid4().hex[:8]}"  # g — attend en ready
    dossier_f = racine / "states" / "blocked" / nom_f
    dossier_f.mkdir()
    (dossier_f / "feature.yaml").write_text(
        serialiser(
            FeatureYaml(
                description="d",
                criteres_acceptation=["c"],
                position_pre_blocage=Position.ANALYSIS,
            )
        ),
        encoding="utf-8",
    )
    _deposer(racine, nom_g)  # g en ready — admissible (§4.2)
    _autorisation_deblocage(racine, nom_f)  # reprise autorisée pour f

    async def scenario() -> None:
        client = await construire_client()
        identifiant_f = f"demo::{nom_f}"
        identifiant_g = f"demo::{nom_g}"
        try:
            async with construire_worker(client):
                # Tick 1 — REPRISE_BLOQUEE pour f ; aucune élection pour g (§5.3).
                intentions = _tick(racine)
                assert any(
                    i.kind is NatureIntention.REPRISE_BLOQUEE and i.feature == nom_f
                    for i in intentions
                )
                assert not any(i.kind is NatureIntention.ELECTION for i in intentions)  # §5.3
                # Cycle 1 — redémarrage défensif de f (aucun workflow ouvert).
                await _un_cycle(client)
                await _attendre(lambda: _validation_pour(racine, nom_f, Position.DELIVERY))
                await _decision(client, identifiant_f, "approbation")
                await _attendre(lambda: (racine / "states" / "completed" / nom_f).is_dir())
                # Projet libéré — le tick 2 élit g (§5.1 : seulement après f completed).
                intentions = _tick(racine)
                assert any(
                    i.kind is NatureIntention.ELECTION and i.feature == nom_g for i in intentions
                )
                await _un_cycle(client)  # cycle 2 — élection de g (mouvement synchrone §5.1)
                # Condition sur le journal (D24 — sans course : `analysis/` transitoire).
                await _attendre(lambda: ("ready", "analysis") in _deplacements(racine, nom_g))
                assert ("blocked", "analysis") in _deplacements(racine, nom_f)  # sortie D21
        finally:
            for identifiant in (identifiant_f, identifiant_g):  # hygiène — jamais bloquant
                with contextlib.suppress(Exception):
                    await client.get_workflow_handle(identifiant).terminate()

    asyncio.run(scenario())
