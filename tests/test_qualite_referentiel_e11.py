"""E11-F05 — Référentiel qualité strict (lots/tests Tier 1).

Couvre : socle commun ``configuration/qualite-commune.yaml`` (schéma strict,
empreinte canonique, rejets explicites — jamais de repli vide), fusion additive
socle + ajouts projet (REC-016 : le retrait d'un contrôle commun est inopposable),
instantané immuable épinglé au lancement (REC-015), évaluation par moteurs
propriétaires avec les cinq états (passed/failed/not_run/requires_human/
not_applicable — ARB-04), porte §9.5 (REC-013/REC-014), politiques d'échec
préclassées, compatibilité descendante des contextes E10 (migration douce) et
affichage honnête sur la fiche projet.

Aucun serveur Temporal ni Goose : activités appelées directement, configuration
temporaire via ``SOFTWARE_FACTORY_CONFIG``, stock atelier synthétique.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.config import (
    MODES_PAR_DEFAUT,
    FactorySettings,
    ModeValidation,
    ProjetInscrit,
    Settings,
)
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.criteres import contexte_validation
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.pilote import qualite as q
from orchestrator.workflows import activites

# -- Utilitaires ---------------------------------------------------------------------------


def _entree(id_: str, etapes: list[str], **extras: Any) -> dict[str, Any]:
    return {"id": id_, "libelle": f"Contrôle {id_}", "etapes": etapes, **extras}


TOUTES_ETAPES = [e.value for e in ETAPES_EXECUTION]


def _ecrire_socle(chemin: Path, entrees: list[dict[str, Any]], *, version: int = 1) -> None:
    corps = {"version": version, "controles": entrees}
    chemin.write_text(
        yaml.safe_dump(corps, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def _socle_demo(tmp_path: Path) -> Path:
    chemin = tmp_path / "socle.yaml"
    _ecrire_socle(
        chemin,
        [
            _entree("livrable_present", TOUTES_ETAPES),
            _entree("exigences_gelees_lisibles", ["test", "delivery"]),
            _entree("empreinte_recipe_verifiee", TOUTES_ETAPES, obligatoire=False),
        ],
    )
    return chemin


def _instantane(
    etape: Position,
    entrees: list[q.EntreeInstantanee],
    *,
    empreinte: str = "sha256:" + "a" * 64,
) -> q.InstantaneQualite:
    return q.InstantaneQualite(etape=etape, empreinte_socle=empreinte, entrees=tuple(entrees))


def _entree_inst(
    id_: str,
    *,
    obligatoire: bool = True,
    politique: str = "correction_test",
    origine: str = "socle_commun",
) -> q.EntreeInstantanee:
    return q.EntreeInstantanee(
        id=id_,
        libelle=f"Contrôle {id_}",
        origine=origine,  # type: ignore[arg-type]
        obligatoire=obligatoire,
        politique_echec=politique,  # type: ignore[arg-type]
        not_applicable_autorise=False,
    )


def _contexte_legacy(reglages: FactorySettings, etape: Position) -> dict[str, Any]:
    """Contexte E10 classique (sans référentiel) — réplique du harnois existant."""
    workflow = activites.resoudre_workflow(reglages, "demo")
    return (
        contexte_validation(
            etape,
            recipe_reference="demo@v1",
            empreinte_recipe=None,
            mode=workflow.modes.get(etape, MODES_PAR_DEFAUT[etape]),
            controles=workflow.controles.get(etape),
            appreciations=workflow.appreciations.get(etape),
        ).model_dump(mode="json")
    )


def _avec_referentiel(contexte: dict[str, Any], instantane: q.InstantaneQualite) -> dict[str, Any]:
    copie = dict(contexte)
    copie["referentiel"] = instantane.model_dump(mode="json")
    return copie


def _journal(racine: Path) -> list[dict[str, Any]]:
    chemin = racine / ".orchestrator" / "journal" / "events.jsonl"
    if not chemin.exists():
        return []
    lignes = chemin.read_text(encoding="utf-8").splitlines()
    return [json.loads(ligne) for ligne in lignes if ligne.strip()]


@pytest.fixture()
def projet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Settings]:
    """Projet temporaire + injections déterministes des activités (harnois E10)."""
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    dossier = racine / "states" / "ready" / "f"
    dossier.mkdir()
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    reglages = Settings(factory=FactorySettings(projets={"demo": ProjetInscrit(root=racine)}))
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    return racine, reglages


# -- Chargement du socle : schéma strict, empreinte, rejets explicites -----------------------


def test_socle_livre_conforme_arb03() -> None:
    """Le socle livré suit l'inventaire minimal ARB-03 (adopté) — trois contrôles,
    deux obligatoires, la revérification d'empreinte facultative par prudence."""
    socle = q.charger_socle()  # chemin par défaut : configuration/qualite-commune.yaml
    assert [e.id for e in socle.controles] == [
        "livrable_present",
        "exigences_gelees_lisibles",
        "empreinte_recipe_verifiee",
    ]
    par_id = {e.id: e for e in socle.controles}
    assert par_id["livrable_present"].obligatoire is True
    assert par_id["exigences_gelees_lisibles"].obligatoire is True
    assert par_id["empreinte_recipe_verifiee"].obligatoire is False
    assert all(e.politique_echec == "correction_test" for e in socle.controles)
    assert socle.empreinte.startswith("sha256:")
    assert par_id["exigences_gelees_lisibles"].etapes == (Position.TEST, Position.DELIVERY)


