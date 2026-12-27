"""Cohérence du stock de Recipes livré (``recipes/``) et de la configuration par défaut.

Garde-fou Tier 1 (aucun binaire Goose requis) : chaque placeholder ``{{ … }}`` d'une
Recipe du stock est déclaré dans ses paramètres, chaque paramètre déclaré est utilisé
(oracle Goose : « Unnecessary parameter definitions »), tout paramètre optionnel porte
un ``default`` (oracle Goose : « Optional parameters missing default values »), et
chaque référence du mapping par défaut de ``configuration/application.yaml`` existe
réellement au stock (D42/D46)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from orchestrator.config import DEFAULT_CONFIG_PATH, REPO_ROOT

STOCK = REPO_ROOT / "recipes"
RECIPES = sorted(STOCK.rglob("*.yaml"))
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")


def _identifiant(chemin: Path) -> str:
    return str(chemin.relative_to(REPO_ROOT))


def test_stock_livre_non_vide_et_racines_par_etape() -> None:
    racines = sorted(STOCK.glob("*/v1/recipe.yaml"))
    assert len(racines) >= 7  # les sept étapes d'exécution ont leur Recipe racine


@pytest.mark.parametrize("chemin", RECIPES, ids=_identifiant)
def test_placeholders_et_parametres_coherents(chemin: Path) -> None:
    contenu = chemin.read_text(encoding="utf-8")
    document = yaml.safe_load(contenu)
    assert isinstance(document, dict)
    definis = {str(p["key"]): p for p in (document.get("parameters") or [])}
    utilises = set(PLACEHOLDER.findall(contenu))
    assert utilises <= set(definis), f"placeholders non déclarés : {utilises - set(definis)}"
    assert set(definis) <= utilises, f"paramètres inutilisés : {set(definis) - utilises}"
    sans_defaut = [
        cle
        for cle, parametre in definis.items()
        if parametre.get("requirement") == "optional" and "default" not in parametre
    ]
    assert not sans_defaut, f"optionnels sans default : {sans_defaut}"


def test_mapping_par_defaut_resout_vers_le_stock() -> None:
    donnees = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    mapping = donnees["factory"]["workflow"]["recipes"]
    assert len(mapping) == 7
    for etape, reference in mapping.items():
        bundle, _, libelle = reference.partition("@")
        assert libelle and (STOCK / bundle / libelle / "recipe.yaml").is_file(), (
            etape,
            reference,
        )
