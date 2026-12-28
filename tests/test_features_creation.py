"""Création d'une fonctionnalité depuis l'interface (§4.1, décision D62 — DOC-02).

Vérifie la primitive contrôlée de création : dossier ``states/backlog/<nom>`` créé sous
verrou projet, garde-fous en amont (nom valide D28, unicité NFC + casse sur l'index global
nom → positions D60 — aucune écriture ni trace en cas de refus), description facultative
écrite au contrat clos §9.4 (seules les clés canoniques, critères nuls), aucun écrasement
et refus des liens symboliques (§11.3), dépôt tracé aux journaux (catégorie existante
« Déplacements de dossiers », ``source: null``, ``creation: true`` — D24/D31).
"""

from __future__ import annotations

import unicodedata
from pathlib import Path

import pytest

from orchestrator.errors import UnsafePathError
from orchestrator.features.admission import FICHIER_CONTRAT
from orchestrator.features.contract import decharger, verifier_invariants
from orchestrator.features.creation import CreationRefuseeError, creer_fonctionnalite
from orchestrator.features.positions import Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal


def _racine(tmp_path: Path) -> Path:
    """Racine de projet — douze positions sous ``states/`` (§9.1 amendé, ADR-045)."""
    racine = tmp_path / "projet-demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    return racine


def _deposer(racine: Path, nom: str, position: Position) -> Path:
    dossier = racine / "states" / str(position) / nom
    dossier.mkdir(parents=True)
    return dossier


def _mouvements(racine: Path) -> list[dict[str, object]]:
    return [
        evenement.donnees
        for evenement in EcrivainJournal(racine).lire_evenements()
        if evenement.categorie is CategorieJournal.DEPLACEMENTS_DOSSIERS
    ]


def test_creation_cree_dossier_backlog_et_trace(tmp_path: Path) -> None:
    racine = _racine(tmp_path)

    chemin = creer_fonctionnalite(racine, "export-csv")

    assert chemin == racine / "states" / "backlog" / "export-csv" and chemin.is_dir()
    assert not (chemin / FICHIER_CONTRAT).exists()  # dossier nu (§4.1) — aucun descriptif requis
    evenements = EcrivainJournal(racine).lire_evenements()
    assert len(evenements) == 1 and evenements[0].fonctionnalite == "export-csv"
    assert evenements[0].categorie is CategorieJournal.DEPLACEMENTS_DOSSIERS
    assert evenements[0].donnees == {
        "source": None,
        "cible": "backlog",
        "creation": True,
    }  # source nulle — convention de la reconstruction (§11.2)


def test_creation_avec_description_ecrit_contrat_conforme(tmp_path: Path) -> None:
    racine = _racine(tmp_path)

    chemin = creer_fonctionnalite(racine, "export-csv", description="  Exporter les ventes.  ")

    contrat = decharger((chemin / FICHIER_CONTRAT).read_text(encoding="utf-8"))
    assert contrat.description == "Exporter les ventes."  # espaces de bord retirés
    assert contrat.criteres_acceptation is None  # admission §4.2 à compléter
    assert verifier_invariants(contrat, Position.BACKLOG) == []  # nullités §9.4


def test_creation_description_vide_ne_cree_aucun_fichier(tmp_path: Path) -> None:
    racine = _racine(tmp_path)

    chemin = creer_fonctionnalite(racine, "f", description="   ")

    assert chemin.is_dir() and not (chemin / FICHIER_CONTRAT).exists()


@pytest.mark.parametrize(
    "nom",
    ["", "   ", "mauvais.nom", " bord", "bord-", "CON", "/etc/passwd", "a" * 101],
)
def test_creation_refuse_nom_invalide_sans_ecriture_ni_trace(tmp_path: Path, nom: str) -> None:
    racine = _racine(tmp_path)

    with pytest.raises(CreationRefuseeError, match="nom invalide"):
        creer_fonctionnalite(racine, nom)

    assert list((racine / "states" / "backlog").iterdir()) == []  # aucune écriture
    assert _mouvements(racine) == []  # aucune trace


def test_creation_refuse_description_non_conforme(tmp_path: Path) -> None:
    racine = _racine(tmp_path)

    with pytest.raises(CreationRefuseeError, match="description non conforme"):
        creer_fonctionnalite(racine, "f", description="x" * 20_001)  # borne §9.4

    assert list((racine / "states" / "backlog").iterdir()) == []
    assert _mouvements(racine) == []


def test_creation_refuse_nom_deja_porte_dans_une_position(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _deposer(racine, "Feature", Position.READY)

    with pytest.raises(CreationRefuseeError, match="nom identique"):
        creer_fonctionnalite(racine, "Feature")
    with pytest.raises(CreationRefuseeError, match="équivalent"):
        creer_fonctionnalite(racine, "feature")  # unicité NFC + repli de casse (§4.1/D28)

    assert not (racine / "states" / "backlog" / "Feature").exists()
    assert not (racine / "states" / "backlog" / "feature").exists()
    assert _mouvements(racine) == []


def test_creation_refuse_nom_equivalent_nfd_dans_une_autre_position(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _deposer(racine, "café", Position.ANALYSIS)  # forme NFC déposée

    with pytest.raises(CreationRefuseeError, match="équivalent"):
        creer_fonctionnalite(racine, unicodedata.normalize("NFD", "café"))

    assert list((racine / "states" / "backlog").iterdir()) == []
    assert _mouvements(racine) == []


def test_creation_refuse_collision_identite_entre_positions(tmp_path: Path) -> None:
    # D60/P1-07 — le nom est déjà en collision entre positions : une création ne l'aggrave pas
    racine = _racine(tmp_path)
    _deposer(racine, "doublon", Position.READY)
    _deposer(racine, "doublon", Position.COMPLETED)

    with pytest.raises(CreationRefuseeError, match="unicité"):
        creer_fonctionnalite(racine, "doublon")

    assert not (racine / "states" / "backlog" / "doublon").exists()


def test_creation_refuse_backlog_lie_par_lien_symbolique(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    ailleurs = tmp_path / "ailleurs"
    ailleurs.mkdir()
    (racine / "states" / "backlog").rmdir()
    (racine / "states" / "backlog").symlink_to(ailleurs)

    with pytest.raises(UnsafePathError, match="lien symbolique"):
        creer_fonctionnalite(racine, "f")

    assert list(ailleurs.iterdir()) == []  # jamais suivi (§11.3)
    assert _mouvements(racine) == []


def test_creation_refuse_backlog_absent(tmp_path: Path) -> None:
    racine = tmp_path / "projet-sans-backlog"
    (racine / "states").mkdir(parents=True)

    with pytest.raises(CreationRefuseeError, match="absent"):
        creer_fonctionnalite(racine, "f")

    assert _mouvements(racine) == []
