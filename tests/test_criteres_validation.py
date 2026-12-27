"""E10.8 — squelette des critères de validation §7.1 : registre (sept types),
résolution (§3.4/D44 pt 9) et consommation par ``validate_step`` — contrôles
déterministes jamais délégués à Goose (« celui qui exécute ne juge pas son résultat »)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from orchestrator.config import (
    MODES_PAR_DEFAUT,
    FactorySettings,
    ProjetInscrit,
    ReglesValidation,
    Settings,
    SurchargesProjet,
    WorkflowGlobal,
    resoudre_workflow,
)
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.criteres import (
    CONTROLE_EXIGENCES_GELEES,
    CONTROLE_LIVRABLE,
    CRITERES_PAR_TYPE,
    contexte_validation,
    criteres_effectifs,
)
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.workflows import activites

# -- registre §7.1 — squelette uniforme des sept types -------------------------------


def test_registre_couvre_les_sept_types_uniformement() -> None:
    """§7.1 — ensemble clos des sept étapes d'exécution (§3.1) ; squelette uniforme :
    livrable attendu et contrôles déterministes non vides pour tous les types."""
    assert set(CRITERES_PAR_TYPE) == {*ETAPES_EXECUTION}
    for squelette in CRITERES_PAR_TYPE.values():
        assert squelette.livrable_attendu  # livrable attendu (§3.1) — uniforme
        assert squelette.controles  # contrôles déterministes — jamais vides (§7.1)


def test_exigences_gelees_seulement_test_et_delivery() -> None:
    """§7.1 — types concernés par le rattachement aux exigences gelées (§4.3) :
    test et delivery uniquement."""
    geles = {e for e, s in CRITERES_PAR_TYPE.items() if s.exigences_gelees}
    assert geles == {Position.TEST, Position.DELIVERY}


def test_dimensions_selon_modes_defaut() -> None:
    """§7.1/§7.2 — dimensions d'appréciation « le cas échéant » : types AUTOMATIQUE
    (development, correction) sans ; types HUMAIN/MIXTE avec."""
    for etape in (Position.DEVELOPMENT, Position.CORRECTION):  # AUTOMATIQUE (§7.2)
        assert CRITERES_PAR_TYPE[etape].dimensions == ()
    for etape in (  # HUMAIN / MIXTE (§7.2) — le jugement siège là
        Position.ANALYSIS,
        Position.SPECIFICATIONS,
        Position.ARCHITECTURE,
        Position.TEST,
        Position.DELIVERY,
    ):
        assert CRITERES_PAR_TYPE[etape].dimensions


def test_criteres_effectifs_configuration_prioritaire() -> None:
    """§7.1/§3.4 — le contenu configuré prime (D44 pt 9 : la SF ne complète jamais
    silencieusement) ; à défaut, la structure du squelette s'applique."""
    assert criteres_effectifs(Position.TEST, ["suite verte"]) == ["suite verte"]
    squelette = CRITERES_PAR_TYPE[Position.TEST]
    attendues = [*squelette.controles, *squelette.dimensions]
    assert criteres_effectifs(Position.TEST, None) == attendues
    assert CONTROLE_LIVRABLE in squelette.controles
    assert CONTROLE_EXIGENCES_GELEES in squelette.controles


# -- résolution §3.4 — configuration globale + surcharge projet -----------------------


def test_resoudre_workflow_criteres_absents_par_defaut() -> None:
    """D44 pt 9 — sans configuration, aucun critère résolu (la SF ne complète pas)."""
    assert resoudre_workflow(FactorySettings(), "demo").criteres == {}


def test_resoudre_workflow_criteres_globales() -> None:
    reglages = FactorySettings(
        workflow=WorkflowGlobal(
            validation={Position.TEST: ReglesValidation(criteres=["suite verte"])}
        )
    )
    assert resoudre_workflow(reglages, "inconnu").criteres[Position.TEST] == ["suite verte"]


def test_resoudre_workflow_surcharge_projet_cle_par_cle() -> None:
    """§3.4 — la surcharge projet remplace les règles de l'étape clé par clé."""
    reglages = FactorySettings(
        workflow=WorkflowGlobal(
            validation={Position.TEST: ReglesValidation(criteres=["suite verte"])}
        ),
        projets={
            "demo": ProjetInscrit(
                root=Path("/x"),
                surcharges=SurchargesProjet(
                    validation={Position.TEST: ReglesValidation(criteres=["critère projet"])}
                ),
            )
        },
    )
    assert resoudre_workflow(reglages, "demo").criteres[Position.TEST] == ["critère projet"]


# -- consommation par validate_step (§7.1 — contrôles déterministes) ------------------


@pytest.fixture()
def projet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Settings]:
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    reglages = Settings(factory=FactorySettings(projets={"demo": ProjetInscrit(root=racine)}))
    # Les activités relisent la configuration à chaque appel (§3.5/D20) — injection
    # déterministe ici (motif E10.6) ; le chemin réel est exercé en intégration.
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    return racine, reglages


