"""E11-F06 — Catalogue et administration des Recipes (pilotage opérationnel).

Couche **pure filesystem** (aucune dépendance Temporal/FastAPI) posée sur le stock
atelier E10 (``storage.recipes_root``, D46) et le mécanisme de publication write-once
existant (``features/publication.py`` — oracles Goose best-effort D38 pt 4,
empreinte SHA-256 du manifeste canonique §9.2, traçage global ``config-changes.jsonl``).

Cycle de vie d'une candidate (ADR-070/ADR-073) :

    déposée → contrôles réussis | contrôles échoués → validée | refusée → publiée
    publiée → indisponible → (remise_disponible | conservée pour consultation)

Les statuts sont **clos** et dérivés par rejeu d'un flux append-only
``<stock>/_publications.jsonl`` (aucun registre autoritaire — ADR-073). Les entrées
préfixées ``_`` du stock constituent un espace réservé (flux, répertoire
``_candidats/``) que l'inventaire E10 (``reconnaitre``, D42) ignore.

Principes honorés :

* le **stock est la source de vérité** de l'existence des versions (spéc. F06 §4.1) ;
  le flux ne porte que le cycle de vie E11 (candidates, disponibilité) ;
* write-once inchangé : ``publier_candidate`` délègue à ``publier_recipe`` — aucune
  version publiée n'est écrasée, une candidate refusée reste consultable ;
* indisponibilité (D19/ADR-070 pt 4) : exclusion immédiate au point de lancement,
  exécutions engagées inchangées (référence épinglée), **jamais de suppression
  physique**, remise à disposition = action explicite tracée ;
* doctrine d'intégrité E11 : une source illisible produit un **motif honnête**,
  jamais une liste vide ni un « sain » supposé (§11.3 — liens symboliques jamais suivis).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from orchestrator.features.publication import (
    _ecrire_atomique,
    empreinte_manifeste,
    publier_recipe,
    valider_recipe,
)
from orchestrator.features.recipes import (
    POINT_ENTREE,
    motif_libelle,
    motif_nom_bundle,
    reconnaitre,
)
from orchestrator.journal.evenements import horodatage_courant

logger = logging.getLogger(__name__)

#: Nom réservé du flux append-only des publications (ADR-073) — à la racine du stock.
FLUX_PUBLICATIONS = "_publications.jsonl"

#: Répertoire réservé des candidates déposées mais non publiées (ADR-070 pt 2).
SOUS_CANDIDATS = "_candidats"

#: Ensemble clos de statuts du cycle de vie (ADR-070 pt 1) — évolution par ADR.
StatutCycle = Literal[
    "deposee",
    "controles_reussis",
    "controles_echoues",
    "validee",
    "refusee",
    "publiee",
    "indisponible",
    "remise_disponible",
]

#: Longueur bornée de l'extrait d'instructions affiché en fiche (ARB-11).
_LIMITE_EXTRAIT = 300


# -- Modèles de vue ------------------------------------------------------------------------


class EvenementPublication(BaseModel):
    """Une ligne du flux ``_publications.jsonl`` — sérialisation canonique héritée
    d'``EvenementJournal`` (ADR-073 pt 2) : UTC ISO-8601 suffixé ``Z``, UTF-8 non
    échappé, ordre de clés fixe (``sort_keys``), parseur strict."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    horodatage: str
    bundle: str
    libelle: str
    statut: StatutCycle
    #: Identifiant de la candidate concernée — ``None`` pour les événements portant
    #: sur une version publiée (disponibilité).
    candidate_id: str | None = None
    empreinte: str | None = None
    motif: str | None = None
    validation: str | None = None


class VersionCataloguee(BaseModel):
    """Une version publiée telle qu'elle apparaît dans l'inventaire."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bundle: str
    libelle: str
    disponible: bool
    #: Libellé d'affichage honnête (disponibilité + origine de la trace).
    statut_affiche: str
    empreinte: str | None = None
    titre: str | None = None
    nombre_fichiers: int = 0
    motifs: tuple[str, ...] = ()


class CandidatEnAttente(BaseModel):
    """Une candidate dont le cycle de vie n'a pas atteint une terminaison."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str
    bundle: str
    libelle: str
    statut_courant: StatutCycle
    empreinte: str | None = None
    validation: str | None = None
    motif: str | None = None
    deposee_le: str | None = None


