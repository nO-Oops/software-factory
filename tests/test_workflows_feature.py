"""D48/ADR-048 — défense en profondeur du ``FeatureWorkflow`` sans successeur effectif.

Le graphe est validé au chargement (``motifs_graphe_inexecutable``) : un succès sans
successeur effectif ne doit plus lever d'``ApplicationError`` non rejouable laissant la
fonctionnalité immobilisée dans une étape active. Le workflow route vers ``blocked`` +
attente durable (§8.4/D21), reprise humaine après correction de la configuration.

Test Tier 1 sans serveur Temporal : ``workflow.execute_activity`` et
``workflow.wait_condition`` sont simulés — ``FeatureWorkflow.run`` est une fonction
ordinaire hors contexte de workflow.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from orchestrator.features.positions import Position
from orchestrator.workflows import feature as module_feature
from orchestrator.workflows.feature import FeatureWorkflow
from orchestrator.workflows.taches import DonneesLancement


class _ArretTest(Exception):
    """Sentinel — interrompt la boucle après la reprise simulée."""


_CONTEXTE: dict[str, Any] = {
    "etape": "analysis",
    "recipe_reference": "demo@v1",
    "mode": "automatique",
}


def test_succes_sans_successeur_effectif_bloque_puis_reprend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    appels: list[tuple[str, tuple[Any, ...]]] = []
    compteur = {"run_recipe": 0}
    workflow_en_cours: dict[str, FeatureWorkflow] = {}

    async def faux_execute_activity(
        fonction: Any, args: list[Any] | None = None, **_kwargs: Any
    ) -> dict[str, Any]:
        nom = getattr(fonction, "__name__", str(fonction))
        appels.append((nom, tuple(args or ())))
        if nom == "move_folder":
            return {"source": "analysis", "cible": (args or [None, None, None])[2]}
        if nom == "run_recipe":
            compteur["run_recipe"] += 1
            if compteur["run_recipe"] > 1:  # après la reprise simulée — fin du test
                raise _ArretTest
            return {
                "run_id": "r",
                "succes": True,
                "nature": None,
                "motif": None,
                "contexte": _CONTEXTE,
            }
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
        # Simule l'autorisation humaine de reprise arrivée pendant l'attente durable.
        workflow_en_cours["wf"]._reprise = "reprise-test"
        assert predicate()  # la condition attendue est bien celle de la reprise

    monkeypatch.setattr(module_feature.workflow, "execute_activity", faux_execute_activity)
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

    async def faux_execute_activity(
        fonction: Any, args: list[Any] | None = None, **_kwargs: Any
    ) -> dict[str, Any]:
        nom = getattr(fonction, "__name__", str(fonction))
        appels.append((nom, tuple(args or ())))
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
        workflow_en_cours["wf"]._reprise = "reprise-test"
        assert predicate()

    monkeypatch.setattr(module_feature.workflow, "execute_activity", faux_execute_activity)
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
