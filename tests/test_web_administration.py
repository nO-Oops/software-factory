"""E10.10 (périmètre D37) — assistant de création : projet géré + dépôt de Recipes.

Publication write-once (§9.2), emprientement SHA-256 du manifeste canonique, oracles Goose
best-effort (D38 pt 4 — validateur injecté : déterminisme sans binaire), squelette §9.1 clos
(D33/D34) et registre (§5.1 — insertion chirurgicale, vérification intégrale)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from orchestrator.api.main import create_app
from orchestrator.features import publication as module_publication
from orchestrator.features.positions import Position
from orchestrator.features.projet import lire_projet  # contrat V1 repris tel quel (D34)
from orchestrator.features.publication import INDISPONIBLE, NATURE_PUBLICATION, publier_recipe
from orchestrator.features.squelette import creer_squelette
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal

#: Forme **prouvée valide** sur le CLI réel 1.57.0 (spike G2, sixième passage) — la route
#: web utilise l'oracle goose réel (non injectable : défaut lié à la définition) ; sans
#: binaire, le statut « indisponible » poursuit la publication (doctrine Tier 1, D38).
RECIPE_VALID = """version: "1.0"
title: Recette démo E10.10
description: Recipe de démonstration pour l'assistant de création.
instructions: |
  Produis le livrable attendu de l'étape, en respectant les critères gelés.
  Salutation : {{ salutation }}
prompt: |
  Travaille sur la fonctionnalité courante.
parameters:
  - key: salutation
    description: Salutation de démonstration.
    input_type: string
    requirement: optional
    default: PONG-DEMO