def test_empreinte_canonique_stable_face_aux_formattages(tmp_path: Path) -> None:
    """L'empreinte porte sur la forme canonique : commentaires et mise en forme ne
    changent rien ; toute évolution de contenu change l'empreinte (traçabilité)."""
    entrees = [_entree("livrable_present", ["analysis"])]
    premier = tmp_path / "a.yaml"
    _ecrire_socle(premier, entrees)
    charge_a = q.charger_socle(premier)

    texte = premier.read_text(encoding="utf-8")
    (tmp_path / "b.yaml").write_text("# commentaire ajouté\n" + texte, encoding="utf-8")
    charge_b = q.charger_socle(tmp_path / "b.yaml")
    assert charge_b.empreinte == charge_a.empreinte

    modifie = tmp_path / "c.yaml"
    _ecrire_socle(modifie, [{**entrees[0], "libelle": "Autre définition"}])
    assert q.charger_socle(modifie).empreinte != charge_a.empreinte


@pytest.mark.parametrize(
    "fabriquer",
    [
        pytest.param(lambda c: None, id="fichier_absent"),
        pytest.param(
            lambda c: c.write_text("- pas\n- un\n- mapping\n", encoding="utf-8"),
            id="racine_liste",
        ),
        pytest.param(
            lambda c: c.write_text("version: 1\n", encoding="utf-8"),
            id="controles_manquants",
        ),
        pytest.param(
            lambda c: _ecrire_socle(
                c,
                [{"id": "x", "libelle": "X", "etapes": ["analysis"], "inconnu": 1}],
            ),
            id="cle_inconnue",
        ),
        pytest.param(
            lambda c: _ecrire_socle(c, [_entree("fantome", ["analysis"])]), id="moteur_inconnu"
        ),
        pytest.param(
            lambda c: _ecrire_socle(c, [_entree("livrable_present", [])]), id="etapes_vides"
        ),
        pytest.param(
            lambda c: _ecrire_socle(c, [_entree("livrable_present", ["backlog"])]),
            id="etape_hors_execution",
        ),
        pytest.param(
            lambda c: _ecrire_socle(
                c,
                [
                    _entree("livrable_present", ["analysis"]),
                    _entree("livrable_present", ["test"]),
                ],
            ),
            id="identifiants_dupliques",
        ),
        pytest.param(
            lambda c: _ecrire_socle(
                c, [{"id": "livrable_present", "libelle": " ", "etapes": ["analysis"]}]
            ),
            id="libelle_vide",
        ),
    ],
)
def test_chargement_refuse_explicite_jamais_de_repli_vide(
    tmp_path: Path, fabriquer: Any
) -> None:
    """Doctrine D7 + contrainte d'intégration E11 : toute défaillance du socle est
    refusée avec un motif honnête — jamais un socle vide ni un repli silencieux."""
    chemin = tmp_path / "socle.yaml"
    fabriquer(chemin)
    with pytest.raises(q.ReferentielRefuseError) as attrape:
        q.charger_socle(chemin)
    assert str(attrape.value)  # motif toujours présent


