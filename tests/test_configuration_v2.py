"""Jalon E10.1 — Section ``factory:`` de la configuration (D26, D39 → D44).

Vérifie l'extension additive de la configuration V2 : valeurs par défaut
complètes (la V1 continue de tourner sans section), plancher d'intervalle 5 s
(D26), clés inconnues refusées à tous les étages (D7), périmètre d'activation
limité aux sept étapes d'exécution (D44), arcs interdits bloquant le démarrage
(§3.6/D44), ancre humaine de ``delivery`` jamais supprimée (§7.4/D30), registre
de projets ancré sur la racine du dépôt (D33/D44) et résolution des surcharges
par projet avec héritage dynamique (§3.4).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from orchestrator.config import (
    MODES_PAR_DEFAUT,
    REPO_ROOT,
    FactorySettings,
    ModeValidation,
    ReglesValidation,
    Settings,
    SurchargesProjet,
    WorkflowGlobal,
    load_settings,
    resoudre_workflow,
)
from orchestrator.features.graph import (
    ARCS_PAR_DEFAUT,
    construire_graphe_effectif,
    depuis_paires,
    successeurs_effectifs,
)
from orchestrator.features.positions import ETAPES_EXECUTION, Position

# ---------------------------------------------------------------------------
# Défauts complets — la V1 continue de tourner sans section factory (D36/B1)
# ---------------------------------------------------------------------------


def test_defaut_sans_section() -> None:
    reglages = Settings()
    assert reglages.factory.scan_interval_s == 60  # §10, D26
    assert reglages.factory.execution.max_duration_s == 7_200  # C5/D43 provisoire
    assert reglages.factory.execution.grace_period_s == 60  # C5/D43 provisoire
    assert reglages.factory.execution.max_concurrent_workflows == 4  # D44 provisoire
    assert reglages.factory.workflow.enabled_steps == list(ETAPES_EXECUTION)


def test_configuration_reelle_charge() -> None:
    # Le fichier de configuration du dépôt porte la section factory (défauts D43/D44).
    reglages = load_settings()
    assert reglages.factory.scan_interval_s == 60


# ---------------------------------------------------------------------------
# Strictitude D7 — clés inconnues refusées à tous les étages, plancher D26
# ---------------------------------------------------------------------------


def test_plancher_intervalle_cinq_secondes() -> None:
    with pytest.raises(ValidationError):
        FactorySettings(scan_interval_s=3)  # D26 : plancher 5 s
    assert FactorySettings(scan_interval_s=5).scan_interval_s == 5


def test_cle_inconnue_refusee_factory() -> None:
    with pytest.raises(ValidationError):
        FactorySettings(scan_intervall_s=60)  # frappe : jamais de repli silencieux


def test_cle_inconnue_refusee_execution() -> None:
    with pytest.raises(ValidationError):
        FactorySettings(execution={"max_duration": 10})  # frappe sur borne C5


# ---------------------------------------------------------------------------
# Périmètre d'activation (D44) — sept étapes d'exécution uniquement
# ---------------------------------------------------------------------------


def test_etapes_hors_activation_refusees() -> None:
    with pytest.raises(ValidationError, match="D44"):
        WorkflowGlobal(enabled_steps=[Position.ANALYSIS, Position.BACKLOG])


def test_etapes_en_double_refusees() -> None:
    with pytest.raises(ValidationError, match="double"):
        WorkflowGlobal(enabled_steps=[Position.TEST, Position.TEST])


# ---------------------------------------------------------------------------
# Arcs interdits — le démarrage est bloqué (défense en profondeur, D7/D44)
# ---------------------------------------------------------------------------


def test_transition_interdite_bloque_le_demarrage() -> None:
    with pytest.raises(ValidationError, match="interdiction 1"):
        WorkflowGlobal(transitions=[["correction", "delivery"]])


def test_noeud_structurel_en_configuration_refuse() -> None:
    with pytest.raises(ValidationError, match="nœud structurel"):
        WorkflowGlobal(transitions=[["delivery", "completed"]])


def test_surcharges_transition_interdite_refusees() -> None:
    with pytest.raises(ValidationError, match="interdiction 4"):
        SurchargesProjet(transitions=[["analysis", "delivery"]])


# ---------------------------------------------------------------------------
# Recipes — format <bundle>@<libellé> (sélection §6.1, agencement D42)
# ---------------------------------------------------------------------------


def test_recipes_format_valide() -> None:
    factory = FactorySettings(workflow={"recipes": {"analysis": "analyse-besoin@v1"}})
    assert factory.workflow.recipes[Position.ANALYSIS] == "analyse-besoin@v1"


@pytest.mark.parametrize(
    "reference", ["BUNDLE v1!", "sans-a-robase", "bundle@", "@v1", "bundle@libellé espace"]
)
def test_recipes_format_invalide(reference: str) -> None:
    # Format <bundle>@<libellé> validé à la construction (sélection §6.1, D42).
    with pytest.raises(ValidationError):
        FactorySettings(workflow={"recipes": {"analysis": reference}})


# ---------------------------------------------------------------------------
# Ancre humaine de delivery (§7.4, D30) — jamais supprimée par surcharge
# ---------------------------------------------------------------------------


def test_ancre_delivery_mode_automatique_refuse() -> None:
    with pytest.raises(ValidationError, match="§7.4"):
        WorkflowGlobal(validation={Position.DELIVERY: ReglesValidation(mode="automatique")})


def test_ancre_delivery_mixte_admis() -> None:
    # Mixte : contrôles automatiques puis approbation humaine — la validation
    # finale demeure humaine (§7.4), l'ancre n'est pas supprimée.
    workflow = WorkflowGlobal(validation={Position.DELIVERY: ReglesValidation(mode="mixte")})
    assert workflow.validation[Position.DELIVERY].mode is ModeValidation.MIXTE


def test_ancre_delivery_refusee_en_surcharges() -> None:
    with pytest.raises(ValidationError, match="§7.4"):
        SurchargesProjet(validation={Position.DELIVERY: ReglesValidation(mode="automatique")})


# ---------------------------------------------------------------------------
# Registre de projets (D44) — clés slug, racines ancrées sur le dépôt
# ---------------------------------------------------------------------------


def test_registre_racine_ancree_sur_le_depot() -> None:
    factory = FactorySettings(projets={"demo": {"root": "projects/demo"}})
    root = factory.projets["demo"].root  # type: ignore[index]
    assert root.is_absolute() and REPO_ROOT in root.parents


def test_registre_cle_slug_refusee() -> None:
    with pytest.raises(ValidationError):
        FactorySettings(projets={"Demo Projet": {"root": "projects/demo"}})


# ---------------------------------------------------------------------------
# Résolution du workflow effectif — héritage dynamique (§3.4, D44)
# ---------------------------------------------------------------------------


def test_resolution_sans_surcharge() -> None:
    factory = FactorySettings()
    resolu = resoudre_workflow(factory, "projet-inconnu-au-registre")
    assert resolu.etapes_activees == frozenset(ETAPES_EXECUTION)
    assert resolu.arcs == ARCS_PAR_DEFAUT  # arcs par défaut §3.2/§3.3 + D14
    assert resolu.modes == MODES_PAR_DEFAUT  # matrice §7.2 (D30)


def test_matrice_modes_par_defaut() -> None:
    # §7.2 : humain pour analysis/specifications/architecture/delivery, automatique
    # pour development/correction, mixte pour test — ancre §7.4 pour delivery.
    assert MODES_PAR_DEFAUT[Position.TEST] is ModeValidation.MIXTE
    assert MODES_PAR_DEFAUT[Position.DEVELOPMENT] is ModeValidation.AUTOMATIQUE
    assert MODES_PAR_DEFAUT[Position.DELIVERY] is ModeValidation.HUMAIN
    assert set(MODES_PAR_DEFAUT) == frozenset(ETAPES_EXECUTION)


def test_resolution_surcharges_remplacent_le_global() -> None:
    # Surcharge cohérente au sens D48 : delivery reste active et les arcs nominaux,
    # avec test/specifications/architecture/correction désactivées, se compriment en
    # ready → analysis → development → delivery.
    transitions = [
        ["ready", "analysis"],
        ["analysis", "specifications"],
        ["specifications", "architecture"],
        ["architecture", "development"],
        ["development", "test"],
        ["test", "delivery"],
    ]
    factory = FactorySettings(
        projets={
            "demo": {
                "root": REPO_ROOT / "projects" / "demo",
                "surcharges": {
                    "enabled_steps": ["analysis", "development", "delivery"],
                    # La surcharge se remplace entière (§3.4) — arcs nominaux valides (§3.6).
                    "transitions": transitions,
                },
            }
        }
    )
    resolu = resoudre_workflow(factory, "demo")
    assert resolu.etapes_activees == frozenset(
        {Position.ANALYSIS, Position.DEVELOPMENT, Position.DELIVERY}
    )
    # Remplacement intégral (§3.4) : les arcs par défaut ne subsistent pas.
    assert resolu.arcs == depuis_paires(
        [(Position(source), Position(cible)) for source, cible in transitions]
    )


# ---------------------------------------------------------------------------
# D48/ADR-048 — invariants d'un graphe exécutable, validés au chargement
# ---------------------------------------------------------------------------


def test_graphe_non_executable_refuse_au_chargement() -> None:
    # G1 — delivery désactivée : le chargement échoue (doctrine D7), nommant le niveau.
    with pytest.raises(ValidationError, match="Graphe de transition non exécutable"):
        FactorySettings(
            workflow={
                "enabled_steps": [
                    str(etape) for etape in ETAPES_EXECUTION if etape is not Position.DELIVERY
                ]
            }
        )


def test_graphe_partiel_refuse_au_chargement() -> None:
    # G2/G3 — transitions partielles : ready et étapes sans successeur effectif.
    with pytest.raises(ValidationError, match="« ready »"):
        FactorySettings(workflow={"transitions": []})
    with pytest.raises(ValidationError, match="« analysis » : aucun successeur effectif"):
        FactorySettings(workflow={"transitions": [["ready", "analysis"]]})


def test_surcharge_projet_graphe_incoherent_refusee() -> None:
    # L'invariant porte sur le workflow résolu (global + surcharges), pas sur la
    # seule déclaration du projet : le motif nomme le projet fautif.
    with pytest.raises(ValidationError, match="projet « demo »"):
        FactorySettings(
            projets={
                "demo": {
                    "root": REPO_ROOT / "projects" / "demo",
                    "surcharges": {"transitions": [["ready", "analysis"]]},
                }
            }
        )


def test_load_settings_refuse_graphe_inexecutable(tmp_path: Path) -> None:
    # Doctrine D7 — une configuration non exécutable bloque le démarrage (chargement).
    chemin = tmp_path / "config.yaml"
    chemin.write_text("factory:\n  workflow:\n    transitions: []\n", encoding="utf-8")
    with pytest.raises(ValidationError, match="Graphe de transition non exécutable"):
        load_settings(chemin)


def test_surcharge_projet_graphe_coherent_valide() -> None:
    # Même surcharge que ci-dessus complétée : le graphe effectif redevient exécutable.
    transitions = [
        ["ready", "analysis"],
        ["analysis", "specifications"],
        ["specifications", "architecture"],
        ["architecture", "development"],
        ["development", "test"],
        ["test", "delivery"],
        ["test", "correction"],
        ["correction", "test"],
    ]
    factory = FactorySettings(
        projets={
            "demo": {
                "root": REPO_ROOT / "projects" / "demo",
                "surcharges": {"transitions": transitions},
            }
        }
    )
    assert resoudre_workflow(factory, "demo").arcs == depuis_paires(
        [(Position(source), Position(cible)) for source, cible in transitions]
    )


# ---------------------------------------------------------------------------
# D49/ADR-049 — graphes personnalisés admis (désactivations) et refus du réordonnancement
# ---------------------------------------------------------------------------


def test_graphe_sans_correction_admis() -> None:
    # Correction désactivée : graphe exécutable ; l'arc test → correction disparaît du
    # graphe effectif, le succès de test suit delivery (l'échec suit blocked, §8.4).
    actives = [str(e) for e in ETAPES_EXECUTION if e is not Position.CORRECTION]
    resolu = resoudre_workflow(
        FactorySettings(workflow={"enabled_steps": actives}), "demo"
    )
    assert Position.CORRECTION not in resolu.etapes_activees
    effectif = construire_graphe_effectif(resolu.etapes_activees, resolu.arcs)
    assert successeurs_effectifs(effectif, Position.TEST) == frozenset({Position.DELIVERY})


def test_graphe_sans_test_ni_correction_compresse_developpement_delivery() -> None:
    # Test et correction désactivés : compression development → delivery (§3.6).
    actives = [
        str(e) for e in ETAPES_EXECUTION if e not in (Position.TEST, Position.CORRECTION)
    ]
    resolu = resoudre_workflow(
        FactorySettings(workflow={"enabled_steps": actives}), "demo"
    )
    effectif = construire_graphe_effectif(resolu.etapes_activees, resolu.arcs)
    assert successeurs_effectifs(effectif, Position.DEVELOPMENT) == frozenset(
        {Position.DELIVERY}
    )
    assert Position.TEST not in resolu.etapes_activees
    assert Position.CORRECTION not in resolu.etapes_activees


@pytest.mark.parametrize(
    ("arc", "motif"),
    [
        (["delivery", "test"], "aucun arc sortant de delivery"),
        (["test", "specifications"], "arc arrière interdit"),
        (["architecture", "specifications"], "arc arrière interdit"),
        (["specifications", "test"], "contournement d'étape"),
    ],
)
def test_reordonnancement_refuse_au_chargement(arc: list[str], motif: str) -> None:
    # Option A (D48/D49) : le réordonnancement n'est pas un graphe valide — refus au
    # chargement avec motif (doctrine D7), jamais découvert à l'exécution.
    transitions = [[a.source.value, a.cible.value] for a in ARCS_PAR_DEFAUT] + [arc]
    with pytest.raises(ValidationError, match=motif):
        FactorySettings(workflow={"transitions": transitions})


def test_echange_d_etapes_refuse_au_chargement() -> None:
    # Réordonnancement par échange (specifications ↔ architecture) : arc arrière refusé.
    transitions = [
        ["ready", "analysis"],
        ["analysis", "specifications"],
        ["architecture", "specifications"],
        ["specifications", "architecture"],
        ["architecture", "development"],
        ["development", "test"],
        ["test", "delivery"],
        ["test", "correction"],
        ["correction", "test"],
    ]
    with pytest.raises(ValidationError, match="arc arrière interdit"):
        FactorySettings(workflow={"transitions": transitions})


def test_resolution_recettes_fusion_cle_par_cle() -> None:
    factory = FactorySettings(
        workflow={"recipes": {"analysis": "global-a@v1", "development": "global-d@v1"}},
        projets={
            "demo": {
                "root": REPO_ROOT / "projects" / "demo",
                "surcharges": {"recipes": {"development": "projet-d@v2"}},
            }
        },
    )
    resolu = resoudre_workflow(factory, "demo")
    # §3.4 : la propriété non surchargée hérite ; la clé portée par le projet prime.
    assert resolu.recipes == {
        Position.ANALYSIS: "global-a@v1",
        Position.DEVELOPMENT: "projet-d@v2",
    }


def test_resolution_modes_surcharge_globale() -> None:
    factory = FactorySettings(
        workflow={"validation": {"test": ReglesValidation(mode=ModeValidation.AUTOMATIQUE)}}
    )
    resolu = resoudre_workflow(factory, "demo")
    assert resolu.modes[Position.TEST] is ModeValidation.AUTOMATIQUE  # surcharge globale
    assert resolu.modes[Position.DELIVERY] is ModeValidation.HUMAIN  # ancre §7.4 intacte
    assert resolu.modes[Position.ANALYSIS] is ModeValidation.HUMAIN  # matrice §7.2
