"""Worker et service fabrique (C1/D39 pt 8) — client Temporal, worker au catalogue
d'activités normatif (D39 pt 4) et boucle du lanceur unique (D12).

Point d'entrée de recette E10.5 : ``servir`` exécute worker + boucle scanner (E10.4) +
boucle lanceur dans le même processus, contre le serveur de dev local (port 7233,
namespace ``default`` — conteneur podman ``temporalio/temporal``, C1). Commande dédiée :

    python -m orchestrator.workflows.worker

Les jalons filesystem (E10.1 → E10.4) n'importent pas ``temporalio`` (contrainte C1) ;
c'est à partir de ce module que la Phase 3 l'importe. L'arrêt gracieux (§8.5) :
Ctrl-C annule les tâches proprement, le worker ferme ses polls en cours.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Worker

from orchestrator.config import Settings, load_settings
from orchestrator.scanner.boucle import boucle_scanner
from orchestrator.workflows.activites import (
    journal_write,
    move_folder,
    reconstruct_feature,
    restore_misplaced_folder,
    run_recipe,
    validate_step,
)
from orchestrator.workflows.feature import FeatureWorkflow
from orchestrator.workflows.lancement import (
    LanceurTemporalReel,
    boucle_lancement,
)
from orchestrator.workflows.reconciliation import (
    ReconciliationBloqueeError,
    reconcilier_projets,
)

logger = logging.getLogger(__name__)

#: Serveur de dev local (C1/D39 pt 8) — namespace ``default``, file unique normative.
ADRESSE_DEFAUT = "localhost:7233"
NAMESPACE_DEFAUT = "default"

#: Catalogue prédéfini clos (D39 pt 4 / §7.3) — aucune activité Git (§13/D32).
#: Annotation explicite : la jointure mypy des callables hétérogènes retomberait
#: sur ``function`` — le contrat du Worker est ``Sequence[Callable[..., Any]]``.
ACTIVITES: list[Callable[..., Any]] = [
    journal_write,
    move_folder,
    run_recipe,
    validate_step,
    restore_misplaced_folder,
    reconstruct_feature,
]


async def construire_client(
    adresse: str = ADRESSE_DEFAUT, namespace: str = NAMESPACE_DEFAUT
) -> Client:
    """Client Temporal — serveur de dev local par défaut (C1).

    Convertisseur Pydantic v2 explicite : les contrats de domaine (``DonneesLancement``,
    résultats d'activités) traversent Temporal en ``json/plain`` avec validation à la
    décodage — le convertisseur par défaut du SDK ne gère pas Pydantic v2 (avertissement
    et sérialisation dégradée)."""
    return await Client.connect(
        adresse, namespace=namespace, data_converter=pydantic_data_converter
    )


def construire_worker(client: Client) -> Worker:
    """Worker sur la file normative ``software-factory`` (D39 pt 3 — séquentialité
    structurelle dérivée du filesystem, jamais portée par des files distinctes).

    La file vient de la configuration (``factory.temporal.task_queue`` — défaut la file
    normative) : les scénarios d'intégration isolent ainsi leur simulation d'un worker
    de développement réel branché sur le même serveur, sans changer la production.

    Le convertisseur Pydantic voyage avec le client (``Worker`` ne le porte pas) :
    encodage/décodage symétriques des contrats d'entrée et de résultat."""
    file = load_settings().factory.temporal.task_queue
    return Worker(
        client, task_queue=file, workflows=[FeatureWorkflow], activities=ACTIVITES
    )


async def servir(
    obtenir_reglages: Callable[[], Settings] = load_settings, *, client: Client | None = None
) -> None:
    """Service fabrique — worker + scanner (E10.4) + lanceur (D12), arrêt gracieux §8.5.

    Le lanceur est le seul lanceur de workflows (D12) : il consomme les intentions
    pending sous validation TOCTOU (§6.3) ; le scanner reste détecteur pur — il n'écrit
    que dans l'espace machine (intentions, constats, curseur)."""
    if client is None:
        client = await construire_client()
    # D54/ADR-054 — réconciliation des orphelins AVANT tout nouveau lancement (§8.5) :
    # un projet dont l'identité de processus n'est pas établie bloque le démarrage.
    rapport = reconcilier_projets(obtenir_reglages().factory)
    if rapport.bloque:
        logger.error(
            "réconciliation des orphelins incomplète — service non démarré : %s",
            ", ".join(rapport.en_attente),
        )
        raise ReconciliationBloqueeError(
            "runs sans fin non résolus au démarrage : " + ", ".join(rapport.en_attente)
        )
    if rapport.cloturees or rapport.neutralisees:
        logger.info(
            "réconciliation au démarrage — clôturées : %d, neutralisées : %d",
            len(rapport.cloturees),
            len(rapport.neutralisees),
        )
    arreter = asyncio.Event()
    lanceur = LanceurTemporalReel(client)
    logger.info(
        "service fabrique — file « %s » (C1/D39 pt 8)",
        load_settings().factory.temporal.task_queue,
    )
    async with construire_worker(client):
        await asyncio.gather(
            boucle_scanner(obtenir_reglages, arreter),
            boucle_lancement(obtenir_reglages, arreter, lanceur),
        )


def main() -> None:
    """Commande dédiée de recette (C1/D39 pt 8) — ``python -m orchestrator.workflows.worker``."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s : %(message)s")
    try:
        asyncio.run(servir())
    except KeyboardInterrupt:  # arrêt gracieux §8.5 — tâches annulées, worker fermé
        logger.info("arrêt gracieux — worker et boucles stoppés (§8.5)")


if __name__ == "__main__":
    main()