# -- Fusion socle + ajouts projet : additivité seule (REC-016) ------------------------------


def test_instantane_socle_seul_couvre_l_etape(tmp_path: Path) -> None:
    socle = q.charger_socle(_socle_demo(tmp_path))
    instantane = q.instantaner(Position.TEST, socle, None)
    assert [(e.id, e.origine) for e in instantane.entrees] == [
        ("livrable_present", "socle_commun"),
        ("exigences_gelees_lisibles", "socle_commun"),
        ("empreinte_recipe_verifiee", "socle_commun"),
    ]
    assert instantane.empreinte_socle == socle.empreinte


def test_rec016_retrait_du_socle_inopposable(tmp_path: Path) -> None:
    """REC-016 : un projet qui ne configure QUE exigences gelées pour ``test`` ne
    retire pas pour autant les autres entrées du socle — la fusion réinjecte le
    socle applicables ; aucune checklist projet ne peut affaiblir le socle."""
    socle = q.charger_socle(_socle_demo(tmp_path))
    instantane = q.instantaner(Position.TEST, socle, ["exigences_gelees_lisibles"])
    ids = {e.id: e.origine for e in instantane.entrees}
    assert ids["livrable_present"] == "socle_commun"  # présent malgré le « retrait »
    assert ids["empreinte_recipe_verifiee"] == "socle_commun"
    assert ids["exigences_gelees_lisibles"] == "socle_commun"  # déduplication — socle prime
    assert len(instantane.entrees) == 3  # aucune entrée dupliquée


def test_ajout_projet_est_additif(tmp_path: Path) -> None:
    """Un identifiant catalogue supplémentaire devient une entrée ``ajout_projet``
    contraignante par défaut (posture stricte — l'assouplissement revient au
    propriétaire)."""
    chemin = tmp_path / "socle-minimal.yaml"
    _ecrire_socle(chemin, [_entree("livrable_present", TOUTES_ETAPES)])
    socle = q.charger_socle(chemin)
    instantane = q.instantaner(
        Position.ANALYSIS, socle, ["livrable_present", "exigences_gelees_lisibles"]
    )
    par_id = {e.id: e for e in instantane.entrees}
    assert par_id["livrable_present"].origine == "socle_commun"
    ajout = par_id["exigences_gelees_lisibles"]
    assert ajout.origine == "ajout_projet"
    assert ajout.obligatoire is True
    assert ajout.politique_echec == "correction_test"


def test_ajout_projet_moteur_inconnu_refuse(tmp_path: Path) -> None:
    """D51 : aucun contrôle libre inventé — un ajout sans moteur connu est refusé
    bruyamment (doctrine D7), jamais accepté puis ignoré."""
    socle = q.charger_socle(_socle_demo(tmp_path))
    with pytest.raises(q.ReferentielRefuseError, match="moteur inconnu|sans moteur"):
        q.instantaner(Position.ANALYSIS, socle, ["controle_fantaisiste"])


# -- Évaluation : cinq états, preuve/motif, ARB-04 ------------------------------------------


