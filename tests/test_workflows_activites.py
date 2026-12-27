"""Jalon E10.5 — activité MoveFolder : primitive partagée avec le lanceur
(``deplacer_fonctionnalite``), idempotence « déjà en place → no-op » (correctif §5.1 :
le mouvement synchrone du lanceur et la phase 1 du workflow ne doivent jamais entrer en
conflit — D40) et gel D41 à l'entrée dans ``analysis``.

Appel direct de la fonction ``@activity.defn`` (callable simple hors contexte Temporal)
— sans serveur ; le câblage réel est testé dans ``test_temporal_integration.py``."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError

from orchestrator.config import (
    MODES_PAR_DEFAUT,
    FactorySettings,
    ModeValidation,
    ProjetInscrit,
    ReglesValidation,
    Settings,
    SurchargesProjet,
    WorkflowGlobal,
    resoudre_workflow,
)
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.criteres import contexte_validation
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.workflows import activites


def _contexte(factory: FactorySettings, etape: Position) -> dict[str, Any]:
    """Contexte épinglé D50 — construit depuis la configuration du test."""
    workflow = resoudre_workflow(factory, "demo")
    return contexte_validation(
        etape,
        recipe_reference=workflow.recipes.get(etape, "demo@v1"),
        empreinte_recipe=None,
        mode=workflow.modes.get(etape, MODES_PAR_DEFAUT[etape]),
        controles=workflow.controles.get(etape),
        appreciations=workflow.appreciations.get(etape),
    ).model_dump(mode="json")


@pytest.fixture()
def projet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Settings]:
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    dossier = racine / "states" / "ready" / "f"
    dossier.mkdir()
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    reglages = Settings(
        factory=FactorySettings(projets={"demo": ProjetInscrit(root=racine)})
    )
    # Les activités relisent la configuration à chaque appel (§3.5/D20) — injection
    # déterministe ici ; le chemin réel (SOFTWARE_FACTORY_CONFIG) est exercé en intégration.
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    return racine, reglages


def _journal(racine: Path) -> list[dict[str, Any]]:
    chemin = racine / ".orchestrator" / "journal" / "events.jsonl"
    if not chemin.exists():
        return []
    lignes = chemin.read_text(encoding="utf-8").splitlines()
    return [json.loads(ligne) for ligne in lignes if ligne.strip()]


def test_move_folder_dossier_absent_erreur_technique_rejouable(
    projet: tuple[Path, Settings],
) -> None:
    """§10.2 coordination — la disparition d'un dossier sous exécution se manifeste
    comme erreur technique (§8.1) : retry Temporal dans l'étape, jamais un échec
    fonctionnel, aucun chemin neuf n'est créé."""
    racine, _ = projet  # « fantome » absent de toute position
    with pytest.raises(ApplicationError) as excinfo:
        asyncio.run(activites.move_folder("demo", "fantome", Position.ANALYSIS.value))
    assert not excinfo.value.non_retryable  # rejouable — rejeu dans l'étape (§8.1)


def test_move_folder_deja_en_place_est_un_noop(projet: tuple[Path, Settings]) -> None:
    # Correctif §5.1 — le lanceur a déjà déplacé synchrone avant l'ouverture : la phase 1
    # du workflow retrouve le dossier en place ; pas de refus, pas de trace fantôme (D24 :
    # aucun mouvement sans trace — ici il n'y a plus de mouvement à tracer).
    racine, _ = projet
    # déjà à la cible — aucun mouvement n'est émis
    (racine / "states" / "ready" / "f").rename(racine / "states" / "analysis" / "f")

    resultat = asyncio.run(activites.move_folder("demo", "f", Position.ANALYSIS.value))

    assert resultat == {"source": "analysis", "cible": "analysis"}
    assert _journal(racine) == []  # no-op — aucune trace, aucun gel rejoué
    assert (racine / "states" / "analysis" / "f" / "feature.yaml").is_file()  # dossier intact


def test_move_folder_mouvement_nominal_avec_gel(projet: tuple[Path, Settings]) -> None:
    # Chemin nominal — journal d'abord (D24), gel D41 à l'entrée dans analysis,
    # rename atomique sous verrou (primitives §9.3).
    racine, _ = projet

    resultat = asyncio.run(activites.move_folder("demo", "f", Position.ANALYSIS.value))

    assert resultat == {"source": "ready", "cible": "analysis"}
    assert (racine / "states" / "analysis" / "f").is_dir()
    assert not (racine / "states" / "ready" / "f").exists()
    deplacements = [e for e in _journal(racine) if e["categorie"] == "Déplacements de dossiers"]
    assert [(e["donnees"]["source"], e["donnees"]["cible"]) for e in deplacements] == [
        ("ready", "analysis")
    ]  # journal d'abord (D24) — premier événement écrit
    gels = [
        e for e in _journal(racine)
        if e["categorie"] == "Transitions" and "fige" in e.get("donnees", {})
    ]
    assert len(gels) == 1  # D41 — photographie des exigences gelée
    assert gels[0]["donnees"]["fige"] == {"description": "d", "criteres_acceptation": ["c"]}


