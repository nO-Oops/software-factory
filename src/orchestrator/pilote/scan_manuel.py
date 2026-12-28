"""E11 — Pilotage opérationnel : scan manuel (lot E11-F07, REC-021).

Un scan manuel **ajoute un passage** au travail du scanner sans jamais toucher au
calendrier périodique (§10/D26) : la boucle conserve son compteur et son intervalle,
le passage supplémentaire utilise le même ``tick_id`` mécanique et le même verrou
single-flight (D40) — un tick périodique concurrent est simplement sauté (« missed
tick », sûr par idempotence §10). Le passage est historisé dans ``logs/scans.jsonl``
(ADR-073, origine « manuel ») comme les ticks périodiques.
"""

from __future__ import annotations

from dataclasses import dataclass

from orchestrator.config import Settings, resoudre_workflow
from orchestrator.errors import DomainError
from orchestrator.journal.evenements import horodatage_courant
from orchestrator.pilote.diagnostics import TickScan, consigner_tick_scan
from orchestrator.scanner.balayage import balayer_si_libre


@dataclass(frozen=True)
class ResultatScanManuel:
    """Compte rendu honnête du passage manuel — chaque projet rend son statut."""

    tick_id: str
    resultats: tuple[tuple[str, str], ...]  # (slug, statut lisible)
    motifs_ecriture: tuple[str, ...] = ()  # échecs d'historisation (rare, jamais silencieux)


def scan_manuel(reglages: Settings) -> ResultatScanManuel:
    """Un passage de balayage par projet inscrit au registre, dans l'ordre
    déterministe des slugs (D44) — aucune modification de la cadence périodique."""
    tick_id = f"manuel-{horodatage_courant()}"
    resultats: list[tuple[str, str]] = []
    for slug, inscrit in sorted(reglages.factory.projets.items(), key=lambda paire: str(paire[0])):
        try:
            workflow = resoudre_workflow(reglages.factory, str(slug))
            rapport = balayer_si_libre(inscrit.root, str(slug), workflow, tick_id=tick_id)
        except (DomainError, OSError) as exc:
            resultats.append((str(slug), f"erreur — {exc}"))
            continue
        if rapport is None:
            resultats.append(
                (str(slug), "sauté — balayage déjà en cours (single-flight D40, missed tick sûr)")
            )
        else:
            resultats.append(
                (
                    str(slug),
                    f"balayé — {len(rapport.intentions)} intention(s), "
                    f"{len(rapport.constats)} constat(s) nouveau(x)",
                )
            )
    motifs: tuple[str, ...] = ()
    motif_ecriture = consigner_tick_scan(
        reglages.logging.root,
        TickScan(
            horodatage=horodatage_courant(),
            origine="manuel",
            tick_id=tick_id,
            projets=tuple(item[0] for item in resultats),
            erreurs=tuple(
                f"{slug} — {statut}" for slug, statut in resultats if statut.startswith("erreur")
            ),
        ),
    )
    if motif_ecriture is not None:
        motifs = (motif_ecriture,)
    return ResultatScanManuel(tick_id=tick_id, resultats=tuple(resultats), motifs_ecriture=motifs)
