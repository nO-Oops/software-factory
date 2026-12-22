"""Identifiant de workflow (D39 pt 2 / conception §7.1 — solde D28/§4.1).

**Point ouvert O1 soldé en E10.5** sur le serveur de dev (C1, sonde du 2026-12-22) :
Temporal accepte les espaces et les accents dans les identifiants — ``demo::Mon Projet
Café`` accepté tel quel. Le schéma nominal s'applique donc sans transformation ; le
repli déterministe défini par D39 (``<slug-projet>::<sha256-du-nom-NFC-en-premiers-32-hex>``,
avec correspondance consignée aux journaux) reste défini mais inutilisé en l'état du
comportement serveur. La sémantique exactement-fois est native : un second lancement sur
le même identifiant est refusé par Temporal tant que le workflow est ouvert (D12).
"""

from __future__ import annotations


def identifiant_workflow(slug: str, nom: str) -> str:
    """``<slug-projet>::<nom-de-dossier-NFC>`` — le slug du registre est ``[a-z0-9-]``,
    le nom de fonctionnalité est déjà contraint par la liste blanche §4.1."""
    return f"{slug}::{nom}"