def test_move_folder_completed_consigne_livraisons(projet: tuple[Path, Settings]) -> None:
    # §12 — « Livraisons » : l'arc unique vers ``completed`` (verrou humain D17,
    # approbation préalable §7.4/D30) porte son événement — avant le mouvement (D24).
    racine, _ = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / "delivery" / "f")

    resultat = asyncio.run(activites.move_folder("demo", "f", Position.COMPLETED.value))

    assert resultat == {"source": "delivery", "cible": "completed"}
    assert (racine / "states" / "completed" / "f").is_dir()
    assert not (racine / "states" / "delivery" / "f").exists()
    livraisons = [e for e in _journal(racine) if e["categorie"] == "Livraisons"]
    assert len(livraisons) == 1
    assert livraisons[0]["donnees"] == {"source": "delivery", "cible": "completed"}


def test_move_folder_sans_gel_hors_analysis(projet: tuple[Path, Settings]) -> None:
    # Le gel D41 ne concerne que l'entrée dans analysis (§4.3) — mouvement direct
    # vers une autre étape : trace du déplacement seule.
    racine, _ = projet
    # en place à specifications — aucun mouvement n'est émis
    (racine / "states" / "ready" / "f").rename(racine / "states" / "specifications" / "f")

    resultat = asyncio.run(activites.move_folder("demo", "f", Position.ARCHITECTURE.value))

    assert resultat == {"source": "specifications", "cible": "architecture"}
    gels = [e for e in _journal(racine) if "fige" in e.get("donnees", {})]
    assert gels == []  # aucun gel hors analysis (D41)


# -- D55/ADR-055 — sortie de blocked : configuration effective relue à la borne ---------


def _bloquer_f(racine: Path, pre_blocage: Position) -> Path:
    dossier = racine / "states" / "blocked" / "f"
    (racine / "states" / "ready" / "f").rename(dossier)
    (dossier / "feature.yaml").write_text(
        serialiser(
            FeatureYaml(
                description="d",
                criteres_acceptation=["c"],
                position_pre_blocage=pre_blocage,
            )
        ),
        encoding="utf-8",
    )
    return dossier


