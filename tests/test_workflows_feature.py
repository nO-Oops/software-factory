"""``FeatureWorkflow`` sans serveur Temporal — Tier 1 déterministe.

Couverture cumulée :
- D48/ADR-048 — défense en profondeur : un succès sans successeur effectif ne lève
  plus d'``ApplicationError`` non rejouable — routage ``blocked`` + attente durable ;
- D49/ADR-049 — ``test`` non concluant sans ``correction`` : ``blocked`` + reprise ;
- D50/ADR-050 — le contexte épinglé retourné par ``run_recipe`` est transmis verbatim ;
- D52/ADR-052 — portes humaines identifiées ``<étape>#<run_id>``, décisions orphelines
  rejetées et consignées ;
- D53/ADR-053 — arrêt effectif (§8.5) : ``run_recipe`` est lancé par
  ``workflow.start_activity`` (heartbeat + ``WAIT_CANCELLATION_COMPLETED``), annulé sur
  signal ``arret``, confirmation attendue avant le rejeu unique de l'étape ;
- D55/ADR-055 — reprise d'une étape désactivée (§3.6/D21) : sortie de ``blocked``
  refusée par la primitive si l'étape pré-blocage n'est pas active, dossier maintenu
  en ``blocked``, motif consigné, attente d'une nouvelle autorisation ;
- D56/ADR-056 — intention de désactivation périmée (P0-04) : notification relue à la
  fin de la Recipe (``etapes_activees`` du résultat) ; étape réactivée → aucun blocage
  (trace « intention périmée ») ; étape toujours désactivée → ``blocked`` D21 ; seule
  la dernière configuration effective compte ;
- D58/ADR-058 — commandes humaines durables (P1-09) : les signaux ``approbation`` /
  ``refus`` portent un ``decision_id`` ; un signal au même ``decision_id`` rejoué par
  la réconciliation est ignoré sans second rejet (idempotence de la livraison) ;
- D59/ADR-059 — annulation traitée dès la fin de la Recipe (P1-10) : avant validation,
  routage, porte ouverte et tout mouvement intermédiaire, quel que soit le mode.

Test Tier 1 sans serveur Temporal : ``workflow.execute_activity``,
``workflow.start_activity`` et ``workflow.wait_condition`` sont simulés —
``FeatureWorkflow.run`` est une fonction ordinaire hors contexte de workflow.
"""

from __future__ import annotations

import asyncio
import inspect
from datetime import timedelta
from typing import Any

import pytest
from temporalio import workflow as workflow_module
from temporalio.exceptions import ApplicationError

from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.workflows import feature as module_feature
from orchestrator.workflows.activites import TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE
from orchestrator.workflows.feature import FeatureWorkflow
from orchestrator.workflows.taches import DonneesLancement


class _ArretTest(Exception):
    """Sentinel — interrompt la boucle après la reprise simulée."""


_CONTEXTE: dict[str, Any] = {
    "etape": "analysis",
    "recipe_reference": "demo@v1",
    "mode": "automatique",
}


class _HandleRecipe:
    """Handle d'activité ``run_recipe`` factice (``workflow.start_activity``).

    ``terminee=False`` simule une Recipe encore en cours (non ``done()`` jusqu'à
    ``cancel()``) ; ``effet`` est une coroutine exécutée à l'``await`` du handle."""
    def __init__(
        self,
        resultat: Any = None,
        *,
        terminee: bool = True,
        effet: Any = None,
    ) -> None:
        self._resultat = resultat
        self._terminee = terminee
        self._effet = effet
        self._annulee = False

    @property
    def annulee(self) -> bool:
        return self._annulee

    def done(self) -> bool:
        return self._terminee or self._annulee

    def cancel(self) -> None:
        self._annulee = True

    def __await__(self) -> Any:
        async def _attendre() -> Any:
            if self._annulee:
                raise asyncio.CancelledError
            if self._effet is not None:
                return await self._effet()
            return self._resultat

        return _attendre().__await__()


