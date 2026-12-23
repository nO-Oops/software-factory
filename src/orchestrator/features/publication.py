"""Publication de Recipes — write-once avec emprientement (§9.2, D37 pts 2/3).

La publication crée le dossier ``recipes/<bundle>/<libellé>/`` de façon **exclusive**
(refusée s'il existe déjà — write-once : aucune version, un remplacement relève d'une
décision humaine explicite hors usine), écrit les fichiers atomiquement (§11.3 — fichier
temporaire + fsync + replace), puis calcule l'empreinte = SHA-256 du manifeste canonique
(lignes ``chemin-relatif-POSIX:sha256hex`` triées par octets, UTF-8 — 64 caractères hexadécimaux
non tronqués). La publication est consignée au journal du projet (« Modifications de
configuration », nature « publication de recipe ») ; cette empreinte sera revérifiée à chaque
lancement (D42 — divergence = lancement refusé, consigné en erreur technique).

La validation ``goose recipe validate`` puis ``--render-recipe`` est best-effort (D38 pt 4 —
oracles de fidélité) : binaire absent → la publication continue avec mention explicite (doctrine
Tier 1 CI) ; recipe invalide → refus **avant toute écriture** (aucun déchet dans l'arbre)."""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from orchestrator.errors import StorageError
from orchestrator.features.recipes import (
    DOSSIER_RECIPES,
    POINT_ENTREE,
    motif_libelle,
    motif_nom_bundle,
)
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal

logger = logging.getLogger(__name__)

#: Délai borné de chaque oracle Goose (§8.3 — jamais illimité).
DELAI_VALIDATION_S = 60

#: Nature de l'événement journal (§9.2).
NATURE_PUBLICATION = "publication de recipe"

#: Statuts de validation (mention explicite — jamais un silence).
VALIDE = "valide"
INDISPONIBLE = "indisponible"


@dataclass(frozen=True)
class ResultatPublication:
    """Résultat d'une tentative de publication — motif honnête, jamais d'état partiel."""

    publiee: bool
    motif: str | None = None
    empreinte: str | None = None
    validation: str | None = None  # « valide » / « invalide : … » / « indisponible »
    fichiers: tuple[str, ...] = ()


def _goose(arguments: list[str]) -> subprocess.CompletedProcess[str] | None:
    """Exécution bornée d'un oracle Goose — ``None`` si le binaire est absent (Tier 1)."""
    try:
        return subprocess.run(  # noqa: S603 — binaire fixe, arguments en liste (§11.3)
            ["goose", *arguments],
            capture_output=True,
            text=True,
            timeout=DELAI_VALIDATION_S,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def valider_recipe(chemin_dossier: Path) -> str:
    """Oracles de fidélité D38 pt 4 : ``goose recipe validate`` puis ``--render-recipe``.

    Retourne ``"valide"``, ``"invalide : <extrait>"`` ou ``"indisponible"`` (binaire absent —
    la publication continue avec mention explicite, doctrine Tier 1 CI)."""
    point_entree = str(chemin_dossier / POINT_ENTREE)
    validation = _goose(["recipe", "validate", point_entree])
    if validation is None:
        return INDISPONIBLE
    if validation.returncode != 0:
        return f"invalide : {_derniere_ligne(validation)}"
    rendu = _goose(["run", "--recipe", point_entree, "--render-recipe"])
    if rendu is None:
        return f"{VALIDE} (rendu non vérifié — binaire disparu)"
    if rendu.returncode != 0:
        return f"invalide : rendu — {_derniere_ligne(rendu)}"
    return VALIDE


def _derniere_ligne(processus: subprocess.CompletedProcess[str]) -> str:
    """Extrait lisible d'un échec Oracle — dernière ligne non vide, bornée (200 caractères)."""
    brut = processus.stderr or processus.stdout
    lignes = [ligne for ligne in brut.splitlines() if ligne.strip()]
    return lignes[-1][:200] if lignes else f"exit {processus.returncode}"


def empreinte_manifeste(dossier: Path) -> tuple[str, list[str]]:
    """SHA-256 du manifeste canonique (§9.2) — (empreinte 64 hex, chemins relatifs).

    Lignes ``chemin-relatif-POSIX:sha256hex`` triées par octets, jointes par LF puis hachées ;
    les liens symboliques ne sont jamais suivis (§11.3) et n'entrent pas au manifeste."""
    lignes: list[str] = []
    relatifs: list[str] = []
    chemins = sorted(dossier.rglob("*"), key=lambda p: str(p.relative_to(dossier)).encode())
    for chemin in chemins:
        if not chemin.is_file() or chemin.is_symlink():  # §11.3 — jamais suivi
            continue
        relatif = chemin.relative_to(dossier).as_posix()
        digest = hashlib.sha256(chemin.read_bytes()).hexdigest()
        lignes.append(f"{relatif}:{digest}")
        relatifs.append(relatif)
    return hashlib.sha256("\n".join(lignes).encode("utf-8")).hexdigest(), relatifs


def _ecrire_atomique(chemin: Path, contenu: str) -> None:
    """Écriture atomique (§11.3 — mkstemp + fsync + replace dans le même répertoire)."""
    descriptor, temporaire = tempfile.mkstemp(dir=str(chemin.parent), suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(contenu)
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, chemin)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporaire)
        raise


