"""E10.10 (périmètre D46) — assistant de création : projet géré + dépôt au stock atelier.

Publication write-once (§9.2), emprientement SHA-256 du manifeste canonique, oracles Goose
best-effort (D38 pt 4 — validateur injecté : déterminisme sans binaire), squelette §9.1 clos
(D33/D34) et registre (§5.1 — insertion chirurgicale, vérification intégrale)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from orchestrator.api.main import create_app
from orchestrator.config import load_settings, resoudre_workflow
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

# Variante déclarant une sub-recipe par chemin relatif (forme réelle : dict {name, path}) —
# Goose résout ces chemins depuis le dossier du bundle ; dépôt placé au chemin référencé.
RECIPE_AVEC_SUBS = RECIPE_VALID + """
sub_recipes:
  - name: audit_depot
    path: subrecipes/audit-depot.yaml
    description: Audit initial du dépôt.
"""


# -- Publication §9.2 (service direct — validateur injecté, déterministe) ---------------------


def test_publication_ecrit_empreinte_et_trace_globale(tmp_path: Path) -> None:
    """D46/ADR-046 — publication vers le stock atelier, traçage au journal global."""
    stock = tmp_path / "stock"
    logs = tmp_path / "logs"

    resultat = publier_recipe(
        stock, "bundle-demo", "v1", {"recipe.yaml": RECIPE_VALID},
        validateur=lambda _: "valide", repertoire_logs=logs,
    )

    assert resultat.publiee and resultat.empreinte and len(resultat.empreinte) == 64
    assert (
        stock / "bundle-demo" / "v1" / "recipe.yaml"
    ).read_text(encoding="utf-8") == RECIPE_VALID
    lignes = (logs / "config-changes.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lignes) == 1
    evenement = json.loads(lignes[0])
    assert evenement["nature"] == NATURE_PUBLICATION  # §9.2 — nature normative
    assert evenement["empreinte"] == resultat.empreinte  # revérifiable au lancement (D29)
    assert evenement["bundle"] == "bundle-demo" and evenement["libelle"] == "v1"
    assert evenement["validation"] == "valide" and evenement["horodatage"]


def test_publication_write_once_refus_seconde_fois(tmp_path: Path) -> None:
    stock = tmp_path / "stock"
    logs = tmp_path / "logs"

    premiere = publier_recipe(
        stock, "b", "v1", {"recipe.yaml": RECIPE_VALID},
        validateur=lambda _: "valide", repertoire_logs=logs,
    )
    seconde = publier_recipe(
        stock, "b", "v1", {"recipe.yaml": RECIPE_VALID},
        validateur=lambda _: "valide", repertoire_logs=logs,
    )

    assert premiere.publiee and not seconde.publiee
    assert "write-once" in (seconde.motif or "")  # §9.2 — refusée s'il existe déjà


def test_publication_invalide_refusee_avant_toute_ecriture(tmp_path: Path) -> None:
    stock = tmp_path / "stock"
    logs = tmp_path / "logs"

    resultat = publier_recipe(
        stock, "b", "v1", {"recipe.yaml": RECIPE_VALID},
        validateur=lambda _: "invalide : schéma refusé", repertoire_logs=logs,
    )

    assert not resultat.publiee and "invalide" in (resultat.motif or "")
    assert not stock.exists()  # aucun déchet dans l'arbre (oracles avant écriture)


def test_publication_indisponible_poursuit_avec_mention(tmp_path: Path) -> None:
    stock = tmp_path / "stock"
    logs = tmp_path / "logs"

    resultat = publier_recipe(
        stock, "b", "v1", {"recipe.yaml": RECIPE_VALID},
        validateur=lambda _: INDISPONIBLE, repertoire_logs=logs,
    )

    assert resultat.publiee and resultat.validation == INDISPONIBLE  # Tier 1 — mention explicite


def test_publication_chemin_non_confine_refuse(tmp_path: Path) -> None:
    stock = tmp_path / "stock"
    logs = tmp_path / "logs"

    resultat = publier_recipe(
        stock, "b", "v1", {"recipe.yaml": RECIPE_VALID, "../evil.yaml": "x"},
        validateur=lambda _: "valide", repertoire_logs=logs,
    )

    assert not resultat.publiee and "§11.3" in (resultat.motif or "")


def test_publication_point_entree_requis(tmp_path: Path) -> None:
    stock = tmp_path / "stock"
    logs = tmp_path / "logs"

    resultat = publier_recipe(
        stock, "b", "v1", {"autre.yaml": "x"},
        validateur=lambda _: "valide", repertoire_logs=logs,
    )

    assert not resultat.publiee and "recipe.yaml" in (resultat.motif or "")


def test_empreinte_canonique_ordre_et_contenu(tmp_path: Path) -> None:
    stock = tmp_path / "stock"
    logs = tmp_path / "logs"

    un = publier_recipe(
        stock, "b", "v1", {"recipe.yaml": RECIPE_VALID},
        validateur=lambda _: "valide", repertoire_logs=logs,
    )
    deux = publier_recipe(
        stock, "b", "v2", {"recipe.yaml": RECIPE_VALID},
        validateur=lambda _: "valide", repertoire_logs=logs,
    )
    trois = publier_recipe(
        stock, "b", "v3", {"recipe.yaml": RECIPE_VALID + "# x\n"},
        validateur=lambda _: "valide", repertoire_logs=logs,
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
    for position in Position:  # arbre §9.1 amendé (ADR-045/D45) — positions sous states/
        assert (racine / "states" / str(position)).is_dir()
    assert (racine / ".orchestrator" / "intents" / "pending").is_dir()
    assert {p.name for p in racine.iterdir()} == {  # arbre clos (§5.1, ADR-045/046)
        "states",
        ".orchestrator",
        "project.yaml",
    }
    assert {p.name for p in (racine / "states").iterdir()} == {  # les douze positions (§3.1)
        str(p) for p in Position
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
        (racine / "states" / str(position)).mkdir(parents=True)
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    storage = tmp_path / "storage"
    storage.mkdir()
    stock = tmp_path / "stock-recettes"  # D46 — stock atelier de Recipes (hermétique)
    logs = tmp_path / "logs"  # traçage global logs/config-changes.jsonl (D44/ADR-046)
    configuration = {  # registre non vide — forme bloc (`projets:`) pour l'insertion
        "storage": {"projects_root": str(storage), "recipes_root": str(stock)},
        "logging": {"root": str(logs)},  # D46 — traçage global hermétisé (sinon fuite)
        "factory": {"scan_interval_s": 60, "projets": {"demo": {"root": str(racine)}}},
    }
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(yaml.safe_dump(configuration), encoding="utf-8")
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    app = create_app()  # load_settings() lit la configuration temporaire (source unique)
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client, racine=racine, chemin_config=chemin_config, storage=storage,
            stock=stock, logs=logs,
        )


def test_administration_page(administration: SimpleNamespace) -> None:
    corps = administration.client.get("/usine/administration").text

    assert "projet-gere" in corps  # formulaire de création (D37)
    assert "Déposer une Recipe" not in corps  # dépôt déplacé vers la page projet (§9.2)


def test_projet_gere_cree_squelette_et_enregistre(administration: SimpleNamespace) -> None:
    parent = administration.chemin_config.parent
    nouveau = parent / "nouveau-projet"

    reponse = administration.client.post(
        "/usine/projet-gere",
        data={
            "identifiant": "nouveau-projet",
            "nom": "Nouveau projet",
            "description": "Créé par l'assistant",
            "dossier": str(parent),  # le dossier saisi héberge le projet (chemin + slug)
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert (nouveau / "states" / "analysis").is_dir()  # squelette §9.1 (D33)
    assert lire_projet(nouveau).name == "Nouveau projet"  # manifeste V1 (D34)
    texte = administration.chemin_config.read_text(encoding="utf-8")
    configuration = yaml.safe_load(texte)
    assert "nouveau-projet" in configuration["factory"]["projets"]  # registre §5.1
    assert configuration["factory"]["projets"]["nouveau-projet"]["root"] == str(nouveau)
    assert "scan_interval_s: 60" in texte  # reste conservé (édition chirurgicale)
    assert "nouveau-projet" in administration.client.get("/usine").text  # visible dans l'usine


def test_projet_gere_racine_concatenation_chemin_slug(administration: SimpleNamespace) -> None:
    # Le dossier saisi héberge le projet : racine = chemin + identifiant, jamais l'inverse.
    parent = administration.chemin_config.parent / "espace"
    reponse = administration.client.post(
        "/usine/projet-gere",
        data={"identifiant": "concatene", "nom": "Concaténé", "dossier": str(parent)},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    racine_attendue = parent / "concatene"
    assert (racine_attendue / "project.yaml").is_file()  # squelette dans le sous-dossier slug
    assert not (parent / "project.yaml").exists()  # le parent lui-même n'est pas la racine
    configuration = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["projets"]["concatene"]["root"] == str(racine_attendue)


def test_projet_gere_identifiant_traversant_refuse(administration: SimpleNamespace) -> None:
    # Contrat V1 (D7/D34) : SLUG_PATTERN interdit « .. » et les séparateurs — aucune
    # évasion de répertoire possible via la concaténation chemin + slug.
    parent = administration.chemin_config.parent
    reponse = administration.client.post(
        "/usine/projet-gere",
        data={"identifiant": "../echappe", "nom": "Piège", "dossier": str(parent)},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert not (parent.parent / "echappe").exists()  # rien créé en dehors du périmètre


def test_projet_gere_tolerance_forme_collee(administration: SimpleNamespace) -> None:
    # Incident terrain du 26/12 : un repli antérieur avait laissé la forme collée
    # « projets: {}# commentaire ». Sans tolérance, l'insertion produit « projets:# … »
    # → ScannerError → retour arrière : squelette créé mais registre vide.
    administration.chemin_config.write_text(
        f'logging:\n  root: "{administration.logs}"\n'
        "factory:\n"
        "  scan_interval_s: 60\n"
        "  projets: {}# registre D44 — alimenté via l'interface\n",
        encoding="utf-8",
    )
    parent = administration.chemin_config.parent

    reponse = administration.client.post(
        "/usine/projet-gere",
        data={"identifiant": "colle-test", "nom": "Colle", "dossier": str(parent)},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    texte = administration.chemin_config.read_text(encoding="utf-8")
    configuration = yaml.safe_load(texte)
    assert configuration["factory"]["projets"]["colle-test"]["root"] == str(parent / "colle-test")
    assert "registre D44" in texte  # commentaire préservé, désormais correctement espacé


def test_cycle_creer_supprimer_recreer(administration: SimpleNamespace) -> None:
    # Chaîne réelle de l'incident : créer (forme commentée commitée) → corbeille (repli)
    # → recréer. Le repli doit émettre une forme valide et la seconde création réussir.
    administration.chemin_config.write_text(
        f'logging:\n  root: "{administration.logs}"\n'
        "factory:\n"
        "  scan_interval_s: 60\n"
        "  projets: {}                     # registre D44 — alimenté via l'interface\n",
        encoding="utf-8",
    )
    parent = administration.chemin_config.parent
    donnees = {"identifiant": "cyclic", "nom": "Cycle", "dossier": str(parent)}

    premiere = administration.client.post(
        "/usine/projet-gere", data=donnees, follow_redirects=False
    )
    assert premiere.status_code == 303 and "info=" in premiere.headers["location"]
    assert (parent / "cyclic" / "project.yaml").is_file()  # racine = chemin + slug

    retrait = administration.client.post(
        "/usine/cyclic/suppression", data={"confirmation": "cyclic"}, follow_redirects=False
    )
    assert retrait.status_code == 303 and "info=" in retrait.headers["location"]
    texte = administration.chemin_config.read_text(encoding="utf-8")
    assert "cyclic" not in texte
    assert "{}#" not in texte  # le repli n'émet plus de forme collée (auto-réparation)

    seconde = administration.client.post(
        "/usine/projet-gere", data=donnees, follow_redirects=False
    )
    assert seconde.status_code == 303 and "info=" in seconde.headers["location"]
    configuration = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    assert configuration["factory"]["projets"]["cyclic"]["root"] == str(parent / "cyclic")


def test_projet_gere_registre_vide_forme_inline(administration: SimpleNamespace) -> None:
    configuration = yaml.safe_load(
        administration.chemin_config.read_text(encoding="utf-8")
    )
    configuration["factory"]["projets"] = {}  # cas `projets: {}` de l'insertion chirurgicale
    administration.chemin_config.write_text(yaml.safe_dump(configuration), encoding="utf-8")
    parent = administration.chemin_config.parent

    reponse = administration.client.post(
        "/usine/projet-gere",
        data={"identifiant": "projet-inline", "nom": "Inline", "dossier": str(parent)},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(
        administration.chemin_config.read_text(encoding="utf-8")
    )
    assert "projet-inline" in configuration["factory"]["projets"]


def test_projet_gere_commentaire_final_et_cles_dupliquees(
    administration: SimpleNamespace,
) -> None:
    # Régression terrain E10.11 — configuration rédigée à la main : commentaire final sur
    # `projets: {}` et clés dupliquées (PyYAML retient la dernière). L'insertion chirurgicale
    # doit viser cette clé, sinon l'enregistrement « réussit » mais reste invisible (D44).
    administration.chemin_config.write_text(
        f'logging:\n  root: "{administration.logs}"\n'
        "factory:\n"
        '  projets: {ancien: {root: "/tmp/ancien"}}\n'
        "  scan_interval_s: 60\n"
        "  projets: {}                     # registre D44 — alimenté via l'interface\n",
        encoding="utf-8",
    )
    parent = administration.chemin_config.parent

    reponse = administration.client.post(
        "/usine/projet-gere",
        data={
            "identifiant": "projet-commente",
            "nom": "Projet commenté",
            "dossier": str(parent),
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    assert "projet-commente" in configuration["factory"]["projets"]  # dernière clé — lue
    assert "projet-commente" in administration.client.get("/usine").text  # visible dans l'usine


def _projet_modifiable(administration: SimpleNamespace) -> Path:
    """Projet géré complet (squelette + manifeste D34) créé par l'assistant — le dossier
    saisi est le parent ; la racine enregistrée vaut chemin + identifiant."""
    parent = administration.chemin_config.parent
    dossier = parent / "projet-modif"
    reponse = administration.client.post(
        "/usine/projet-gere",
        data={
            "identifiant": "projet-modif",
            "nom": "Projet à modifier",
            "description": "Description initiale",
            "dossier": str(parent),
        },
        follow_redirects=False,
    )
    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    return dossier


def test_modifier_formulaire_prefilled(administration: SimpleNamespace) -> None:
    dossier = _projet_modifiable(administration)

    corps = administration.client.get("/usine/projet-modif/modifier").text

    assert "Projet à modifier" in corps and "Description initiale" in corps  # pré-rempli
    assert str(dossier) in corps  # dossier d'enregistrement — lecture seule (§11)


def test_modifier_renomme_efface_description_et_consigne(
    administration: SimpleNamespace,
) -> None:
    dossier = _projet_modifiable(administration)

    reponse = administration.client.post(
        "/usine/projet-modif/modifier",
        data={"nom": "Nouveau nom", "description": ""},  # description vidée — sémantique V1
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    projet = lire_projet(dossier)
    assert projet.name == "Nouveau nom" and projet.description is None  # contrat V1 (D34)
    evenements = EcrivainJournal(dossier).lire_evenements()
    modifs = [e for e in evenements if e.categorie is CategorieJournal.MODIFICATIONS_CONFIGURATION]
    assert len(modifs) == 1 and set(modifs[0].donnees["champs"]) == {"nom", "description"}


def test_modifier_sans_changement_aucune_ecriture(administration: SimpleNamespace) -> None:
    dossier = _projet_modifiable(administration)
    avant = (dossier / "project.yaml").read_bytes()

    reponse = administration.client.post(
        "/usine/projet-modif/modifier",
        data={"nom": "Projet à modifier", "description": "Description initiale"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert (dossier / "project.yaml").read_bytes() == avant  # sans changement — pas d'écriture


def test_modifier_nom_invalide_refus_honnete(administration: SimpleNamespace) -> None:
    dossier = _projet_modifiable(administration)
    avant = (dossier / "project.yaml").read_bytes()

    reponse = administration.client.post(
        "/usine/projet-modif/modifier",
        data={"nom": "   ", "description": ""},  # nom vide après strip — contrat V1 (D7)
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert (dossier / "project.yaml").read_bytes() == avant  # aucune écriture


def test_modifier_slug_inconnu_honnete(administration: SimpleNamespace) -> None:
    get = administration.client.get("/usine/inexistant/modifier", follow_redirects=False)
    post = administration.client.post(
        "/usine/inexistant/modifier", data={"nom": "X"}, follow_redirects=False
    )

    assert get.status_code == 303 and "erreur=" in get.headers["location"]
    assert post.status_code == 303 and "erreur=" in post.headers["location"]


def test_publication_recipe_invalide_refusee_honnetement(
    administration: SimpleNamespace,
) -> None:
    # Refus honnête — oracle Goose avant toute écriture (D38 pt 4) : aucun déchet au stock.
    reponse = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-invalide", "libelle": "v1"},
        files=[("fichier", ("recipe.yaml", "ceci:n'est:pas:une:recipe\n"))],
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert not (administration.stock / "recette-invalide").exists()  # oracles avant écriture


def test_publication_sans_libelle_version_auto(administration: SimpleNamespace) -> None:
    # Libellé absent : vN auto (D42), write-once par version — un redépôt du même nom
    # de dossier crée la version suivante, jamais d'écrasement (§9.2).
    premiere = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-auto"},
        files=[("fichier", ("recipe.yaml", RECIPE_VALID))],  # format httpx — paires
        follow_redirects=False,
    )
    seconde = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-auto"},
        files=[("fichier", ("recipe.yaml", RECIPE_VALID))],
        follow_redirects=False,
    )

    assert premiere.status_code == 303 and "info=" in premiere.headers["location"]
    assert seconde.status_code == 303 and "info=" in seconde.headers["location"]
    assert (administration.stock / "recette-auto" / "v1" / "recipe.yaml").is_file()
    assert (administration.stock / "recette-auto" / "v2" / "recipe.yaml").is_file()
    assert "recette-auto%40v1" in premiere.headers["location"]  # bandeau : référence D42
    assert "recette-auto%40v2" in seconde.headers["location"]


def test_publication_avec_specifications(administration: SimpleNamespace) -> None:
    # Zone « spécifications » : plusieurs fichiers versés dans le sous-dossier du
    # bundle, couverts par l'empreinte SHA-256 (§9.2 — manifeste canonique récursif).
    reponse = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-specs"},
        files=[  # format httpx — paires (champ, fichier) pour les noms répétés
            ("fichier", ("recipe.yaml", RECIPE_VALID)),
            ("specifications", ("cahier.md", "# Cahier des charges\n")),
            ("specifications", ("contrat.txt", "Contrat fonctionnel v1.\n")),
        ],
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    bundle = administration.stock / "recette-specs" / "v1"
    assert (bundle / "recipe.yaml").is_file()  # point d'entrée §9.2
    assert (bundle / "specifications" / "cahier.md").is_file()  # zone « spécifications »
    assert (bundle / "specifications" / "contrat.txt").is_file()


def test_publication_sub_recipes_aux_chemins_references(
    administration: SimpleNamespace,
) -> None:
    # Cas terrain : recipe.yaml déclare sub_recipes avec « path » relatif ; le fichier
    # déposé est placé à ce chemin (résolution Goose depuis le bundle).
    reponse = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-fondations"},
        files=[  # format httpx — paires (champ, fichier) pour les noms répétés
            ("fichier", ("01-001_foundations.yaml", RECIPE_AVEC_SUBS)),
            ("sub_recipes", ("audit-depot.yaml", 'version: "1.0"\ntitle: Audit\n')),
        ],
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    bundle = administration.stock / "recette-fondations" / "v1"
    assert (bundle / "recipe.yaml").is_file()  # point d'entrée — nom du fichier ignoré
    assert (bundle / "subrecipes" / "audit-depot.yaml").is_file()  # chemin référencé (D42)


def test_publication_sub_recipe_non_referencee_refusee(
    administration: SimpleNamespace,
) -> None:
    # Refus honnête — une sub-recipe que recipe.yaml ne référence jamais n'est pas déposée.
    reponse = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-orpheline"},
        files=[  # format httpx — paires (champ, fichier) pour les noms répétés
            ("fichier", ("recipe.yaml", RECIPE_VALID)),  # ne déclare aucun sub_recipes
            ("sub_recipes", ("sous-orpheline.yaml", 'version: "1.0"\n')),
        ],
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert not (administration.stock / "recette-orpheline").exists()  # aucun déchet


def test_publication_reference_sub_recette_absente_refusee(
    administration: SimpleNamespace,
) -> None:
    # Refus honnête avant l'oracle — recipe.yaml référence un fichier non déposé.
    reponse = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-manquante"},
        files=[("fichier", ("recipe.yaml", RECIPE_AVEC_SUBS))],  # référence sans dépôt
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert not (administration.stock / "recette-manquante").exists()  # aucun déchet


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
        administration.stock / "recette-demo" / "v1" / "recipe.yaml"
    ).is_file()  # write-once §9.2 — dossier créé
    lignes = (administration.logs / "config-changes.jsonl").read_text(
        encoding="utf-8"
    ).splitlines()
    assert len(lignes) == 1  # D46 — traçage global, plus au journal du projet
    evenement = json.loads(lignes[0])
    assert evenement["nature"] == NATURE_PUBLICATION and evenement["empreinte"]


def test_publication_via_web_fichier_principal(administration: SimpleNamespace) -> None:
    # E10.11 — recipe téléversée en fichier : le point d'entrée est toujours
    # « recipe.yaml » (§9.2), quel que soit le nom du fichier téléversé.
    reponse = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-fichier", "libelle": "v1"},
        files={"fichier": ("mon-nom-peu-importe.yaml", RECIPE_VALID)},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert (
        administration.stock / "recette-fichier" / "v1" / "recipe.yaml"
    ).is_file()


def test_publication_via_web_sub_recipes_rattachees(administration: SimpleNamespace) -> None:
    reponse = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-annexes", "libelle": "v1"},
        files=[  # format httpx — paires (champ, fichier) pour les noms répétés
            ("fichier", ("recipe.yaml", RECIPE_AVEC_SUBS)),
            ("sub_recipes", ("audit-depot.yaml", 'version: "1.0"\ntitle: Sub\n')),
        ],
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    dossier = administration.stock / "recette-annexes" / "v1"
    assert (dossier / "recipe.yaml").is_file()  # point d'entrée §9.2
    assert (dossier / "subrecipes" / "audit-depot.yaml").is_file()  # chemin référencé (D42)
    assert "sub-recipe" in reponse.headers["location"]  # compte annexé — bandeau honnête


def test_publication_sans_recipe_refusee_honnetement(administration: SimpleNamespace) -> None:
    reponse = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-vide", "libelle": "v1"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert not (administration.stock / "recette-vide").exists()  # aucun déchet


def test_publication_sub_recipe_dupliquee_refusee(administration: SimpleNamespace) -> None:
    # Deux dépôts du même nom → même chemin référencé — jamais d'écrasement silencieux.
    reponse = administration.client.post(
        "/usine/publication",
        data={"projet": "demo", "bundle": "recette-dupliquee", "libelle": "v1"},
        files=[  # format httpx — paires (champ, fichier) pour les noms répétés
            ("fichier", ("recipe.yaml", RECIPE_AVEC_SUBS)),
            ("sub_recipes", ("audit-depot.yaml", 'version: "1.0"\n')),
            ("sub_recipes", ("audit-depot.yaml", 'version: "1.0"\n')),
        ],
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert not (administration.stock / "recette-dupliquee").exists()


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


def _ensemencer_stock(administration: SimpleNamespace, paquets: dict[str, list[str]]) -> None:
    """Sème le stock atelier hermétique : <bundle>/<libellé>/recipe.yaml (D42/D46)."""
    for bundle, libelles in paquets.items():
        for libelle in libelles:
            dossier = administration.stock / bundle / libelle
            dossier.mkdir(parents=True, exist_ok=True)
            (dossier / "recipe.yaml").write_text(
                'version: "1.0"\ntitle: T\nprompt: P\n', encoding="utf-8"
            )


def _definir_defaut_global(administration: SimpleNamespace, mapping: dict[str, str]) -> None:
    """Fixe factory.workflow.recipes dans la configuration hermétique (relu à chaud)."""
    donnees = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    donnees.setdefault("factory", {}).setdefault("workflow", {})["recipes"] = mapping
    administration.chemin_config.write_text(yaml.safe_dump(donnees), encoding="utf-8")


def test_administration_affiche_etapes_et_versions_du_stock(
    administration: SimpleNamespace,
) -> None:
    # Catalogue D46 : les 7 étapes exécutable, versions du stock, défaut pré-sélectionné.
    _ensemencer_stock(administration, {"alpha": ["v2", "v1"], "beta": ["v1"]})
    _definir_defaut_global(administration, {"analysis": "alpha@v1"})

    corps = administration.client.get("/usine/administration").text
    encadre = corps.split("Recipes par étape")[1].split("</fieldset>")[0]

    for etape in (
        "analysis", "specifications", "architecture", "development",
        "test", "correction", "delivery",
    ):
        assert f'name="recipe_{etape}"' in encadre
    assert 'name="recipe_backlog"' not in encadre  # positions structurelles exclues (§3.1)
    assert "<select" not in encadre  # cases à cocher (radios mutuellement exclusives)
    assert encadre.count('name="recipe_analysis"') == 2  # alpha v1+v2 — familles mappées seules
    assert 'value="alpha@v2"' in encadre
    assert 'value="beta@v1"' not in encadre  # famille hors correspondance : non proposée ici
    assert 'value="alpha@v1" checked' in encadre  # défaut global (application.yaml) pré-coché
    assert "sm:grid-cols-[12rem_minmax(0,1fr)]" in encadre  # État à gauche, cases à droite
    assert encadre.index(">analysis<") < encadre.index('name="recipe_analysis"')
    assert "aucune version reconnue" in encadre  # étapes sans défaut — indice honnête
    # Libellés : version seule pour la famille mappée (cas courant)
    assert '<span class="font-mono text-xs">v1</span>' in encadre


def test_projet_gere_choix_recipe_devient_surcharge(administration: SimpleNamespace) -> None:
    # Lecture A/D46 : l'écart au défaut global devient surcharges.recipes (§3.4/D44).
    _ensemencer_stock(administration, {"alpha": ["v1", "v2"]})
    parent = administration.chemin_config.parent

    reponse = administration.client.post(
        "/usine/projet-gere",
        data={
            "identifiant": "nouveau-projet",
            "nom": "Nouveau projet",
            "dossier": str(parent),
            "recipe_development": "alpha@v2",
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    entree_registre = configuration["factory"]["projets"]["nouveau-projet"]
    assert entree_registre["surcharges"]["recipes"] == {"development": "alpha@v2"}
    reglages = load_settings(administration.chemin_config)
    resolu = resoudre_workflow(reglages.factory, "nouveau-projet")
    assert resolu.recipes[Position.DEVELOPMENT] == "alpha@v2"  # surcharge effective
    assert (parent / "nouveau-projet" / "project.yaml").is_file()  # squelette créé


def test_projet_gere_defaut_repris_aucune_surcharge(administration: SimpleNamespace) -> None:
    # Reprendre le défaut global ne crée aucune redondance ; position structurelle ignorée.
    _ensemencer_stock(administration, {"alpha": ["v1"]})
    _definir_defaut_global(administration, {"analysis": "alpha@v1"})
    parent = administration.chemin_config.parent

    reponse = administration.client.post(
        "/usine/projet-gere",
        data={
            "identifiant": "herite",
            "nom": "Hérité",
            "dossier": str(parent),
            "recipe_analysis": "alpha@v1",  # égal au défaut → pas d'écart
            "recipe_backlog": "alpha@v1",   # position structurelle → ignorée
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    texte = administration.chemin_config.read_text(encoding="utf-8")
    assert "surcharges" not in texte  # entrée pure — zéro redondance
    reglages = load_settings(administration.chemin_config)
    resolu = resoudre_workflow(reglages.factory, "herite")
    assert resolu.recipes[Position.ANALYSIS] == "alpha@v1"  # hérité du défaut global


@pytest.mark.parametrize(
    "mauvaise",
    ["fantome@v9", "alpha", "../alpha@v1", "alpha@v1#abcdef", "alp ha@v1"],
)
def test_projet_gere_reference_invalide_refusee_sans_effet(
    administration: SimpleNamespace, mauvaise: str
) -> None:
    # Validation AVANT tout effet de bord : ni squelette, ni entrée de registre.
    _ensemencer_stock(administration, {"alpha": ["v1"]})
    parent = administration.chemin_config.parent

    reponse = administration.client.post(
        "/usine/projet-gere",
        data={
            "identifiant": "nouveau-projet",
            "nom": "Nouveau projet",
            "dossier": str(parent),
            "recipe_analysis": mauvaise,
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    assert not (parent / "nouveau-projet").exists()  # aucun effet de bord
    configuration = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    assert "nouveau-projet" not in configuration["factory"]["projets"]


def test_modifier_prefill_valeurs_effectives(administration: SimpleNamespace) -> None:
    """La modification mirror la création : pré-cochage sur les valeurs EFFECTIVES
    (surcharges fusionnées au défaut global — §3.4/D44), pas sur le seul défaut."""
    _ensemencer_stock(administration, {"alpha": ["v1", "v2"]})
    _definir_defaut_global(administration, {"analysis": "alpha@v1"})
    _projet_modifiable(administration)
    donnees = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    donnees["factory"]["projets"]["projet-modif"]["surcharges"] = {
        "recipes": {"development": "alpha@v2"}
    }
    administration.chemin_config.write_text(yaml.safe_dump(donnees), encoding="utf-8")

    corps = administration.client.get("/usine/projet-modif/modifier").text

    assert 'name="recipe_development" value="alpha@v2" checked' in corps  # effectif
    assert 'name="recipe_analysis" value="alpha@v1" checked' in corps     # défaut global
    # dépôt retiré du formulaire de modification — publication : route dédiée /usine/publication
    assert "Déposer une Recipe" not in corps


def test_modifier_change_version_met_a_jour_surcharges(
    administration: SimpleNamespace,
) -> None:
    _ensemencer_stock(administration, {"alpha": ["v1", "v2"]})
    etapes_alpha = (
        "analysis", "specifications", "architecture",
        "development", "test", "correction", "delivery",
    )
    _definir_defaut_global(administration, dict.fromkeys(etapes_alpha, "alpha@v1"))
    _projet_modifiable(administration)

    reponse = administration.client.post(
        "/usine/projet-modif/modifier",
        data={
            "nom": "Projet à modifier",
            "description": "Description initiale",
            "recipe_development": "alpha@v2",
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    entree = configuration["factory"]["projets"]["projet-modif"]
    assert entree["surcharges"]["recipes"] == {"development": "alpha@v2"}

    # Retour au défaut global → la surcharge disparaît (entrée pure, zéro redondance)
    reponse = administration.client.post(
        "/usine/projet-modif/modifier",
        data={
            "nom": "Projet à modifier",
            "description": "Description initiale",
            "recipe_development": "alpha@v1",
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    configuration = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    entree = configuration["factory"]["projets"]["projet-modif"]
    assert "surcharges" not in entree


@pytest.mark.parametrize("mauvaise", ["../pivot", "alpha", "alpha@v1#deadbeef"])
def test_modifier_reference_invalide_refusee_sans_ecrit(
    administration: SimpleNamespace, mauvaise: str
) -> None:
    """Validation AVANT tout effet de bord — même doctrine qu'à la création."""
    _ensemencer_stock(administration, {"alpha": ["v1"]})
    _definir_defaut_global(administration, {"analysis": "alpha@v1"})
    _projet_modifiable(administration)

    reponse = administration.client.post(
        "/usine/projet-modif/modifier",
        data={
            "nom": "Nouveau nom refusé",  # le manifeste NE doit pas bouger davantage
            "description": "Description initiale",
            "recipe_analysis": mauvaise,
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    corps = administration.client.get("/usine/projet-modif/modifier").text
    assert "Projet à modifier" in corps and "Nouveau nom refusé" not in corps
    configuration = yaml.safe_load(administration.chemin_config.read_text(encoding="utf-8"))
    assert "surcharges" not in configuration["factory"]["projets"]["projet-modif"]


def test_projet_gere_consigne_au_journal_global(administration: SimpleNamespace) -> None:
    """D44 pt 8/D46 — la création d'un projet est consignée au journal global."""
    parent = administration.chemin_config.parent
    reponse = administration.client.post(
        "/usine/projet-gere",
        data={
            "identifiant": "journal-projet",
            "nom": "Projet journal",
            "description": "",
            "dossier": str(parent),
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    lignes = (administration.logs / "config-changes.jsonl").read_text(encoding="utf-8").splitlines()
    evenement = json.loads(lignes[-1])
    assert evenement["nature"] == "creation de projet"
    assert evenement["projet"] == "journal-projet"
    assert evenement["surcharges_recipes"] == {}


def test_modifier_surcharges_consigne_au_journal_global(
    administration: SimpleNamespace,
) -> None:
    """D44 pt 8/D46 — un changement de surcharges Recipes est consigné (avant/après)."""
    _ensemencer_stock(administration, {"alpha": ["v1", "v2"]})
    _definir_defaut_global(administration, {"development": "alpha@v1"})
    _projet_modifiable(administration)

    reponse = administration.client.post(
        "/usine/projet-modif/modifier",
        data={
            "nom": "Projet à modifier",
            "description": "Description initiale",
            "recipe_development": "alpha@v2",
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    lignes = (administration.logs / "config-changes.jsonl").read_text(encoding="utf-8").splitlines()
    evenements = [json.loads(ligne) for ligne in lignes]
    modifs = [e for e in evenements if e["nature"] == "modification de projet"]
    assert len(modifs) == 1
    assert modifs[0]["projet"] == "projet-modif"
    assert modifs[0]["surcharges_recipes"] == {
        "avant": {},
        "apres": {"development": "alpha@v2"},
    }
