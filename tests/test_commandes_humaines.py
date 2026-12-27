"""P1-09/D58 — commandes humaines durables (``workflows/commandes.py``).

Tests déterministes Tier 1 — journal append-only sur projet temporaire, livreur de
signaux factice : décision consignée ``en_attente`` avant livraison, accusé
``livree`` / ``non_livree``, replay ``commandes_en_attente`` (jamais stocké, D31/D40),
réconciliation idempotente par ``decision_id``.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from orchestrator.features.positions import Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal
from orchestrator.workflows.commandes import (
    STATUT_EN_ATTENTE,
    STATUT_LIVREE,
    STATUT_NON_LIVREE,
    CommandeHumaine,
    commandes_en_attente,
    consigner_accuse,
    consigner_commande,
    construire_payload,
    livrer_commande,
    reconcilier_commandes,
)


def _racine(tmp_path: Path) -> Path:
    racine = tmp_path / "demo"
    racine.mkdir()
    return racine


class _Livreur:
    """Livreur de signaux factice — enregistre, peut échouer ou refuser la cible."""

    def __init__(self, *, delivre: bool = True, panne: Exception | None = None) -> None:
        self.delivre = delivre
        self.panne = panne
        self.signaux: list[tuple[str, str, str, dict[str, str]]] = []

    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        self.signaux.append((slug, nom, signal_name, payload))
        if self.panne is not None:
            raise self.panne
        return self.delivre


def _evenements(racine: Path) -> list[dict[str, Any]]:
    return [e.model_dump(mode="json")["donnees"] for e in EcrivainJournal(racine).lire_evenements()]


def _commande(racine: Path, decision: str = "approbation", **extra: Any) -> CommandeHumaine:
    return consigner_commande(
        racine,
        fonctionnalite="f",
        decision=decision,
        gate_id="analysis#run-1",
        etape="analysis",
        run_id="run-1",
        **extra,
    )


def test_commande_consignee_en_attente_puis_accusee_definitivement(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    commande = _commande(racine)

    charge = _evenements(racine)[0]
    assert charge == {
        "decision": "approbation",
        "gate_id": "analysis#run-1",
        "etape": "analysis",
        "run_id": "run-1",
        "decision_id": commande.decision_id,
        "livraison": STATUT_EN_ATTENTE,
    }
    assert commandes_en_attente(racine) == [commande]  # journal d'abord, état replay

    consigner_accuse(racine, commande, STATUT_LIVREE)

    assert commandes_en_attente(racine) == []
    assert _evenements(racine)[1] == {"decision_id": commande.decision_id, "livraison": "livree"}


def test_accuse_non_livree_retire_la_commande_definitivement(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    commande = _commande(racine)
    consigner_accuse(
        racine, commande, STATUT_NON_LIVREE, motif_livraison="aucun workflow ouvert"
    )
    assert commandes_en_attente(racine) == []
    assert _evenements(racine)[1] == {
        "decision_id": commande.decision_id,
        "livraison": "non_livree",
        "motif_livraison": "aucun workflow ouvert",
    }


def test_refus_consigne_dans_refus_et_motifs_avec_motif_et_observations(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    commande = _commande(racine, "refus", motif="suite rouge", observations="anomalie A-1")
    evenement = EcrivainJournal(racine).lire_evenements()[0]
    assert evenement.categorie is CategorieJournal.REFUS_ET_MOTIFS
    assert evenement.donnees["motif"] == "suite rouge"
    assert evenement.donnees["observations"] == "anomalie A-1"
    assert evenement.donnees["livraison"] == STATUT_EN_ATTENTE
    assert construire_payload(commande) == {
        "gate_id": "analysis#run-1",
        "decision_id": commande.decision_id,
        "motif": "suite rouge",
    }
    consigner_accuse(racine, commande, STATUT_LIVREE)
    assert EcrivainJournal(racine).lire_evenements()[1].categorie is (
        CategorieJournal.REFUS_ET_MOTIFS
    )


def test_commandes_multiples_independantes_ordre_du_journal(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    premiere = _commande(racine)
    seconde = _commande(racine, "refus", motif="m")
    assert [c.decision_id for c in commandes_en_attente(racine)] == [
        premiere.decision_id,
        seconde.decision_id,
    ]
    consigner_accuse(racine, premiere, STATUT_LIVREE)
    assert [c.decision_id for c in commandes_en_attente(racine)] == [seconde.decision_id]
    consigner_accuse(racine, seconde, STATUT_NON_LIVREE)
    assert commandes_en_attente(racine) == []


def test_evenements_hors_protocole_ignores(tmp_path: Path) -> None:
    """L'autorisation de reprise (``autorisation: deblocage``), les décisions rejetées
    par le workflow et les constats ne sont pas des commandes en attente."""
    racine = _racine(tmp_path)
    journal = EcrivainJournal(racine)
    journal.consigner(
        CategorieJournal.DECISIONS_HUMAINES,
        "f",
        autorisation="deblocage",
        decision_id="dec-reprise",
    )
    journal.consigner(
        CategorieJournal.DECISIONS_HUMAINES,
        "f",
        decision="approbation_rejetee",
        decision_id="dec-rejetee",
        gate_id="analysis#r0",
    )
    journal.consigner(CategorieJournal.DECISIONS_HUMAINES, "f", decision="approbation")
    assert commandes_en_attente(racine) == []


def test_livrer_commande_temporal_injoignable_laisse_en_attente_sans_accuse(
    tmp_path: Path,
) -> None:
    racine = _racine(tmp_path)
    commande = _commande(racine)
    livreur = _Livreur(panne=RuntimeError("connexion refusée"))

    resultat = asyncio.run(livrer_commande(racine, "demo", commande, livreur))

    assert resultat.statut == STATUT_EN_ATTENTE
    assert "Temporal injoignable" in (resultat.erreur or "")
    assert commandes_en_attente(racine) == [commande]  # aucun accusé écrit
    assert len(_evenements(racine)) == 1


def test_livrer_commande_aucun_workflow_marque_non_livree(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    commande = _commande(racine)
    livreur = _Livreur(delivre=False)

    resultat = asyncio.run(livrer_commande(racine, "demo", commande, livreur))

    assert resultat.statut == STATUT_NON_LIVREE and resultat.erreur is None
    assert commandes_en_attente(racine) == []
    accuse = _evenements(racine)[1]
    assert accuse["livraison"] == STATUT_NON_LIVREE and "aucun workflow ouvert" in (
        accuse["motif_livraison"]
    )
    assert livreur.signaux == [
        (
            "demo",
            "f",
            "approbation",
            {"gate_id": "analysis#run-1", "decision_id": commande.decision_id},
        )
    ]


def test_reconcilier_commandes_livre_et_accuse_chaque_commande_en_attente(
    tmp_path: Path,
) -> None:
    racine = _racine(tmp_path)
    premiere = _commande(racine)
    seconde = _commande(racine, "refus", motif="suite rouge")
    livreur = _Livreur()

    resultats = asyncio.run(reconcilier_commandes(racine, "demo", livreur))

    assert [r.statut for r in resultats] == [STATUT_LIVREE, STATUT_LIVREE]
    assert commandes_en_attente(racine) == []
    assert [s[2] for s in livreur.signaux] == ["approbation", "refus"]
    assert {s[3]["decision_id"] for s in livreur.signaux} == {
        premiere.decision_id,
        seconde.decision_id,
    }
    # Seconde réconciliation : plus rien à livrer (idempotence).
    assert asyncio.run(reconcilier_commandes(racine, "demo", livreur)) == []


def test_decision_inconnue_refusee(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    with pytest.raises(ValueError, match="inconnue"):
        consigner_commande(
            racine,
            fonctionnalite="f",
            decision="validation",
            gate_id="analysis#r",
            etape="analysis",
            run_id="r",
        )
    # Aucune écriture partielle, aucune commande fantôme.
    assert _evenements(racine) == [] and commandes_en_attente(racine) == []


def test_positions_ne_sont_pas_modifiees_par_le_module(tmp_path: Path) -> None:
    """La commande est un événement de journal — aucun dossier de position touché."""
    racine = _racine(tmp_path)
    (racine / "states" / Position.ANALYSIS).mkdir(parents=True)
    commande = _commande(racine)
    consigner_accuse(racine, commande, STATUT_LIVREE)
    assert list((racine / "states" / Position.ANALYSIS).iterdir()) == []
