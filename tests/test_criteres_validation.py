"""E10.8/D51 — critères de validation §7.1 : registre (sept types), catalogue fermé
des contrôles déterministes, résolution (§3.4/D44 pt 9), verdicts critère par critère
(``passed`` / ``failed`` / ``not_applicable`` / ``requires_human``) et consommation par
``validate_step`` — contrôles jamais délégués à Goose (« celui qui exécute ne juge pas
son résultat »)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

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
from orchestrator.features.controles import (
    CONTROLES_DETERMINISTES,
    ControleDeterministe,
    VerdictCritere,
    evaluer_controle,
    evaluer_controles,
)
from orchestrator.features.criteres import (
    CONTROLE_EXIGENCES_GELEES,
    CONTROLE_LIVRABLE,
    CRITERES_PAR_TYPE,
    checklist_effective,
    contexte_validation,
)
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.workflows import activites
from orchestrator.workflows.taches import ContexteValidation

# -- registre §7.1 — squelette uniforme des sept types -------------------------------


def test_registre_couvre_les_sept_types_uniformement() -> None:
    """§7.1 — ensemble clos des sept étapes d'exécution (§3.1) ; squelette uniforme :
    livrable attendu et contrôles déterministes non vides pour tous les types."""
    assert set(CRITERES_PAR_TYPE) == {*ETAPES_EXECUTION}
    for squelette in CRITERES_PAR_TYPE.values():
        assert squelette.livrable_attendu  # livrable attendu (§3.1) — uniforme
        assert squelette.controles  # contrôles déterministes — jamais vides (§7.1)
        assert set(squelette.controles) <= set(CONTROLES_DETERMINISTES)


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


def test_checklist_effective_configuration_prioritaire() -> None:
    """§7.1/§3.4/D51 — le bloc configuré prime (D44 pt 9 : la SF ne complète jamais
    silencieusement ; le champ omis vaut liste vide) ; à défaut, le squelette."""
    squelette = CRITERES_PAR_TYPE[Position.TEST]
    configuree = checklist_effective(Position.TEST, [CONTROLE_LIVRABLE], ["suite verte"])
    assert configuree.controles == (CONTROLE_LIVRABLE,)
    assert configuree.appreciations == ("suite verte",)
    assert configuree.source == "configuration"
    # Bloc configuré partiel : le champ omis reste vide, jamais complété par le squelette.
    partielle = checklist_effective(Position.TEST, [CONTROLE_LIVRABLE], None)
    assert partielle.controles == (CONTROLE_LIVRABLE,)
    assert partielle.appreciations == ()
    assert partielle.source == "configuration"
    par_defaut = checklist_effective(Position.TEST, None, None)
    assert par_defaut.controles == squelette.controles
    assert par_defaut.appreciations == squelette.dimensions
    assert par_defaut.source == "squelette"
    assert CONTROLE_LIVRABLE in squelette.controles
    assert CONTROLE_EXIGENCES_GELEES in squelette.controles


# -- catalogue fermé des contrôles déterministes (D51/ADR-051) ------------------------


def test_catalogue_ferme_et_applicabilite() -> None:
    assert set(CONTROLES_DETERMINISTES) == {
        CONTROLE_LIVRABLE,
        CONTROLE_EXIGENCES_GELEES,
    }
    assert CONTROLES_DETERMINISTES[CONTROLE_LIVRABLE].etapes_applicables == frozenset(
        Position
    )
    assert CONTROLES_DETERMINISTES[CONTROLE_EXIGENCES_GELEES].etapes_applicables == {
        Position.TEST,
        Position.DELIVERY,
    }


def test_controle_livrable_present_preuve_et_motif(tmp_path: Path) -> None:
    echec = evaluer_controle(CONTROLE_LIVRABLE, tmp_path)
    assert echec.verdict == "failed" and echec.motif
    assert echec.preuve is None
    livrable = tmp_path / "livrable.md"
    livrable.write_text("# Livrable\n", encoding="utf-8")
    passe = evaluer_controle(CONTROLE_LIVRABLE, tmp_path)
    assert passe.verdict == "passed"
    assert passe.preuve == {"chemin": "livrable.md", "taille": livrable.stat().st_size}


def test_controle_exigences_gelees_preuve_et_motif(tmp_path: Path) -> None:
    absent = evaluer_controle(CONTROLE_EXIGENCES_GELEES, tmp_path)
    assert absent.verdict == "failed" and "absentes" in (absent.motif or "")
    (tmp_path / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c1", "c2"])),
        encoding="utf-8",
    )
    passe = evaluer_controle(CONTROLE_EXIGENCES_GELEES, tmp_path)
    assert passe.verdict == "passed"
    assert passe.preuve is not None
    assert passe.preuve["criteres_gelees"] == 2
    assert str(passe.preuve["empreinte_contrat"]).startswith("sha256:")
    (tmp_path / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=[])),
        encoding="utf-8",
    )
    vide = evaluer_controle(CONTROLE_EXIGENCES_GELEES, tmp_path)
    assert vide.verdict == "failed" and "vides" in (vide.motif or "")


def test_controle_inconnu_echoue_avec_motif(tmp_path: Path) -> None:
    verdict = evaluer_controle("inventé_par_erreur", tmp_path)
    assert verdict.verdict == "failed"
    assert "inconnu du catalogue" in (verdict.motif or "")


# -- résolution §3.4 — configuration globale + surcharge projet -----------------------


def test_resoudre_workflow_checklists_absentes_par_defaut() -> None:
    """D44 pt 9 — sans configuration, aucune checklist résolue (squelette à l'exécution)."""
    resolu = resoudre_workflow(FactorySettings(), "demo")
    assert resolu.controles == {} and resolu.appreciations == {}


def test_resoudre_workflow_checklists_globales() -> None:
    reglages = FactorySettings(
        workflow=WorkflowGlobal(
            validation={
                Position.TEST: ReglesValidation(
                    controles=[CONTROLE_LIVRABLE], appreciations=["suite verte"]
                )
            }
        )
    )
    resolu = resoudre_workflow(reglages, "inconnu")
    assert resolu.controles[Position.TEST] == [CONTROLE_LIVRABLE]
    assert resolu.appreciations[Position.TEST] == ["suite verte"]


def test_resoudre_workflow_surcharge_projet_cle_par_cle() -> None:
    """§3.4 — la surcharge projet remplace les règles de l'étape clé par clé."""
    reglages = FactorySettings(
        workflow=WorkflowGlobal(
            validation={
                Position.TEST: ReglesValidation(
                    controles=[CONTROLE_LIVRABLE], appreciations=["suite verte"]
                )
            }
        ),
        projets={
            "demo": ProjetInscrit(
                root=Path("/x"),
                surcharges=SurchargesProjet(
                    validation={
                        Position.TEST: ReglesValidation(
                            controles=[CONTROLE_LIVRABLE], appreciations=["critère projet"]
                        )
                    }
                ),
            )
        },
    )
    resolu = resoudre_workflow(reglages, "demo")
    assert resolu.appreciations[Position.TEST] == ["critère projet"]


def test_ancienne_cle_criteres_refusee_avec_message() -> None:
    """D51 — la clé historique ``criteres`` (chaînes libres ambiguës) est refusée."""
    with pytest.raises(ValidationError, match="« criteres » remplacée"):
        ReglesValidation.model_validate({"criteres": ["suite verte"]})


def test_checklist_configuration_invalide_refusee_au_chargement() -> None:
    cas = [
        ({"controles": ["inventé"]}, "inconnu du catalogue"),
        ({"controles": [CONTROLE_EXIGENCES_GELEES]}, "non applicable"),  # sur analysis
        (
            {"mode": ModeValidation.AUTOMATIQUE, "appreciations": ["x"]},
            "appréciations incompatibles",
        ),
        ({"controles": [], "appreciations": []}, "checklist de validation vide"),
        ({"controles": [CONTROLE_LIVRABLE, CONTROLE_LIVRABLE]}, "en double"),
        ({"appreciations": ["  "]}, "appréciation vide"),
    ]
    for regles, motif in cas:
        with pytest.raises(ValidationError, match=motif):
            FactorySettings(
                workflow=WorkflowGlobal(validation={Position.ANALYSIS: ReglesValidation(**regles)})
            )
    # Surcharge projet : mêmes invariants (étape par défaut AUTOMATIQUE : development).
    with pytest.raises(ValidationError, match="appréciations incompatibles"):
        SurchargesProjet(
            validation={Position.DEVELOPMENT: ReglesValidation(appreciations=["à apprécier"])}
        )
    # Position hors étapes d'exécution : motif explicite, jamais une erreur interne.
    with pytest.raises(ValidationError, match="hors étapes d'exécution"):
        FactorySettings(
            workflow=WorkflowGlobal(
                validation={Position.BACKLOG: ReglesValidation(controles=[CONTROLE_LIVRABLE])}
            )
        )


def test_checklist_controles_seuls_admise_en_mode_mixte() -> None:
    factory = FactorySettings(
        workflow=WorkflowGlobal(
            validation={Position.TEST: ReglesValidation(controles=[CONTROLE_LIVRABLE])}
        )
    )
    resolu = resoudre_workflow(factory, "demo")
    assert resolu.controles[Position.TEST] == [CONTROLE_LIVRABLE]
    assert resolu.appreciations[Position.TEST] == []


# -- consommation par validate_step (§7.1/D51 — verdicts critère par critère) ---------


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
    """Contexte épinglé D50/D51 — construit depuis la configuration courante du test."""
    workflow = resoudre_workflow(activites._reglages_factory(), "demo")
    return contexte_validation(
        position,
        recipe_reference=workflow.recipes.get(position, "demo@v1"),
        empreinte_recipe=None,
        mode=workflow.modes.get(position, MODES_PAR_DEFAUT[position]),
        controles=workflow.controles.get(position),
        appreciations=workflow.appreciations.get(position),
    ).model_dump(mode="json")


def _valider(
    racine: Path, nom: str, position: Position, succes: bool = True
) -> dict[str, Any]:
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
    """§7.1/§4.3/D51 — type test : Recipe conclue + marqueur présent mais le contrôle
    ``exigences_gelees_lisibles`` échoue → critère ``failed`` motivé, verdict global
    faux, routage §8.4 existant (test → correction, §3.3)."""
    racine, _ = projet
    _deposer(racine, "f", Position.TEST, criteres=[])

    resultat = _valider(racine, "f", Position.TEST)

    assert resultat["deterministe_valide"] is False
    assert resultat["prochaine_etape"] == "correction"
    verdicts = {v["id"]: v for v in resultat["criteres"]}
    assert verdicts[CONTROLE_LIVRABLE]["verdict"] == "passed"
    assert verdicts[CONTROLE_EXIGENCES_GELEES]["verdict"] == "failed"
    assert "vides" in verdicts[CONTROLE_EXIGENCES_GELEES]["motif"]
    evenement = _dernier_validation(racine, "f")
    assert evenement["donnees"]["controles_en_echec"] == [CONTROLE_EXIGENCES_GELEES]
    assert "exigences" in evenement["donnees"]["motif_echec"]


def test_validate_step_exigences_gelees_presents_valide(
    projet: tuple[Path, Settings],
) -> None:
    """§7.1/D51 — test avec exigences gelées présentes : chaque contrôle est évalué
    avec sa preuve ; les appréciations du squelette restent ``requires_human``."""
    racine, _ = projet
    _deposer(racine, "f", Position.TEST)

    resultat = _valider(racine, "f", Position.TEST)

    assert resultat["deterministe_valide"] is True
    assert resultat["prochaine_etape"] == "delivery"
    verdicts = {v["id"]: v for v in resultat["criteres"]}
    assert verdicts[CONTROLE_LIVRABLE]["verdict"] == "passed"
    assert verdicts[CONTROLE_LIVRABLE]["preuve"]["chemin"] == "livrable.md"
    assert verdicts[CONTROLE_EXIGENCES_GELEES]["verdict"] == "passed"
    assert verdicts[CONTROLE_EXIGENCES_GELEES]["preuve"]["criteres_gelees"] == 1
    appreciations = [v for v in resultat["criteres"] if v["nature"] == "appreciation"]
    assert len(appreciations) == len(CRITERES_PAR_TYPE[Position.TEST].dimensions)
    assert all(v["verdict"] == "requires_human" for v in appreciations)
    assert all(v["preuve"] is None for v in appreciations)
    assert resultat["requires_human"] is True
    assert resultat["criteres_source"] == "squelette"


def test_validate_step_squelette_en_mode_automatique_sans_appreciations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.1/D51 — les dimensions du squelette sont « le cas échéant » (modes
    humain/mixte) : une étape ``analysis`` passée en mode automatique par la
    configuration ne porte pas d'appréciation et son verdict est purement déterministe."""
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    reglages = Settings(
        factory=FactorySettings(
            workflow=WorkflowGlobal(
                validation={Position.ANALYSIS: ReglesValidation(mode=ModeValidation.AUTOMATIQUE)}
            ),
            projets={"demo": ProjetInscrit(root=racine)},
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    _deposer(racine, "f", Position.ANALYSIS)

    resultat = _valider(racine, "f", Position.ANALYSIS)

    (verdict,) = resultat["criteres"]
    assert verdict["id"] == CONTROLE_LIVRABLE and verdict["verdict"] == "passed"
    assert resultat["requires_human"] is False
    assert resultat["deterministe_valide"] is True
    assert resultat["prochaine_etape"] == "specifications"


def test_validate_step_ne_rend_aucun_critere_satisfait_sur_le_plancher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1-04/D51 — audit : ne jamais marquer un critère satisfait simplement parce que
    la Recipe a réussi ou que livrable.md existe. Un contrôle en échec fait échouer le
    verdict global alors que Recipe + marqueur sont présents."""
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    reglages = Settings(
        factory=FactorySettings(
            workflow=WorkflowGlobal(
                validation={
                    Position.TEST: ReglesValidation(controles=[CONTROLE_EXIGENCES_GELEES])
                }
            ),
            projets={"demo": ProjetInscrit(root=racine)},
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    _deposer(racine, "f", Position.TEST, criteres=[])  # livrable présent, exigences vides

    resultat = _valider(racine, "f", Position.TEST)

    assert resultat["deterministe_valide"] is False  # Recipe + livrable ne suffisent pas
    assert resultat["prochaine_etape"] == "correction"
    (verdict,) = resultat["criteres"]
    assert verdict["id"] == CONTROLE_EXIGENCES_GELEES and verdict["verdict"] == "failed"


def test_validate_step_plancher_non_tenu_criteres_vrais(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1-04/D51 — inverse : ``livrable_present`` peut passer (critère vrai) alors que
    le plancher échoue (Recipe en échec) → verdict global faux."""
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    reglages = Settings(
        factory=FactorySettings(
            workflow=WorkflowGlobal(
                validation={
                    Position.TEST: ReglesValidation(controles=[CONTROLE_LIVRABLE])
                }
            ),
            projets={"demo": ProjetInscrit(root=racine)},
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    _deposer(racine, "f", Position.TEST)  # livrable.md présent

    resultat = _valider(racine, "f", Position.TEST, succes=False)

    (verdict,) = resultat["criteres"]
    assert verdict["verdict"] == "passed"  # le critère dit sa propre vérité
    assert resultat["deterministe_valide"] is False  # le plancher §3.1 n'est pas tenu
    evenement = _dernier_validation(racine, "f")
    assert "plancher" in evenement["donnees"]["motif_echec"]


def test_validate_step_delivery_sans_exigences_gelees(
    projet: tuple[Path, Settings],
) -> None:
    """§7.1/§8.4 — delivery sans exigences gelées : contrôle en échec → échec
    fonctionnel → aucun successeur (blocked hors test) ; l'ancre humaine ne compense pas."""
    racine, _ = projet
    _deposer(racine, "f", Position.DELIVERY, criteres=[])

    resultat = _valider(racine, "f", Position.DELIVERY)

    assert resultat["deterministe_valide"] is False
    assert resultat["prochaine_etape"] is None
    verdicts = {v["id"]: v for v in resultat["criteres"]}
    assert verdicts[CONTROLE_EXIGENCES_GELEES]["verdict"] == "failed"


def test_validate_step_hors_types_geles_inchange(projet: tuple[Path, Settings]) -> None:
    """§7.1 — types non concernés (development ici) : squelette = livrable seul,
    aucune appréciation (mode automatique), sans lecture du contrat."""
    racine, _ = projet
    dossier = racine / "states" / "development" / "f"
    dossier.mkdir(parents=True)
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")
    # Pas de feature.yaml — le squelette de development ne lit pas le contrat.

    resultat = _valider(racine, "f", Position.DEVELOPMENT)

    assert resultat["deterministe_valide"] is True
    assert resultat["prochaine_etape"] == "test"
    (verdict,) = resultat["criteres"]
    assert verdict["id"] == CONTROLE_LIVRABLE and verdict["verdict"] == "passed"
    assert resultat["requires_human"] is False


def test_validate_step_criteres_configuration_consignes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.1/§3.4/D51 — la checklist configurée (contrôles + appréciations) est évaluée
    critère par critère et consignée structurée au journal."""
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    reglages = Settings(
        factory=FactorySettings(
            workflow=WorkflowGlobal(
                validation={
                    Position.TEST: ReglesValidation(
                        controles=[CONTROLE_LIVRABLE], appreciations=["suite verte"]
                    )
                }
            ),
            projets={"demo": ProjetInscrit(root=racine)},
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    _deposer(racine, "f", Position.TEST)

    resultat = _valider(racine, "f", Position.TEST)

    assert resultat["criteres_source"] == "configuration"
    assert [v["verdict"] for v in resultat["criteres"]] == ["passed", "requires_human"]
    assert resultat["criteres"][0]["id"] == CONTROLE_LIVRABLE
    assert resultat["criteres"][1]["libelle"] == "suite verte"
    evenement = _dernier_validation(racine, "f")
    assert evenement["donnees"]["criteres"] == resultat["criteres"]
    assert evenement["donnees"]["criteres_source"] == "configuration"
    assert "criteres_appliques" not in evenement["donnees"]  # schéma structuré D51


def test_validate_step_squelette_par_defaut_consigne(
    projet: tuple[Path, Settings],
) -> None:
    """§7.1/D51 — sans configuration, la structure du squelette s'applique : contrôles
    évalués, dimensions en ``requires_human``, le tout consigné au journal."""
    racine, _ = projet
    _deposer(racine, "f", Position.TEST)

    resultat = _valider(racine, "f", Position.TEST)

    squelette = CRITERES_PAR_TYPE[Position.TEST]
    assert [v["id"] for v in resultat["criteres"]] == [
        *squelette.controles,
        *[f"appreciation:{i}" for i in range(1, len(squelette.dimensions) + 1)],
    ]
    evenement = _dernier_validation(racine, "f")
    assert evenement["donnees"]["criteres"] == resultat["criteres"]


def test_validate_step_controle_inconnu_dans_le_contexte_echoue(
    projet: tuple[Path, Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """D51 — contexte altéré : contrôle inconnu → verdict ``failed`` motivé (défense)."""
    racine, reglages = projet
    _deposer(racine, "f", Position.TEST)
    contexte = contexte_validation(
        Position.TEST,
        recipe_reference="demo@v1",
        empreinte_recipe=None,
        mode=ModeValidation.MIXTE,
        controles=["inventé"],
        appreciations=[],
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    resultat = asyncio.run(
        activites.validate_step(
            "demo", "f", Position.TEST.value, True, contexte.model_dump(mode="json")
        )
    )
    (verdict,) = resultat["criteres"]
    assert verdict["verdict"] == "failed"
    assert "inconnu du catalogue" in verdict["motif"]
    assert resultat["deterministe_valide"] is False


def test_validate_step_not_applicable_ne_fait_pas_echouer(
    projet: tuple[Path, Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """D51 — un contrôle ``not_applicable`` n'est ni ``passed`` ni bloquant."""
    racine, reglages = projet
    _deposer(racine, "f", Position.TEST)

    def _sans_objet(dossier: Path) -> VerdictCritere:
        return VerdictCritere(
            id="stub",
            nature="controle",
            libelle="contrôle sans objet",
            verdict="not_applicable",
            motif="aucun objet à évaluer",
        )

    monkeypatch.setitem(
        CONTROLES_DETERMINISTES,
        "stub",
        ControleDeterministe(
            nom="stub",
            libelle="contrôle sans objet",
            etapes_applicables=frozenset(Position),
            evaluer=_sans_objet,
        ),
    )
    contexte = contexte_validation(
        Position.TEST,
        recipe_reference="demo@v1",
        empreinte_recipe=None,
        mode=ModeValidation.MIXTE,
        controles=["stub"],
        appreciations=[],
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    resultat = asyncio.run(
        activites.validate_step(
            "demo", "f", Position.TEST.value, True, contexte.model_dump(mode="json")
        )
    )
    (verdict,) = resultat["criteres"]
    assert verdict["verdict"] == "not_applicable"
    assert verdict["motif"] == "aucun objet à évaluer"
    assert resultat["deterministe_valide"] is True


def test_validate_step_appreciations_en_mode_automatique_refusees(
    projet: tuple[Path, Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    """D51 — défense : une appréciation en mode automatique (contexte altéré) rend le
    verdict global faux — aucune porte humaine ne peut la recueillir (§7.2)."""
    racine, reglages = projet
    _deposer(racine, "f", Position.DEVELOPMENT)
    contexte = contexte_validation(
        Position.DEVELOPMENT,
        recipe_reference="demo@v1",
        empreinte_recipe=None,
        mode=ModeValidation.AUTOMATIQUE,
        controles=[CONTROLE_LIVRABLE],
        appreciations=["à apprécier"],
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    resultat = asyncio.run(
        activites.validate_step(
            "demo", "f", Position.DEVELOPMENT.value, True, contexte.model_dump(mode="json")
        )
    )
    assert resultat["deterministe_valide"] is False
    evenement = _dernier_validation(racine, "f")
    assert "appréciations en mode automatique" in evenement["donnees"]["motif_echec"]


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
                validation={
                    Position.TEST: ReglesValidation(
                        controles=[CONTROLE_LIVRABLE], appreciations=["suite verte"]
                    )
                }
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
    assert [v["libelle"] for v in resultat["criteres"]] == [
        "marqueur livrable livrable.md présent (§3.1)",
        "suite verte",
    ]


def test_evaluer_controles_un_verdict_par_critere(tmp_path: Path) -> None:
    (tmp_path / "livrable.md").write_text("# Livrable\n", encoding="utf-8")
    verdicts = evaluer_controles(Position.TEST, [CONTROLE_LIVRABLE], tmp_path)
    assert len(verdicts) == 1 and verdicts[0].verdict == "passed"
    assert verdicts[0].preuve is not None
    # Empreinte du contrat = SHA-256 du fichier lu (preuve reproductible).
    (tmp_path / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])),
        encoding="utf-8",
    )
    verdicts = evaluer_controles(Position.TEST, [CONTROLE_EXIGENCES_GELEES], tmp_path)
    attendu = hashlib.sha256((tmp_path / "feature.yaml").read_bytes()).hexdigest()
    assert verdicts[0].preuve == {
        "criteres_gelees": 1,
        "empreinte_contrat": f"sha256:{attendu}",
    }


def test_contexte_validation_valide_ses_champs_d51() -> None:
    """D51 — le contexte épinglé porte contrôles + appréciations séparés (contrat clos)."""
    ctx = ContexteValidation(
        etape=Position.TEST,
        recipe_reference="demo@v1",
        empreinte_recipe=None,
        mode=ModeValidation.MIXTE,
        controles=[CONTROLE_LIVRABLE],
        appreciations=["suite verte"],
        criteres_source="configuration",
        livrable_attendu="vérification de la fonctionnalité (§3.1)",
        exigences_gelees_requises=True,
    )
    assert ctx.controles == [CONTROLE_LIVRABLE]
    assert ctx.appreciations == ["suite verte"]
    with pytest.raises(ValidationError):
        ContexteValidation.model_validate(
            {
                **ctx.model_dump(mode="json"),
                "criteres": ["ancien"],
            }
        )