def _installer_faux(
    monkeypatch: pytest.MonkeyPatch,
    repondre: Any,
    appels: list[tuple[str, tuple[Any, ...]]],
) -> None:
    """Installe les faux ``execute_activity`` et ``start_activity``.

    ``repondre(nom, args)`` retourne un résultat, un handle (``_HandleRecipe``) ou une
    coroutine (exécutée à l'``await`` du handle pour ``run_recipe``)."""

    async def faux_execute_activity(
        fonction: Any, args: list[Any] | None = None, **_kwargs: Any
    ) -> Any:
        nom = getattr(fonction, "__name__", str(fonction))
        appels.append((nom, tuple(args or ())))
        reponse = repondre(nom, args)
        if inspect.isawaitable(reponse):
            return await reponse
        return reponse

    def faux_start_activity(
        fonction: Any, arg: Any = None, *, args: list[Any] | None = None, **recus: Any
    ) -> _HandleRecipe:
        nom = getattr(fonction, "__name__", str(fonction))
        appels.append((nom, tuple(args or ())))
        reponse = repondre(nom, args, recus)
        if isinstance(reponse, _HandleRecipe):
            return reponse
        if inspect.isawaitable(reponse):

            async def _effet() -> Any:
                return await reponse

            return _HandleRecipe(effet=_effet)
        return _HandleRecipe(reponse)

    monkeypatch.setattr(module_feature.workflow, "execute_activity", faux_execute_activity)
    monkeypatch.setattr(module_feature.workflow, "start_activity", faux_start_activity)


def _gate_run(run_id: str = "r1") -> dict[str, Any]:
    return {
        "run_id": run_id,
        "succes": True,
        "nature": None,
        "motif": None,
        "contexte": _CONTEXTE,
    }


def _validation_humaine(prochaine: str | None = "development") -> dict[str, Any]:
    return {
        "mode": "humain",
        "deterministe_valide": True,
        "prochaine_etape": prochaine,
        "criteres": [],
    }


# -- D48/D49/D50 — routage et défense en profondeur -------------------------------


def test_succes_sans_successeur_effectif_bloque_puis_reprend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    appels: list[tuple[str, tuple[Any, ...]]] = []
    compteur = {"run_recipe": 0}
    workflow_en_cours: dict[str, FeatureWorkflow] = {}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "analysis", "cible": (args or [None, None, None])[2]}
        if nom == "run_recipe":
            compteur["run_recipe"] += 1
            if compteur["run_recipe"] > 1:  # après la reprise simulée — fin du test
                raise _ArretTest
            return _gate_run("r")
        if nom == "validate_step":
            # Succès déterministe sans successeur effectif — cas impossible après
            # validation D48, simulé ici en défense en profondeur.
            return {
                "mode": "automatique",
                "deterministe_valide": True,
                "prochaine_etape": None,
                "criteres": [],
            }
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():  # attente de la Recipe déjà résolue (handle terminé)
            return
        # Simule l'autorisation humaine de reprise arrivée pendant l'attente durable.
        workflow_en_cours["wf"]._reprise = "reprise-test"
        assert predicate()  # la condition attendue est bien celle de la reprise

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)

    instance = FeatureWorkflow()
    workflow_en_cours["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )

    with pytest.raises(_ArretTest):  # jamais ApplicationError non rejouable
        asyncio.run(instance.run(entree))

    deplacements = [args for nom, args in appels if nom == "move_folder"]
    # Phase 1 : ready → analysis ; puis blockage tracé ; puis reprise vers analysis.
    assert [args[2] for args in deplacements] == ["analysis", "blocked", "analysis"]
    assert "graphe sans successeur effectif" in str(deplacements[1][3])
    assert [nom for nom, _ in appels].count("validate_step") == 1
    # D50/ADR-050 — le contexte épinglé retourné par run_recipe est transmis verbatim.
    (args_validation,) = [args for nom, args in appels if nom == "validate_step"]
    assert args_validation[4] == _CONTEXTE


def test_test_non_concluant_sans_correction_bloque_puis_reprend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D49/ADR-049 — en ``test`` sans ``correction`` activée, un verdict non concluant
    (``prochaine_etape = None``) suit l'échec fonctionnel §8.4 : ``blocked`` + reprise."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    compteur = {"run_recipe": 0}
    workflow_en_cours: dict[str, FeatureWorkflow] = {}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "test", "cible": (args or [None, None, None])[2]}
        if nom == "run_recipe":
            compteur["run_recipe"] += 1
            if compteur["run_recipe"] > 1:
                raise _ArretTest
            return {
                "run_id": "r",
                "succes": False,
                "nature": None,
                "motif": None,
                "contexte": _CONTEXTE,
            }
        if nom == "validate_step":
            return {
                "mode": "automatique",
                "deterministe_valide": False,
                "prochaine_etape": None,
                "criteres": [],
            }
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        workflow_en_cours["wf"]._reprise = "reprise-test"
        assert predicate()

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)

    instance = FeatureWorkflow()
    workflow_en_cours["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.TEST,
    )

    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    deplacements = [args for nom, args in appels if nom == "move_folder"]
    assert [args[2] for args in deplacements] == ["test", "blocked", "test"]
    assert "échec fonctionnel en « test »" in str(deplacements[1][3])


