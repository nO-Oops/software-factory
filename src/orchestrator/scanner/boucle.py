"""Boucle périodique du scanner (E10.4, D40) — boucle ``asyncio`` unique de l'usine.

Cadencement (§10/D26) : intervalle configurable, valeur initiale 60 s, plancher
5 s (imposé par la validation D44) — une seule valeur globale statique, aucune
adaptation automatique selon l'activité. La configuration est **relu à chaque
cycle** : toute modification (y compris l'intervalle) s'applique au tick suivant,
sans révision et sans effet de bord sur les exécutions en cours (§3.5/D20 —
l'idempotence du scanner absorbe la cadence). Aucun filesystem watcher (§10) :
polling périodique seul.

Single-flight par projet (D40) : verrou non bloquant — si le balayage d'un projet
est déjà en cours, son tick est sauté (« missed tick », sûr par idempotence §10).
L'ordre des projets est déterministe (slugs du registre alphabétiquement, D44 —
l'usine connaît ses projets par registre §9.1/D33, jamais par parcours du dossier
parent). Un projet en échec est constaté et ne stoppe pas les autres (résilience
d'exploitation — le journal du projet concerné porte la trace quand il est lisible).

Arrêt gracieux : l'événement ``arreter`` interrompt l'attente immédiatement
(§8.5 — arrêt à l'initiative de l'utilisateur depuis l'interface, sans identité
d'acteur D16). La boucle ne lance jamais un traitement : elle scanne et émet des
intentions (D12 — le lanceur côté Temporal worker consomme, E10.5).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable

from orchestrator.config import Settings, resoudre_workflow
from orchestrator.errors import DomainError
from orchestrator.journal.evenements import horodatage_courant
from orchestrator.pilote.alertes import derive_alertes
from orchestrator.pilote.diagnostics import TickScan, consigner_tick_scan
from orchestrator.scanner.balayage import balayer_si_libre

logger = logging.getLogger(__name__)


async def boucle_scanner(obtenir_reglages: Callable[[], Settings], arreter: asyncio.Event) -> None:
    """Un tick par intervalle — configuration relue à chaque cycle (§15/D20/D26).

    ``arreter`` positionné → l'attente est interrompue et la boucle rend la main
    proprement (arrêt gracieux §8.5). Chaque projet du registre est balayé dans
    l'ordre déterministe de ses slugs ; un projet occupé (single-flight D40) ou en
    échec est sauté sans stopper les autres.
    """
    compteur = 0
    while not arreter.is_set():
        reglages = obtenir_reglages()  # relecture à chaque cycle — D26/D40, §15
        intervalle = reglages.factory.scan_interval_s  # plancher déjà validé (ge=5, D44)
        compteur += 1
        tick_id = f"{horodatage_courant()}-{compteur:04d}"
        projets = sorted(reglages.factory.projets.items(), key=lambda paire: str(paire[0]))
        balayes: list[str] = []
        erreurs: list[str] = []
        for slug, inscrit in projets:
            try:
                workflow = resoudre_workflow(reglages.factory, str(slug))
                # Single-flight (D40) : verrou occupé → tick sauté (« missed », sûr
                # par idempotence §10) ; échec du projet → constaté, les autres suivent.
                balayer_si_libre(inscrit.root, str(slug), workflow, tick_id=tick_id)
                balayes.append(str(slug))
            except (DomainError, OSError) as exc:
                logger.warning("balayage du projet %s sauté : %s", slug, exc)
                erreurs.append(f"{slug} : {exc}")
        # E11-F07/ADR-073 — historisation best-effort du tick (support de la sonde
        # scanner) : écriture légère, AUCUN changement de cadence (§10/D26) ; un échec
        # d'écriture ne doit jamais interrompre la boucle périodique.
        with contextlib.suppress(Exception):
            consigner_tick_scan(
                reglages.logging.root,
                TickScan(
                    horodatage=horodatage_courant(),
                    origine="periodique",
                    tick_id=tick_id,
                    projets=tuple(balayes),
                    erreurs=tuple(erreurs),
                ),
            )
        # E11-F03 — dérivation best-effort des alertes (§6.3/ADR-069) : constats D31,
        # fins anormales/forcées, durée C5, sonde Temporal. Zéro changement de cadence ;
        # un échec d'écriture ou de sonde n'interrompt jamais la boucle périodique.
        with contextlib.suppress(Exception):
            derive_alertes(reglages)
        # Intervalle écoulé → le tick suivant relit la configuration (§15/D20).
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(arreter.wait(), timeout=intervalle)