def publier_recipe(
    racine: Path,
    bundle: str,
    libelle: str,
    fichiers: dict[str, str],
    *,
    validateur: Callable[[Path], str] = valider_recipe,
) -> ResultatPublication:
    """§9.2 — publication write-once avec emprientement et traçage au journal (D37 pts 2/3).

    ``fichiers`` : chemin relatif → contenu (le point d'entrée conventionnel ``recipe.yaml``
    est requis). Ordre : noms valides (§4.1) → confinement des chemins (§11.3) → validation du
    contenu (refus **avant toute écriture**) → création exclusive du dossier (write-once —
    refusée s'il existe) → écritures atomiques → empreinte du manifeste canonique → traçage au
    journal (« Modifications de configuration », nature « publication de recipe »)."""
    refus = motif_nom_bundle(bundle)
    if refus is not None:
        return ResultatPublication(False, motif=f"nom de bundle invalide — {refus}")
    refus = motif_libelle(libelle)
    if refus is not None:
        return ResultatPublication(False, motif=f"libellé invalide — {refus}")
    if POINT_ENTREE not in fichiers:
        return ResultatPublication(False, motif=f"point d'entrée « {POINT_ENTREE} » absent")
    for relatif in fichiers:  # confinement §11.3 — jamais de traversée ni d'absolu
        parties = Path(relatif).parts
        if Path(relatif).is_absolute() or ".." in parties:
            return ResultatPublication(False, motif=f"chemin refusé : « {relatif} » (§11.3)")
    # Validation avant toute écriture — aucun déchet dans l'arbre (oracles D38 pt 4).
    with tempfile.TemporaryDirectory() as temporaire:
        dossier_tmp = Path(temporaire)
        for relatif, contenu in fichiers.items():
            cible_tmp = dossier_tmp / relatif
            cible_tmp.parent.mkdir(parents=True, exist_ok=True)
            _ecrire_atomique(cible_tmp, contenu)
        statut = validateur(dossier_tmp)
    if statut.startswith("invalide"):
        return ResultatPublication(False, motif=f"recipe invalide — {statut}", validation=statut)
    # Création EXCLUSIVE du dossier (write-once §9.2 — refusée s'il existe déjà).
    dossier_recette = racine / DOSSIER_RECIPES / bundle / libelle
    try:
        dossier_recette.mkdir(parents=True)  # FileExistsError → refus write-once
    except FileExistsError:
        return ResultatPublication(
            False,
            motif=f"« {bundle}/{libelle} » existe déjà — publication write-once (§9.2)",
            validation=statut,
        )
    for relatif, contenu in sorted(fichiers.items()):  # écritures atomiques (§11.3)
        cible = dossier_recette / relatif
        cible.parent.mkdir(parents=True, exist_ok=True)  # sous-dossiers du dossier neuf
        _ecrire_atomique(cible, contenu)
    empreinte, relatifs = empreinte_manifeste(dossier_recette)
    try:  # traçage initial au journal (§9.2 — D16 : aucune identité d'acteur)
        EcrivainJournal(racine).consigner(
            CategorieJournal.MODIFICATIONS_CONFIGURATION,
            None,  # niveau projet — aucune fonctionnalité concernée
            nature=NATURE_PUBLICATION,
            bundle=bundle,
            libelle=libelle,
            empreinte=empreinte,
            fichiers=list(relatifs),
            validation=statut,
        )
    except (OSError, StorageError) as exc:
        return ResultatPublication(
            False,
            motif=f"recipe publiée mais non consignée — journal : {exc}",  # honnête
            empreinte=empreinte,
            validation=statut,
        )
    return ResultatPublication(
        True, empreinte=empreinte, validation=statut, fichiers=tuple(relatifs)
    )
