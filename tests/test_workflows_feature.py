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


# -- D52/ADR-052 — portes humaines identifiées par étape et run ----------------------


def _lancer_avec_faux(
    monkeypatch: pytest.MonkeyPatch,
    *,
    entrees: list[DonneesLancement] | None = None,
    reponses: list[tuple[str, dict[str, Any]]],
    attentes: list[Any],
    appels: list[tuple[str, tuple[Any, ...]]],
) -> tuple[FeatureWorkflow, DonneesLancement]:
    """Exécute ``FeatureWorkflow.run`` avec des activités scriptées et une attente simulée."""
    wf_courant: dict[str, FeatureWorkflow] = {}
    index = {"run": 0, "attente": 0}

    async def faux_execute_activity(
        fonction: Any, args: list[Any] | None = None, **_kwargs: Any
    ) -> Any:
        nom = getattr(fonction, "__name__", str(fonction))
        appels.append((nom, tuple(args or ())))
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom in ("run_recipe", "validate_step"):
            reponse = reponses[index["run"]][1]
            if reponse is None:
                raise _ArretTest
            index["run"] += 1
            return reponse
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        wf = wf_courant["wf"]
        if wf._porte is None:  # attente de reprise après blocage
            wf._reprise = "reprise-test"
            assert predicate()
            return
        attente = attentes[index["attente"]]
        index["attente"] += 1
        await attente(wf, predicate)

    monkeypatch.setattr(module_feature.workflow, "execute_activity", faux_execute_activity)
    monkeypatch.setattr(module_feature.workflow, "wait_condition", fausse_attente)

    instance = FeatureWorkflow()
    wf_courant["wf"] = instance
    entree = DonneesLancement(
        slug="demo",
        fonctionnalite="f",
        position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    return instance, entree


def _gate_run(run_id: str = "r1", *, prochaine: str | None = "development") -> dict[str, Any]:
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

    async def faux_execute_activity(
        fonction: Any, args: list[Any] | None = None, **_kwargs: Any
    ) -> Any:
        nom = getattr(fonction, "__name__", str(fonction))
        appels.append((nom, tuple(args or ())))
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            wf = wf_courant["wf"]
            etat["requete_pendant_recipe"] = wf.porte_humaine()  # None avant la porte
            if any(nom_ == "validate_step" for nom_, _ in appels):
                await wf.approbation({"gate_id": "analysis#r0"})  # trace orpheline suivante
                raise _ArretTest
            await wf.approbation({"gate_id": "analysis#r0"})  # pendant la première Recipe
            etat["requete_pendant_recipe"] = wf.porte_humaine()
            return _gate_run("r1")
        if nom == "validate_step":
            return _validation_humaine("development")
        raise AssertionError(f"activité inattendue : {nom}")

    async def fausse_attente(predicate: Any) -> None:
        await attente_porte(wf_courant["wf"], predicate)

    monkeypatch.setattr(module_feature.workflow, "execute_activity", faux_execute_activity)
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
    compteur = {"attente": 0}

    async def fausse_attente(predicate: Any) -> None:
        wf = wf_courant["wf"]
        if wf._porte is None:
            wf._reprise = "reprise-test"
            assert predicate()
            return
        compteur["attente"] += 1
        assert wf._porte is not None
        portes_vues.append(wf._porte.id)
        assert not predicate()
        await wf.approbation({"gate_id": wf._porte.id})
        assert predicate()

    async def faux_execute_activity(
        fonction: Any, args: list[Any] | None = None, **_kwargs: Any
    ) -> Any:
        nom = getattr(fonction, "__name__", str(fonction))
        appels.append((nom, tuple(args or ())))
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            wf = wf_courant["wf"]
            rang = sum(1 for n, _ in appels if n == "run_recipe")
            if rang == 2:
                # approbation de la porte précédente arrivée pendant la seconde Recipe
                await wf.approbation({"gate_id": "analysis#r1"})
                return _gate_run("r2")
            if rang == 1:
                return _gate_run("r1")
            raise _ArretTest
        if nom == "validate_step":
            if sum(1 for n, _ in appels if n == "validate_step") == 1:
                return _validation_humaine("specifications")
            return _validation_humaine("delivery")
        raise AssertionError(f"activité inattendue : {nom}")

    monkeypatch.setattr(module_feature.workflow, "execute_activity", faux_execute_activity)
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
            await wf.approbation({"gate_id": "analysis#r1"})  # ancienne porte — rejetée ?
            await wf.approbation({"gate_id": wf._porte.id})
        assert predicate()

    async def faux_execute_activity(
        fonction: Any, args: list[Any] | None = None, **_kwargs: Any
    ) -> Any:
        nom = getattr(fonction, "__name__", str(fonction))
        appels.append((nom, tuple(args or ())))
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

    monkeypatch.setattr(module_feature.workflow, "execute_activity", faux_execute_activity)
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
        wf = wf_courant["wf"]
        assert wf._porte is not None and wf._porte.id == "analysis#r1"
        wf._annulation = True  # ordre global — non lié à une porte (§4.5)
        assert predicate()

    async def faux_execute_activity(
        fonction: Any, args: list[Any] | None = None, **_kwargs: Any
    ) -> Any:
        nom = getattr(fonction, "__name__", str(fonction))
        appels.append((nom, tuple(args or ())))
        if nom == "move_folder":
            return {"source": "x", "cible": (args or [None, None, None])[2]}
        if nom == "journal_write":
            return None
        if nom == "run_recipe":
            return _gate_run("r1")
        if nom == "validate_step":
            return _validation_humaine("delivery")
        raise AssertionError(f"activité inattendue : {nom}")

    monkeypatch.setattr(module_feature.workflow, "execute_activity", faux_execute_activity)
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
