"""Jalon E10.1 — Recipes (D37/D42) et manifeste projet (D34).

Vérifie la reconnaissance du dossier ``recipes/`` racine — l'agencement est le
registre (listes = résolutions, doctrine du calculé-non-stocké) — et la lecture
du ``project.yaml`` au contrat V1 repris tel quel (aucune évolution de schéma).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from orchestrator.errors import CorruptProjectDataError
from orchestrator.features.projet import FICHIER_PROJET, lire_projet
from orchestrator.features.recipes import (
    DOSSIER_RECIPES,
    POINT_ENTREE,
    VersionReconnue,
    motif_libelle,
    motif_nom_bundle,
    reconnaitre,
)

# ---------------------------------------------------------------------------
# Noms D42 — slug machine du bundle, libellé de version au point autorisé
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nom", ["analyse-besoin", "v2pipeline", "a" * 64, "Bundle_1"])
def test_noms_bundle_valides(nom: str) -> None:
    assert motif_nom_bundle(nom) is None


@pytest.mark.parametrize("nom", ["Analyse besoin", "-debut-tiret", "a" * 65, "", "accentué"])
def test_noms_bundle_invalides(nom: str) -> None:
    motif = motif_nom_bundle(nom)
    assert motif is not None and "bundle" in motif


@pytest.mark.parametrize("libelle", ["v1", "v1.2.0", "release-2026.12", "a" * 32])
def test_libelles_valides(libelle: str) -> None:
    assert motif_libelle(libelle) is None


@pytest.mark.parametrize("libelle", ["v 1", ".cache", "a" * 33, "", "-tiret"])
def test_libelles_invalides(libelle: str) -> None:
    motif = motif_libelle(libelle)
    assert motif is not None and "libellé" in motif


# ---------------------------------------------------------------------------
# Reconnaissance — lister égale résoudre (D42), anomalies retournées jamais levées
# ---------------------------------------------------------------------------


def test_reconnaissance_arborescence_valide(tmp_path: Path) -> None:
    recipes = tmp_path / DOSSIER_RECIPES
    (recipes / "analyse-besoin" / "v1").mkdir(parents=True)
    (recipes / "analyse-besoin" / "v1" / POINT_ENTREE).write_text("# point d'entrée\n")
    (recipes / "analyse-besoin" / "v2").mkdir(parents=True)  # sans point d'entrée

    versions, motifs = reconnaitre(recipes)
    assert motifs == []
    assert versions == (
        VersionReconnue(
            bundle="analyse-besoin",
            libelle="v1",
            chemin_relif=Path("analyse-besoin/v1"),
            point_entree=True,
        ),
        VersionReconnue(
            bundle="analyse-besoin",
            libelle="v2",
            chemin_relif=Path("analyse-besoin/v2"),
            point_entree=False,
        ),
    )


def test_reconnaissance_dossier_absent(tmp_path: Path) -> None:
    # Un projet peut précéder sa première publication : le dossier absent n'est
    # pas une anomalie de reconnaissance (le contrôle d'intégrité relève d'E10.4).
    versions, motifs = reconnaitre(tmp_path / DOSSIER_RECIPES)
    assert (versions, motifs) == ((), [])


def test_reconnaissance_anomalies_d_agencement(tmp_path: Path) -> None:
    recipes = tmp_path / DOSSIER_RECIPES
    (recipes / "Mon Bundle").mkdir(parents=True)  # espace : slug invalide
    (recipes / "notes.txt").write_text("hors agencement\n")  # fichier à la racine
    valide = recipes / "bundle-ok" / "v1"
    valide.mkdir(parents=True)
    (valide.parent / "fichier-orphelin.txt").write_text("hors agencement\n")

    versions, motifs = reconnaitre(recipes)
    # Le bundle valide est reconnu malgré les anomalies ailleurs — aucune
    # suppression automatique (§11), les motifs sont retournés pour journalisation.
    assert versions == (
        VersionReconnue(
            bundle="bundle-ok",
            libelle="v1",
            chemin_relif=Path("bundle-ok/v1"),
            point_entree=False,
        ),
    )
    texte = " | ".join(motifs)
    assert "slug de bundle invalide" in texte
    assert "fichier hors agencement" in texte  # racine du dossier ET dedans le bundle


# ---------------------------------------------------------------------------
# project.yaml — contrat du manifeste V1 repris tel quel (D34)
# ---------------------------------------------------------------------------


MANIFESTE_V1 = "id: demo-projet\nname: Projet Démo\n"


def test_lire_projet_valide(tmp_path: Path) -> None:
    (tmp_path / FICHIER_PROJET).write_text(MANIFESTE_V1, encoding="utf-8")
    projet = lire_projet(tmp_path)
    assert projet.id == "demo-projet"
    assert projet.name == "Projet Démo"


def test_lire_projet_absent(tmp_path: Path) -> None:
    with pytest.raises(CorruptProjectDataError, match="absent"):
        lire_projet(tmp_path)


def test_lire_projet_cle_inconnue_refusee(tmp_path: Path) -> None:
    # D7/D34 : le contrat V1 est strict — aucune clé supplémentaire.
    (tmp_path / FICHIER_PROJET).write_text(MANIFESTE_V1 + "inconnu: 1\n", encoding="utf-8")
    with pytest.raises(CorruptProjectDataError, match="contrat V1"):
        lire_projet(tmp_path)


def test_lire_projet_yaml_invalide(tmp_path: Path) -> None:
    (tmp_path / FICHIER_PROJET).write_text("id: [non fermé\n", encoding="utf-8")
    with pytest.raises(CorruptProjectDataError, match="YAML invalide"):
        lire_projet(tmp_path)


def test_lire_projet_identifiant_hors_slug_refuse(tmp_path: Path) -> None:
    (tmp_path / FICHIER_PROJET).write_text("id: Demo Projet\nname: x\n", encoding="utf-8")
    with pytest.raises(CorruptProjectDataError, match="contrat V1"):
        lire_projet(tmp_path)


def test_lecteur_n_inspecte_que_la_racine(tmp_path: Path) -> None:
    # D33 : la racine du projet est le périmètre opérationnel exclusif — un
    # project.yaml déposé ailleurs (dossier parent) n'est jamais lu.
    projet = tmp_path / "projet"
    projet.mkdir()
    (tmp_path / FICHIER_PROJET).write_text(MANIFESTE_V1, encoding="utf-8")
    with pytest.raises(CorruptProjectDataError):
        lire_projet(projet)  # la racine du projet n'a pas de manifeste