def _deposer(
    racine: Path,
    nom: str,
    position: Position,
    *,
    criteres: list[str] | None = None,
    livrable: bool = True,
) -> Path:
    dossier = racine / "states" / position.value / nom
    dossier.mkdir(parents=True)
    accepte = ["critère A"] if criteres is None else criteres
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=accepte)), encoding="utf-8"
    )
    if livrable:
        (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")
    return dossier


def _contexte(position: Position) -> dict[str, Any]:
    """Contexte épinglé D50 — construit depuis la configuration courante du test."""
    workflow = resoudre_workflow(activites._reglages_factory(), "demo")
    return contexte_validation(
        position,
        recipe_reference=workflow.recipes.get(position, "demo@v1"),
        empreinte_recipe=None,
        mode=workflow.modes.get(position, MODES_PAR_DEFAUT[position]),
        configure=workflow.criteres.get(position),
    ).model_dump(mode="json")


def _valider(racine: Path, nom: str, position: Position, succes: bool = True) -> dict[str, Any]:
    return asyncio.run(
        activites.validate_step("demo", nom, position.value, succes, _contexte(position))
    )


def _dernier_validation(racine: Path, nom: str) -> dict[str, Any]:
    """Dernier événement « Résultats des validations » d'une fonctionnalité (§12 — le
    journal est la mémoire, D24)."""
    chemin = racine / ".orchestrator" / "journal" / "events.jsonl"
    lignes = chemin.read_text(encoding="utf-8").splitlines()
    evenements = [json.loads(ligne) for ligne in lignes if ligne]
    validations = [
        e
        for e in evenements
        if e["categorie"] == "Résultats des validations" and e.get("fonctionnalite") == nom
    ]
    return validations[-1]


def test_validate_step_exigences_gelees_absentes_echec_fonctionnel(
    projet: tuple[Path, Settings],
) -> None:
    """§7.1/§4.3 — type test : Recipe conclue + marqueur présent mais exigences gelées
    absentes → mesure impossible = échec fonctionnel (§8.1) ; le routage §8.4 existant
    s'applique (test → correction, §3.3) — aucun chemin neuf n'est créé (§7.2)."""
    racine, _ = projet
    _deposer(racine, "f", Position.TEST, criteres=[])

    resultat = _valider(racine, "f", Position.TEST)

    assert resultat["deterministe_valide"] is False
    assert resultat["prochaine_etape"] == "correction"


def test_validate_step_exigences_gelees_presents_valide(
    projet: tuple[Path, Settings],
) -> None:
    """§7.1 — test avec exigences gelées présentes : mesure possible → valide, routage
    test → delivery (§3.2) — le squelette ne change pas le comportement nominal."""
    racine, _ = projet
    _deposer(racine, "f", Position.TEST)

    resultat = _valider(racine, "f", Position.TEST)

    assert resultat["deterministe_valide"] is True
    assert resultat["prochaine_etape"] == "delivery"


def test_validate_step_delivery_sans_exigences_gelees(
    projet: tuple[Path, Settings],
) -> None:
    """§7.1/§8.4 — delivery sans exigences gelées : échec fonctionnel → aucun successeur
    (blocked hors test) ; l'ancre humaine ne compense pas (§7.4)."""
    racine, _ = projet
    _deposer(racine, "f", Position.DELIVERY, criteres=[])

    resultat = _valider(racine, "f", Position.DELIVERY)

    assert resultat["deterministe_valide"] is False
    assert resultat["prochaine_etape"] is None


def test_validate_step_hors_types_geles_inchange(projet: tuple[Path, Settings]) -> None:
    """§7.1 — types non concernés (development ici) : le plancher s'applique telle
    quelle (Recipe + marqueur), sans contrôle de contrat ajouté."""
    racine, _ = projet
    dossier = racine / "states" / "development" / "f"
    dossier.mkdir(parents=True)
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")
    # Pas de feature.yaml — le plancher des types sans exigences gelées ne le lit pas.

    resultat = _valider(racine, "f", Position.DEVELOPMENT)

    assert resultat["deterministe_valide"] is True
    assert resultat["prochaine_etape"] == "test"


def test_validate_step_criteres_configuration_consignes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.1/§3.4 — la checklist configurée paraît dans le résultat et au journal
    (interface E10.10 ; §12 — le journal est la mémoire, D24)."""
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    reglages = Settings(
        factory=FactorySettings(
            workflow=WorkflowGlobal(
                validation={Position.TEST: ReglesValidation(criteres=["suite verte"])}
            ),
            projets={"demo": ProjetInscrit(root=racine)},
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    _deposer(racine, "f", Position.TEST)

    resultat = _valider(racine, "f", Position.TEST)

    assert resultat["criteres"] == ["suite verte"]
    evenement = _dernier_validation(racine, "f")
    assert evenement["donnees"]["criteres_appliques"] == ["suite verte"]


def test_validate_step_squelette_par_defaut_consigne(
    projet: tuple[Path, Settings],
) -> None:
    """§7.1 — sans configuration, la structure du squelette s'applique (critères définis
    par la SF) : contrôles + dimensions consignés au journal."""
    racine, _ = projet
    _deposer(racine, "f", Position.TEST)

    resultat = _valider(racine, "f", Position.TEST)

    squelette = CRITERES_PAR_TYPE[Position.TEST]
    assert resultat["criteres"] == [*squelette.controles, *squelette.dimensions]
    evenement = _dernier_validation(racine, "f")
    assert evenement["donnees"]["criteres_appliques"] == resultat["criteres"]


def test_validate_step_deux_etages_distincts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.1 — deux étages distincts : les critères de validation configurés ne remplacent
    jamais les critères d'acceptation gelés (contrat inchangé), et inversement."""
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    reglages = Settings(
        factory=FactorySettings(
            workflow=WorkflowGlobal(
                validation={Position.TEST: ReglesValidation(criteres=["suite verte"])}
            ),
            projets={"demo": ProjetInscrit(root=racine)},
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    dossier = _deposer(racine, "f", Position.TEST)  # gelées : ["critère A"]

    resultat = _valider(racine, "f", Position.TEST)

    texte = (dossier / "feature.yaml").read_text(encoding="utf-8")
    assert "critère A" in texte  # critères d'acceptation gelés intacts (§7.1)
    assert "suite verte" not in texte  # critères de validation hors feature.yaml (D23)
    assert resultat["criteres"] == ["suite verte"]  # checklist de validation — autre étage
