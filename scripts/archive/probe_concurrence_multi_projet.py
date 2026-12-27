#!/usr/bin/env python3
"""E10.11 — probes de concurrence multi-projets (scanner vs exécuteurs).

Scénario : P projets × N fonctionnalités déposées dans ``ready/`` (contrats conformes,
noms uniques préfixés ``f-a*`` / ``f-b*`` pour vérifier l'ordre §5.2). Le **vrai service**
tourne en processus : worker Temporal + ``boucle_scanner`` (plancher 5 s — D26) +
``boucle_lancement`` (cycle 1 s, plafond §12/D44 pt 7). Avec ``plafond < P``, les
élections des projets en surnombre sont **reportées silencieusement** ; la sonde
approuve chaque livraison (§7.4 — signal ``approbation``) dès que la chaîne atteint le
gate : les chaînes se complètent, la capacité se libère, les projets différés sont élus.

Mesures par échantillonnage filesystem (0,15 s — vérité terrain D24) :

* **plafond global** — workflows ouverts simultanés jamais supérieurs à ``--plafond`` ;
* **§5.1 séquentialité** — jamais deux fonctionnalités en étapes d'exécution dans le
  même projet au même échantillon ;
* **§5.2 ordre alphabétique** — la première fonctionnalité élue par projet est bien
  la plus petite ;
* **scanner vs exécuteurs** — aucune anomalie de déplacement (constats), toutes les
  chaînes aboutissent en ``completed/``.

Prérequis : serveur Temporal C1 (port 7233) ; **aucun autre worker ne doit consommer
la file ``software-factory``** (il volerait les workflows — leçon E10.5). Moteur
factice (Tier 1) : la sonde mesure l'orchestration, pas le jugement.

Usage::

    .venv/bin/python scripts/probe_concurrence_multi_projet.py \
        [--projets 6] [--par-projet 2] [--plafond 4] [--duree-max 300]

Codes de sortie : 0 = toutes les chaînes complétées sans violation,
1 = violation constatée ou délai dépassé avec chaînes incomplètes,
2 = environnement inutilisable (serveur injoignable). Rapport JSON : chemin imprimé.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import socket
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import yaml  # noqa: E402
from temporalio.client import Client  # noqa: E402

from orchestrator.config import load_settings  # noqa: E402
from orchestrator.features.contract import FeatureYaml, serialiser  # noqa: E402
from orchestrator.features.positions import ETAPES_EXECUTION, Position  # noqa: E402
from orchestrator.features.squelette import creer_squelette  # noqa: E402
from orchestrator.scanner.boucle import boucle_scanner  # noqa: E402
from orchestrator.workflows.lancement import (  # noqa: E402
    LanceurTemporalReel,
    boucle_lancement,
    identifiant_workflow,
)
from orchestrator.workflows.worker import construire_client, construire_worker  # noqa: E402

ADRESSE_SERVEUR = ("localhost", 7233)
ECHANTILLON_S = 0.15
APPROBATION_S = 0.3


def _serveur_jointable() -> bool:
    try:
        with socket.create_connection(ADRESSE_SERVEUR, timeout=1.0):
            return True
    except OSError:
        return False


def _ecrire_configuration(scratch: Path, racines: dict[str, Path], plafond: int) -> Path:
    """Configuration de la sonde — G6 : validation automatique sur les six premières
    étapes, ancre humaine de ``delivery`` conservée (§7.4/D30) ; moteur factice."""
    modes = {str(etape): {"mode": "automatique"} for etape in ETAPES_EXECUTION}
    modes["delivery"] = {"mode": "humain"}  # ancre §7.4/D30 — jamais supprimable
    configuration = {
        "factory": {
            "scan_interval_s": 5,  # plancher D26 — le scanner cadence à 5 s
            "execution": {
                "moteur": "factice",
                "max_duration_s": 120,
                "grace_period_s": 10,
                "max_concurrent_workflows": plafond,
            },
            "workflow": {
                "recipes": {str(etape): "recette-demo@v1" for etape in ETAPES_EXECUTION},
                "validation": modes,
            },
            "projets": {slug: {"root": str(racine)} for slug, racine in sorted(racines.items())},
        }
    }
    chemin = scratch / "config.yaml"
    chemin.write_text(yaml.safe_dump(configuration, allow_unicode=True), encoding="utf-8")
    return chemin


def _deposer_fonctionnalites(racines: dict[str, Path], par_projet: int) -> list[tuple[str, str]]:
    """Dépose les fonctionnalités dans ``ready/`` — contrats conformes (§9.4), noms
    préfixés pour vérifier l'ordre alphabétique §5.2 (``f-a*`` avant ``f-b*``)."""
    depots: list[tuple[str, str]] = []
    lettres = "abcdefgh"[:par_projet]
    for slug, racine in sorted(racines.items()):
        for lettre in lettres:
            nom = f"f-{lettre}-{uuid.uuid4().hex[:6]}"
            dossier = racine / "ready" / nom
            dossier.mkdir(parents=True)
            document = FeatureYaml(description="sonde concurrence", criteres_acceptation=["c"])
            (dossier / "feature.yaml").write_text(serialiser(document), encoding="utf-8")
            depots.append((slug, nom))
    return depots


