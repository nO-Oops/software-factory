"""Exécuteur factice déterministe (D38 Tier 1 — CI ; conception §8.1/§13).

Sans processus, sans Goose, sans temporisation : ``lancer`` enregistre une
exécution en attente ; ``surveiller`` la résout de façon déterministe — écrit un
livrable marqueur dans le dossier de la fonctionnalité (succès) ou retourne un
échec classé selon ``parametres["echec"]`` (``"fonctionnel"`` ou ``"technique"``,
injection de pannes pour les tests d'orchestration, conception §13).

Les fixtures dorées in-tree et le cycle de vie processus (groupe, escalade §8.5,
réconciliation au redémarrage) arrivent avec l'exécuteur réel en E10.7, après le
spike G2 — porte D1.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from orchestrator.executors.contrat import (
    NATURE_FONCTIONNELLE,
    NATURE_TECHNIQUE,
    ResultatExecution,
)

#: Livrable marqueur écrit par l'exécuteur factice — contrôle déterministe
#: disponible pour ``ValidateStep`` (« celui qui exécute ne juge pas son résultat », §7).
LIVRABLE_MARQUEUR = "livrable.md"


class ExecuteurFactice:
    """Implémentation déterministe du contrat §8.1 — aucune I/O besides le livrable."""

    nom = "factice"

    def __init__(self) -> None:
        self._en_attente: dict[str, tuple[Path, str, dict[str, str]]] = {}
        self._arretes: set[str] = set()

    def lancer(
        self,
        reference: str,
        dossier_fonctionnalite: Path,
        parametres: dict[str, str],
        sur_metadonnees: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        # Exécuteur sans processus : aucune métadonnée §8.2 à persister (D54).
        del sur_metadonnees
        handle = f"factice-{uuid.uuid4()}"
        self._en_attente[handle] = (dossier_fonctionnalite, reference, dict(parametres))
        return handle

    def surveiller(self, handle: str) -> ResultatExecution:
        try:
            dossier, reference, parametres = self._en_attente.pop(handle)
        except KeyError:
            return ResultatExecution(
                succes=False, nature=NATURE_TECHNIQUE, motif="handle inconnu ou déjà résolu"
            )
        if handle in self._arretes:
            return ResultatExecution(
                succes=False,
                nature=NATURE_TECHNIQUE,
                motif="interruption par arrêt (§8.5)",
                forcee=True,
            )
        echec = parametres.get("echec")
        if echec == NATURE_FONCTIONNELLE:
            return ResultatExecution(
                succes=False,
                nature=NATURE_FONCTIONNELLE,
                motif="échec fonctionnel simulé (exécuteur factice)",
            )
        if echec == NATURE_TECHNIQUE:
            return ResultatExecution(
                succes=False, nature=NATURE_TECHNIQUE, motif="erreur technique simulée (factice)"
            )
        if echec is not None:  # valeur inconnue — erreur de configuration, technique
            return ResultatExecution(
                succes=False,
                nature=NATURE_TECHNIQUE,
                motif=f"paramètre « echec » inconnu : {echec}",
            )
        livrable = dossier / LIVRABLE_MARQUEUR
        livrable.write_text(
            f"# Livrable factice\n\nRecipe : {reference}\n", encoding="utf-8"
        )
        return ResultatExecution(succes=True)

    def arreter(self, handle: str) -> None:
        self._arretes.add(handle)
