"""Commandes humaines durables (P1-09/D58) — décision consignée d'abord, accusé de
livraison, réconciliation au redémarrage.

Une décision humaine (approbation, refus) est une **commande durable** : elle est
consignée au journal (D24 — journal d'abord) sous un identifiant ``decision_id`` et
avec l'état de livraison ``en_attente`` **avant** tout signal Temporal. La livraison
(signal portant ``gate_id`` et ``decision_id``) est ensuite tentée et son issue est
consignée en accusé (même catégorie que la décision, même ``decision_id``) :

- ``livree`` — le signal a été pris en charge par Temporal : le workflow consume la
  décision à sa porte (D52) ; un rejeu du même ``decision_id`` est ignoré par le
  workflow (idempotence de la livraison — ``approbation``/``refus``) ;
- ``non_livree`` — aucun workflow ouvert (porte fermée entre-temps, §6.3 d) : la
  commande est définitive, jamais rejouée ;
- ``en_attente`` — Temporal injoignable ou accusé non consigné : la commande est
  reprise par la réconciliation du lanceur (``reconcilier_commandes``) au cycle
  suivant, puis accusée.

L'interface n'annonce une décision comme réussie que lorsque sa trace durable et son
accusé de livraison sont acquis ; D16 inchangé (aucune identité d'acteur). Les
catégories du §12 sont inchangées : approbation dans « Décisions humaines », refus
dans « Refus et motifs » (le motif du refus y est déjà consigné).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from orchestrator.errors import StorageError
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal

#: États de livraison d'une commande humaine (accusé) — ensemble clos.
STATUT_EN_ATTENTE = "en_attente"
STATUT_LIVREE = "livree"
STATUT_NON_LIVREE = "non_livree"

_DECISIONS = ("approbation", "refus")


class LivreurSignaux(Protocol):
    """Ce dont la livraison a besoin — ``LanceurTemporal`` (``signaler``) satisfait ce
    protocole : ``False`` si aucun workflow ouvert, exception si Temporal injoignable."""

    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        """Adresse un signal au workflow ouvert ; ``False`` si aucun n'est ouvert."""
        ...


@dataclass(frozen=True)
class CommandeHumaine:
    """Une décision humaine consignée — commande durable identifiée par ``decision_id``."""

    decision_id: str
    fonctionnalite: str
    decision: str  # "approbation" | "refus"
    gate_id: str
    etape: str
    run_id: str
    motif: str = ""
    observations: str = ""


@dataclass(frozen=True)
class ResultatLivraison:
    """Issue de la livraison d'une commande — ``statut`` ∈ ``STATUT_*``, ``erreur`` pour
    un message honnête d'interface (jamais un succès si la livraison n'est pas acquise)."""

    statut: str
    erreur: str | None = None


def _categorie(decision: str) -> CategorieJournal:
    """Catégorie §12 de la commande — inchangée : approbation « Décisions humaines »,
    refus « Refus et motifs » (D31 — aucune catégorie nouvelle)."""
    if decision == "refus":
        return CategorieJournal.REFUS_ET_MOTIFS
    return CategorieJournal.DECISIONS_HUMAINES


def consigner_commande(
    racine: Path,
    *,
    fonctionnalite: str,
    decision: str,
    gate_id: str,
    etape: str,
    run_id: str,
    motif: str = "",
    observations: str = "",
) -> CommandeHumaine:
    """Consigne la décision **d'abord** (D24) avec ``decision_id`` et état
    ``en_attente`` — un échec d'écriture lève (``StorageError``/``OSError``) : aucun
    signal ne doit partir sans trace durable."""
    if decision not in _DECISIONS:
        raise ValueError(f"décision humaine inconnue « {decision} »")
    decision_id = str(uuid.uuid4())
    commande = CommandeHumaine(
        decision_id=decision_id,
        fonctionnalite=fonctionnalite,
        decision=decision,
        gate_id=gate_id,
        etape=etape,
        run_id=run_id,
        motif=motif,
        observations=observations,
    )
    charge: dict[str, Any] = {
        "decision": decision,
        "gate_id": gate_id,
        "etape": etape,
        "run_id": run_id,
        "decision_id": decision_id,
        "livraison": STATUT_EN_ATTENTE,
    }
    if decision == "refus":
        charge["motif"] = motif
        charge["observations"] = observations or None  # D16 — aucune identité d'acteur
    EcrivainJournal(racine).consigner(_categorie(decision), fonctionnalite, **charge)
    return commande


