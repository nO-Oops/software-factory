"""Jalon E10.1 — Admission dans ``ready`` (§4.2) : verdicts recalculés (D27).

Vérifie les contrôles d'admission : description et critères d'acceptation présents
et non vides, nom de dossier valide (§4.1), absence de jumeau ; les dossiers non
admis ne sont pas électibles et attendent une disposition humaine — le verdict est
recalculé à chaque évaluation, aucun état n'est stocké (contrat §9.4).
"""

from __future__ import annotations

from pathlib import Path

from orchestrator.features.admission import (
    FICHIER_CONTRAT,
    evaluer_admission,
    evaluer_dossier_ready,
)
from orchestrator.features.contract import FeatureYaml

# ---------------------------------------------------------------------------
# Évaluation pure (§4.2)
# ---------------------------------------------------------------------------


def test_dossier_complet_admis() -> None:
    document = FeatureYaml(
        description="Décrire la fonctionnalité", criteres_acceptation=["critère un"]
    )
    verdict = evaluer_admission("ma-fonctionnalite", document)
    assert verdict.admis and verdict.motifs == ()


def test_description_absente() -> None:
    verdict = evaluer_admission("nom-valide", FeatureYaml(criteres_acceptation=["c"]))
    assert not verdict.admis and "description absente ou vide" in verdict.motifs


def test_description_vide_ou_blanc() -> None:
    for description in ("", "   "):
        verdict = evaluer_admission("nom-valide", FeatureYaml(description=description))
        assert not verdict.admis and "description absente ou vide" in verdict.motifs


def test_criteres_absents_ou_vides() -> None:
    for criteres in (None, []):
        document = FeatureYaml(description="x", criteres_acceptation=criteres)
        verdict = evaluer_admission("nom-valide", document)
        assert not verdict.admis and "critères d'acceptation absents ou vides" in verdict.motifs


def test_nom_invalide_non_admis() -> None:
    document = FeatureYaml(description="x", criteres_acceptation=["c"])
    verdict = evaluer_admission(".cache", document)
    assert not verdict.admis and any("nom de dossier invalide" in m for m in verdict.motifs)


def test_jumeau_non_admis_en_attente_disposition_humaine() -> None:
    # §4.1 : les deux dossiers ne sont pas admis tant qu'une disposition humaine
    # n'est pas intervenue — aucun départage automatique.
    document = FeatureYaml(description="x", criteres_acceptation=["c"])
    verdict = evaluer_admission("Café", document, est_jumeau=True)
    assert not verdict.admis and any("disposition humaine" in m for m in verdict.motifs)


def test_document_absent() -> None:
    verdict = evaluer_admission("nom-valide", None)
    assert not verdict.admis and FICHIER_CONTRAT in verdict.motifs[0]


def test_motif_lecture_prime_sur_le_contenu() -> None:
    verdict = evaluer_admission("nom-valide", None, "YAML invalide")
    assert not verdict.admis and any("illisible ou non conforme" in m for m in verdict.motifs)


# ---------------------------------------------------------------------------
# Évaluation complète d'un dossier en ready (lecture seule, filesystem temporaire)
# ---------------------------------------------------------------------------


def _ecrire(dossier: Path, contenu: str | None) -> None:
    dossier.mkdir(parents=True)
    if contenu is not None:
        (dossier / FICHIER_CONTRAT).write_text(contenu, encoding="utf-8")


def test_dossier_complet_en_ready(tmp_path: Path) -> None:
    dossier = tmp_path / "export-csv"
    _ecrire(
        dossier,
        "description: Export CSV des projets\n"
        "criteres_acceptation:\n- encodage UTF-8 vérifié\n",
    )
    verdict = evaluer_dossier_ready(dossier)
    assert verdict.admis, verdict.motifs


def test_depot_direct_incomplet_non_admis(tmp_path: Path) -> None:
    # §4.2 : un dépôt direct dans ready sans critères complets n'est pas admis —
    # il n'est pas électible et attend une disposition humaine (quatre voies de remède).
    dossier = tmp_path / "depot-direct"
    _ecrire(dossier, "description: Description seule\n")
    verdict = evaluer_dossier_ready(dossier)
    assert not verdict.admis and "critères d'acceptation absents ou vides" in verdict.motifs


def test_verdict_recalcule_apres_completion(tmp_path: Path) -> None:
    # Doctrine D27 : le verdict est recalculé, aucun état n'est stocké — compléter
    # les informations restaure l'éligibilité à la prochaine évaluation.
    dossier = tmp_path / "a-completer"
    _ecrire(dossier, "description: Incomplet\n")
    assert not evaluer_dossier_ready(dossier).admis
    (dossier / FICHIER_CONTRAT).write_text(
        "description: Incomplet\ncriteres_acceptation:\n- complété\n", encoding="utf-8"
    )
    assert evaluer_dossier_ready(dossier).admis


def test_cle_inconnue_non_admise(tmp_path: Path) -> None:
    # §4.2/D7 : un fichier comportant une clé inconnue n'est pas admis.
    dossier = tmp_path / "avec-cle-inconnue"
    _ecrire(dossier, "description: x\ncriteres_acceptation:\n- c\nidentifiant: duplique\n")
    verdict = evaluer_dossier_ready(dossier)
    assert not verdict.admis and any("§9.4" in m for m in verdict.motifs)


def test_yaml_invalide_non_admis(tmp_path: Path) -> None:
    dossier = tmp_path / "yaml-casse"
    _ecrire(dossier, "description: [non fermé\n")
    verdict = evaluer_dossier_ready(dossier)
    assert not verdict.admis and any("YAML invalide" in m for m in verdict.motifs)


def test_sans_fichier_descriptif(tmp_path: Path) -> None:
    dossier = tmp_path / "vide"
    _ecrire(dossier, None)  # dépôt sans feature.yaml : aucun fichier obligatoire en backlog…
    verdict = evaluer_dossier_ready(dossier)  # …mais pas en ready (§4.2).
    assert not verdict.admis and FICHIER_CONTRAT in verdict.motifs[0]


def test_nom_invalide_constate_en_ready(tmp_path: Path) -> None:
    dossier = tmp_path / ".cache"  # point en bordure : nom invalide (§4.1)
    _ecrire(dossier, "description: x\ncriteres_acceptation:\n- c\n")
    verdict = evaluer_dossier_ready(dossier)
    assert not verdict.admis and any("nom de dossier invalide" in m for m in verdict.motifs)
