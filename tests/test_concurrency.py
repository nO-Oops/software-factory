"""E8.7 — Sonde de concurrence reproductible (deux processus réels).

Rend automatique la preuve « 30/30 » revendiquée dans
``docs/acceptation-v1.md`` : le script ``scripts/concurrency_probe.py``
lance deux processus système distincts qui mettent à jour simultanément
le même projet via la vraie pile (service + repository verrouillé), puis
vérifie sérialisation des écritures, exhaustivité du journal d'audit et
absence d'anomalie d'intégrité. Ce module n'en rejoue que l'issue ; les
contrôles fins vivent dans le script lui-même.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

# Plateformes sans fcntl (hors cible V1) : la sonde n'a pas de sens.
pytest.importorskip("fcntl", reason="sonde réservée aux systèmes POSIX (flock)")

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "concurrency_probe.py"


def test_sonde_de_concurrence_deux_processus_reels(tmp_path: Path) -> None:
    """Deux processus, 15 mises à jour chacun sur le même projet : 30/30."""
    resultat = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "--racine",
            str(tmp_path / "projets"),
            "--mises-a-jour",
            "15",
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert resultat.returncode == 0, resultat.stdout + resultat.stderr
    assert "Processus A : 15/15 mises à jour réussies" in resultat.stdout
    assert "Processus B : 15/15 mises à jour réussies" in resultat.stdout
    assert "SONDE CONCURRENCE : 30/30 mises à jour réussies, 0 anomalie" in resultat.stdout


def test_sonde_signale_une_charge_legere_differente(tmp_path: Path) -> None:
    """La sonde reste valide avec un volume différent (1+2 mises à jour)."""
    resultat = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "--racine",
            str(tmp_path / "projets"),
            "--projet",
            "sonde-tres-court",
            "--mises-a-jour",
            "1",
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert resultat.returncode == 0, resultat.stdout + resultat.stderr
    assert "SONDE CONCURRENCE : 2/2 mises à jour réussies, 0 anomalie" in resultat.stdout