def consigner_accuse(
    racine: Path,
    commande: CommandeHumaine,
    statut: str,
    *,
    motif_livraison: str | None = None,
) -> None:
    """Consigne l'accusé de livraison — même catégorie, même ``decision_id``."""
    charge: dict[str, Any] = {"decision_id": commande.decision_id, "livraison": statut}
    if motif_livraison:
        charge["motif_livraison"] = motif_livraison
    EcrivainJournal(racine).consigner(
        _categorie(commande.decision), commande.fonctionnalite, **charge
    )


def construire_payload(commande: CommandeHumaine) -> dict[str, str]:
    """Charge utile du signal — ``gate_id`` (D52) et ``decision_id`` (D58, idempotence)."""
    payload = {"gate_id": commande.gate_id, "decision_id": commande.decision_id}
    if commande.decision == "refus":
        payload["motif"] = commande.motif
    return payload


def commandes_en_attente(racine: Path) -> list[CommandeHumaine]:
    """Commandes humaines sans accusé définitif — état recalculé par replay du journal
    (D31/D40, jamais stocké). Ordre du journal (déterministe)."""
    en_attente: dict[str, CommandeHumaine] = {}
    for evenement in EcrivainJournal(racine).lire_evenements():
        if evenement.categorie not in (
            CategorieJournal.DECISIONS_HUMAINES,
            CategorieJournal.REFUS_ET_MOTIFS,
        ):
            continue
        donnees = evenement.donnees
        decision_id = donnees.get("decision_id")
        if not isinstance(decision_id, str) or not decision_id:
            continue  # événement sans identifiant — hors protocole (ex. autorisation reprise)
        livraison = donnees.get("livraison")
        decision = donnees.get("decision")
        if livraison == STATUT_EN_ATTENTE and decision in _DECISIONS:
            if evenement.fonctionnalite is None:
                continue
            en_attente[decision_id] = CommandeHumaine(
                decision_id=decision_id,
                fonctionnalite=evenement.fonctionnalite,
                decision=str(decision),
                gate_id=str(donnees.get("gate_id", "")),
                etape=str(donnees.get("etape", "")),
                run_id=str(donnees.get("run_id", "")),
                motif=str(donnees.get("motif") or ""),
                observations=str(donnees.get("observations") or ""),
            )
        elif livraison in (STATUT_LIVREE, STATUT_NON_LIVREE):
            en_attente.pop(decision_id, None)
    return list(en_attente.values())


async def livrer_commande(
    racine: Path, slug: str, commande: CommandeHumaine, livreur: LivreurSignaux
) -> ResultatLivraison:
    """Tente la livraison d'une commande durable et consigne l'accusé.

    - signal livré → accusé ``livree`` ; si l'accusé ne peut être consigné, l'état
      reste ``en_attente`` (la réconciliation rejouera le signal — idempotence par
      ``decision_id`` côté workflow) ;
    - aucun workflow ouvert → accusé ``non_livree`` (définitif) ;
    - Temporal injoignable → aucune écriture, état ``en_attente`` conservé.
    """
    payload = construire_payload(commande)
    try:
        delivre = await livreur.signaler(
            slug, commande.fonctionnalite, commande.decision, payload
        )
    except Exception as exc:  # Temporal injoignable — retenté par la réconciliation
        return ResultatLivraison(
            STATUT_EN_ATTENTE, f"Temporal injoignable — {type(exc).__name__} : {exc}"
        )
    if not delivre:
        try:
            consigner_accuse(
                racine,
                commande,
                STATUT_NON_LIVREE,
                motif_livraison="aucun workflow ouvert — porte fermée entre-temps (§6.3 d)",
            )
        except (OSError, StorageError) as exc:
            return ResultatLivraison(
                STATUT_NON_LIVREE, f"accusé de non-livraison non consigné — journal : {exc}"
            )
        return ResultatLivraison(STATUT_NON_LIVREE)
    try:
        consigner_accuse(racine, commande, STATUT_LIVREE)
    except (OSError, StorageError) as exc:
        return ResultatLivraison(
            STATUT_EN_ATTENTE,
            "signal livré mais accusé non consigné — journal : "
            f"{exc} (réconciliation au cycle suivant)",
        )
    return ResultatLivraison(STATUT_LIVREE)


async def reconcilier_commandes(
    racine: Path, slug: str, livreur: LivreurSignaux
) -> list[ResultatLivraison]:
    """Réconcilie les commandes humaines en attente (redémarrage, Temporal revenu) :
    chaque commande sans accusé définitif est livrée à nouveau (idempotent par
    ``decision_id``) puis accusée."""
    return [
        await livrer_commande(racine, slug, commande, livreur)
        for commande in commandes_en_attente(racine)
    ]