"""


# -- Publication §9.2 (service direct — validateur injecté, déterministe) ---------------------


def test_publication_ecrit_empreinte_et_journal(tmp_path: Path) -> None:
    racine = tmp_path / "projet"

    resultat = publier_recipe(
        racine, "bundle-demo", "v1", {"recipe.yaml": RECIPE_VALID},
        validateur=lambda _: "valide",
    )

    assert resultat.publiee and resultat.empreinte and len(resultat.empreinte) == 64
    assert (
        racine / "recipes" / "bundle-demo" / "v1" / "recipe.yaml"
    ).read_text(encoding="utf-8") == RECIPE_VALID
    publications = [
        e
        for e in EcrivainJournal(racine).lire_evenements()
        if e.categorie is CategorieJournal.MODIFICATIONS_CONFIGURATION
    ]
    assert len(publications) == 1
    donnees = publications[0].donnees
    assert donnees["nature"] == NATURE_PUBLICATION  # §9.2 — nature normative
    assert donnees["empreinte"] == resultat.empreinte  # revérifiable au lancement (D42)
    assert donnees["bundle"] == "bundle-demo" and donnees["libelle"] == "v1"


def test_publication_write_once_refus_seconde_fois(tmp_path: Path) -> None:
    racine = tmp_path / "projet"

    premiere = publier_recipe(
        racine, "b", "v1", {"recipe.yaml": RECIPE_VALID}, validateur=lambda _: "valide"
    )
    seconde = publier_recipe(
        racine, "b", "v1", {"recipe.yaml": RECIPE_VALID}, validateur=lambda _: "valide"
    )

    assert premiere.publiee and not seconde.publiee
    assert "write-once" in (seconde.motif or "")  # §9.2 — refusée s'il existe déjà


def test_publication_invalide_refusee_avant_toute_ecriture(tmp_path: Path) -> None:
    racine = tmp_path / "projet"

    resultat = publier_recipe(
        racine, "b", "v1", {"recipe.yaml": RECIPE_VALID},
        validateur=lambda _: "invalide : schéma refusé",
    )

    assert not resultat.publiee and "invalide" in (resultat.motif or "")
    assert not (racine / "recipes").exists()  # aucun déchet dans l'arbre


def test_publication_indisponible_poursuit_avec_mention(tmp_path: Path) -> None:
    racine = tmp_path / "projet"

    resultat = publier_recipe(
        racine, "b", "v1", {"recipe.yaml": RECIPE_VALID}, validateur=lambda _: INDISPONIBLE
    )

    assert resultat.publiee and resultat.validation == INDISPONIBLE  # Tier 1 — mention explicite


def test_publication_chemin_non_confine_refuse(tmp_path: Path) -> None:
    racine = tmp_path / "projet"

    resultat = publier_recipe(
        racine, "b", "v1", {"recipe.yaml": RECIPE_VALID, "../evil.yaml": "x"},
        validateur=lambda _: "valide",
    )

    assert not resultat.publiee and "§11.3" in (resultat.motif or "")


def test_publication_point_entree_requis(tmp_path: Path) -> None:
    racine = tmp_path / "projet"

    resultat = publier_recipe(
        racine, "b", "v1", {"autre.yaml": "x"}, validateur=lambda _: "valide"
    )

    assert not resultat.publiee and "recipe.yaml" in (resultat.motif or "")


def test_empreinte_canonique_ordre_et_contenu(tmp_path: Path) -> None:
    racine = tmp_path / "projet"

    un = publier_recipe(
        racine, "b", "v1", {"recipe.yaml": RECIPE_VALID}, validateur=lambda _: "valide"
    )
    deux = publier_recipe(
        racine, "b", "v2", {"recipe.yaml": RECIPE_VALID}, validateur=lambda _: "valide"
    )
    trois = publier_recipe(
        racine, "b", "v3", {"recipe.yaml": RECIPE_VALID + "# x\n"},
        validateur=lambda _: "valide",
    )

    assert un.empreinte == deux.empreinte  # mêmes octets → même empreinte (manifeste canonique)
    assert trois.empreinte != un.empreinte  # contenu différent → empreinte différente


def test_valider_recipe_binaire_absent_indisponible(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def _absent(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(module_publication.subprocess, "run", _absent)

    assert module_publication.valider_recipe(tmp_path) == INDISPONIBLE  # doctrine Tier 1 (D38)


# -- Squelette géré (§3.1/D33 — arbre clos, manifeste V1 D34) ---------------------------------


def test_squelette_arbre_clos_et_manifeste_v1(tmp_path: Path) -> None:
    racine = tmp_path / "projet"

    manifeste = creer_squelette(racine, "mon-projet", "Mon projet", "Description")

    assert manifeste.name == "Mon projet"
    for position in Position:  # arbre §9.1 fixé (D33) — dossiers d'étapes
        assert (racine / str(position)).is_dir()
    assert (racine / "recipes").is_dir()  # dépôt D42
    assert (racine / ".orchestrator" / "intents" / "pending").is_dir()
    assert {p.name for p in racine.iterdir()} == {  # arbre clos — rien d'autre (§5.1)
        *(str(p) for p in Position),
        "recipes",
        ".orchestrator",
        "project.yaml",
    }
    relu = lire_projet(racine)  # contrat V1 repris tel quel (D34) — round-trip
    assert relu.name == "Mon projet"


def test_squelette_racine_peuplee_refusee(tmp_path: Path) -> None:
    racine = tmp_path / "projet"

    creer_squelette(racine, "p", "P")
    with pytest.raises(FileExistsError):  # write-once — aucune réécriture
        creer_squelette(racine, "p", "P")


def test_squelette_identifiant_invalide_contrat_v1(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):  # D7/D34 — contrat V1 strict (extra="forbid")
        creer_squelette(tmp_path / "p", "", "")


# -- Assistant web (formulaires → 303, bandeaux honnêtes) --------------------------------------


@pytest.fixture
def administration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    racine = tmp_path / "projet-demo"
    for position in Position:
        (racine / str(position)).mkdir(parents=True)
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    storage = tmp_path / "storage"
    storage.mkdir()
    configuration = {  # registre non vide — forme bloc (`projets:`) pour l'insertion
        "storage": {"projects_root": str(storage)},
        "factory": {"scan_interval_s": 60, "projets": {"demo": {"root": str(racine)}}},
    }
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(yaml.safe_dump(configuration), encoding="utf-8")
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    app = create_app()  # load_settings() lit la configuration temporaire (source unique)
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client, racine=racine, chemin_config=chemin_config, storage=storage
        )


def test_administration_page(administration: SimpleNamespace) -> None:
    corps = administration.client.get("/usine/administration").text

    assert "projet-gere" in corps and "publication" in corps  # deux formulaires (D37)
    assert 'value="demo"' in corps  # registre déterministe (D27)


def test_projet_gere_cree_squelette_et_enregistre(administration: SimpleNamespace) -> None:
    nouveau = administration.chemin_config.parent / "nouveau-projet"

    reponse = administration.client.post(
        "/usine/projet-gere",
        data={
            "identifiant": "nouveau-projet",
            "nom": "Nouveau projet",
            "description": "Créé par l'assistant",
            "dossier": str(nouveau),
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert (nouveau / str(Position.ANALYSIS)).is_dir()  # squelette §9.1 (D33)
    assert lire_projet(nouveau).name == "Nouveau projet"  # manifeste V1 (D34)
    texte = administration.chemin_config.read_text(encoding="utf-8")
    configuration = yaml.safe_load(texte)
    assert "nouveau-projet" in configuration["factory"]["projets"]  # registre §5.1
    assert "scan_interval_s: 60" in texte  # reste conservé (édition chirurgicale)
    assert "nouveau-projet" in administration.client.get("/usine").text  # visible dans l'usine


def test_projet_gere_registre_vide_forme_inline(administration: SimpleNamespace) -> None:
    configuration = yaml.safe_load(
        administration.chemin_config.read_text(encoding="utf-8")
    )
    configuration["factory"]["projets"] = {}  # cas `projets: {}` de l'insertion chirurgicale
    administration.chemin_config.write_text(yaml.safe_dump(configuration), encoding="utf-8")
    nouveau = administration.chemin_config.parent / "projet-inline"

    reponse = administration.client.post(
        "/usine/projet-gere",
        data={"identifiant": "projet-inline", "nom": "Inline", "dossier": str(nouveau)},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(
        administration.chemin_config.read_text(encoding="utf-8")
    )
    assert "projet-inline" in configuration["factory"]["projets"]


def test_projet_gere_dossier_relif_refuse(administration: SimpleNamespace) -> None:
    reponse = administration.client.post(
        "/usine/projet-gere",
        data={"identifiant": "x-projet", "nom": "X", "dossier": "relatif"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]


def test_publication_via_web(administration: SimpleNamespace) -> None:
    reponse = administration.client.post(
        "/usine/publication",
        data={
            "projet": "demo",
            "bundle": "recette-demo",
            "libelle": "v1",
            "contenu": RECIPE_VALID,
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert (
        administration.racine / "recipes" / "recette-demo" / "v1" / "recipe.yaml"
    ).is_file()  # write-once §9.2 — dossier créé
    publications = [
        e
        for e in EcrivainJournal(administration.racine).lire_evenements()
        if e.categorie is CategorieJournal.MODIFICATIONS_CONFIGURATION
    ]
    assert len(publications) == 1 and publications[0].donnees["empreinte"]


def test_publication_projet_inconnu_refuse(administration: SimpleNamespace) -> None:
    reponse = administration.client.post(
        "/usine/publication",
        data={
            "projet": "fantome",
            "bundle": "b",
            "libelle": "v1",
            "contenu": RECIPE_VALID,
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert not (administration.racine / "recipes").exists()


def test_acueil_redirige_vers_usine(administration: SimpleNamespace) -> None:
    # Surface web V1 supprimée (option A, 2026-12-23) — l'accueil redirige vers l'usine.
    reponse = administration.client.get("/", follow_redirects=False)

    assert reponse.status_code == 307 and reponse.headers["location"] == "/usine"
