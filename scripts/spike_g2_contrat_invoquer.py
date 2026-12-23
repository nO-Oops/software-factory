#!/usr/bin/env python3
"""Spike G2 (P0.b) — contrat d'invocation Goose sur le CLI réel.

PoC exécutable de la porte G2 (porte de sortie D1 — plan E10, §3 P0.b) : il valide
sur le CLI Goose installé le **contrat attendu** défini en conception (§8.1) avant
l'engagement de E10.7 (moteur d'exécution et cycle de vie Goose) :

- résolution par référence épinglée — agencement D42 ``recipes/<bundle>/<libellé>/``
  avec empreinte SHA-256 (rôle du spike selon ``features/recipes.py``) ;
- rendu — ``--render-recipe`` / ``--explain`` (oracles de fidélité, D38 pt 4) ;
- codes de sortie — succès, échec fonctionnel, résolution impossible ;
- signaling et escalade (§8.5 / C5) — SIGTERM au **groupe de processus**
  (``start_new_session``, conception §8.2), délai borné, puis SIGKILL ;
- arbre de processus — inventaire ``ps`` pendant l'exécution (Subrecipes et
  serveurs MCP compris, §6.2/D25) ;
- flux d'événements — ``--output-format stream-json`` (matière du point ouvert O3).

Usage
-----
::

    .venv/bin/python scripts/spike_g2_contrat_invoquer.py [--dossier-scratch DIR]
                                                          [--delai-signal S]
                                                          [--grace-s S]

Le script est autonome : il crée son propre projet de démonstration (agencement
D42), exécute toutes les sondes dans l'ordre et écrit un rapport d'observations
JSON (chemin imprimé en fin de run) plus un résumé lisible. Les observations ne
sont pas des verdicts — la conclusion G2 (et l'éventuel arbitrage D1) se lit dans
``docs/rapport-spike-g2.md``, complété à partir de ce rapport.

Doctrine : ``goose update`` n'est **jamais** invoqué (anti-dérive, D38 pt 2) ;
aucun secret n'est lu ni écrit — la configuration Goose est celle que le CLI
utilise de lui-même ; les sorties brutes sont conservées dans le scratch.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

#: Version plancher de Goose (D38 pt 1) — révisée après G2 si le contrat exige davantage.
VERSION_PLANCHER = (1, 57, 0)

#: Recette minimale de la sonde — schéma au plus simple ; ``goose recipe validate``
#: fait foi (le spike est empirique : toute divergence de schéma est une observation).
RECIPE_YAML = """\
title: Recette spike G2
description: Sonde du contrat d'invocation (P0.b) — ne pas utiliser en recette.
instructions: |
  Tu es une sonde d'invocation : ne réponds rien d'autre que le mot demandé.
  N'utilise aucun outil, ne lis ni n'écris aucun fichier.
prompt: |
  Réponds exactement « {{ salutation }} » et rien d'autre.
parameters:
  - key: salutation
    description: Mot de réponse attendu (sonde de fidélité du rendu).
    input_type: string
    requirement: optional
    default: PONG-SPIKE-G2
"""

#: Subrecette incluse à la main — agencement D37 pt 4 / D42 (même dossier que le bundle).
SUBRECIPE_YAML = """\
title: Subrecette spike G2
description: Sous-recette incluse à la main pendant le run dynamique.
instructions: |
  N'exécute aucune instruction supplémentaire — sonde d'inclusion uniquement.
"""

#: YAML volontairement invalide — oracle du chemin d'échec de ``recipe validate``.
RECIPE_INVALIDE_YAML = "title: [non fermé\ninstructions: |\n  ceci n'est pas du YAML valide : [\n"


# --------------------------------------------------------------------------- #
# Primitives d'exécution
# --------------------------------------------------------------------------- #


def _goose(*arguments: str, timeout: int = 90) -> tuple[int, str, str]:
    """Exécute ``goose <arguments>`` et capture code de sortie + stdout/stderr."""
    termine = subprocess.run(  # noqa: S603 — binaire Goose installé, arguments fixes
        ["goose", *arguments], capture_output=True, text=True, timeout=timeout
    )
    return termine.returncode, termine.stdout, termine.stderr


def _arbre(pgid: int) -> list[dict[str, str]]:
    """Inventaire ``ps`` des processus du groupe donné (arbre complet, §8.2)."""
    ps = subprocess.run(  # noqa: S603 — inventaire système en lecture seule
        ["ps", "-axo", "pid=,ppid=,pgid=,command="], capture_output=True, text=True, timeout=15
    )
    membres: list[dict[str, str]] = []
    for ligne in ps.stdout.splitlines():
        champs = ligne.strip().split(None, 3)
        if len(champs) == 4 and champs[2] == str(pgid):
            membres.append(
                {"pid": champs[0], "ppid": champs[1], "commande": champs[3][:120]}
            )
    return membres


def _empreinte(chemin: Path) -> str:
    """Empreinte SHA-256 d'un fichier — référence épinglée ``<chemin>@<libellé>#<sha256>``."""
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- #
# Mise en place du scratch (agencement D42)
# --------------------------------------------------------------------------- #