class BundleRecette(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    nom: str
    versions: tuple[VersionCataloguee, ...] = ()
    motif: str | None = None  # anomalie d'agencement du dossier bundle


class CatalogueStock(BaseModel):
    """Inventaire complet — listes vides accompagnées d'un motif quand la source
    est illisible (jamais de silence trompeur)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bundles: tuple[BundleRecette, ...] = ()
    candidats: tuple[CandidatEnAttente, ...] = ()
    anomalies: tuple[str, ...] = ()
    motif: str | None = None


class FichierManifeste(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    chemin: str  # relatif POSIX au dossier version
    sha256: str
    octets: int


class VersionDetail(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    bundle: str
    libelle: str
    disponible: bool
    statut_affiche: str
    empreinte: str | None = None
    titre: str | None = None
    instructions_extrait: str | None = None
    sub_recipes: tuple[str, ...] = ()
    fichiers: tuple[FichierManifeste, ...] = ()
    historique: tuple[EvenementPublication, ...] = ()
    motifs: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResultatDepot:
    """Résultat d'un dépôt de candidate — motif honnête, jamais d'état partiel."""

    deposee: bool
    candidate_id: str | None = None
    bundle: str | None = None
    libelle: str | None = None
    statut: StatutCycle | None = None
    motif: str | None = None
    empreinte: str | None = None
    validation: str | None = None
    fichiers: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResultatAction:
    """Résultat d'une transition humaine (validation, refus, publication,
    disponibilité) — ``ok=False`` avec motif, sans effet secondaire."""

    ok: bool
    motif: str | None = None
    statut: StatutCycle | None = None
    empreinte: str | None = None


# -- Flux append-only des publications -------------------------------------------------------


def chemin_flux(stock: Path) -> Path:
    return stock / FLUX_PUBLICATIONS


def chemin_candidats(stock: Path) -> Path:
    return stock / SOUS_CANDIDATS


def consigner_evenement(
    stock: Path,
    *,
    bundle: str,
    libelle: str,
    statut: StatutCycle,
    candidate_id: str | None = None,
    empreinte: str | None = None,
    motif: str | None = None,
    validation: str | None = None,
) -> None:
    """Ajout append-only au flux (flush + fsync — rien n'est perdu, rien n'est réécrit).
    Sérialisation canonique ADR-073 pt 2 : clés triées, UTF-8 non échappé, UTC ``Z``."""
    flux = chemin_flux(stock)
    flux.parent.mkdir(parents=True, exist_ok=True)
    evenement = EvenementPublication(
        horodatage=horodatage_courant(),
        bundle=bundle,
        libelle=libelle,
        statut=statut,
        candidate_id=candidate_id,
        empreinte=empreinte,
        motif=motif,
        validation=validation,
    )
    ligne = json.dumps(evenement.model_dump(), ensure_ascii=False, sort_keys=True) + "\n"
    with open(flux, "a", encoding="utf-8") as cours:
        cours.write(ligne)
        cours.flush()
        os.fsync(cours.fileno())


def lire_flux(stock: Path) -> tuple[list[EvenementPublication], str | None]:
    """Rejeu du flux — ``(événements conformes, motif si lignes illisibles)``.

    Un flux absent vaut « aucun événement E11 » (versions antérieures : le disque
    fait foi). Des lignes corrompues ou à clé inconnue sont comptées et motivées —
    jamais avalées en silence (doctrine d'intégrité E11)."""
    flux = chemin_flux(stock)
    if not flux.exists():
        return [], None
    if flux.is_symlink():  # §11.3 — jamais suivi
        return [], "flux de publications lié par lien symbolique — lecture refusée (§11.3)"
    try:
        brut = flux.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [], f"flux de publications illisible ({type(exc).__name__})"
    evenements: list[EvenementPublication] = []
    aberrations = 0
    for ligne in brut.splitlines():
        if not ligne.strip():
            continue
        try:
            evenements.append(EvenementPublication.model_validate(json.loads(ligne)))
        except (json.JSONDecodeError, ValidationError, ValueError):
            aberrations += 1
    motif = (
        f"{aberrations} ligne(s) du flux de publications non rejouable(s) — "
        "statuts partiels possibles"
        if aberrations
        else None
    )
    return evenements, motif


def _chaines_candidate(
    evenements: list[EvenementPublication], candidate_id: str
) -> list[EvenementPublication]:
    return [e for e in evenements if e.candidate_id == candidate_id]


def statut_courant_candidate(
    evenements: list[EvenementPublication], candidate_id: str
) -> StatutCycle | None:
    chaine = _chaines_candidate(evenements, candidate_id)
    return chaine[-1].statut if chaine else None


def _disponibilite_version(
    evenements: list[EvenementPublication], bundle: str, libelle: str
) -> tuple[bool, str]:
    """Plie les événements porteurs de version (``candidate_id`` nul) en disponibilité.

    Retourne ``(disponible, statut_affiché)``. Sans événement : « publiée » — le
    disque fait foi pour l'existence, le flux n'apporte que les marques E11."""
    disponible = True
    marque: str | None = None
    for evenement in evenements:
        if evenement.candidate_id is not None:
            continue
        if evenement.bundle != bundle or evenement.libelle != libelle:
            continue
        if evenement.statut == "indisponible":
            disponible, marque = False, "indisponible (marquée E11-F06)"
        elif evenement.statut == "remise_disponible":
            disponible, marque = True, "publiée — remis à disposition"
    return disponible, marque or "publiée"


def _a_marque_version(
    evenements: list[EvenementPublication], bundle: str, libelle: str
) -> bool:
    """La version porte-t-elle au moins un événement de cycle de vie E11 ?"""
    return any(
        e.candidate_id is None and e.bundle == bundle and e.libelle == libelle
        for e in evenements
    )


def sonder_disponibilite(
    stock: Path, bundle: str, libelle: str
) -> bool | None:
    """Disponibilité d'une version au point de lancement (ADR-070 pt 4).

    ``True`` disponible, ``False`` marquée indisponible, ``None`` **indéterminée**
    (flux illisible) — l'appelant refuse alors faute de preuve (§11 : une erreur de
    lecture n'est jamais traitée comme « saine »)."""
    evenements, motif = lire_flux(stock)
    if motif is not None:
        logger.warning("flux de publications partiellement illisible : %s", motif)
        return None
    disponible, _ = _disponibilite_version(evenements, bundle, libelle)
    return disponible


def extraire_identifiants(reference: str) -> tuple[str, str] | None:
    """Extrait ``(bundle, libellé)`` d'une référence plate ``bundle@libellé[#sha…]``
    (fragment d'empreinte ignoré). ``None`` si la forme ou les noms sont invalides."""
    bundle, _, reste = reference.partition("@")
    if not reste:
        return None
    libelle = reste.partition("#")[0]
    if motif_nom_bundle(bundle) is not None or motif_libelle(libelle) is not None:
        return None
    return bundle, libelle


# -- Inventaire et fiche ---------------------------------------------------------------------


def _metadonnees_recipe(dossier: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Parse le point d'entrée d'une version — ``(données, motif)``. Best effort :
    un YAML invalide motive l'affichage, ne bloque jamais l'inventaire."""
    point_entree = dossier / POINT_ENTREE
    if not point_entree.exists():
        return None, f"point d'entrée « {POINT_ENTREE} » absent"
    if point_entree.is_symlink():  # §11.3
        return None, f"« {POINT_ENTREE} » lié par lien symbolique — lu avec prudence refusée"
    try:
        donnees = yaml.safe_load(point_entree.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return None, f"« {POINT_ENTREE} » illisible ({type(exc).__name__})"
    if not isinstance(donnees, dict):
        return None, f"« {POINT_ENTREE} » n'est pas une carte YAML"
    return donnees, None


def _extras_affichage(
    donnees: dict[str, Any] | None,
) -> tuple[str | None, str | None, tuple[str, ...]]:
    """(titre, extrait d'instructions borné, sub-recipes déclarées) — best effort."""
    if not donnees:
        return None, None, ()
    titre = donnees.get("title") or donnees.get("name")
    titre = str(titre)[:120] if titre else None
    instructions = donnees.get("instructions")
    extrait = str(instructions)[:_LIMITE_EXTRAIT] if isinstance(instructions, str) else None
    declarations = donnees.get("sub_recipes") or ()
    noms: list[str] = []
    if isinstance(declarations, (list, tuple)):
        for entree in declarations:
            if isinstance(entree, dict) and entree.get("name"):
                noms.append(str(entree["name"]))
            elif isinstance(entree, str):
                noms.append(entree)
    return titre, extrait, tuple(noms)


def inventorier(stock: Path) -> CatalogueStock:
    """Inventaire du stock atelier — réutilise la résolution E10 ``reconnaitre``
    (D42 « lister = résoudre ») puis superpose : empreintes recalculées, métadonnées
    best effort, disponibilités du flux, candidates en attente.

    Le stock absent n'est pas une anomalie (il peut précéder sa première publication) ;
    toute indigestion produit un ``motif`` — jamais une liste vide trompeuse."""
    versions_reprises, anomalies = reconnaitre(stock)
    evenements, motif_flux = lire_flux(stock)
    if motif_flux is not None:
        anomalies = [*anomalies, motif_flux]

    par_bundle: dict[str, list[VersionCataloguee]] = {}
    for version in versions_reprises:
        dossier = stock / version.chemin_relif
        if dossier.is_symlink():  # §11.3 — reconnu par le parcours, écarté ici
            continue
        motifs: list[str] = []
        donnees, motif_lecture = _metadonnees_recipe(dossier)
        if motif_lecture is not None:
            motifs.append(motif_lecture)
        empreinte: str | None = None
        nombre_fichiers = 0
        try:
            empreinte, relatifs = empreinte_manifeste(dossier)
            nombre_fichiers = len(relatifs)
        except OSError as exc:
            motifs.append(f"empreinte du manifeste impossible ({type(exc).__name__})")
        disponible, statut_affiche = _disponibilite_version(
            evenements, version.bundle, version.libelle
        )
        if not _a_marque_version(evenements, version.bundle, version.libelle):
            statut_affiche = "publiée — aucun événement E11 (version antérieure au flux)"
        par_bundle.setdefault(version.bundle, []).append(
            VersionCataloguee(
                bundle=version.bundle,
                libelle=version.libelle,
                disponible=disponible,
                statut_affiche=statut_affiche,
                empreinte=empreinte,
                titre=_extras_affichage(donnees)[0],
                nombre_fichiers=nombre_fichiers,
                motifs=tuple(motifs),
            )
        )

    bundles = tuple(
        BundleRecette(nom=nom, versions=tuple(sorted(versions, key=lambda v: v.libelle)))
        for nom, versions in sorted(par_bundle.items())
    )

    # Candidates en attente — chaînes non terminées (publiee/refusee exclues).
    candidats: list[CandidatEnAttente] = []
    identifiants_vus: set[str] = set()
    for evenement in evenements:
        if evenement.candidate_id is None or evenement.candidate_id in identifiants_vus:
            continue
        identifiants_vus.add(evenement.candidate_id)
    for cid in sorted(identifiants_vus):
        chaine = _chaines_candidate(evenements, cid)
        courant = chaine[-1]
        if courant.statut in ("publiee", "refusee"):
            continue
        premier = next((e for e in chaine if e.statut == "deposee"), chaine[0])
        candidats.append(
            CandidatEnAttente(
                candidate_id=cid,
                bundle=premier.bundle,
                libelle=premier.libelle,
                statut_courant=courant.statut,
                empreinte=courant.empreinte,
                validation=courant.validation,
                motif=courant.motif,
                deposee_le=premier.horodatage,
            )
        )

    motif_stock = (
        "stock atelier présent mais sans être un dossier — inventaire impossible"
        if stock.exists() and not stock.is_dir()
        else None
    )
    return CatalogueStock(
        bundles=bundles,
        candidats=tuple(candidats),
        anomalies=tuple(anomalies),
        motif=motif_stock,
    )


def detail_version(stock: Path, bundle: str, libelle: str) -> VersionDetail | None:
    """Fiche détaillée d'une version publiée — ``None`` si elle n'existe pas ou si
    les identifiants sont invalides. Métadonnées réellement disponibles uniquement
    (critère d'acceptation F06 CA-1) : rien n'est inventé."""
    if motif_nom_bundle(bundle) is not None or motif_libelle(libelle) is not None:
        return None
    dossier = stock / bundle / libelle
    if not dossier.is_dir() or dossier.is_symlink():  # §11.3 — jamais suivi
        return None
    motifs: list[str] = []
    donnees, motif_lecture = _metadonnees_recipe(dossier)
    if motif_lecture is not None:
        motifs.append(motif_lecture)
    titre, extrait, sub_recipes = _extras_affichage(donnees)

    fichiers: list[FichierManifeste] = []
    empreinte: str | None = None
    try:
        chemin = sorted(dossier.rglob("*"), key=lambda p: str(p.relative_to(dossier)).encode())
        for candidat in chemin:
            if not candidat.is_file() or candidat.is_symlink():
                continue  # §11.3 — liens jamais suivis ni listés comme contenus
            contenu = candidat.read_bytes()
            fichiers.append(
                FichierManifeste(
                    chemin=candidat.relative_to(dossier).as_posix(),
                    sha256=hashlib.sha256(contenu).hexdigest(),
                    octets=len(contenu),
                )
            )
        empreinte, _ = empreinte_manifeste(dossier)
    except OSError as exc:
        motifs.append(f"manifeste illisible ({type(exc).__name__})")

    evenements, motif_flux = lire_flux(stock)
    if motif_flux is not None:
        motifs.append(motif_flux)
    disponible, statut_affiche = _disponibilite_version(evenements, bundle, libelle)
    historique = tuple(
        e
        for e in evenements
        if e.bundle == bundle
        and e.libelle == libelle
        and (e.candidate_id is None or e.statut == "publiee")
    )
    return VersionDetail(
        bundle=bundle,
        libelle=libelle,
        disponible=disponible,
        statut_affiche=statut_affiche,
        empreinte=empreinte,
        titre=titre,
        instructions_extrait=extrait,
        sub_recipes=sub_recipes,
        fichiers=tuple(fichiers),
        historique=historique,
        motifs=tuple(motifs),
    )


# -- Cycle de vie des candidates (ADR-070) ---------------------------------------------------


def prochain_libelle_local(stock: Path, bundle: str) -> str:
    """Premier « vN » libre sous ``<stock>/<bundle>/`` — même déterminisme que la
    route E10 existante (v1, v2, … ; vu le disque, write-once préservé)."""
    repertoire = stock / bundle
    pris: set[str] = set()
    if repertoire.is_dir():
        pris = {e.name for e in repertoire.iterdir() if e.is_dir()}
    numero = 1
    while f"v{numero}" in pris:
        numero += 1
    return f"v{numero}"


def deposer_candidate(
    stock: Path,
    bundle: str,
    libelle: str,
    fichiers: dict[str, str],
    *,
    validateur: Callable[[Path], str] = valider_recipe,
) -> ResultatDepot:
    """Dépôt d'une candidate hors stock publié (ADR-070 pt 2) — écriture dans
    ``<stock>/_candidats/<id>/``, contrôles automatiques immédiats (structurels +
    oracles Goose best-effort D38 pt 4), événement ``deposee`` puis
    ``controles_reussis``/``controles_echoues`` au flux.

    Garde-fous miroir de ``publier_recipe`` : noms valides (§4.1/D42), confinement
    des chemins (§11.3), point d'entrée requis, version déjà publiée refusée tôt
    (write-once). Un contrôle échoué **interdit la publication** (CA-3) mais la
    candidate reste consultable (CA-4 : sans approbation humaine, rien n'est publié)."""
    refus = motif_nom_bundle(bundle)
    if refus is not None:
        return ResultatDepot(False, motif=f"nom de bundle invalide — {refus}")
    libelle_eff = libelle.strip() or prochain_libelle_local(stock, bundle)
    refus = motif_libelle(libelle_eff)
    if refus is not None:
        return ResultatDepot(False, motif=f"libellé invalide — {refus}")
    if POINT_ENTREE not in fichiers:
        return ResultatDepot(False, motif=f"point d'entrée « {POINT_ENTREE} » absent")
    for relatif in fichiers:  # confinement §11.3 — jamais de traversée ni d'absolu
        parties = Path(relatif).parts
        if Path(relatif).is_absolute() or ".." in parties:
            return ResultatDepot(False, motif=f"chemin refusé : « {relatif} » (§11.3)")
    if (stock / bundle / libelle_eff).exists():
        return ResultatDepot(
            False,
            bundle=bundle,
            libelle=libelle_eff,
            motif=(
                f"« {bundle}/{libelle_eff} » existe déjà dans le stock — write-once §9.2 :"
                " déposez une nouvelle version"
            ),
        )

    candidate_id = uuid.uuid4().hex
    dossier = chemin_candidats(stock) / candidate_id
    try:
        for relatif, contenu in sorted(fichiers.items()):
            cible = dossier / relatif
            cible.parent.mkdir(parents=True, exist_ok=True)
            _ecrire_atomique(cible, contenu)
    except OSError as exc:
        return ResultatDepot(False, bundle=bundle, libelle=libelle_eff,
                             motif=f"écriture de la candidate impossible ({exc})")

    empreinte, relatifs = empreinte_manifeste(dossier)
    consigner_evenement(stock, bundle=bundle, libelle=libelle_eff, statut="deposee",
                        candidate_id=candidate_id, empreinte=empreinte)

    # Contrôles automatiques — structurels d'abord (coût nul), oracles ensuite.
    donnees, motif_structurel = _metadonnees_recipe(dossier)
    if motif_structurel is not None:
        statut: StatutCycle = "controles_echoues"
        motif = f"contrôle structurel — {motif_structurel}"
        validation = None
    else:
        verdict_oracle = validateur(dossier)
        if verdict_oracle.startswith("invalide"):
            statut = "controles_echoues"
            motif = f"oracles Goose — {verdict_oracle}"
            validation = verdict_oracle
        else:
            statut = "controles_reussis"
            motif = None
            validation = verdict_oracle  # « valide » / « indisponible » (mention explicite)
    consigner_evenement(stock, bundle=bundle, libelle=libelle_eff, statut=statut,
                        candidate_id=candidate_id, empreinte=empreinte, motif=motif,
                        validation=validation)
    return ResultatDepot(
        True,
        candidate_id=candidate_id,
        bundle=bundle,
        libelle=libelle_eff,
        statut=statut,
        motif=motif,
        empreinte=empreinte,
        validation=validation,
        fichiers=tuple(relatifs),
    )


def _localiser_candidate(
    stock: Path, evenements: list[EvenementPublication], candidate_id: str
) -> tuple[str, str] | None:
    for evenement in reversed(evenements):
        if evenement.candidate_id == candidate_id:
            return evenement.bundle, evenement.libelle
    return None


def approuver_candidate(stock: Path, candidate_id: str) -> ResultatAction:
    """Validation humaine explicite (CA-4) — transition ``controles_reussis →
    validee``. Un contrôle échoué interdit la validation (CA-3/ADR-070 pt 3)."""
    evenements, motif_flux = lire_flux(stock)
    if motif_flux is not None:
        return ResultatAction(False, motif=f"flux de publications douteux — {motif_flux}")
    localisation = _localiser_candidate(stock, evenements, candidate_id)
    if localisation is None:
        return ResultatAction(False, motif=f"candidate « {candidate_id[:8]}… » inconnue du flux")
    bundle, libelle = localisation
    courant = statut_courant_candidate(evenements, candidate_id)
    if courant != "controles_reussis":
        return ResultatAction(
            False,
            motif=(
                f"validation impossible — contrôles au statut « {courant} » "
                "(seuls des contrôles réussis peuvent être validés)"
            ),
            statut=courant,
        )
    consigner_evenement(stock, bundle=bundle, libelle=libelle, statut="validee",
                        candidate_id=candidate_id)
    return ResultatAction(True, statut="validee")


def refuser_candidate(stock: Path, candidate_id: str, motif: str | None = None) -> ResultatAction:
    """Refus humain — la candidate **reste non publiée et consultable** (CA-4) ;
    une correction produira une nouvelle candidate (ADR-070 pt 3)."""
    evenements, motif_flux = lire_flux(stock)
    if motif_flux is not None:
        return ResultatAction(False, motif=f"flux de publications douteux — {motif_flux}")
    localisation = _localiser_candidate(stock, evenements, candidate_id)
    if localisation is None:
        return ResultatAction(False, motif=f"candidate « {candidate_id[:8]}… » inconnue du flux")
    bundle, libelle = localisation
    courant = statut_courant_candidate(evenements, candidate_id)
    if courant in ("validee", "publiee", "refusee"):
        return ResultatAction(
            False,
            motif=f"refus impossible — candidate déjà au statut « {courant} »",
            statut=courant,
        )
    consigner_evenement(stock, bundle=bundle, libelle=libelle, statut="refusee",
                        candidate_id=candidate_id, motif=motif)
    return ResultatAction(True, statut="refusee")


def publier_candidate(
    stock: Path,
    candidate_id: str,
    *,
    repertoire_logs: Path,
    validateur: Callable[[Path], str] = valider_recipe,
) -> ResultatAction:
    """Publication write-once d'une candidate **validée** — délègue intégralement à
    ``publier_recipe`` (oracles rejoués, création exclusive, empreinte, traçage
    global D46/ADR-046), puis consigne ``publiee`` au flux. En cas d'échec (dont
    conflit write-once), aucun événement ``publiee`` n'est ajouté — motif honnête."""
    evenements, motif_flux = lire_flux(stock)
    if motif_flux is not None:
        return ResultatAction(False, motif=f"flux de publications douteux — {motif_flux}")
    localisation = _localiser_candidate(stock, evenements, candidate_id)
    if localisation is None:
        return ResultatAction(False, motif=f"candidate « {candidate_id[:8]}… » inconnue du flux")
    bundle, libelle = localisation
    courant = statut_courant_candidate(evenements, candidate_id)
    if courant != "validee":
        return ResultatAction(
            False,
            motif=(
                f"publication impossible — candidate au statut « {courant} » "
                "(validation humaine préalable exigée, CA-4)"
            ),
            statut=courant,
        )
    dossier = chemin_candidats(stock) / candidate_id
    if not dossier.is_dir():
        court = candidate_id[:8]
        return ResultatAction(False, motif=f"répertoire de la candidate « {court}… » absent")
    fichiers: dict[str, str] = {}
    for chemin in sorted(dossier.rglob("*")):
        if not chemin.is_file() or chemin.is_symlink():
            continue  # §11.3 — liens jamais repris au bundle publié
        try:
            fichiers[chemin.relative_to(dossier).as_posix()] = chemin.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return ResultatAction(
                False, motif=f"lecture de la candidate impossible ({type(exc).__name__})"
            )
    resultat = publier_recipe(
        stock, bundle, libelle, fichiers,
        validateur=validateur, repertoire_logs=repertoire_logs,
    )
    if not resultat.publiee:
        return ResultatAction(False, motif=resultat.motif)
    consigner_evenement(stock, bundle=bundle, libelle=libelle, statut="publiee",
                        candidate_id=candidate_id, empreinte=resultat.empreinte,
                        validation=resultat.validation)
    return ResultatAction(True, statut="publiee", empreinte=resultat.empreinte)


def marquer_indisponible(stock: Path, bundle: str, libelle: str) -> ResultatAction:
    """Indisponibilité immédiate pour les nouveaux lancements (D19/ADR-070 pt 4) —
    marque append-only, **aucune suppression ni modification** du contenu publié ;
    la version reste consultable (CA-6) et les exécutions engagées continuent."""
    if motif_nom_bundle(bundle) is not None or motif_libelle(libelle) is not None:
        return ResultatAction(False, motif="identifiants de version invalides (§4.1/D42)")
    dossier = stock / bundle / libelle
    if not dossier.is_dir() or dossier.is_symlink():
        return ResultatAction(False, motif=f"« {bundle}/{libelle} » absente du stock")
    disponible = sonder_disponibilite(stock, bundle, libelle)
    if disponible is None:
        return ResultatAction(
            False, motif="flux de publications illisible — marque refusée faute de preuve"
        )
    if not disponible:
        return ResultatAction(False, motif=f"« {bundle}/{libelle} » déjà indisponible")
    consigner_evenement(stock, bundle=bundle, libelle=libelle, statut="indisponible")
    return ResultatAction(True, statut="indisponible")


def remettre_disponible(stock: Path, bundle: str, libelle: str) -> ResultatAction:
    """Remise à disposition — action humaine explicite et tracée (ADR-070 pt 4)."""
    if motif_nom_bundle(bundle) is not None or motif_libelle(libelle) is not None:
        return ResultatAction(False, motif="identifiants de version invalides (§4.1/D42)")
    dossier = stock / bundle / libelle
    if not dossier.is_dir() or dossier.is_symlink():
        return ResultatAction(False, motif=f"« {bundle}/{libelle} » absente du stock")
    disponible = sonder_disponibilite(stock, bundle, libelle)
    if disponible is None:
        return ResultatAction(
            False, motif="flux de publications illisible — marque refusée faute de preuve"
        )
    if disponible:
        return ResultatAction(False, motif=f"« {bundle}/{libelle} » est déjà disponible")
    consigner_evenement(stock, bundle=bundle, libelle=libelle, statut="remise_disponible")
    return ResultatAction(True, statut="remise_disponible")