def test_verdicts_livrable_preuve_ou_motif(tmp_path: Path) -> None:
    dossier = tmp_path / "etape"
    dossier.mkdir()
    socle = q.charger_socle(_socle_demo(tmp_path))
    instantane = q.instantaner(Position.ANALYSIS, socle, None)
    avant = q.evaluer_instantane(
        instantane, dossier, recipe_reference="demo@v1", empreinte_recipe=None
    )
    livrable = next(v for v in avant if v.id == "livrable_present")
    assert livrable.verdict == "failed" and livrable.motif  # motif explicite, jamais nu
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")
    apres = q.evaluer_instantane(
        instantane, dossier, recipe_reference="demo@v1", empreinte_recipe=None
    )
    livrable = next(v for v in apres if v.id == "livrable_present")
    assert livrable.verdict == "passed" and livrable.preuve  # preuve = faits observés


def test_moteur_absent_produit_not_run_bloquant(tmp_path: Path) -> None:
    """REC-014 (état) : un contrôle figé sans moteur exécutable vaut ``not_run``
    motivé — jamais un ``passed`` par défaut ; obligatoire ⇒ progression interdite."""
    instantane = _instantane(Position.ANALYSIS, [_entree_inst("fantome")])
    verdicts = q.evaluer_instantane(
        instantane, tmp_path, recipe_reference="demo@v1", empreinte_recipe=None
    )
    assert verdicts[0].verdict == "not_run"
    assert "catalogue fermé" in (verdicts[0].motif or "")
    porte = q.porte_progression(verdicts, instantane)
    assert porte.bloquant is True and porte.imposer_blocage_humain is False


def test_sans_objet_arb04_normalise() -> None:
    """ARB-04 : « sans objet » n'existe que si le contrôle le déclare ET qu'une
    justification l'accompagne ; sinon conversion honnête en échec motivé."""
    autorise = _entree_inst("x", origine="socle_commun")
    autorise = autorise.model_copy(update={"not_applicable_autorise": True})
    from orchestrator.features.controles import VerdictCritere

    sans_objet = VerdictCritere(
        id="x", nature="controle", libelle="X", verdict="not_applicable"
    )
    converti = q._normaliser_sans_objet(_entree_inst("x"), sans_objet)
    assert converti.verdict == "failed" and "non autorisé" in (converti.motif or "")
    sans_justification = q._normaliser_sans_objet(autorise, sans_objet)
    assert sans_justification.verdict == "failed"
    assert "justification" in (sans_justification.motif or "")
    justifie = sans_objet.model_copy(update={"justification": "phase non concernée"})
    assert q._normaliser_sans_objet(autorise, justifie).verdict == "not_applicable"


