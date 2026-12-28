"""Micro-lot E11 — formulaire d'ajout des contrôles qualité propres au projet.

Reliquat signalé au lot E11-F05 : la saisie des ajouts projet restait confinée à la
configuration YAML. Ce micro-lot l'ouvre dans l'écran d'édition du projet
(`/usine/<slug>/modifier`) avec les mêmes garanties que le reste de l'usine :
catalogue fermé uniquement (D51), validation AVANT toute écriture, réécriture
chirurgicale du registre sous verrou avec retour arrière, consignation au journal
global, et fusion strictement additive au socle commun rappelée à l'écran (REC-016).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.config import Position, load_settings, resoudre_workflow
from orchestrator.features.positions import Position as PositionEnum


@pytest.fixture
def projet_edite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    racine = tmp_path / "projets" / "demo"
    for position in PositionEnum:
        (racine / "states" / str(position)).mkdir(parents=True)
    (racine / "project.yaml").write_text(
        yaml.safe_dump(
            {"id": "demo", "name": "Demo", "description": "projet de test"}, sort_keys=False
        ),
        encoding="utf-8",
    )
    storage = tmp_path / "storage"
    stock = tmp_path / "stock"
    logs = tmp_path / "logs"
    for dossier in (storage, stock, logs):
        dossier.mkdir()
    (stock / "recette-demo" / "v1").mkdir(parents=True)
    (stock / "recette-demo" / "v1" / "recipe.yaml").write_text(
        "title: Demo\ninstructions: Faire.\nsub_recipes: []\n", encoding="utf-8"
    )
    chemin_config = tmp_path / "config.yaml"
    donnees = {
        "storage": {"projects_root": str(storage), "recipes_root": str(stock)},
        "logging": {"root": str(logs)},
        "factory": {
            "scan_interval_s": 60,
            "projets": {"demo": {"root": str(racine)}},
        },
    }
    chemin_config.write_text(yaml.safe_dump(donnees, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    app = create_app()
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client,
            racine=racine,
            logs=logs,
            chemin_config=chemin_config,
            donnees_base=donnees,
        )


def _poster_qualite(
    projet_edite: SimpleNamespace, *champs: tuple[str, str | list[str]], **supplementaires: str
) -> object:
    donnees: dict[str, object] = {
        "nom": "Demo",
        "description": "projet de test",
        "qualite_section": "1",  # jeton explicite de remise à zéro de la section qualité
    }
    donnees.update(supplementaires)
    for cle, valeur in champs:
        donnees.setdefault(cle, valeur)
    return projet_edite.client.post(
        "/usine/demo/modifier", data=donnees, follow_redirects=False
    )


def test_formulaire_affiche_socle_figé_et_options_filtrées(
    projet_edite: SimpleNamespace,
) -> None:
    corps = projet_edite.client.get("/usine/demo/modifier").text

    assert "Contrôles qualité — ajouts projet (E11-F05)" in corps
    # Le socle commun est affiché figé — il ne peut être ni retiré ni affaibli (REC-016).
    assert "Socle commun (figé)" in corps
    assert "empreinte_recipe_verifiee" in corps and "livrable_present" in corps
    # Catalogue fermé actuellement couvert par le socle → note honnête, pas de case bidon.
    assert "Aucun contrôle additionnel disponible" in corps


def test_ajout_valide_ecrit_la_surcharge_chirurgicalement(
    projet_edite: SimpleNamespace,
) -> None:
    # Surcharge pré-existante sur une autre étape — doit survivre à l'ajout ci-dessous.
    donnees = yaml.safe_load(projet_edite.chemin_config.read_text(encoding="utf-8"))
    donnees["factory"]["projets"]["demo"]["surcharges"] = {
        "validation": {"architecture": {"controles": ["livrable_present"]}}
    }
    projet_edite.chemin_config.write_text(
        yaml.safe_dump(donnees, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )

    reponse = _poster_qualite(
        projet_edite, ("ctrl_delivery", ["exigences_gelees_lisibles"])
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    texte = projet_edite.chemin_config.read_text(encoding="utf-8")
    assert "validation:" in texte and "delivery:" in texte
    reglages = load_settings()
    resolus = resoudre_workflow(reglages.factory, "demo")
    assert "exigences_gelees_lisibles" in (resolus.controles.get(Position.DELIVERY) or [])
    # La surcharge pré-existante est préservée (réécriture intégrale mais fidèle).
    assert "livrable_present" in (resolus.controles.get(Position.ARCHITECTURE) or [])


def test_identifiant_inconnu_refuse_avant_toute_ecriture(
    projet_edite: SimpleNamespace,
) -> None:
    avant = projet_edite.chemin_config.read_text(encoding="utf-8")

    reponse = _poster_qualite(projet_edite, ("ctrl_test", ["contre Fantaisie"]))

    assert reponse.status_code == 303
    emplacement = unquote(reponse.headers["location"])
    assert "erreur=" in emplacement and "catalogue fermé" in emplacement
    assert projet_edite.chemin_config.read_text(encoding="utf-8") == avant  # D51 — rien d'écrit


def test_combinaison_invalide_rejetee_parc_configuration(
    projet_edite: SimpleNamespace,
) -> None:
    """« exigences_gelees_lisibles » n'est pas applicable à ANALYSIS — même si le
    formulaire était contourné, la validation de configuration rejette et l'écriture
    revient en arrière (relecture intégrale sous verrou)."""
    avant = projet_edite.chemin_config.read_text(encoding="utf-8")

    reponse = _poster_qualite(
        projet_edite, ("ctrl_analysis", ["exigences_gelees_lisibles"])
    )

    assert reponse.status_code == 303
    assert "erreur=" in reponse.headers["location"]
    assert projet_edite.chemin_config.read_text(encoding="utf-8") == avant


def test_desélection_totale_retour_au_defaut_global(
    projet_edite: SimpleNamespace,
) -> None:
    donnees = yaml.safe_load(projet_edite.chemin_config.read_text(encoding="utf-8"))
    donnees["factory"]["projets"]["demo"]["surcharges"] = {
        "validation": {"test": {"controles": ["exigences_gelees_lisibles"]}}
    }
    projet_edite.chemin_config.write_text(
        yaml.safe_dump(donnees, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    assert "exigences_gelees_lisibles" in (
        resoudre_workflow(load_settings().factory, "demo").controles.get(Position.TEST) or []
    )

    # Soumission sans aucune case qualité cochée → la surcharge tombe, retour au défaut.
    reponse = _poster_qualite(projet_edite)

    assert reponse.status_code == 303
    reglages = load_settings()
    inscrit = reglages.factory.projets["demo"]
    assert inscrit.surcharges is None or not (inscrit.surcharges.validation or {})


def test_flux_recettes_non_regression(projet_edite: SimpleNamespace) -> None:
    """Le jeu de cases Recipes existant continue de fonctionner seul (E10/D46)."""
    reponse = _poster_qualite(
        projet_edite, recipe_analysis="recette-demo@v1"
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    reglages = load_settings()
    inscrit = reglages.factory.projets["demo"]
    assert inscrit.surcharges is not None
    assert inscrit.surcharges.recipes == {"analysis": "recette-demo@v1"}


def test_consignation_journal_global(projet_edite: SimpleNamespace) -> None:
    _poster_qualite(projet_edite, ("ctrl_delivery", ["exigences_gelees_lisibles"]))

    journal = projet_edite.logs / "config-changes.jsonl"
    assert journal.exists()
    texte_journal = journal.read_text(encoding="utf-8")
    lignes = [
        json.loads(ligne) for ligne in texte_journal.splitlines() if ligne.strip()
    ]
    qualite = [
        ligne for ligne in lignes
        if isinstance(ligne, dict) and "surcharges_qualite" in ligne
    ]
    assert qualite, "changement qualité non consigné au journal global"
    contenu = json.dumps(qualite[-1], ensure_ascii=False)
    assert "exigences_gelees_lisibles" in contenu and "delivery" in contenu