def _projet_demo(dossier: Path) -> dict[str, Path]:
    """Crée ``recipes/recette-spike/v1/{recipe.yaml,subrecette.yaml}`` (D42) et un
    dossier de fonctionnalité — ``cwd`` du run dynamique : le contrat place le moteur
    dans le dossier de la fonctionnalité."""
    bundle = dossier / "recipes" / "recette-spike" / "v1"
    bundle.mkdir(parents=True, exist_ok=True)
    recette = bundle / "recipe.yaml"
    subrecette = bundle / "subrecette.yaml"
    recette.write_text(RECIPE_YAML, encoding="utf-8")
    subrecette.write_text(SUBRECIPE_YAML, encoding="utf-8")
    invalide = dossier / "recipes" / "invalide" / "v1"
    invalide.mkdir(parents=True, exist_ok=True)
    (invalide / "recipe.yaml").write_text(RECIPE_INVALIDE_YAML, encoding="utf-8")
    fonctionnalite = dossier / "fonctionnalite-demo"
    fonctionnalite.mkdir(exist_ok=True)
    return {
        "recette": recette,
        "subrecette": subrecette,
        "invalide": invalide / "recipe.yaml",
        "fonctionnalite": fonctionnalite,
    }


# --------------------------------------------------------------------------- #
# Sondes
# --------------------------------------------------------------------------- #


def sonde_version() -> dict[str, object]:
    """Plancher D38 pt 1 — ``goose --version`` (consigné aux journaux à chaque lancement)."""
    code, stdout, stderr = _goose("--version")
    motif = re.search(r"(\d+)\.(\d+)\.(\d+)", stdout + stderr)
    version = tuple(int(part) for part in motif.groups()) if motif else None  # type: ignore[operator]
    return {
        "code_sortie": code,
        "version_detectee": ".".join(map(str, version)) if version else None,
        "plancher_ok": bool(version and version >= VERSION_PLANCHER),
    }


def sonde_validate(chemins: dict[str, Path]) -> dict[str, object]:
    """``goose recipe validate`` — oracle de schéma (valide + invalide)."""
    code_valide, stdout_v, stderr_v = _goose("recipe", "validate", str(chemins["recette"]))
    code_invalide, stdout_i, stderr_i = _goose(
        "recipe", "validate", str(chemins["invalide"])
    )
    return {
        "valide": {
            "code_sortie": code_valide,
            "stdout": stdout_v[:2000],
            "stderr": stderr_v[:2000],
        },
        "invalide": {
            "code_sortie": code_invalide,
            "stdout": stdout_i[:2000],
            "stderr": stderr_i[:2000],
        },
    }


def sonde_rendu(chemins: dict[str, Path]) -> dict[str, object]:
    """``--render-recipe --params`` et ``--explain`` — oracles de fidélité (D38 pt 4)."""
    code_r, stdout_r, stderr_r = _goose(
        "run", "--recipe", str(chemins["recette"]),
        "--params", "salutation=PONG-RENDU", "--render-recipe",
    )
    code_e, stdout_e, stderr_e = _goose(
        "run", "--recipe", str(chemins["recette"]), "--explain"
    )
    return {
        "render": {
            "code_sortie": code_r,
            "stdout": stdout_r[:4000],
            "stderr": stderr_r[:2000],
            "parametre_remplace": "PONG-RENDU" in stdout_r,
        },
        "explain": {"code_sortie": code_e, "stdout": stdout_e[:2000], "stderr": stderr_e[:1000]},
    }