@pytest.fixture()
def stock_atelier(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Path, str]]:
    """Stock atelier synthétique + configuration temporaire (recipes_root isolé)."""
    from orchestrator.executors.goose import resoudre_reference

    stock = tmp_path / "stock"
    (stock / "bundle-demo" / "recette-un").mkdir(parents=True)
    (stock / "bundle-demo" / "recette-un" / "recipe.yaml").write_text(
        "nom: recette un\nversion: 1\n", encoding="utf-8"
    )
    _, empreinte = resoudre_reference("bundle-demo@recette-un", stock)
    storage = tmp_path / "storage"
    storage.mkdir()
    logs = tmp_path / "logs"
    chemin = tmp_path / "config.yaml"
    chemin.write_text(
        yaml.safe_dump(
            {
                "storage": {"projects_root": str(storage), "recipes_root": str(stock)},
                "logging": {"root": str(logs)},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin))
    yield stock, empreinte


@pytest.mark.parametrize(
    ("reference", "epinglee", "attendu"),
    [
        ("bundle-demo@recette-un", None, "not_run"),  # épinglage best effort manqué
        ("bundle-demo@recette-un", "__EMPREINTE__", "passed"),  # identique — conforme
        ("bundle-demo@recette-un", "sha256:" + "0" * 64, "failed"),  # divergence — altération
        ("bundle-inconnu@recette", "__EMPREINTE__", "failed"),  # irrésoluble dans le stock
    ],
)
def test_empreinte_recipe_verifiee(
    stock_atelier: tuple[Path, str],
    tmp_path: Path,
    reference: str,
    epinglee: str | None,
    attendu: str,
) -> None:
    """Moteur contextuel ARB-03 : la revérification compare l'empreinte épinglée au
    stock courant — conformité, divergence, absence ou indisponibilité sont distinguées
    honnêtement (jamais de réussite supposée)."""
    _, empreinte_reelle = stock_atelier
    valeur = empreinte_reelle if epinglee == "__EMPREINTE__" else epinglee
    instantane = _instantane(
        Position.ANALYSIS, [_entree_inst(q.MOTEUR_EMPREINTE_RECIPE, obligatoire=False)]
    )
    verdicts = q.evaluer_instantane(
        instantane, tmp_path, recipe_reference=reference, empreinte_recipe=valeur
    )
    assert verdicts[0].verdict == attendu
    if attendu == "passed":
        preuve = verdicts[0].preuve or {}
        assert preuve["empreinte_epinglee"] == preuve["empreinte_stock"]
    if attendu in ("failed", "not_run"):
        assert verdicts[0].motif  # motif explicite systématique


# -- Borne de validation : porte §9.5, politiques, migration douce --------------------------


def test_rec013_echec_obligatoire_suivi_du_cycle_correction_test(
    projet: tuple[Path, Settings],
) -> None:
    """REC-013 : contrôle obligatoire en échec avec politique ``correction_test`` —
    progression interdite, routage par le graphe effectif existant (test→correction)."""
    racine, reglages = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / "test" / "f")
    dossier = racine / "states" / "test" / "f"
    dossier.joinpath("feature.yaml").unlink()  # exigences gelées absentes → échec
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")  # plancher tenu

    socle = q.charger_socle(_socle_demo(Path(racine)))
    instantane = q.instantaner(Position.TEST, socle, None)
    contexte = _avec_referentiel(_contexte_legacy(reglages.factory, Position.TEST), instantane)

    resultat = asyncio.run(
        activites.validate_step("demo", "f", Position.TEST.value, True, contexte)
    )

    assert resultat["deterministe_valide"] is False  # §9.5 — obligatoire en échec
    assert resultat["prochaine_etape"] == Position.CORRECTION.value  # cycle E10 permis
    evenement = _journal(racine)[-1]
    assert evenement["donnees"]["motif_echec"].startswith("contrôles bloquants (§9.5)")
    assert evenement["donnees"]["referentiel_empreinte"] == instantane.empreinte_socle


def test_rec014_not_run_obligatoire_interdit_la_progression(
    projet: tuple[Path, Settings],
) -> None:
    """REC-014 : contrôle obligatoire non exécuté (moteur absent) — progression
    interdite ; hors ``test``, sans cible ⇒ blocage (§8.4)."""
    racine, reglages = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / "analysis" / "f")
    dossier = racine / "states" / "analysis" / "f"
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")

    instantane = _instantane(Position.ANALYSIS, [_entree_inst("fantome")])
    contexte = _avec_referentiel(_contexte_legacy(reglages.factory, Position.ANALYSIS), instantane)

    resultat = asyncio.run(
        activites.validate_step("demo", "f", Position.ANALYSIS.value, True, contexte)
    )

    assert resultat["deterministe_valide"] is False
    assert resultat["prochaine_etape"] is None  # échec hors test → blocked (§8.4)
    motif = _journal(racine)[-1]["donnees"]["motif_echec"]
    assert "§9.5" in motif and "fantome" in motif


