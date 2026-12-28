"""Reconnaissance du stock atelier de Recipes (D46/ADR-046) — l'agencement est le registre (D42).

Depuis ADR-046/D46, les Recipes vivent dans un stock unique au niveau de
l'application (``storage.recipes_root``, défaut ``recipes/`` à la racine du dépôt),
partagé par tous les projets gérés : une seule version disponible par étape, publiée
une fois (write-once §9.2) et référencée globalement (``factory.workflow.recipes``).
L'agencement interne reste celui conçu en E10.1 (décision D42, validée le
2026-12-21) :

.. code-block:: text

   <stock>/<nom-du-bundle>/<libellé-de-version>/
   ├── recipe.yaml          ← point d'entrée du bundle (convention)
   └── <subrecipes>.yaml    ← Subrecipes dans le même dossier (D37 pt 4)

**Pas de registre distinct** : lister les bundles et libellés égale les résoudre
(doctrine du calculé-non-stocké, esprit D27). Ce module ne fait que la reconnaissance
du stock : validation des noms (slug machine pour les bundles, libellés de version
au point autorisé), listing et détection des anomalies d'agencement. La publication
write-once, le calcul et la revérification des empreintes SHA-256 et la résolution de
référence complète ``<bundle>@<libellé>[#<sha256>]`` relèvent respectivement de
l'E10.10 (interface d'administration), du lancement (E10.7) et du spike G2
(invocation réelle).

Noms (D42) : bundle = slug machine ``^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`` (pas d'espace
ni d'accent — chemin manipulé en ligne de commande) ; libellé de version =
``^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$`` (points autorisés pour un libellé de type
semver — espace de noms distinct des noms de fonctionnalités, la liste blanche du
§4.1 ne s'y applique pas).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

#: Slug machine d'un bundle de Recipes (D42).
PATTERN_BUNDLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

#: Libellé de version publié (D42) — points autorisés (type semver).
PATTERN_LIBELLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$")

#: Point d'entrée conventionnel d'un bundle publié (D42).
POINT_ENTREE = "recipe.yaml"


@dataclass(frozen=True)
class VersionReconnue:
    """Une version publiée reconnue : ``<stock>/<bundle>/<libellé>/``."""

    bundle: str
    libelle: str
    #: Chemin relatif au stock atelier (ex. ``analyse-besoin/v1``).
    chemin_relif: Path
    #: Le point d'entrée conventionnel ``recipe.yaml`` est-il présent ?
    point_entree: bool


def motif_nom_bundle(nom: str) -> str | None:
    """D42 — motif d'invalidité d'un nom de bundle, ou ``None`` si valide."""
    if not PATTERN_BUNDLE.match(nom):
        return "slug de bundle invalide (^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$)"
    return None


def motif_libelle(libelle: str) -> str | None:
    """D42 — motif d'invalidité d'un libellé de version, ou ``None`` si valide."""
    if not PATTERN_LIBELLE.match(libelle):
        return "libellé de version invalide (^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$)"
    return None


def reconnaitre(racine_recipes: Path) -> tuple[tuple[VersionReconnue, ...], list[str]]:
    """Liste = résolution (D42) : versions reconnues + anomalies d'agencement.

    Le stock absent n'est pas une anomalie ici (il peut précéder sa première
    publication) ; le contrôle d'intégrité (§11, scanner E10.4) traitera des éléments
    attendus ou inattendus. Les anomalies retournées (noms invalides,
    fichiers hors agencement) sont formulées pour la journalisation (§12) ; aucune
    exception n'est levée, rien n'est jamais supprimé automatiquement (§11).
    """
    versions: list[VersionReconnue] = []
    motifs: list[str] = []

    if not racine_recipes.is_dir():
        return (), motifs

    prefixe = racine_recipes.name  # motif locateur neutre vis-à-vis du stock (D46)
    for entree_bundle in sorted(racine_recipes.iterdir()):
        if entree_bundle.name.startswith("_"):
            continue  # espace réservé E11 (ADR-073) : flux _publications.jsonl, _candidats/
        if entree_bundle.is_file() or entree_bundle.is_symlink():
            motifs.append(
                f"{prefixe}/{entree_bundle.name} : fichier hors agencement — "
                "seuls les dossiers de bundles sont attendus (D42)"
            )
            continue
        motif_bundle = motif_nom_bundle(entree_bundle.name)
        if motif_bundle is not None:
            motifs.append(f"{prefixe}/{entree_bundle.name} : {motif_bundle}")
            continue

        for entree_version in sorted(entree_bundle.iterdir()):
            if entree_version.name.startswith("_"):
                continue  # espace réservé E11 (ADR-073)
            if not entree_version.is_dir():
                motifs.append(
                    f"{prefixe}/{entree_bundle.name}/{entree_version.name} : fichier hors "
                    "agencement — seules les versions publiées sont attendues (D42)"
                )
                continue
            motif_version = motif_libelle(entree_version.name)
            if motif_version is not None:
                motifs.append(
                    f"{prefixe}/{entree_bundle.name}/{entree_version.name} : {motif_version}"
                )
                continue
            versions.append(
                VersionReconnue(
                    bundle=entree_bundle.name,
                    libelle=entree_version.name,
                    chemin_relif=Path(entree_bundle.name) / entree_version.name,
                    point_entree=(entree_version / POINT_ENTREE).is_file(),
                )
            )

    return tuple(versions), motifs
