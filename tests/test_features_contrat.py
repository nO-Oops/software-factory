"""Jalon E10.1 — Contrat ``feature.yaml`` (§9.4) : sérialisation canonique et gel (D41).

Vérifie la liste close de quatre champs avec refus des clés inconnues (D7/D23),
la sérialisation canonique (quatre clés toujours écrites, nullités explicites,
ordre du tableau §9.4, Unicode non échappé), les invariants de nullité dépendant
de la position physique (§9.4, D21) et la fenêtre de mutation positionnelle
(§4.3 : mutée en ``backlog``/``ready``, figée dès l'entrée dans ``analysis``).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from orchestrator.features.contract import (
    POSITIONS_FENETRE_MUTATION,
    FeatureYaml,
    decharger,
    fenetre_mutation_ouverte,
    serialiser,
    verifier_invariants,
)
from orchestrator.features.positions import Position

# ---------------------------------------------------------------------------
# Lecture stricte — liste close (D7/D23)
# ---------------------------------------------------------------------------


def test_document_minimal() -> None:
    document = decharger("{}")
    assert document == FeatureYaml()
    assert document.description is None
    assert document.criteres_acceptation is None


def test_document_complet() -> None:
    texte = (
        "description: Écrire le module d'export\n"
        "criteres_acceptation:\n"
        "- suite de tests verte\n"
        "- ruff et mypy propres\n"
    )
    document = decharger(texte)
    assert document.description == "Écrire le module d'export"
    assert document.criteres_acceptation == ["suite de tests verte", "ruff et mypy propres"]
    assert document.position_pre_blocage is None


def test_cle_inconnue_refusee() -> None:
    # Décision D7 : toute clé inconnue rejette la lecture — jamais de repli silencieux.
    with pytest.raises(ValidationError):
        decharger("description: x\ninconnu: 1\n")


def test_position_inconnue_refusee() -> None:
    with pytest.raises(ValidationError):
        decharger("position_pre_blocage: etape-inexistante\n")


def test_fichier_vide_n_est_pas_un_contrat() -> None:
    with pytest.raises(ValidationError):
        decharger("")
    with pytest.raises(ValidationError):
        decharger("null")


def test_criteres_non_textuels_refuses() -> None:
    with pytest.raises(ValidationError):
        decharger("criteres_acceptation:\n  - a\n  - 1\n")


# ---------------------------------------------------------------------------
# Sérialisation canonique (D41) — quatre clés toujours écrites, ordre fixe
# ---------------------------------------------------------------------------


def test_quatre_cles_toujours_ecrites() -> None:
    texte = serialiser(FeatureYaml())
    for cle in (
        "description:",
        "criteres_acceptation:",
        "position_pre_blocage:",
        "raison_blocage:",
    ):
        assert cle in texte, f"clé manquante : {cle}"
    # Nullités explicites — pas d'omission de clé.
    assert "description: null" in texte
    assert "raison_blocage: null" in texte


def test_ordre_canonique_des_cles() -> None:
    # Ordre du tableau §9.4 : description, criteres_acceptation,
    # position_pre_blocage, raison_blocage.
    texte = serialiser(FeatureYaml(description="x"))
    positions = [texte.index(cle) for cle in ("description:", "criteres_acceptation:")]
    assert positions == sorted(positions)


def test_unicode_non_echappe() -> None:
    texte = serialiser(FeatureYaml(description="Écrire été à la maison"))
    assert "Écrire été" in texte  # aucun échappement \\uXXXX


def test_aller_retour_identique() -> None:
    document = FeatureYaml(
        description="Décrire",
        criteres_acceptation=["critère un", "critère deux"],
        position_pre_blocage=Position.TEST,
        raison_blocage="Échec fonctionnel constaté",
    )
    texte = serialiser(document)
    assert "position_pre_blocage: test" in texte  # enum sérialisé en valeur texte
    assert decharger(texte) == document
    assert serialiser(decharger(texte)) == texte  # idempotence canonique


# ---------------------------------------------------------------------------
# Invariants de nullité (§9.4) — dépendants de la position physique
# ---------------------------------------------------------------------------


def test_invariants_conformes_hors_blocked() -> None:
    document = FeatureYaml(description="x", criteres_acceptation=["y"])
    assert verifier_invariants(document, Position.READY) == []


def test_pre_blocage_non_nul_hors_blocked() -> None:
    document = FeatureYaml(position_pre_blocage=Position.ANALYSIS)
    motifs = verifier_invariants(document, Position.READY)
    assert len(motifs) == 1 and "hors blocked" in motifs[0]


def test_raison_non_nulle_hors_blocked() -> None:
    motifs = verifier_invariants(FeatureYaml(raison_blocage="refus"), Position.COMPLETED)
    assert len(motifs) == 1 and "raison_blocage" in motifs[0]


def test_blocked_exige_la_position_pre_blocage() -> None:
    # Invariant D21 : la position pré-blocage est écrite avant tout mouvement.
    motifs = verifier_invariants(FeatureYaml(), Position.BLOCKED)
    assert len(motifs) == 1 and "D21" in motifs[0]


def test_blocked_raison_facultative() -> None:
    # §9.4 : raison_blocage est facultative (motif de refus ou échec fonctionnel).
    document = FeatureYaml(position_pre_blocage=Position.DELIVERY)
    assert verifier_invariants(document, Position.BLOCKED) == []


# ---------------------------------------------------------------------------
# Fenêtre de mutation positionnelle (§4.3, D41) — gel dès l'entrée dans analysis
# ---------------------------------------------------------------------------


def test_fenetre_ouverte_en_entree() -> None:
    assert fenetre_mutation_ouverte(Position.BACKLOG)
    assert fenetre_mutation_ouverte(Position.READY)


@pytest.mark.parametrize(
    "position",
    [
        Position.ANALYSIS,
        Position.SPECIFICATIONS,
        Position.ARCHITECTURE,
        Position.DEVELOPMENT,
        Position.TEST,
        Position.CORRECTION,
        Position.DELIVERY,
        Position.COMPLETED,
        Position.BLOCKED,
        Position.CANCELLED,
    ],
)
def test_fenetre_fermee_au_dela_de_l_entree(position: Position) -> None:
    assert not fenetre_mutation_ouverte(position)


def test_inventaire_positions_mutables() -> None:
    assert frozenset({Position.BACKLOG, Position.READY}) == POSITIONS_FENETRE_MUTATION