# -- D52/ADR-052 — portes humaines identifiées par étape et run ----------------------


def test_approbation_pendant_run_recipe_ne_satisfait_pas_la_porte_suivante(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P1-05 — une approbation orpheline (gate_id absent/ancien) reçue pendant une Recipe
    est sans effet, consignée rejetée ; seule la décision portant l'identité de la porte
    ouverte la consomme."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    etat = {"requete_pendant_recipe": "non-observé", "cles_requete": []}

    async def attente_porte(wf: FeatureWorkflow, predicate: Any) -> None:
        etat["cles_requete"].append(wf.porte_humaine())
        assert not predicate()  # la décision orpheline a été purgée avant l'attente
        assert wf._porte is not None
        assert wf._porte.id == "analysis#r1"
        await wf.approbation({"gate_id": "analysis#r0"})  # orpheline — ne satisfait pas
        await wf.approbation({"gate_id": wf._porte.id})  # décision de la porte ouverte
        assert predicate()

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":

            async def effet() -> dict[str, Any]:
                wf = wf_courant["wf"]
                etat["requete_pendant_recipe"] = wf.porte_humaine()  # None avant la porte
                if any(nom_ == "validate_step" for nom_, _ in appels):
                    await wf.approbation({"gate_id": "analysis#r0"})  # orpheline suivante
                    raise _ArretTest
                await wf.approbation({"gate_id": "analysis#r0"})  # pendant la Recipe
                etat["requete_pendant_recipe"] = wf.porte_humaine()
                return _gate_run("r1")

            return effet()
        if nom == "validate_step":
            return _validation_humaine("development")
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        await attente_porte(wf_courant["wf"], predicate)

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo", fonctionnalite="f", position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    assert etat["requete_pendant_recipe"] is None  # pas de porte pendant la Recipe
    assert etat["cles_requete"] and etat["cles_requete"][0]["id"] == "analysis#r1"
    deplacements = [args[2] for nom, args in appels if nom == "move_folder"]
    assert deplacements == ["analysis", "development"]  # la porte a bien été franchie
    rejets = [args[3] for nom, args in appels if nom == "journal_write"]
    assert rejets
    assert rejets[0]["decision"] == "approbation_rejetee"
    assert rejets[0]["gate_id"] == "analysis#r0"
    assert rejets[0]["porte_courante"] == "analysis#r1"


def test_deux_portes_successives_exigent_deux_gate_id_distincts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    portes_vues: list[str] = []

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        wf = wf_courant["wf"]
        if wf._porte is None:
            wf._reprise = "reprise-test"
            assert predicate()
            return
        assert wf._porte is not None
        portes_vues.append(wf._porte.id)
        assert not predicate()
        await wf.approbation({"gate_id": wf._porte.id})
        assert predicate()

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            wf = wf_courant["wf"]
            rang = sum(1 for n, _ in appels if n == "run_recipe")
            if rang == 2:
                # approbation de la porte précédente arrivée pendant la seconde Recipe
                async def effet() -> dict[str, Any]:
                    await wf.approbation({"gate_id": "analysis#r1"})
                    return _gate_run("r2")

                return effet()
            if rang == 1:
                return _gate_run("r1")
            raise _ArretTest
        if nom == "validate_step":
            if sum(1 for n, _ in appels if n == "validate_step") == 1:
                return _validation_humaine("specifications")
            return _validation_humaine("delivery")
        raise AssertionError(f"activité inattendue : {nom}")

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo", fonctionnalite="f", position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    assert portes_vues == ["analysis#r1", "specifications#r2"]  # deux portes distinctes
    deplacements = [args[2] for nom, args in appels if nom == "move_folder"]
    assert deplacements == ["analysis", "specifications", "delivery"]
    rejets = [args[3] for nom, args in appels if nom == "journal_write"]
    assert rejets and rejets[0]["gate_id"] == "analysis#r1"
    assert rejets[0]["porte_courante"] == "specifications#r2"


def test_refus_porte_correcte_bloque_puis_reprise_nouvelle_porte(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    portes_vues: list[str] = []
    etat = {"attentes": 0}

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        wf = wf_courant["wf"]
        if wf._porte is None:  # attente durable de reprise
            wf._reprise = "reprise-test"
            assert predicate()
            return
        assert wf._porte is not None
        portes_vues.append(wf._porte.id)
        etat["attentes"] += 1
        if etat["attentes"] == 1:
            await wf.refus({"gate_id": wf._porte.id, "motif": "résultat insuffisant"})
        else:
            assert not predicate()
            await wf.approbation({"gate_id": "analysis#r1"})  # ancienne porte — rejetée
            await wf.approbation({"gate_id": wf._porte.id})
        assert predicate()

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            if sum(1 for n, _ in appels if n == "run_recipe") == 1:
                return _gate_run("r1")
            if sum(1 for n, _ in appels if n == "run_recipe") == 2:
                return _gate_run("r2")
            raise _ArretTest
        if nom == "validate_step":
            return _validation_humaine("delivery")
        raise AssertionError(f"activité inattendue : {nom}")

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo", fonctionnalite="f", position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    assert portes_vues == ["analysis#r1", "analysis#r2"]  # nouveau run → nouvelle porte
    deplacements = [args[2] for nom, args in appels if nom == "move_folder"]
    # ready → analysis, puis refus → blocked, reprise → analysis, puis approbation → delivery
    assert deplacements == ["analysis", "blocked", "analysis", "delivery"]


def test_annulation_satisfait_attente_de_porte_sans_gate_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        wf = wf_courant["wf"]
        assert wf._porte is not None and wf._porte.id == "analysis#r1"
        wf._annulation = True  # ordre global — non lié à une porte (§4.5)
        assert predicate()

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            return _gate_run("r1")
        if nom == "validate_step":
            return _validation_humaine("delivery")
        raise AssertionError(f"activité inattendue : {nom}")

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo", fonctionnalite="f", position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    assert asyncio.run(instance.run(entree)) == "cancelled"
    deplacements = [args[2] for nom, args in appels if nom == "move_folder"]
    assert deplacements == ["analysis", "cancelled"]
    assert instance.porte_humaine() is None  # porte fermée après annulation


# -- D53/ADR-053 — arrêt effectif (§8.5) : canal d'annulation d'activité ----------------


def test_start_activity_configure_heartbeat_et_annulation_attendue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D53 — la Recipe est lancée par ``start_activity`` avec heartbeat (canal de
    livraison de l'annulation) et ``WAIT_CANCELLATION_COMPLETED`` (la confirmation de
    terminaison est attendue avant tout rejeu)."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    recus_start: dict[str, Any] = {}

    def repondre(nom: str, args: Any, recus: Any = None) -> Any:
        if recus is not None:
            recus_start.update(recus)
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "run_recipe":
            raise _ArretTest
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        assert predicate()  # handle factice déjà terminé

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
        borne_execution_s=1234,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(FeatureWorkflow().run(entree))

    assert recus_start["heartbeat_timeout"] == timedelta(seconds=10)
    assert (
        recus_start["cancellation_type"]
        == workflow_module.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED
    )
    assert recus_start["start_to_close_timeout"] == timedelta(seconds=1234)
    assert "retry_policy" in recus_start


def test_arret_pendant_recipe_annule_puis_rejoue_une_seule_fois(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D53 — un signal ``arret`` pendant la Recipe annule l'activité (le handle n'est
    pas terminé), attend la confirmation, puis rejoue l'étape exactement une fois : le
    signal est consommé (aucune relance en boucle)."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    handles: list[_HandleRecipe] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    etat = {"attente_recipe_observee": False}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "run_recipe":
            if len(handles) == 0:
                handle = _HandleRecipe(terminee=False)  # Recipe encore en cours
                handles.append(handle)
                return handle
            raise _ArretTest  # un seul rejeu — le test s'arrête sur le 2e lancement
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        wf = wf_courant["wf"]
        if predicate():
            return
        assert wf._porte is None
        etat["attente_recipe_observee"] = True
        await wf.arret({})  # signal d'arrêt §8.5 pendant la Recipe en cours
        assert predicate()

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo", fonctionnalite="f", position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    assert etat["attente_recipe_observee"] is True
    assert handles and handles[0].annulee is True  # annulation d'activité demandée
    assert [nom for nom, _ in appels].count("run_recipe") == 2  # un seul rejeu
    assert not [nom for nom, _ in appels if nom == "validate_step"]
    assert instance._arret is False  # signal consommé


def test_arret_arrive_avec_la_fin_de_recipe_rejoue_sans_annuler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D53 — le signal arrive alors que la Recipe vient de finir : aucune annulation,
    le signal est consommé et l'étape est rejouée une seule fois."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    handles: list[_HandleRecipe] = []
    wf_courant: dict[str, FeatureWorkflow] = {}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "run_recipe":
            if len(handles) == 0:

                async def effet() -> dict[str, Any]:
                    wf_courant["wf"]._arret = True  # signal reçu avec la fin de la Recipe
                    return _gate_run("r1")

                handle = _HandleRecipe(effet=effet)
                handles.append(handle)
                return handle
            raise _ArretTest
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        assert predicate()

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo", fonctionnalite="f", position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    assert handles and handles[0].annulee is False
    assert [nom for nom, _ in appels].count("run_recipe") == 2  # signal consommé
    assert not [nom for nom, _ in appels if nom == "validate_step"]


# -- D55/ADR-055 — reprise d'une étape désactivée (§3.6/D21, audit P0-03) ----------------


def _refus_reprise() -> ApplicationError:
    """Refus émis par l'activité ``move_folder`` quand l'étape pré-blocage est désactivée."""
    return ApplicationError(
        "reprise refusée — étape pré-blocage « analysis » désactivée dans la configuration "
        "effective — reprise non admise (§3.6, D21)",
        type=TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE,
        non_retryable=True,
    )


def test_redemarrage_blocked_etape_desactivee_reste_en_blocked_puis_reprise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P0-03 — au redémarrage depuis blocked, la sortie est refusée si l'étape
    pré-blocage est désactivée : dossier maintenu en blocked, motif consigné
    (« Refus et motifs »), attente d'une nouvelle autorisation — la reprise n'a lieu
    qu'à la tentative suivante, une fois l'étape active."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    etat = {"tentatives": 0}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            cible = (args or [None, None, None])[2]
            if cible == "analysis":
                etat["tentatives"] += 1
                if etat["tentatives"] == 1:
                    raise _refus_reprise()  # étape désactivée à la première tentative
            return {"source": "x", "cible": cible}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            raise _ArretTest
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        wf_courant["wf"]._reprise = "reprise-test"  # nouvelle autorisation humaine
        assert predicate()

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.BLOCKED,
        pre_blocage=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    assert etat["tentatives"] == 2  # refus puis reprise effective
    refus = [args for nom, args in appels if nom == "journal_write"]
    assert len(refus) == 1  # une seule tentative refusée — signal consommé
    assert refus[0][1] == "Refus et motifs"  # catégorie existante (§12/D31)
    assert refus[0][2] == "f"
    assert refus[0][3]["nature"] == "reprise_refusee"
    assert "désactivée" in refus[0][3]["motif"]  # motif clair
    assert refus[0][3]["etape_pre_blocage"] == "analysis"
    assert [nom for nom, _ in appels].count("run_recipe") == 1  # l'étape reprise a rejoué


def test_reprise_signalee_etape_desactivee_reste_en_blocked_puis_reprise_effective(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P0-03 — workflow déjà ouvert : une autorisation de reprise arrivée alors que
    l'étape pré-blocage est désactivée ne déplace pas le dossier ; il reste en blocked,
    le motif est consigné et l'attente reprend jusqu'à une autorisation effective."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    etat = {"tentatives": 0, "recipe": 0, "attentes": 0, "en_blocked": False}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            cible = (args or [None, None, None])[2]
            if cible == "blocked":
                etat["en_blocked"] = True
            elif cible == "analysis" and etat["en_blocked"]:  # tentative de reprise
                etat["tentatives"] += 1
                if etat["tentatives"] == 1:
                    raise _refus_reprise()
            return {"source": "x", "cible": cible}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            etat["recipe"] += 1
            if etat["recipe"] == 1:
                return {
                    "run_id": "r",
                    "succes": False,
                    "nature": None,
                    "motif": None,
                    "contexte": _CONTEXTE,
                }
            raise _ArretTest
        if nom == "validate_step":
            return {
                "mode": "automatique",
                "deterministe_valide": False,
                "prochaine_etape": None,
                "criteres": [],
            }
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return  # attente de Recipe déjà satisfaite
        etat["attentes"] += 1
        wf_courant["wf"]._reprise = f"reprise-{etat['attentes']}"
        assert predicate()

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    cibles = [args[2] for nom, args in appels if nom == "move_folder"]
    assert cibles == ["analysis", "blocked", "analysis", "analysis"]  # 2e tentative effective
    assert etat["attentes"] == 2 and etat["recipe"] == 2
    refus = [args for nom, args in appels if nom == "journal_write"]
    assert len(refus) == 1 and refus[0][3]["nature"] == "reprise_refusee"


def test_reprise_refusee_puis_annulation_depuis_blocked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P0-03 — après un refus de reprise, l'annulation depuis blocked reste effective :
    le dossier part en cancelled, aucune Recipe n'est lancée."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            cible = (args or [None, None, None])[2]
            if cible == "analysis":
                raise _refus_reprise()  # étape toujours désactivée
            return {"source": "x", "cible": cible}
        if nom == "journal_write":
            return None
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        # Refus au redémarrage (autorisation consommée par l'ouverture), puis
        # annulation pendant l'attente en blocked (§4.5).
        wf_courant["wf"]._annulation = True
        assert predicate()

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.BLOCKED,
        pre_blocage=Position.ANALYSIS,
    )
    assert asyncio.run(instance.run(entree)) == "cancelled"
    cibles = [args[2] for nom, args in appels if nom == "move_folder"]
    assert cibles == ["analysis", "cancelled"]  # aucun déplacement hors blocked avant l'annulation
    assert [nom for nom, _ in appels].count("run_recipe") == 0


# -- P0-04/D56 — intention de désactivation périmée (relue à la fin de la Recipe) ----


def _actives(*exclues: Position) -> list[str]:
    """Instantané ``etapes_activees`` du résultat de ``run_recipe`` (fin de Recipe)."""
    return [etape.value for etape in ETAPES_EXECUTION if etape not in exclues]


def test_desactivation_reactivation_pendant_recipe_sans_blocage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P0-04/D56 — l'intention de désactivation est une notification de changement :
    l'étape est réactivée pendant la Recipe (dernière configuration effective active en
    fin de Recipe) → l'intention périmée est ignorée (trace « intention périmée » dans
    une catégorie existante) et la fonctionnalité poursuit selon le graphe courant —
    aucun mouvement vers ``blocked``."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    etat = {"recipe": 0}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            etat["recipe"] += 1
            if etat["recipe"] == 1:
                # Signal de désactivation reçu pendant la Recipe — étape réactivée
                # avant la fin (la configuration effective de fin la contient).
                wf_courant["wf"]._desactivation = "desac-1"
                return {**_gate_run("r"), "etapes_activees": _actives()}
            raise _ArretTest
        if nom == "validate_step":
            return {
                "mode": "automatique",
                "deterministe_valide": True,
                "prochaine_etape": "development",
                "criteres": [],
            }
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return  # attente de la Recipe déjà satisfaite
        raise AssertionError("aucune attente durable attendue : pas de blocage")

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    cibles = [args[2] for nom, args in appels if nom == "move_folder"]
    assert cibles == ["analysis", "development"]  # jamais de blocked
    assert [nom for nom, _ in appels].count("validate_step") == 1  # poursuite normale
    traces = [args for nom, args in appels if nom == "journal_write"]
    assert len(traces) == 1
    assert traces[0][1] == "Erreurs techniques et fonctionnelles"  # catégorie existante
    assert traces[0][3]["nature"] == "intention périmée"
    assert traces[0][3]["etape"] == "analysis"
    assert "réactivée" in traces[0][3]["motif"]