def test_move_folder_sortie_blocked_etape_desactivee_refusee(
    projet: tuple[Path, Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    # P0-03 — l'étape pré-blocage est désactivée dans la configuration effective :
    # le mouvement est refusé (type dédié, non rejouable) avant tout rename, le
    # dossier reste en blocked et aucun déplacement n'est consigné.
    racine, _ = projet
    dossier = _bloquer_f(racine, Position.ANALYSIS)
    surcharges = SurchargesProjet(
        enabled_steps=[e for e in ETAPES_EXECUTION if e is not Position.ANALYSIS]
    )
    reglages = Settings(
        factory=FactorySettings(
            projets={"demo": ProjetInscrit(root=racine, surcharges=surcharges)}
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)

    with pytest.raises(ApplicationError) as excinfo:
        asyncio.run(activites.move_folder("demo", "f", Position.ANALYSIS.value))

    assert excinfo.value.type == activites.TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE
    assert excinfo.value.non_retryable is True
    assert "désactivée" in excinfo.value.message and "analysis" in excinfo.value.message
    assert dossier.is_dir()  # aucun déplacement hors de blocked
    assert [e for e in _journal(racine) if e["categorie"] == "Déplacements de dossiers"] == []


def test_move_folder_sortie_blocked_etape_active_permise(projet: tuple[Path, Settings]) -> None:
    racine, _ = projet
    _bloquer_f(racine, Position.ANALYSIS)

    resultat = asyncio.run(activites.move_folder("demo", "f", Position.ANALYSIS.value))

    assert resultat == {"source": "blocked", "cible": "analysis"}
    assert (racine / "states" / "analysis" / "f").is_dir()


# -- ValidateStep — table du §8.4 cellule par cellule : routage de l'échec (§7.2) -----
#
# §7.2 — « un échec de contrôle automatique est un échec fonctionnel » : le routage
# précède les portes humaines (le workflow ne demande d'approbation que sur résultat
# valide). En test, la suite rouge suit le chemin désigné correction (§3.3) ; hors
# test (§8.4), None ⇒ le workflow bloque (aucune relance automatique). Les cellules
# comportementales complètes sont exercées sur le serveur réel (test_reprises_integration).


@pytest.mark.parametrize(
    ("etape", "attendue"),
    [
        (Position.ANALYSIS, None),  # §8.4 — échec hors test → blocked (workflow)
        (Position.SPECIFICATIONS, None),  # idem — cellule par cellule de la table
        (Position.ARCHITECTURE, None),  # idem
        (Position.DEVELOPMENT, None),  # idem
        (Position.TEST, Position.CORRECTION.value),  # §3.3 — chemin désigné (suite rouge)
        (Position.CORRECTION, None),  # §8.4 — échec en correction → blocked (pas de boucle)
        (Position.DELIVERY, None),  # D17 — ancre humaine ; le workflow gère completed
    ],
)
def test_validate_step_echec_fonctionnel_route_par_position(
    projet: tuple[Path, Settings], etape: Position, attendue: str | None
) -> None:
    racine, reglages = projet
    # la fonctionnalité à l'étape
    (racine / "states" / "ready" / "f").rename(racine / "states" / etape.value / "f")

    resultat = asyncio.run(
        activites.validate_step(
            "demo", "f", etape.value, False, _contexte(reglages.factory, etape)
        )
    )

    assert resultat["deterministe_valide"] is False  # §7.2 — échec = fonctionnel
    assert resultat["prochaine_etape"] == attendue


@pytest.mark.parametrize(
    ("etape", "attendue"),
    [
        (Position.ANALYSIS, Position.SPECIFICATIONS.value),  # chaîne §3.2
        (Position.SPECIFICATIONS, Position.ARCHITECTURE.value),  # idem
        (Position.ARCHITECTURE, Position.DEVELOPMENT.value),  # idem
        (Position.DEVELOPMENT, Position.TEST.value),  # idem
        (Position.TEST, Position.DELIVERY.value),  # §3.3 — suite verte
        (Position.CORRECTION, Position.TEST.value),  # §3.3 — retour OBLIGATOIRE en test
        (Position.DELIVERY, None),  # D17/§7.4 — l'approbation mène à completed (workflow)
    ],
)
def test_validate_step_succes_route_par_position(
    projet: tuple[Path, Settings], etape: Position, attendue: str | None
) -> None:
    # Succès déterministe = Recipe conclue + livrable marqueur présent (plancher §7 —
    # le squelette par type de tâche est le livrable d'E10.8).
    racine, reglages = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / etape.value / "f")
    dossier = racine / "states" / etape.value / "f"  # rebound après le déplacement
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")

    resultat = asyncio.run(
        activites.validate_step(
            "demo", "f", etape.value, True, _contexte(reglages.factory, etape)
        )
    )

    assert resultat["deterministe_valide"] is True
    assert resultat["prochaine_etape"] == attendue


def test_validate_step_sans_correction_echec_test_sans_cible(
    projet: tuple[Path, Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """D49/ADR-049 — correction désactivée : un test non concluant n'a plus de cible
    (échec fonctionnel → blocked, §8.4) ; le test concluant suit delivery."""
    racine, _ = projet
    surcharges = SurchargesProjet(
        enabled_steps=[e for e in ETAPES_EXECUTION if e is not Position.CORRECTION]
    )
    reglages = Settings(
        factory=FactorySettings(
            projets={"demo": ProjetInscrit(root=racine, surcharges=surcharges)}
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    (racine / "states" / "ready" / "f").rename(racine / "states" / "test" / "f")
    dossier = racine / "states" / "test" / "f"

    contexte = _contexte(reglages.factory, Position.TEST)
    echec = asyncio.run(
        activites.validate_step("demo", "f", Position.TEST.value, False, contexte)
    )
    assert echec["deterministe_valide"] is False
    assert echec["prochaine_etape"] is None  # plus de correction active → blocked

    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")
    succes = asyncio.run(
        activites.validate_step("demo", "f", Position.TEST.value, True, contexte)
    )
    assert succes["deterministe_valide"] is True
    assert succes["prochaine_etape"] == Position.DELIVERY.value


# -- Contexte épinglé (D50/ADR-050 — P1-03) -------------------------------------------


def test_validate_step_utilise_le_contexte_epingle_malgre_changement_de_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1-03/D50 — le verdict utilise le mode et la checklist épinglés au lancement,
    même si la configuration change pendant la Recipe ; la nouvelle configuration
    s'applique à l'étape suivante (D20)."""
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    dossier = racine / "states" / "test" / "f"
    dossier.mkdir()
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["critère A"])),
        encoding="utf-8",
    )
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")
    config_a = Settings(
        factory=FactorySettings(
            workflow=WorkflowGlobal(
                validation={
                    Position.TEST: ReglesValidation(
                        controles=["livrable_present"],
                        appreciations=["critère A"],
                        mode=ModeValidation.MIXTE,
                    )
                }
            ),
            projets={"demo": ProjetInscrit(root=racine)},
        )
    )
    config_b = Settings(
        factory=FactorySettings(
            workflow=WorkflowGlobal(
                validation={
                    Position.TEST: ReglesValidation(
                        controles=["livrable_present"], mode=ModeValidation.AUTOMATIQUE
                    )
                }
            ),
            projets={"demo": ProjetInscrit(root=racine)},
        )
    )
    courant = {"factory": config_a.factory}
    monkeypatch.setattr(activites, "_reglages_factory", lambda: courant["factory"])
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)

    contexte_epingle = _contexte(config_a.factory, Position.TEST)
    # Modification de configuration pendant la Recipe (étape suivante : config B).
    courant["factory"] = config_b.factory

    resultat = asyncio.run(
        activites.validate_step("demo", "f", Position.TEST.value, True, contexte_epingle)
    )
    assert resultat["mode"] == "mixte"  # mode épinglé — la config B ne s'applique pas
    assert [v["libelle"] for v in resultat["criteres"]] == [
        "marqueur livrable livrable.md présent (§3.1)",
        "critère A",
    ]  # checklist épinglée (contrôle + appréciation, D51)
    assert resultat["requires_human"] is True
    assert resultat["criteres_source"] == "configuration"
    evenement = [
        e for e in _journal(racine)
        if e["categorie"] == "Résultats des validations"
    ][-1]
    assert evenement["donnees"]["criteres"] == resultat["criteres"]
    assert evenement["donnees"]["recipe_reference"] == "demo@v1"

    # La nouvelle configuration s'applique à l'étape suivante (contexte re-résolu).
    contexte_suivant = _contexte(config_b.factory, Position.TEST)
    resultat_suivant = asyncio.run(
        activites.validate_step("demo", "f", Position.TEST.value, True, contexte_suivant)
    )
    assert resultat_suivant["mode"] == "automatique"
    assert [v["id"] for v in resultat_suivant["criteres"]] == ["livrable_present"]


def test_validate_step_graphe_relu_a_la_borne_avec_contexte_epingle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D50/D20 — le verdict est épinglé, mais le graphe de routage est relu à la
    borne : une désactivation de ``correction`` pendant la Recipe s'applique au routage."""
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    dossier = racine / "states" / "test" / "f"
    dossier.mkdir()
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["critère A"])),
        encoding="utf-8",
    )
    config_a = Settings(
        factory=FactorySettings(projets={"demo": ProjetInscrit(root=racine)})
    )
    config_b = Settings(
        factory=FactorySettings(
            projets={
                "demo": ProjetInscrit(
                    root=racine,
                    surcharges=SurchargesProjet(
                        enabled_steps=[
                            e for e in ETAPES_EXECUTION if e is not Position.CORRECTION
                        ]
                    ),
                )
            }
        )
    )
    courant = {"factory": config_a.factory}
    monkeypatch.setattr(activites, "_reglages_factory", lambda: courant["factory"])
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    contexte_epingle = _contexte(config_a.factory, Position.TEST)
    courant["factory"] = config_b.factory

    resultat = asyncio.run(
        activites.validate_step("demo", "f", Position.TEST.value, False, contexte_epingle)
    )
    assert resultat["deterministe_valide"] is False
    assert resultat["prochaine_etape"] is None  # graphe relu : plus de correction active


def test_validate_step_refuse_contexte_absent_invalide_ou_incoherent(
    projet: tuple[Path, Settings],
) -> None:
    racine, reglages = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / "test" / "f")
    valide = _contexte(reglages.factory, Position.TEST)
    mauvais_etape = {**valide, "etape": Position.ANALYSIS.value}

    for contexte in (None, {"etape": "test"}, mauvais_etape):
        with pytest.raises(ApplicationError) as excinfo:
            asyncio.run(
                activites.validate_step(
                    "demo", "f", Position.TEST.value, True, contexte  # type: ignore[arg-type]
                )
            )
        assert excinfo.value.non_retryable  # erreur d'appel — jamais rejouée
        assert "contexte de validation" in str(excinfo.value)