def test_rec015_snapshot_immuable_face_au_referentiel_modifie(
    projet: tuple[Path, Settings], tmp_path: Path
) -> None:
    """REC-015 : le snapshot épinglé au lancement est consommé tel quel — modifier
    le fichier de socle pendant le run ne change ni les verdicts ni l'empreinte."""
    racine, reglages = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / "analysis" / "f")
    dossier = racine / "states" / "analysis" / "f"
    dossier.mkdir(exist_ok=True)
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")

    instantane = _instantane(Position.ANALYSIS, [_entree_inst("fantome")])
    contexte_serialise = _avec_referentiel(
        _contexte_legacy(reglages.factory, Position.ANALYSIS), instantane
    )

    # Pendant le run : le référentiel sur disque évolue (autre contenu, autre empreinte)…
    socle_modifie = tmp_path / "socle-apres.yaml"
    _ecrire_socle(socle_modifie, [_entree("livrable_present", ["analysis"], obligatoire=False)])
    autre = q.charger_socle(socle_modifie)
    assert autre.empreinte != instantane.empreinte_socle

    # …la borne consomme néanmoins le snapshot d'origine, inchangé.
    resultat = asyncio.run(
        activites.validate_step("demo", "f", Position.ANALYSIS.value, True, contexte_serialise)
    )
    ids_verdicts = {c["id"]: c["verdict"] for c in resultat["criteres"]}
    assert ids_verdicts["fantome"] == "not_run"
    assert resultat["deterministe_valide"] is False
    assert _journal(racine)[-1]["donnees"]["referentiel_empreinte"] == instantane.empreinte_socle


@pytest.mark.parametrize(
    ("politique", "attendue"),
    [
        ("correction_test", Position.CORRECTION.value),  # cycle E10 via graphe effectif
        ("intervention_humaine", None),  # blocage imposé (§9.5)
        ("non_corrigeable_automatiquement", None),  # blocage imposé (§9.5)
    ],
)
def test_politiques_echec_classifiees_avant_lancement(
    projet: tuple[Path, Settings], politique: str, attendue: str | None
) -> None:
    """REC-013 (classification) : la politique d'échec fixée AVANT lancement pilote
    le traitement — correction→test, intervention humaine ou non corrigeable ; le
    blocage humain court-circuite le graphe effectif (pas de boucle automatique)."""
    racine, reglages = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / "test" / "f")
    dossier = racine / "states" / "test" / "f"
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")

    instantane = _instantane(Position.TEST, [_entree_inst("fantome", politique=politique)])
    contexte = _avec_referentiel(_contexte_legacy(reglages.factory, Position.TEST), instantane)

    resultat = asyncio.run(
        activites.validate_step("demo", "f", Position.TEST.value, True, contexte)
    )

    assert resultat["deterministe_valide"] is False
    assert resultat["prochaine_etape"] == attendue
    motif = _journal(racine)[-1]["donnees"]["motif_echec"]
    if attendue is None:
        prefixes = ("intervention humaine requise (§9.5)", "contrôles bloquants (§9.5)")
        assert motif.startswith(prefixes)
        if politique != "correction_test":
            assert motif.startswith("intervention humaine requise (§9.5)")


def test_politique_informative_tracee_sans_bloquer(
    projet: tuple[Path, Settings],
) -> None:
    """Politique ``informatif`` : l'échec/non-exécution est tracé au journal sans
    jamais interrompre la progression (§9.5)."""
    racine, reglages = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / "analysis" / "f")
    dossier = racine / "states" / "analysis" / "f"
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")

    instantane = _instantane(
        Position.ANALYSIS, [_entree_inst("fantome", politique="informatif")]
    )
    contexte = _avec_referentiel(_contexte_legacy(reglages.factory, Position.ANALYSIS), instantane)

    resultat = asyncio.run(
        activites.validate_step("demo", "f", Position.ANALYSIS.value, True, contexte)
    )

    assert resultat["deterministe_valide"] is True  # informatif — jamais bloquant
    assert resultat["prochaine_etape"] == Position.SPECIFICATIONS.value
    donnees = _journal(racine)[-1]["donnees"]
    assert len(donnees["controles_informatifs"]) == 1
    assert "fantome" in donnees["controles_informatifs"][0]


