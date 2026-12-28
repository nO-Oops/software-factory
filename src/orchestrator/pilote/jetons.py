"""E11-F03 — Jetons d'idempotence des commandes UI (conception §6.7, D07).

Chaque mutation E11 portée par l'interface est protégée par un jeton : généré à
l'ouverture de la page de confirmation (``uuid4``), rejoué tel quel par le formulaire.
Le serveur déduplicate par identifiant dans un registre append-only dédié
(``<projet>/.orchestrator/actions/jetons.jsonl``) — esprit D58 : rejeu → même accusé,
second effet nul (REC-008). Jamais de fichier d'état autoritaire : l'enregistrement se
fait par ajout, la consultation par rejeu.

Politique d'enregistrement (choix d'implémentation documenté, asymétrie assumée) :

- toute issue **terminale** est consignée (succès ou refus métier) — un rejeu ramène
  exactement le même bandeau ;
- les issues **transitoires** (marqueurs explicites : Temporal injoignable, livraison
  différée, journal inaccessible…) ne consomment pas le jeton — la réconciliation
  automatique P1-09 prend le relais et un nouvel essai reste possible ;
- chaque visite de la page de confirmation régénère un jeton : un jeton bloqué ne
  piège jamais l'opérateur (retour → nouveau jeton → exécution fraîche). Le pire cas
  d'un classement transitoire excessif est donc toujours récupérable, tandis que le
  pire cas d'un classement terminal manqué produirait un double effet (interdit).

Seules les réponses ``RedirectResponse`` portant nos bandeaux ``info=``/``erreur=``
sont analysées ; toute réponse tierce traverse sans consignation.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from orchestrator.journal.evenements import horodatage_courant

SOUS_FLUX_JETONS = Path(".orchestrator") / "actions"
FLUX_JETONS = SOUS_FLUX_JETONS / "jetons.jsonl"

#: Marques d'échec transitoire — une telle issue ne consomme pas le jeton.
MARQUEURS_TRANSITOIRES: tuple[str, ...] = (
    "Temporal injoignable",
    "non encore livrée",
    "réessayée automatiquement",
    "journal inaccessible",
    "journal :",
)


def chemin_jetons(racine: Path) -> Path:
    """Registre des jetons consumés d'un projet géré."""
    return racine / FLUX_JETONS


def generer_jetons() -> str:
    """Nouveau jeton — appelé à l'ouverture de la page de confirmation (§6.7)."""
    return str(uuid.uuid4())


@dataclass(frozen=True)
class Recu:
    """Accusé rejouable — même bandeau qu'au premier passage."""

    message: str
    erreur: bool
    action: str
    horodatage: str


def _lire_registre(chemin: Path) -> dict[str, dict[str, Any]]:
    """Rejeu intégral — dernière entrée gagnante par ``commande_id``.

    Les lignes corrompues sont ignorées silencieusement ici : le registre ne porte
    que de l'idempotence (jamais de fait métier) — l'honnêteté forte incombe aux flux
    d'alertes et au journal. Un lien symbolique est refusé (§11.3) : registre vide.
    """
    if not chemin.exists() or chemin.is_symlink():
        return {}
    try:
        texte = chemin.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    consume: dict[str, dict[str, Any]] = {}
    for ligne in texte.splitlines():
        if not ligne.strip():
            continue
        try:
            entree = json.loads(ligne)
            cle = str(entree["commande_id"])
            consume[cle] = entree
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
    return consume


def rejeu(racine: Path, commande_id: str) -> Recu | None:
    """Accusé déjà enregistré pour ce jeton — ``None`` si inconnu (première visite)."""
    if not commande_id:
        return None
    entree = _lire_registre(chemin_jetons(racine)).get(commande_id)
    if entree is None:
        return None
    return Recu(
        message=str(entree.get("message", "")),
        erreur=bool(entree.get("erreur", False)),
        action=str(entree.get("action", "")),
        horodatage=str(entree.get("horodatage", "")),
    )


def est_transitoire(message: str) -> bool:
    """Un message porteur d'une marque transitoire ne consomme pas le jeton."""
    return any(marque in message for marque in MARQUEURS_TRANSITOIRES)


def lire_bandeau(location: str) -> tuple[str, bool] | None:
    """Extrait ``(message, erreur)`` d'une redirection ``info=``/``erreur=`` — sinon None."""
    analyses = urlparse(location)
    requete = parse_qs(analyses.query)
    if "info" in requete:
        return requete["info"][0], False
    if "erreur" in requete:
        return requete["erreur"][0], True
    return None


def enregistrer(
    reponse_location: str,
    *,
    commande_id: str,
    racine: Path,
    action: str,
    slug: str,
    fonctionnalite: str,
    motif: str = "",
) -> str | None:
    """Consigne l'issue terminale d'un jeton — ``None`` si consigné, motif sinon.

    Traverse sans écrire si : pas de jeton, réponse hors bandeaux connus, ou issue
    transitoire (l'essai restera possible — voir docstring du module).
    """
    if not commande_id:
        return None
    lecture = lire_bandeau(reponse_location)
    if lecture is None:
        return None
    message, erreur = lecture
    if est_transitoire(message):
        return None
    entree = {
        "commande_id": commande_id,
        "action": action,
        "projet": slug,
        "fonctionnalite": fonctionnalite,
        "message": message,
        "erreur": erreur,
        "horodatage": horodatage_courant(),
    }
    if motif.strip():
        entree["motif"] = motif.strip()  # annulation : motif recommandé (§4 du cadrage F03)
    chemin = chemin_jetons(racine)
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        ligne = json.dumps(entree, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        with open(chemin, "a", encoding="utf-8") as cours:
            cours.write(ligne + "\n")
            cours.flush()
            os.fsync(cours.fileno())
    except OSError as exc:
        return f"registre des jetons illisible en écriture ({type(exc).__name__})"
    return None