def test_desactivation_maintenue_jusqua_la_fin_bloque_puis_reprise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P0-04/D56 — étape toujours désactivée dans la dernière configuration effective
    à la fin de la Recipe : traitement D21 — ``blocked`` après la Recipe (aucune
    validation), attente durable puis rejeu complet de l'étape après autorisation."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    etat = {"recipe": 0}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            etat["recipe"] += 1
            if etat["recipe"] == 1:
                wf_courant["wf"]._desactivation = "desac-1"  # pendant la Recipe
                return {**_gate_run("r"), "etapes_activees": _actives(Position.ANALYSIS)}
            raise _ArretTest
        if nom == "validate_step":
            raise AssertionError("aucune validation avant le blocage D21")
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        wf_courant["wf"]._reprise = "reprise-1"  # autorisation humaine de reprise
        assert predicate()

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    deplacements = [args for nom, args in appels if nom == "move_folder"]
    assert [args[2] for args in deplacements] == ["analysis", "blocked", "analysis"]
    assert "étape désactivée (§3.5/D21)" in str(deplacements[1][3])
    assert [nom for nom, _ in appels].count("validate_step") == 0
    assert [nom for nom, _ in appels].count("run_recipe") == 2  # rejeu complet après reprise
    assert [args for nom, args in appels if nom == "journal_write"] == []  # pas de périmée