def test_contexte_legacy_comportement_e10_inchange(
    projet: tuple[Path, Settings],
) -> None:
    """Migration douce : un contexte sans ``referentiel`` (runs E10 déjà lancés)
    suit exactement le chemin E10 — aucun champ E11 au journal."""
    racine, reglages = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / "analysis" / "f")

    resultat = asyncio.run(
        activites.validate_step(
            "demo", "f", Position.ANALYSIS.value, False,
            _contexte_legacy(reglages.factory, Position.ANALYSIS),
        )
    )

    assert resultat["deterministe_valide"] is False  # plancher §3.1 — Recipe en échec
    assert "referentiel_empreinte" not in _journal(racine)[-1]["donnees"]


def test_appreciations_humaines_conservees_requires_human(
    projet: tuple[Path, Settings],
) -> None:
    """Canal humain E10 (≡ ``awaiting_human``) : les appréciations restent toujours
    ``requires_human`` — jamais validées par la machine ni par Goose (§7.1/§7.2)."""
    racine, reglages = projet
    (racine / "states" / "ready" / "f").rename(racine / "states" / "analysis" / "f")
    dossier = racine / "states" / "analysis" / "f"
    (dossier / "livrable.md").write_text("# Livrable\n", encoding="utf-8")

    contexte = contexte_validation(
        Position.ANALYSIS,
        recipe_reference="demo@v1",
        empreinte_recipe=None,
        mode=ModeValidation.MIXTE,
        controles=[],
        appreciations=["couverture du besoin"],
        referentiel=_instantane(Position.ANALYSIS, []),
    ).model_dump(mode="json")

    resultat = asyncio.run(
        activites.validate_step("demo", "f", Position.ANALYSIS.value, True, contexte)
    )

    appreciation = next(c for c in resultat["criteres"] if c["id"] == "appreciation:1")
    assert appreciation["verdict"] == "requires_human"


# -- Interface : affichage honnête sur la fiche projet --------------------------------------


class FauxLanceurMinimal:
    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        return False

    async def porte_humaine(self, slug: str, nom: str) -> dict[str, str] | None:
        return None

    async def workflows_ouverts(self, slug: str) -> list[str]:
        return []


@pytest.fixture
def usine_web(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    racine = tmp_path / "projet-demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    storage = tmp_path / "storage"
    storage.mkdir()
    logs = tmp_path / "logs"
    configuration = {
        "storage": {"projects_root": str(storage)},
        "logging": {"root": str(logs)},
        "factory": {"scan_interval_s": 60, "projets": {"demo": {"root": str(racine)}}},
    }
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(yaml.safe_dump(configuration), encoding="utf-8")
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    app = create_app()
    app.state.usine_lanceur = FauxLanceurMinimal()
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, racine=racine, chemin_config=chemin_config)


def test_fiche_projet_affiche_le_referentiel(usine_web: SimpleNamespace) -> None:
    corps = usine_web.client.get("/usine/demo/journal").text

    assert "Référentiel qualité (E11-F05)" in corps
    assert "socle commun" in corps
    assert "sha256:" in corps
    assert "Corrigeable par le cycle correction→test" in corps
    assert "livrable_present" in corps and "empreinte_recipe_verifiee" in corps
    assert "facultatif" in corps  # empreinte_recipe_verifiee — obligatoire: false


def test_fiche_projet_motif_honnete_si_socle_introuvable(usine_web: SimpleNamespace) -> None:
    """Contrainte d'intégration E11 : une source illisible rend son motif — jamais
    une liste vide trompeuse ni un écran cassé."""
    donnees = yaml.safe_load(usine_web.chemin_config.read_text(encoding="utf-8"))
    donnees["factory"]["qualite"] = {"fichier_socle": str(usine_web.racine.parent / "absent.yaml")}
    usine_web.chemin_config.write_text(yaml.safe_dump(donnees), encoding="utf-8")

    reponse = usine_web.client.get("/usine/demo/journal")

    assert reponse.status_code == 200
    assert "socle qualité introuvable" in reponse.text
    assert "liste vide trompeuse" in reponse.text
