#!/usr/bin/env python3
"""Sonde de concurrence reproductible (preuve E5, industrialisée en E8.7).

Deux processus système *distincts* mettent à jour simultanément le même
projet via la vraie pile applicative (``ProjectService`` + ``ProjectRepository``,
verrou inter-processus ``fcntl.flock``). La sonde vérifie ensuite :

* que chaque mise à jour a réussi (ni perte, ni plantage) ;
* que le manifeste final correspond intégralement au dernier écritrant
  (écritures sérialisées, aucun contenu mêlé) ;
* que le journal d'audit contient exactement un événement par mise à jour
  et que chaque ligne de ``events.jsonl`` est un JSON valide (aucune
  écriture partielle) ;
* que le contrôle d'intégrité ne signale rien.

Usage::

    .venv/bin/python scripts/concurrency_probe.py [--mises-a-jour 15]

Codes de sortie : 0 = succès, 1 = anomalie constatée, 2 = environnement
inutilisable (``fcntl`` absent, dépendances non installées).

Réservé aux systèmes POSIX (``fcntl.flock``), cohérent avec la cible V1.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Exécution directe depuis le dépôt, même sans installation préalable.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    import fcntl  # noqa: F401  (simple garde de disponibilité POSIX)
except ImportError:  # pragma: no cover - plateforme non cible
    print("Environnement inutilisable : fcntl indisponible (POSIX requis).")
    sys.exit(2)

from orchestrator.config import Settings, StorageSettings  # noqa: E402
from orchestrator.filesystem import ProjectRepository  # noqa: E402
from orchestrator.models import ProjectCreate, ProjectUpdate  # noqa: E402
from orchestrator.services import ProjectService  # noqa: E402

_MOTIFS = ("A", "B")
_LIGNE_SUCCES = re.compile(r"^SUCCES ([AB]) (\d+)$")


def _construire_service(racine: Path) -> ProjectService:
    settings = Settings(storage=StorageSettings(projects_root=racine))
    return ProjectService(ProjectRepository(settings.storage.projects_root))


def _mode_esclave(marqueur: str, racine: Path, projet_id: str, nb: int) -> int:
    """Un esclave : NB mises à jour successives et horodatées du même projet."""
    service = _construire_service(racine)
    for index in range(nb):
        try:
            service.update(
                projet_id,
                ProjectUpdate(description=f"maj-{marqueur}-{index:04d}"),
            )
        except Exception as exc:  # toute erreur ici est une anomalie de la sonde
            print(f"ECHEC {marqueur} à la mise à jour {index + 1} : {exc!r}", file=sys.stderr)
            return 1
        print(f"SUCCES {marqueur} {index + 1}", flush=True)
    return 0


def _demarrer_esclave(script: Path, marqueur: str, racine: Path, projet_id: str,
                      nb: int) -> subprocess.Popen[str]:
    """Lance un esclave SANS attendre : la concurrence exige deux vivants."""
    commande = [
        sys.executable, str(script), "--esclave", marqueur,
        "--racine", str(racine), "--projet", projet_id, "--mises-a-jour", str(nb),
    ]
    return subprocess.Popen(
        commande, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )


def _recueillir(processus: subprocess.Popen[str], timeout: float) -> tuple[int, list[str]]:
    try:
        sortie, _ = processus.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        processus.kill()
        processus.communicate()
        raise
    lignes = [ligne for ligne in (sortie or "").splitlines() if ligne.strip()]
    return processus.returncode or 0, lignes


def _sonder(args: argparse.Namespace) -> int:
    script = Path(__file__).resolve()
    nb = args.mises_a_jour
    temporaire_cree = args.racine is None
    racine = (
        Path(tempfile.mkdtemp(prefix="sf-sonde-concurrence-"))
        if args.racine is None else Path(args.racine)
    )
    racine.mkdir(parents=True, exist_ok=True)
    try:
        # Amorcage : un projet unique partagé par les deux esclaves.
        service = _construire_service(racine)
        projet = service.create(
            ProjectCreate(id=args.projet, name="Sonde de concurrence")
        )

        resultats: dict[str, tuple[int, list[str]]] = {}
        esclaves = {
            marqueur: _demarrer_esclave(script, marqueur, racine, projet.id, nb)
            for marqueur in _MOTIFS
        }
        try:
            for marqueur, processus in esclaves.items():
                try:
                    resultats[marqueur] = _recueillir(processus, args.timeout)
                except subprocess.TimeoutExpired:
                    print(f"ANOMALIE : l'esclave {marqueur} a dépassé {args.timeout}s.")
                    return 1
        finally:
            # Toute sortie anticipée tue les esclaves survivants pour ne rien laisser vivre.
            for processus in esclaves.values():
                if processus.poll() is None:
                    processus.kill()
                    processus.communicate()

        # 1. Les deux esclaves doivent se terminer sans erreur.
        for marqueur in _MOTIFS:
            code, _ = resultats[marqueur]
            if code != 0:
                print(f"ANOMALIE : l'esclave {marqueur} a rendu le code {code}.")
                return 1

        # 2. Exhaustivité : NB réussites par esclave, tracées une à une.
        compteurs = dict.fromkeys(_MOTIFS, 0)
        for marqueur, (_, lignes) in resultats.items():
            for ligne in lignes:
                match = _LIGNE_SUCCES.match(ligne)
                if match and match.group(1) == marqueur:
                    compteurs[marqueur] += 1
        total_reussi = sum(compteurs.values())
        for marqueur in _MOTIFS:
            print(f"Processus {marqueur} : {compteurs[marqueur]}/{nb} mises à jour réussies")
            if compteurs[marqueur] != nb:
                print("ANOMALIE : mises à jour perdues ou dupliquées.")
                return 1

        # 3. Sérialisation : le manifeste final est celui du DERNIER écritrant,
        #    c'est-à-dire sa dernière mise à jour, sans mélange possible.
        projet_final = _construire_service(racine).get(projet.id)
        attendu = re.fullmatch(r"maj-([AB])-(\d{4})", projet_final.description or "")
        if not attendu or int(attendu.group(2)) != nb - 1:
            print(f"ANOMALIE : manifeste final incohérent ({projet_final.description!r}).")
            return 1
        gagnant = attendu.group(1)
        print(f"Manifeste final : {projet_final.description} (dernier écritrant {gagnant}, entier)")

        # 4. Journal d'audit : une ligne JSON valide par opération, aucune
        #    écriture partielle ni entrelacement.
        fichier_events = (
            racine / projet.id / ".orchestrator" / "history" / "events.jsonl"
        )
        lignes_brutes = fichier_events.read_text(encoding="utf-8").splitlines()
        try:
            evenements = [json.loads(ligne) for ligne in lignes_brutes]
        except json.JSONDecodeError as exc:
            print(f"ANOMALIE : ligne d'audit invalide ({exc}).")
            return 1
        creations = sum(1 for e in evenements if e["type"] == "project_created")
        modifications = sum(1 for e in evenements if e["type"] == "project_updated")
        if creations != 1 or modifications != 2 * nb:
            print(
                "ANOMALIE : journal incohérent "
                f"({creations} créations, {modifications} mises à jour pour {2 * nb} attendues)."
            )
            return 1
        print(
            f"Journal d'audit : {len(evenements)} événements valides "
            f"(1 création + {modifications} mises à jour)"
        )

        # 5. Intégrité : rien d'inattendu sur disque après la tempête.
        anomalies = _construire_service(racine).integrity_report()
        if anomalies:
            print(f"ANOMALIE : intégrité dégradée ({len(anomalies)} anomalies).")
            return 1
        print("Contrôle d'intégrité : aucune anomalie")

        print(f"SONDE CONCURRENCE : {total_reussi}/{2 * nb} mises à jour réussies, 0 anomalie")
        return 0
    finally:
        if temporaire_cree:
            shutil.rmtree(racine, ignore_errors=True)


def _parser_arguments() -> argparse.Namespace:
    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analyseur.add_argument("--racine", type=Path, default=None,
                           help="répertoire de stockage (défaut : répertoire temporaire)")
    analyseur.add_argument("--projet", default="sonde-concurrence",
                           help="identifiant du projet sondé (défaut : %(default)s)")
    analyseur.add_argument("--mises-a-jour", type=int, default=15, metavar="NB",
                           help="mises à jour par processus (défaut : %(default)s)")
    analyseur.add_argument("--timeout", type=float, default=120.0, metavar="SECONDES",
                           help="délai maximal par esclave (défaut : %(default)s)")
    analyseur.add_argument("--esclave", choices=_MOTIFS, default=None,
                           help=argparse.SUPPRESS)  # usage interne
    return analyseur.parse_args()


def main() -> int:
    args = _parser_arguments()
    if args.esclave is not None:
        if args.racine is None:
            print("Mode esclave : --racine obligatoire.", file=sys.stderr)
            return 2
        return _mode_esclave(args.esclave, args.racine, args.projet, args.mises_a_jour)
    if args.mises_a_jour < 1:
        print("--mises-a-jour doit valoir au moins 1.", file=sys.stderr)
        return 2
    return _sonder(args)


if __name__ == "__main__":
    sys.exit(main())
