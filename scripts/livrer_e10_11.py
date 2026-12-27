#!/usr/bin/env python3
"""E10.11 — livraison : archive, empreinte hors archive, preuve de reproductibilité.

Construit ``software-factory-v2-e10.zip`` à la racine du dépôt (contenu trié —
reproductibilité), calcule son empreinte SHA-256 et la **consigne hors archive** dans
``docs/empreinte-livraison-e10.txt`` (ADR-036 pt 9). Les archives antérieures restent
intanches : le script refuse d'écraser une archive existante sans ``--force`` et ne
mute jamais les autres fichiers ``*.zip``.

L'archive embarque le stock atelier de Recipes (``recipes/``, D46 — référence du
mapping par défaut de la configuration livrée), le ``CHANGELOG.md`` et la documentation ;
les données d'exécution (``logs/``, ``projects/``), les caches et les fichiers cachés
(``.DS_Store``, …) sont exclus.

Mode ``--preuve-venv-frais`` : extraction de l'archive dans un scratch, création d'un
venv **frais**, installation ``pip install -e ".[dev]"`` puis exécution de la suite
complète — la preuve que l'archive suffit à reproduire le jalon vert (le marqueur
``temporal` saute proprement si le serveur C1 est injoignable).

Usage::

    .venv/bin/python scripts/livrer_e10_11.py                 # archive + empreinte
    .venv/bin/python scripts/livrer_e10_11.py --force         # remplace la cible
    .venv/bin/python scripts/livrer_e10_11.py --preuve-venv-frais
    .venv/bin/python scripts/livrer_e10_11.py --force --preuve-venv-frais

Codes de sortie : 0 = succès, 1 = échec (construction ou preuve), 2 = cible existante
sans ``--force``.
"""

from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path

RACINE_DEPOT = Path(__file__).resolve().parent.parent
ARCHIVE_CIBLE = RACINE_DEPOT / "software-factory-v2-e10.zip"
EMPREINTE_HORS_ARCHIVE = RACINE_DEPOT / "docs" / "empreinte-livraison-e10.txt"

# Dossiers et motifs exclus de l'archive (données d'exécution, caches, artefacts).
EXCLUSIONS_DOSSIERS = frozenset({
    ".git", ".venv", "node_modules", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "logs", "projects",
})
EXCLUSIONS_SUFFIXES = (".zip", ".pyc")
# Le fichier d'empreinte est écrit APRÈS la construction : jamais dans l'archive
# (un rebuild ``--force`` l'embarquerait sinon — empreinte périmée, auto-référence).
EXCLUSIONS_CHEMINS = frozenset({Path("docs/empreinte-livraison-e10.txt")})


def _inclus(chemin: Path) -> bool:
    """Un fichier entre dans l'archive s'il n'est ni exclu, ni caché (dotfiles)."""
    relative = chemin.relative_to(RACINE_DEPOT)
    if relative in EXCLUSIONS_CHEMINS:
        return False
    if any(part in EXCLUSIONS_DOSSIERS for part in relative.parts):
        return False
    if any(part.startswith(".") for part in relative.parts):
        return False
    return chemin.suffix not in EXCLUSIONS_SUFFIXES


def _membres_tries() -> list[Path]:
    cibles = ("src", "tests", "scripts", "docs", "specifications", "configuration", "recipes")
    fichiers: list[Path] = []
    for dossier in cibles:
        base = RACINE_DEPOT / dossier
        if base.is_dir():
            fichiers.extend(p for p in base.rglob("*") if p.is_file() and _inclus(p))
    for nom in ("README.md", "CHANGELOG.md", "pyproject.toml", ".gitignore", "DECISIONS.md",
                "docker-compose.temporal.yaml"):
        chemin = RACINE_DEPOT / nom
        if chemin.is_file():
            fichiers.append(chemin)
    return sorted(fichiers, key=lambda p: str(p.relative_to(RACINE_DEPOT)))


def _construire_archive() -> str:
    membres = _membres_tries()
    horodatage = datetime.now(UTC)
    with zipfile.ZipFile(ARCHIVE_CIBLE, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for chemin in membres:
            info = zipfile.ZipInfo(
                filename=str(chemin.relative_to(RACINE_DEPOT)),
                date_time=horodatage.timetuple()[:6],
            )
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, chemin.read_bytes())
    empreinte = hashlib.sha256(ARCHIVE_CIBLE.read_bytes()).hexdigest()
    EMPREINTE_HORS_ARCHIVE.write_text(
        f"{empreinte}  {ARCHIVE_CIBLE.name}\n"
        f"# construit le {horodatage.strftime('%Y-%m-%dT%H:%M:%SZ')} — "
        f"{len(membres)} fichiers, contenu trié (reproductibilité)\n",
        encoding="utf-8",
    )
    return empreinte


def _preuve_venv_frais() -> int:
    """Extraction de l'archive, venv frais, installation, suite complète."""
    scratch = Path(tempfile.mkdtemp(prefix="preuve-venv-frais-e10-"))
    extraction = scratch / "depot"
    with zipfile.ZipFile(ARCHIVE_CIBLE) as archive:
        archive.extractall(extraction)
    venv = scratch / "venv-frais"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    pip = venv / "bin" / "pip"
    pytest = venv / "bin" / "pytest"
    print(f"Preuve — installation dans le venv frais ({venv})…")
    subprocess.run([str(pip), "install", "-q", "-e", ".[dev]"], cwd=extraction, check=True)
    print("Preuve — suite complète dans le venv frais…")
    resultat = subprocess.run([str(pytest), "-q"], cwd=extraction)
    print(f"Preuve — scratch conservé pour inspection : {scratch}")
    return 0 if resultat.returncode == 0 else 1


def main() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--force", action="store_true",
                           help="remplace l'archive cible si elle existe déjà")
    analyseur.add_argument("--preuve-venv-frais", action="store_true",
                           help="extraction + venv frais + suite complète (preuve E10.11)")
    options = analyseur.parse_args()

    anterieures = sorted(p.name for p in RACINE_DEPOT.glob("*.zip")
                         if p != ARCHIVE_CIBLE and not p.name.startswith("~$"))
    if anterieures:
        print(f"Archives antérieures (intanches — ADR-036 pt 9) : {anterieures}")

    if ARCHIVE_CIBLE.exists() and not options.force:
        print(f"KO — {ARCHIVE_CIBLE.name} existe déjà ; « --force » pour le remplacer.",
              file=sys.stderr)
        return 2

    empreinte = _construire_archive()
    taille = ARCHIVE_CIBLE.stat().st_size
    print(f"Archive construite : {ARCHIVE_CIBLE.name} ({taille:,} octets)")
    print(f"Empreinte SHA-256 (consignée hors archive) : {empreinte}")
    print(f"Fichier d'empreinte : {EMPREINTE_HORS_ARCHIVE.relative_to(RACINE_DEPOT)}")

    if options.preuve_venv_frais:
        return _preuve_venv_frais()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