def test_desactivations_reactivations_multiples_seule_la_derniere_compte(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P0-04/D56 — plusieurs modifications pendant une Recipe (désactivation,
    réactivation, réorganisation) sont réduites à la dernière configuration effective :
    la première étape est active en fin de Recipe (aucun blocage) tandis que la seconde
    reste désactivée en fin de Recipe (blocage D21)."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    etat = {"recipe": 0}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            etat["recipe"] += 1
            if etat["recipe"] == 1:
                # Analyse : désactivée puis réactivée (signaux multiples) — la dernière
                # configuration effective la contient de nouveau.
                wf_courant["wf"]._desactivation = "d1"
                wf_courant["wf"]._desactivation = "d2"
                return {**_gate_run("r"), "etapes_activees": _actives()}
            if etat["recipe"] == 2:
                # Development : réactivée puis désactivée de nouveau — la dernière
                # configuration effective ne la contient plus.
                wf_courant["wf"]._desactivation = "d3"
                wf_courant["wf"]._desactivation = "d4"
                return {**_gate_run("r"), "etapes_activees": _actives(Position.DEVELOPMENT)}
            raise _ArretTest
        if nom == "validate_step":
            return {
                "mode": "automatique",
                "deterministe_valide": True,
                "prochaine_etape": "development",
                "criteres": [],
            }
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        wf_courant["wf"]._reprise = "reprise-1"
        assert predicate()

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    deplacements = [args for nom, args in appels if nom == "move_folder"]
    # analysis → development (poursuite : périmée) → blocked (development désactivée)
    # → development (reprise effective, rejeu de l'étape).
    assert [args[2] for args in deplacements] == [
        "analysis",
        "development",
        "blocked",
        "development",
    ]
    assert [nom for nom, _ in appels].count("validate_step") == 1  # seule analysis validée
    traces = [args for nom, args in appels if nom == "journal_write"]
    assert len(traces) == 1
    assert traces[0][3]["nature"] == "intention périmée"
    assert traces[0][3]["etape"] == "analysis"


# -- P1-10/D59 — annulation traitée dès la fin de la Recipe -------------------------


@pytest.mark.parametrize("mode", ["automatique", "humain", "mixte"])
def test_annulation_pendant_recipe_traitee_des_la_fin_sans_validation(
    monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """P1-10/D59 — annulation reçue pendant ``run_recipe`` (étapes automatique, humaine
    ou mixte) : traitée dès la fin normale de la Recipe, avant ``validate_step``, avant
    toute porte et tout mouvement intermédiaire — dossier directement en ``cancelled``."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}
    etat = {"porte_apres_annulation": "non-observé"}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "run_recipe":

            async def effet() -> dict[str, Any]:
                wf = wf_courant["wf"]
                wf._annulation = True  # signal reçu pendant l'exécution Goose
                etat["porte_apres_annulation"] = wf.porte_humaine()
                return _gate_run("r1")

            return effet()
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "validate_step":
            # Si la validation était appelée, le mode de la matrice s'appliquerait —
            # l'assertion d'absence de validate_step couvre les trois modes.
            raise AssertionError(f"validate_step ne doit pas être appelé (mode {mode})")
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        assert predicate()  # la Recipe est terminée — aucune attente durable attendue

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    assert asyncio.run(instance.run(entree)) == "cancelled"

    cibles = [args[2] for nom, args in appels if nom == "move_folder"]
    assert cibles == ["analysis", "cancelled"]  # aucun mouvement intermédiaire
    assert [nom for nom, _ in appels].count("validate_step") == 0
    assert [nom for nom, _ in appels].count("run_recipe") == 1
    assert etat["porte_apres_annulation"] is None  # aucune porte ouverte


def test_annulation_pendant_validation_traitee_avant_routage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P1-10/D59 — annulation reçue pendant ``validate_step`` (mode humain) : traitée
    avant le routage et l'ouverture de la porte — ``cancelled`` sans mouvement vers
    l'étape suivante."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "run_recipe":
            return _gate_run("r1")
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "validate_step":

            async def effet() -> dict[str, Any]:
                wf_courant["wf"]._annulation = True  # signal pendant la validation
                return _validation_humaine("development")

            return effet()
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        assert predicate()  # aucune attente de porte : la validation n'ouvre rien

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    assert asyncio.run(instance.run(entree)) == "cancelled"

    cibles = [args[2] for nom, args in appels if nom == "move_folder"]
    assert cibles == ["analysis", "cancelled"]  # ni development ni blocked
    assert [nom for nom, _ in appels].count("validate_step") == 1
    assert instance.porte_humaine() is None


# -- P1-09/D58 — livraison idempotente des décisions humaines (decision_id) ---------


def test_decision_humaine_rejouee_meme_decision_id_ignoree_sans_rejet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """P1-09/D58 — la réconciliation peut rejouer un signal livré dont l'accusé n'a pas
    été consigné : le workflow ignore tout signal portant un ``decision_id`` déjà vu
    (aucune seconde décision, aucun rejet d'orpheline parasite) et l'approbation
    originale franchit la porte normalement."""
    appels: list[tuple[str, tuple[Any, ...]]] = []
    wf_courant: dict[str, FeatureWorkflow] = {}

    def repondre(nom: str, args: Any, _recus: Any = None) -> Any:
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            if any(nom_ == "validate_step" for nom_, _ in appels):
                raise _ArretTest
            return _gate_run("r1")
        if nom == "validate_step":
            return _validation_humaine("development")
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        if predicate():
            return
        wf = wf_courant["wf"]
        assert wf._porte is not None
        decision = {"gate_id": wf._porte.id, "decision_id": "dec-1"}
        await wf.approbation(decision)  # première livraison — consomme la porte
        assert predicate()
        await wf.approbation(decision)  # rejeu de réconciliation — même decision_id
        assert len(wf._decisions) == 1  # ignoré : pas de seconde décision ni d'orphelin

    _installer_faux(monkeypatch, repondre, appels)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)
    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo", fonctionnalite="f", position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    with pytest.raises(_ArretTest):
        asyncio.run(instance.run(entree))

    deplacements = [args[2] for nom, args in appels if nom == "move_folder"]
    assert deplacements == ["analysis", "development"]  # porte franchie une seule fois
    rejets = [args for nom, args in appels if nom == "journal_write"]
    assert rejets == []  # le rejeu idempotent n'est jamais consigné rejeté
