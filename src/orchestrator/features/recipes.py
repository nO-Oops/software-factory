"""Reconnaissance du dossier ``recipes/`` racine (§9.1, D37) — l'agencement est le registre (D42).

Chaque projet géré héberge ses Recipes dans ``recipes/`` à sa racine — non partagé
entre projets (décision D37). L'agencement interne retenu en conception (décision
D42, validée le 2026-12-21) :

.. code-block:: text

   recipes/<nom-du-bundle>/<libellé-de-version>/
   ├── recipe.yaml          ← point d'entrée du bundle (convention)
   └── <subrecipes>.yaml    ← Subrecipes dans le même dossier (D37 pt 4)

**Pas de registre distinct** : lister les bundles et libellés égale les résoudre
(doctrine du calculé-non-stocké, esprit D27). Ce module ne fait que la reconnaissance
du jalon E10.1 : validation des noms (slug machine pour les bundles, libellés de
version au point autorisé), listing et détection des anomalies d'agencement. La
publication write-once, le calcul et la revérification des empreintes SHA-256 et la
résolution de référence complète ``<chemin>@<libellé>#<sha256>`` relèvent
respectivement d'E10.10 (interface d'administration), d'E10.7 (lancement) et du
spike G2 (invocation réelle).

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

#: Nom du dossier contenant les Recipes d'un projet (§9.1, D37).
DOSSIER_RECIPES = "recipes"

#: Point d'entrée conventionnel d'un bundle publié (D42).
POINT_ENTREE = "recipe.yaml"


@dataclass(frozen=True)
class VersionReconnue:
    """Une version publiée reconnue : ``recipes/<bundle>/<libellé>/``."""

    bundle: str
    libelle: str
    #: Chemin relatif au dossier ``recipes/`` (ex. ``analyse-besoin/v1``).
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

    Le dossier absent n'est pas une anomalie ici (un projet peut précéder sa première
    publication) ; le contrôle d'intégrité de la racine (§11, scanner E10.4) traitera
    des éléments attendus ou inattendus. Les anomalies retournées (noms invalides,
    fichiers hors agencement) sont formulées pour la journalisation (§12) ; aucune
    exception n'est levée, rien n'est jamais supprimé automatiquement (§11).
    """
    versions: list[VersionReconnue] = []
    motifs: list[str] = []

    if not racine_recipes.is_dir():
        return (), motifs

    for entree_bundle in sorted(racine_recipes.iterdir()):
        if entree_bundle.is_file() or entree_bundle.is_symlink():
            motifs.append(
                f"recipes/{entree_bundle.name} : fichier hors agencement — "
                "seuls les dossiers de bundles sont attendus (D42)"
            )
            continue
        motif_bundle = motif_nom_bundle(entree_bundle.name)
        if motif_bundle is not None:
            motifs.append(f"recipes/{entree_bundle.name} : {motif_bundle}")
            continue

        for entree_version in sorted(entree_bundle.iterdir()):
            if not entree_version.is_dir():
                motifs.append(
                    f"recipes/{entree_bundle.name}/{entree_version.name} : fichier hors "
                    "agencement — seules les versions publiées sont attendues (D42)"
                )
                continue
            motif_version = motif_libelle(entree_version.name)
            if motif_version is not None:
                motifs.append(
                    f"recipes/{entree_bundle.name}/{entree_version.name} : {motif_version}"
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