def _positions(racines: dict[str, Path]) -> dict[tuple[str, str], Position]:
    """Position actuelle de chaque fonctionnalité — vérité terrain filesystem (D24)."""
    positions: dict[tuple[str, str], Position] = {}
    for slug, racine in sorted(racines.items()):
        for position in Position:
            dossier = racine / str(position)
            if not dossier.is_dir() or dossier.is_symlink():
                continue
            for entree in sorted(dossier.iterdir()):
                if entree.is_dir() and not entree.is_symlink():
                    positions[(slug, entree.name)] = position
    return positions


def _occupes(positions: dict[tuple[str, str], Position]) -> dict[str, int]:
    """Fonctionnalités en étapes d'exécution par projet (§5.1 — occupation)."""
    compte: dict[str, int] = {}
    for (slug, _nom), position in positions.items():
        if position in ETAPES_EXECUTION:
            compte[slug] = compte.get(slug, 0) + 1
    return compte


async def _echantillonneur(
    racines: dict[str, Path], plafond: int, arret: asyncio.Event,
) -> dict[str, Any]:
    """Échantillonne le filesystem : plafond global, séquentialité §5.1, ordre §5.2."""
    vus: dict[tuple[str, str], float] = {}  # première apparition en étapes d'exécution
    max_global = 0
    violations: list[str] = []
    debut = time.monotonic()
    while not arret.is_set():
        positions = _positions(racines)
        en_execution = {couple: pos for couple, pos in positions.items()
                        if pos in ETAPES_EXECUTION}
        maintenant = time.monotonic() - debut
        for couple in en_execution:
            vus.setdefault(couple, maintenant)
        global_ouverts = len(en_execution) + sum(
            1 for pos in positions.values() if pos is Position.BLOCKED
        )
        max_global = max(max_global, global_ouverts)
        if global_ouverts > plafond:
            violation = f"plafond dépassé : {global_ouverts} > {plafond} à t={maintenant:.1f}s"
            if violation not in violations:
                violations.append(violation)
        for slug, nombre in _occupes(positions).items():
            if nombre >= 2:
                violation = f"§5.1 violé : {nombre} fonctionnalités simultanées « {slug} » " \
                            f"à t={maintenant:.1f}s"
                if violation not in violations:
                    violations.append(violation)
        await asyncio.sleep(ECHANTILLON_S)
    # Ordre §5.2 : par projet, la première élue est-elle la plus petite ?
    ordre: dict[str, list[str]] = {}
    par_projet: dict[str, list[tuple[float, str]]] = {}
    for (slug, nom), instant in vus.items():
        par_projet.setdefault(slug, []).append((instant, nom))
    for slug, apparitions in sorted(par_projet.items()):
        apparitions.sort()
        ordre[slug] = [nom for _instant, nom in apparitions]
    return {"max_global_ouvert": max_global, "violations": violations, "ordre_elu": ordre}


async def _approbateur(racines: dict[str, Path], lanceur: LanceurTemporalReel,
                       arret: asyncio.Event) -> dict[str, int]:
    """Approuve chaque livraison atteignant le gate (§7.4) — les chaînes se
    complètent, la capacité se libère pour les élections différées (D44 pt 7)."""
    approuvees: dict[str, int] = {}
    while not arret.is_set():
        for (slug, nom), position in _positions(racines).items():
            if position is Position.DELIVERY:
                with contextlib.suppress(Exception):  # workflow fermé entre-temps — sans objet
                    await lanceur.signaler(slug, nom, "approbation", {})
                approuvees[f"{slug}::{nom}"] = approuvees.get(f"{slug}::{nom}", 0) + 1
        await asyncio.sleep(APPROBATION_S)
    return approuvees


async def _servir(client: Client, arreter: asyncio.Event) -> None:
    """Le vrai service (esprit ``servir()`` — D12) : worker + scanner + lanceur,
    arrêt gracieux §8.5 par l'événement partagé."""
    async with construire_worker(client):
        await asyncio.gather(
            boucle_scanner(load_settings, arreter),
            boucle_lancement(load_settings, arreter, LanceurTemporalReel(client)),
        )