def sonde_resolution_impossible(chemins: dict[str, Path]) -> dict[str, object]:
    """Chemin de référence introuvable — rendu d'erreur et code de sortie."""
    inexistant = chemins["recette"].parent / "absent.yaml"
    code, stdout, stderr = _goose("run", "--recipe", str(inexistant), "--no-session")
    return {
        "code_sortie": code,
        "stdout": stdout[:2000],
        "stderr": stderr[:2000],
    }


def sonde_dynamique(
    chemins: dict[str, Path], delai_signal: float, grace: float, dossier: Path
) -> dict[str, object]:
    """Run réel en groupe de processus : arbre ``ps``, flux stream-json (O3),
    SIGTERM au groupe puis escalade SIGKILL bornée (§8.5 / C5)."""
    flux_sortie = dossier / "run-dynamique.stdout"
    flux_erreurs = dossier / "run-dynamique.stderr"
    commande = [
        "goose", "run", "--recipe", str(chemins["recette"]),
        "--sub-recipe", str(chemins["subrecette"]),
        # --recipe et --text sont mutuellement exclusifs (clap, code 2 — quatrième
        # passage) : le prompt vient du champ `prompt` de la Recipe elle-même.
        "--no-session", "--output-format", "stream-json",
    ]
    with flux_sortie.open("w", encoding="utf-8") as sortie, flux_erreurs.open(
        "w", encoding="utf-8"
    ) as erreurs:
        processus = subprocess.Popen(  # noqa: S603 — sonde d'invocation Goose
            commande, stdout=sortie, stderr=erreurs, start_new_session=True,
            cwd=str(chemins["fonctionnalite"]),  # contrat : dossier de la fonctionnalité
        )  # groupe dédié (conception §8.2) — pgid == pid de l'enfant
        inventaire: list[dict[str, object]] = []
        t0 = time.monotonic()
        while time.monotonic() - t0 < delai_signal:
            if processus.poll() is not None:
                break
            inventaire.append(
                {"t_s": round(time.monotonic() - t0, 2), "processus": _arbre(processus.pid)}
            )
            time.sleep(0.5)
        termine_avant_signal = processus.poll() is not None
        if termine_avant_signal:
            code_sortie = processus.returncode
            delai_arret_s = None
            escalade = "aucune — le processus est terminé avant le signal"
        else:
            t_signal = time.monotonic()
            os.killpg(processus.pid, signal.SIGTERM)  # gracieux d'abord (§8.5)
            try:
                code_sortie = processus.wait(timeout=grace)
                delai_arret_s = round(time.monotonic() - t_signal, 2)
                escalade = "gracieuse (SIGTERM au groupe)"
            except subprocess.TimeoutExpired:
                os.killpg(processus.pid, signal.SIGKILL)  # puis forcée, bornée
                try:
                    code_sortie = processus.wait(timeout=15)
                except subprocess.TimeoutExpired:  # observation D1 majeure — jamais un crash
                    code_sortie = "vivant après SIGKILL (15 s) — arbitrage propriétaire requis"
                delai_arret_s = round(time.monotonic() - t_signal, 2)
                escalade = f"forcée (SIGKILL après {grace:g} s de grace)"
            finally:
                reste = _arbre(processus.pid)  # l'arbre doit être vide après escalade
                if reste:
                    inventaire.append({"t_s": "après-escalade", "processus": reste})
    # Flux d'événements (O3) — structure brute observée, verdict dans le rapport.
    lignes = flux_sortie.read_text(encoding="utf-8").splitlines()
    types_vus: list[str] = []
    for ligne in lignes[:200]:
        try:
            evenement = json.loads(ligne)
        except json.JSONDecodeError:
            types_vus.append("<non-json>")
            continue
        cle = evenement.get("type") or evenement.get("event") or sorted(evenement)[:3]
        types_vus.append(str(cle))
    extraits_stderr = flux_erreurs.read_text(encoding="utf-8")[-1500:]
    return {
        "commande": commande,
        "code_sortie": code_sortie,  # négatif : tué par le signal (Python) — observation brute
        "extraits_stderr": extraits_stderr,  # diagnostic direct du run dynamique
        "delai_avant_signal_s": delai_signal if not termine_avant_signal else None,
        "delai_arret_apres_signal_s": delai_arret_s,
        "escalade": escalade,
        "arbre_pendant_execution": inventaire,
        "stream_json": {
            "lignes_stdout": len(lignes),
            "types_evenements": types_vus[:40],
        },
    }


