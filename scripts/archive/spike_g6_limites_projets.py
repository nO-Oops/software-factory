#!/usr/bin/env python3
"""Spike G6 (P0.c) — limites de ressources inter-projets : sonde exécutable.

Mesure empirique de la politique provisoire §12/D44 pt 7 (parallélisme borné par
``execution.max_concurrent_workflows``, défaut proposé 4) sur le serveur Temporal de
dev réel (C1 — conteneur podman ``temporal``, port 7233) :

* **K workflows** (P projets × N fonctionnalités, moteur **factice** — D38 Tier 1,
  déterministe) ouverts directement par ``start_workflow`` (forme canonique du
  lanceur : identifiant ``<slug>::<nom>``, file unique ``software-factory``,
  réutilisation ALLOW_DUPLICATE_FAILED_ONLY — D39 pt 2/pt 3) ;
* chaque chaîne factice traverse les sept étapes et **s'arrête à la porte humaine de
  ``delivery``** — les workflows restent ouverts : état stable mesurable. La matrice
  §7.2 par défaut pose des portes humaines en analysis/specifications/architecture ; la
  sonde les passe en validation automatique (elle mesure des ressources, pas le
  jugement) — l'ancre humaine de delivery (§7.4/D30) est conservée ;
* échantillonnage du processus sonde (worker inclus) : **RSS** (``ps -o rss=``),
  **threads actifs** ; durée jusqu'au gate par fonctionnalité (filesystem — vérité
  terrain, doctrine D24) ;
* **introspection statique** du ``Worker`` temporalio : paramètres de concurrence
  exposés par le SDK (matière de l'avis — point d'application côté worker) ;
* audit terrain : aucune limite n'est câblée aujourd'hui (``max_concurrent_workflows``
  non consommé — constat P0.c) ; la sonde montre le nombre de workflows réellement
  simultanés (K > 4 attendu par défaut).

Hygiène serveur : tous les identifiants sont terminés en fin de sonde, jamais
bloquant (leçon E10.5/E10.6). Usage::

    .venv/bin/python scripts/spike_g6_limites_projets.py [--projets 3] [--par-projet 2]

Codes de sortie : 0 = toutes les chaînes ont atteint le gate, 1 = anomalie
constatée (dépassement de fenêtre), 2 = environnement inutilisable (serveur
injoignable). Rapport JSON : ``rapport-observations.json`` dans le scratch imprimé.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import inspect
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

# Exécution directe depuis le dépôt, même sans installation préalable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import yaml  # noqa: E402
from temporalio.client import Client  # noqa: E402
from temporalio.common import WorkflowIDReusePolicy  # noqa: E402
from temporalio.contrib.pydantic import pydantic_data_converter  # noqa: E402
from temporalio.worker import Worker  # noqa: E402

from orchestrator.features.contract import FeatureYaml, serialiser  # noqa: E402
from orchestrator.features.positions import Position  # noqa: E402
from orchestrator.workflows.feature import FeatureWorkflow  # noqa: E402
from orchestrator.workflows.lancement import FILE_DE_TACHES  # noqa: E402
from orchestrator.workflows.taches import DonneesLancement  # noqa: E402
from orchestrator.workflows.worker import ACTIVITES  # noqa: E402 — catalogue clos D39 pt 4

ADRESSE_SERVEUR = "localhost:7233"
PORT_SERVEUR = 7233
NOMS_PROJETS = ("alpha", "bravo", "charlie", "delta", "echo")
LETTRES = {nom: lettre for lettre, nom in zip("abcde", NOMS_PROJETS, strict=True)}
ETAPES = (
    "analysis",
    "specifications",
    "architecture",
    "development",
    "test",
    "correction",
    "delivery",
)


def _horodatage() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rss_ko() -> int:
    """RSS du processus courant (worker inclus) — ``ps -o rss=`` en kilooctets."""
    brut = subprocess.run(  # noqa: S603 — échantillonnage local (macOS/Linux)
        ["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True
    )
    try:
        return int(brut.stdout.strip())
    except ValueError:
        return -1


def _serveur_joignable() -> bool:
    """Sonde TCP — même convention que le marqueur pytest ``temporal`` (skip propre)."""
    try:
        with socket.create_connection(("localhost", PORT_SERVEUR), timeout=2):
            return True
    except OSError:
        return False


def _ecrire_configuration(dossier: Path, racines: dict[str, Path]) -> Path:
    """Configuration isolée (SOFTWARE_FACTORY_CONFIG) — registre D44, recettes pour
    les sept étapes (le factice ignore la référence ; ``run_recipe`` l'exige), moteur
    factice explicite (D38 Tier 1) et politique provisoire sous mesure (D44 pt 7)."""
    contenu = {
        "factory": {
            "scan_interval_s": 60,
            "execution": {"moteur": "factice", "max_concurrent_workflows": 4},
            "workflow": {
                "recipes": dict.fromkeys(ETAPES, "demo@v1"),
                # §7.2 — la matrice par défaut pose des portes humaines (analysis/
                # specifications/architecture HUMAIN, test MIXTE) : premier passage de
                # la sonde — 6/6 chaînes arrêtées en analysis. La sonde mesure des
                # ressources, pas le jugement : validation automatique sur les six
                # premières étapes ; l'ancre humaine de delivery (§7.4/D30) est
                # conservée — c'est le gate final où les chaînes s'attendent.
                "validation": {
                    etape: {"mode": "automatique"} for etape in ETAPES if etape != "delivery"
                },
            },
            "projets": {slug: {"root": str(racine)} for slug, racine in racines.items()},
        }
    }
    chemin = dossier / "config.yaml"
    chemin.write_text(yaml.safe_dump(contenu, sort_keys=False), encoding="utf-8")
    return chemin


def _construire_projets(
    scratch: Path, nombre: int, par_projet: int
) -> dict[str, list[tuple[str, str]]]:
    """P projets × N fonctionnalités en ``ready/`` — contrat conforme (critères
    présents : gel D41 à l'entrée dans ``analysis``). Retourne {slug: [(slug, nom)]}."""
    projets: dict[str, list[tuple[str, str]]] = {}
    for index in range(nombre):
        slug = NOMS_PROJETS[index]
        racine = scratch / f"projet-{slug}"
        for position in Position:
            (racine / str(position)).mkdir(parents=True, exist_ok=True)
        fonctionnalites: list[tuple[str, str]] = []
        for i in range(1, par_projet + 1):
            nom = (
                f"{LETTRES[slug]}{i}-"
                f"{hashlib.sha256(f'{slug}{i}'.encode()).hexdigest()[:8]}"
            )
            dossier = racine / "ready" / nom
            dossier.mkdir()
            (dossier / "feature.yaml").write_text(
                serialiser(
                    FeatureYaml(
                        description=f"Sonde G6 — {slug}", criteres_acceptation=["critère A"]
                    ),
                ),
                encoding="utf-8",
            )
            fonctionnalites.append((slug, nom))
        projets[slug] = fonctionnalites
    return projets


def _parametres_concurrence_worker() -> list[str]:
    """Introspection statique du ``Worker`` temporalio — paramètres de concurrence
    exposés par le SDK (matière de l'avis : point d'application côté worker)."""
    try:
        parametres = list(inspect.signature(Worker.__init__).parameters)
    except (TypeError, ValueError):  # signature opaque — fait contrat en soi
        return ["<signature opaque>"]
    mots_cles = ("concurren", "activit", "poll")
    return [nom for nom in parametres if any(mot in nom.lower() for mot in mots_cles)]


def _position_de(racines: dict[str, Path], slug: str, nom: str) -> str | None:
    """Position observée d'une fonctionnalité — filesystem, vérité terrain (D24)."""
    for position in Position:
        if (racines[slug] / str(position) / nom).is_dir():
            return position.value
    return None


async def _sonde(
    projets: dict[str, list[tuple[str, str]]], racines: dict[str, Path], fenetre_s: float
) -> dict:
    client = await Client.connect(ADRESSE_SERVEUR, data_converter=pydantic_data_converter)

    echantillons: list[dict[str, float]] = []
    durees: dict[str, float] = {}
    positions_fin: dict[str, str] = {}

    async with Worker(
        client, task_queue=FILE_DE_TACHES, workflows=[FeatureWorkflow], activities=ACTIVITES
    ):
        rapport: dict = {"horodatage": _horodatage(), "serveur": ADRESSE_SERVEUR}
        rapport["rss_base_kb"] = _rss_ko()
        echantillons.append(
            {"t_s": 0.0, "rss_kb": rapport["rss_base_kb"], "threads": threading.active_count()}
        )

        depart = time.monotonic()
        amorces: dict[str, float] = {}
        for fonctionnalites in projets.values():
            for slug, nom in fonctionnalites:
                identifiant = f"{slug}::{nom}"
                await client.start_workflow(
                    FeatureWorkflow.run,
                    DonneesLancement(
                        slug=slug,
                        fonctionnalite=nom,
                        position_initiale=Position.READY,
                        prochaine_etape=Position.ANALYSIS,
                    ),
                    id=identifiant,
                    task_queue=FILE_DE_TACHES,
                    id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,
                )
                amorces[identifiant] = time.monotonic()

        # Fenêtre d'observation : toutes les chaînes au gate humain de delivery
        # (filesystem — vérité terrain) ou dépassement de fenêtre.
        total = sum(len(v) for v in projets.values())
        while time.monotonic() - depart < fenetre_s:
            await asyncio.sleep(0.5)
            echantillons.append(
                {"t_s": round(time.monotonic() - depart, 1), "rss_kb": _rss_ko(),
                 "threads": threading.active_count()}
            )
            complet = True
            for fonctionnalites in projets.values():
                for slug, nom in fonctionnalites:
                    identifiant = f"{slug}::{nom}"
                    position = _position_de(racines, slug, nom)
                    if position is None:
                        complet = False  # pas encore visible — la chaîne court
                        continue
                    positions_fin[identifiant] = position
                    if position == "delivery":
                        durees.setdefault(
                            identifiant, round(time.monotonic() - amorces[identifiant], 2)
                        )
                    else:
                        complet = False  # encore en cours d'étapes
            if complet and len(durees) == total:
                break

        # État stable — workflows ouverts à la porte humaine (aucun signal émis).
        await asyncio.sleep(2.0)
        echantillons.append(
            {"t_s": round(time.monotonic() - depart, 1), "rss_kb": _rss_ko(),
             "threads": threading.active_count()}
        )

        rapport.update(
            {
                "projets": sorted(projets),
                "fonctionnalites_par_projet": len(next(iter(projets.values()))),
                "nb_fonctionnalites_lancees": len(amorces),
                "positions_fin": positions_fin,
                "nb_au_gate_delivery": sum(1 for p in positions_fin.values() if p == "delivery"),
                "durees_jusqu_au_gate_s": durees,
                "rss_pic_kb": max(e["rss_kb"] for e in echantillons),
                "threads_pic": max(int(e["threads"]) for e in echantillons),
                "echantillons_rss": echantillons,
                "worker_parametres_concurrence": _parametres_concurrence_worker(),
                "cpu_count": os.cpu_count(),
                "pool_thread_defaut_estime": min(32, (os.cpu_count() or 1) + 4),
                "duree_fenetre_s": round(time.monotonic() - depart, 1),
            }
        )
    return rapport


def main() -> int:
    parseur = argparse.ArgumentParser(description="Spike G6 — limites inter-projets (P0.c)")
    parseur.add_argument("--projets", type=int, default=3, help="nombre de projets (1–5)")
    parseur.add_argument("--par-projet", type=int, default=2, help="fonctionnalités par projet")
    arguments = parseur.parse_args()

    if not 1 <= arguments.projets <= len(NOMS_PROJETS) or arguments.par_projet < 1:
        print("paramètres hors périmètre (projets 1–5, par-projet ≥ 1)", file=sys.stderr)
        return 2

    if not _serveur_joignable():
        print(f"environnement inutilisable : serveur Temporal injoignable ({ADRESSE_SERVEUR})",
              file=sys.stderr)
        return 2

    scratch = Path(tempfile.mkdtemp(prefix="spike-g6-"))
    projets = _construire_projets(scratch, arguments.projets, arguments.par_projet)
    racines = {slug: scratch / f"projet-{slug}" for slug in projets}

    os.environ["SOFTWARE_FACTORY_CONFIG"] = str(_ecrire_configuration(scratch, racines))

    try:
        rapport = asyncio.run(_sonde(projets, racines, fenetre_s=60.0))
    finally:
        # Hygiène serveur — terminaison de tous les identifiants lancés, jamais bloquant.
        async def _nettoyer() -> None:
            client = await Client.connect(ADRESSE_SERVEUR, data_converter=pydantic_data_converter)
            for fonctionnalites in projets.values():
                for slug, nom in fonctionnalites:
                    with contextlib.suppress(Exception):
                        await client.get_workflow_handle(f"{slug}::{nom}").terminate()

        with contextlib.suppress(Exception):
            asyncio.run(_nettoyer())

    rapport["racines"] = {slug: str(racine) for slug, racine in racines.items()}
    rapport["scratch"] = str(scratch)

    chemin_rapport = scratch / "rapport-observations.json"
    chemin_rapport.write_text(json.dumps(rapport, indent=2, ensure_ascii=False), encoding="utf-8")

    total = sum(len(v) for v in projets.values())
    delta = (rapport["rss_pic_kb"] - rapport["rss_base_kb"]) // max(total, 1)
    durees = list(rapport["durees_jusqu_au_gate_s"].values())
    moyenne = round(sum(durees) / len(durees), 2) if durees else None
    print(f"rss base       : {rapport['rss_base_kb']} Ko (worker seul)")
    print(f"rss pic        : {rapport['rss_pic_kb']} Ko — delta ≈ {delta} Ko par fonctionnalité")
    print(
        f"threads actives: pic {rapport['threads_pic']} "
        f"(pool par défaut estimé : {rapport['pool_thread_defaut_estime']}, "
        f"cpu {rapport['cpu_count']})"
    )
    print(f"durée gate     : moyenne {moyenne} s sur {len(durees)}/{total} chaînes (factice)")
    print(
        f"au gate        : {rapport['nb_au_gate_delivery']}/{total} en delivery — "
        f"workflows simultanés réels : {rapport['nb_au_gate_delivery']} "
        "(aucun plafond appliqué — politique D44 pt 7 non câblée)"
    )
    print(f"worker         : paramètres de concurrence exposés = "
          f"{rapport['worker_parametres_concurrence']}")
    print(f"rapport        : {chemin_rapport}")

    if rapport["nb_au_gate_delivery"] != total:
        print("anomalie : toutes les chaînes n'ont pas atteint le gate", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