async def main() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--projets", type=int, default=6)
    analyseur.add_argument("--par-projet", type=int, default=2)
    analyseur.add_argument("--plafond", type=int, default=4)
    analyseur.add_argument("--duree-max", type=float, default=300.0)
    options = analyseur.parse_args()

    if not _serveur_jointable():
        print("KO — serveur Temporal (C1) injoignable sur localhost:7233 "
              "(« podman start temporal »).", file=sys.stderr)
        return 2

    scratch = Path(tempfile.mkdtemp(prefix="probe-concurrence-e10-"))
    racines: dict[str, Path] = {}
    for numero in range(1, options.projets + 1):
        slug = f"proj-{numero:02d}"
        racine = scratch / slug
        creer_squelette(racine, slug, f"Sonde {slug}")
        racines[slug] = racine
    depots = _deposer_fonctionnalites(racines, options.par_projet)
    chemin_config = _ecrire_configuration(scratch, racines, options.plafond)
    os.environ["SOFTWARE_FACTORY_CONFIG"] = str(chemin_config)

    print(f"Sonde E10.11 — {options.projets} projets × {options.par_projet} fonctionnalités, "
          f"plafond {options.plafond}, scratch : {scratch}")
    client = await construire_client()
    arreter_service = asyncio.Event()
    tache_service = asyncio.create_task(_servir(client, arreter_service))

    arret_mesure = asyncio.Event()
    tache_echantillons = asyncio.create_task(
        _echantillonneur(racines, options.plafond, arret_mesure))
    tache_approbateur = asyncio.create_task(
        _approbateur(racines, LanceurTemporalReel(client), arret_mesure))

    debut = time.monotonic()
    completions: dict[str, float] = {}
    mesures: dict[str, Any] = {}
    try:
        while time.monotonic() - debut < options.duree_max:
            positions = _positions(racines)
            for slug, nom in depots:
                couple = f"{slug}::{nom}"
                if positions.get((slug, nom)) is Position.COMPLETED and couple not in completions:
                    completions[couple] = time.monotonic() - debut
            if len(completions) == len(depots):
                break
            await asyncio.sleep(0.25)
    finally:
        # Les deux tâches de mesure bouclent sur « arret » : elles rendent leurs
        # résultats proprement avant tout cancellement (les mesures comptent).
        arret_mesure.set()
        arreter_service.set()  # arrêt gracieux §8.5 du service
        with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
            await asyncio.wait_for(tache_service, timeout=10.0)
        with contextlib.suppress(asyncio.TimeoutError):
            mesures = await asyncio.wait_for(tache_echantillons, timeout=5.0)
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(tache_approbateur, timeout=5.0)
    positions_finales = _positions(racines)
    incomplete = [f"{slug}::{nom}" for slug, nom in depots
                  if positions_finales.get((slug, nom)) is not Position.COMPLETED]

    # Hygiène serveur — terminaison de tous les identifiants (leçon G6).
    for slug, nom in depots:
        with contextlib.suppress(Exception):
            handle = client.get_workflow_handle(identifiant_workflow(slug, nom))
            await handle.terminate(reason="sonde E10.11 — hygiène serveur")

    violations = list(mesures.get("violations", []))
    ordre = mesures.get("ordre_elu", {})
    for slug, noms in sorted(ordre.items()):
        attendus = sorted(nom for s, nom in depots if s == slug)
        if noms[: len(attendus)] != attendus:
            violations.append(f"§5.2 — ordre d'élection inattendu pour « {slug} » : {noms}")

    bilan = {
        "horodatage_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parametres": {"projets": options.projets, "par_projet": options.par_projet,
                       "plafond": options.plafond},
        "max_global_ouvert": mesures.get("max_global_ouvert"),
        "violations": violations,
        "ordre_elu": ordre,
        "completions_secondes": {couple: round(secondes, 2)
                                 for couple, secondes in sorted(completions.items())},
        "incomplete": incomplete,
        "positions_finales": {f"{s}::{n}": str(p)
                              for (s, n), p in sorted(positions_finales.items())},
        "scratch": str(scratch),
    }
    rapport = scratch / "rapport-observations.json"
    rapport.write_text(json.dumps(bilan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"\nPlafond observé : {bilan['max_global_ouvert']} (borné {options.plafond})")
    print(f"Chaînes complétées : {len(completions)}/{len(depots)} "
          f"en {time.monotonic() - debut:.1f} s")
    if violations:
        print("VIOLATIONS :")
        for violation in violations:
            print(f"  — {violation}")
    if incomplete:
        print(f"Incomplètes à l'issue du délai : {incomplete}")
    print(f"Rapport JSON : {rapport}")
    if violations or incomplete:
        return 1
    print("VERDICT — aucune violation : plafond respecté, séquentialité §5.1 tenue, "
          "ordre §5.2 conforme.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