def sonde_empreinte(chemins: dict[str, Path]) -> dict[str, object]:
    """Résolution de référence épinglée (rôle du spike selon ``features/recipes.py``) :
    ``<bundle>@<libellé>`` → chemin absolu + empreinte SHA-256 revérifiable."""
    recette = chemins["recette"]
    empreinte = _empreinte(recette)
    reference = f"recipes/recette-spike/v1/recipe.yaml@v1#{empreinte}"
    return {
        "reference": reference,
        "chemin_absolu": str(recette.resolve()),
        "empreinte_sha256": empreinte,
        "revérifiable": _empreinte(recette) == reference.split("#", 1)[1],
    }


# --------------------------------------------------------------------------- #
# Point d'entrée
# --------------------------------------------------------------------------- #


def main() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument(
        "--dossier-scratch", type=Path, default=None,
        help="répertoire de travail conservé (défaut : répertoire temporaire système)",
    )
    analyseur.add_argument(
        "--delai-signal", type=float, default=3.0,
        help="délai d'observation avant SIGTERM au groupe (secondes — 3 s couvre le "
        "chargement des extensions ; réduire pour intercepter un run éphémère)",
    )
    analyseur.add_argument(
        "--grace-s", type=float, default=15.0,
        help="délai gracieux avant escalade SIGKILL (secondes — C5 production : 60 s)",
    )
    arguments = analyseur.parse_args()

    if shutil.which("goose") is None:
        print("ERREUR : goose introuvable dans PATH — spike G2 impossible (C3).", file=sys.stderr)
        return 2

    scratch = arguments.dossier_scratch or Path(tempfile.mkdtemp(prefix="spike-g2-"))
    scratch.mkdir(parents=True, exist_ok=True)
    chemins = _projet_demo(scratch)

    rapport: dict[str, object] = {
        "horodatage_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "scratch": str(scratch),
        "sondes": {},
    }
    ordre: list[tuple[str, object]] = [
        ("version", sonde_version()),
        ("empreinte", sonde_empreinte(chemins)),
        ("validate", sonde_validate(chemins)),
        ("rendu", sonde_rendu(chemins)),
        ("resolution_impossible", sonde_resolution_impossible(chemins)),
        (
            "dynamique",
            sonde_dynamique(chemins, arguments.delai_signal, arguments.grace_s, scratch),
        ),
    ]
    for nom, observation in ordre:
        rapport["sondes"][nom] = observation  # type: ignore[index]
        print(f"— sonde {nom} : terminée")

    chemin_rapport = scratch / "rapport-observations.json"
    chemin_rapport.write_text(
        json.dumps(rapport, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Résumé lisible — les faits bruts, pas de verdicts (verdicts : docs/rapport-spike-g2.md).
    sondes = rapport["sondes"]  # type: ignore[index]
    print()
    print(f"version      : {sondes['version']['version_detectee']} "  # type: ignore[index]
          f"(plancher {'OK' if sondes['version']['plancher_ok'] else 'NON ATTEINT'})")  # type: ignore[index]
    print(f"validate     : valide={sondes['validate']['valide']['code_sortie']} "  # type: ignore[index]
          f"invalide={sondes['validate']['invalide']['code_sortie']}")  # type: ignore[index]
    rendu = sondes["rendu"]  # type: ignore[index]
    print(f"render       : code={rendu['render']['code_sortie']} "  # type: ignore[index]
          f"paramètre remplacé={rendu['render']['parametre_remplace']}")  # type: ignore[index]
    print(f"explain      : code={rendu['explain']['code_sortie']}")  # type: ignore[index]
    print(f"résolution impossible : code="  # type: ignore[index]
          f"{sondes['resolution_impossible']['code_sortie']}")  # type: ignore[index]
    dynamique = sondes["dynamique"]  # type: ignore[index]
    print(f"dynamique    : code={dynamique['code_sortie']} escalade={dynamique['escalade']} "  # type: ignore[index]
          f"délai d'arrêt={dynamique['delai_arret_apres_signal_s']} s "  # type: ignore[index]
          f"lignes stream-json={dynamique['stream_json']['lignes_stdout']}")  # type: ignore[index]
    print(f"\nrapport d'observations : {chemin_rapport}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
