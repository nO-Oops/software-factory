"""Jalon E10.5 — structure de la tâche d'exécution (D39 pt 5/§7.4), identifiant de
workflow (O1 soldé sur le serveur de dev) et exécuteur factice déterministe
(D38 Tier 1 — sans processus, sans Goose)."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError

from orchestrator.config import ModeValidation
from orchestrator.executors.contrat import (
    NATURE_FONCTIONNELLE,
    NATURE_TECHNIQUE,
    ResultatExecution,
)
from orchestrator.executors.factice import LIVRABLE_MARQUEUR, ExecuteurFactice
from orchestrator.features.criteres import CRITERES_PAR_TYPE, contexte_validation
from orchestrator.features.positions import Position
from orchestrator.workflows.identification import identifiant_workflow
from orchestrator.workflows.taches import (
    ContexteValidation,
    DonneesLancement,
    ExecutionTask,
    PorteHumaine,
    nouvelle_tache,
)

# -- Identification (O1 — sonde serveur de dev du 2026-12-22, D39 pt 2) ------------


def test_identifiant_nominal() -> None:
    # O1 soldé : Temporal accepte espaces et accents — schéma nominal tel quel.
    assert identifiant_workflow("demo", "Mon Projet Café") == "demo::Mon Projet Café"
    assert identifiant_workflow("sonde-1", "f") == "sonde-1::f"


# -- ExecutionTask (§7.4/D39 pt 5) --------------------------------------------------


def _tache(**surclassements: object) -> ExecutionTask:
    base: dict[str, object] = {
        "projet": "demo",
        "fonctionnalite": "f",
        "etape": Position.ANALYSIS,
        "recipe_reference": "demo@v1",
        "criteres": ["c"],
        "mode": ModeValidation.AUTOMATIQUE,
        "executer": "factice",
    }
    base.update(surclassements)
    return nouvelle_tache(**base)  # type: ignore[arg-type]


def test_nouvelle_tache_run_id_uuid4_unique() -> None:
    une = _tache()
    deux = _tache()
    assert une.run_id != deux.run_id
    uuid.UUID(une.run_id)  # uuid4 valide — identifiant de run unique (§8.2)


def test_tache_aller_retour_runs_json() -> None:
    tache = _tache()
    tache.debut = "2026-12-22T10:00:00Z"
    tache.fin = "2026-12-22T10:05:00Z"
    tache.type_terminaison = "normale"
    copie = ExecutionTask.model_validate_json(tache.vers_runs_json())
    assert copie == tache  # roundtrip canonique — contrat clos (D7)


def test_tache_refuse_cle_inconnue() -> None:
    with pytest.raises(ValidationError):
        ExecutionTask.model_validate(  # type: ignore[call-arg]
            {
                "run_id": "r",
                "projet": "demo",
                "fonctionnalite": "f",
                "etape": "analysis",
                "recipe_reference": "demo@v1",
                "criteres": [],
                "mode": "humain",
                "executer": "factice",
                "cle_inconnue": 1,
            }
        )


# -- ContexteValidation (D50/ADR-050 — contexte épinglé au début de l'étape) ---------


def test_contexte_validation_epingle_et_fige() -> None:
    contexte = contexte_validation(
        Position.TEST,
        recipe_reference="recette-demo@v1#abc",
        empreinte_recipe="abc",
        mode=ModeValidation.MIXTE,
        controles=["livrable_present"],
        appreciations=["suite verte"],
    )
    assert contexte.controles == ["livrable_present"]
    assert contexte.appreciations == ["suite verte"]
    assert contexte.criteres_source == "configuration"
    assert contexte.exigences_gelees_requises is True  # squelette test (§4.3)
    assert contexte.livrable_attendu
    with pytest.raises(ValidationError):  # gelé — immuable pour toute la durée de l'étape
        contexte.mode = ModeValidation.AUTOMATIQUE  # type: ignore[misc]
    with pytest.raises(ValidationError):  # contrat clos (D7)
        ContexteValidation.model_validate(
            {**contexte.model_dump(mode="json"), "cle_inconnue": 1}
        )


def test_contexte_validation_squelette_par_defaut() -> None:
    contexte = contexte_validation(
        Position.ANALYSIS,
        recipe_reference="demo@v1",
        empreinte_recipe=None,  # best effort — références non résolues au stock
        mode=ModeValidation.HUMAIN,
        controles=None,
        appreciations=None,
    )
    squelette = CRITERES_PAR_TYPE[Position.ANALYSIS]
    assert contexte.controles == list(squelette.controles)
    assert contexte.appreciations == list(squelette.dimensions)
    assert contexte.criteres_source == "squelette"
    assert contexte.exigences_gelees_requises is False


def test_tache_porte_le_contexte_de_validation() -> None:
    contexte = contexte_validation(
        Position.TEST,
        recipe_reference="recette-demo@v1",
        empreinte_recipe="e" * 64,
        mode=ModeValidation.MIXTE,
        controles=["livrable_present"],
        appreciations=["suite verte"],
    )
    tache = _tache(contexte_validation=contexte)
    copie = ExecutionTask.model_validate_json(tache.vers_runs_json())
    assert copie.contexte_validation == contexte  # persistance runs/<run-id>.json (D50)


# -- DonneesLancement (contrat d'entrée clos — D7) ------------------------------------


def test_election_exige_prochaine_etape() -> None:
    with pytest.raises(ValidationError):
        DonneesLancement(slug="demo", fonctionnalite="f", position_initiale=Position.READY)
    entree = DonneesLancement(
        slug="demo", fonctionnalite="f", position_initiale=Position.READY,
        prochaine_etape=Position.ANALYSIS,
    )
    assert entree.prochaine_etape is Position.ANALYSIS


def test_redemarrage_depuis_blocked_exige_pre_blocage() -> None:
    with pytest.raises(ValidationError):
        DonneesLancement(slug="demo", fonctionnalite="f", position_initiale=Position.BLOCKED)
    entree = DonneesLancement(
        slug="demo", fonctionnalite="f", position_initiale=Position.BLOCKED,
        pre_blocage=Position.TEST,
    )
    assert entree.pre_blocage is Position.TEST


def test_borne_execution_positive() -> None:
    with pytest.raises(ValidationError):  # C5 — borne ≥ 1 s (valeurs provisoires D43)
        DonneesLancement(
            slug="demo",
            fonctionnalite="f",
            position_initiale=Position.READY,
            prochaine_etape=Position.ANALYSIS,
            borne_execution_s=0,
        )


# -- Exécuteur factice (D38 Tier 1 — déterministe, sans processus) ---------------------


def test_factice_succes_ecrit_livrable(tmp_path: Path) -> None:
    executeur = ExecuteurFactice()
    handle = executeur.lancer("demo@v1", tmp_path, {"reference": "demo@v1"})
    resultat = executeur.surveiller(handle)
    assert resultat.succes is True and resultat.nature is None and resultat.motif is None
    livrable = tmp_path / LIVRABLE_MARQUEUR
    assert livrable.is_file() and "demo@v1" in livrable.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "echec, nature_attendue",
    [("fonctionnel", NATURE_FONCTIONNELLE), ("technique", NATURE_TECHNIQUE)],
)
def test_factice_echec_classes_81(echec: str, nature_attendue: str) -> None:
    executeur = ExecuteurFactice()
    handle = executeur.lancer("demo@v1", Path("."), {"echec": echec})
    resultat = executeur.surveiller(handle)
    assert not resultat.succes and resultat.nature == nature_attendue


def test_factice_echec_inconnu_class_technique() -> None:
    executeur = ExecuteurFactice()
    handle = executeur.lancer("demo@v1", Path("."), {"echec": "aberrant"})
    resultat = executeur.surveiller(handle)
    assert not resultat.succes and resultat.nature == NATURE_TECHNIQUE


def test_factice_arret_interruption_technique() -> None:
    executeur = ExecuteurFactice()  # §8.5 — arrêt : interruption technique, rejeu de l'étape
    handle = executeur.lancer("demo@v1", Path("."), {})
    executeur.arreter(handle)
    resultat = executeur.surveiller(handle)
    assert not resultat.succes and resultat.nature == NATURE_TECHNIQUE


def test_factice_handle_inconnu_technique() -> None:
    executeur = ExecuteurFactice()
    resultat = executeur.surveiller("handle-inconnu")
    assert not resultat.succes and resultat.nature == NATURE_TECHNIQUE


def test_resultat_execution_incoherent_refuse() -> None:
    with pytest.raises(ValueError):  # §8.1 — un succès ne porte ni nature ni motif
        ResultatExecution(succes=True, nature=NATURE_TECHNIQUE)
    with pytest.raises(ValueError):  # un échec est toujours classé (§8.1)
        ResultatExecution(succes=False, motif="sans nature")


# -- PorteHumaine (D52/ADR-052) ------------------------------------------------------


def test_porte_humaine_identite_et_contrat_clos() -> None:
    porte = PorteHumaine(
        id="delivery#run-1", etape="delivery", run_id="run-1", mode="humain"
    )
    assert porte.model_dump(mode="json") == {
        "id": "delivery#run-1",
        "etape": "delivery",
        "run_id": "run-1",
        "mode": "humain",
    }
    with pytest.raises(ValidationError):
        PorteHumaine(
            id="delivery#run-1", etape="delivery", run_id="run-1", mode="humain",
            extra="inconnu",
        )
    with pytest.raises(ValidationError):
        PorteHumaine(
            id="delivery#run-1", etape="delivery", run_id="run-1", mode="automatique"
        )
