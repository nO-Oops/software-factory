"""Corpus des Memory Models par projet (E11-F09) — lot 9.1 « socle registre ».

Ce module porte la couche DATA du socle : règles de constitution des corpus
(fichier versionné ``configuration/corpus-memoires.yaml``), collecte avec
denylist et refus des liens symboliques (§11.3), scanner de secrets à double
filet (ARB-F09-08), instantanés immuables avec manifeste et empreintes
SHA-256 (E11-D41/D42), et primitives d'intégrité partagées avec
``orchestrator.memoire.registre``.

Doctrine (conception technique F09 adoptée le 2026-12-29) :
- la mémoire est une représentation DÉRIVÉE et VÉRIFIABLE des sources de
  vérité — elles restent autoritaires (E11-D37) ;
- toute détection de secret BLOQUE la construction avant effet de bord, avec
  signal franc (chemin + ligne + identifiant de motif) sans jamais reproduire
  la valeur détectée ;
- une source illisible n'est jamais traitée comme saine ou vide (§11) ;
- les identifiants d'instantanés sont adressés par le contenu : même corpus →
  même identifiant, corpus modifié → identifiant distinct (REC-033/034).

Aucune technologie modèle n'est engagée ici : constructeurs, évaluations et
publications humaines arrivent après le spike comparatif obligatoire
(E11-D45), lots 9.2+.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from orchestrator.config import REPO_ROOT
from orchestrator.errors import (
    CorruptProjectDataError,
    DomainError,
    StorageError,
    UnsafePathError,
)
from orchestrator.journal.evenements import horodatage_courant

# ---------------------------------------------------------------------------
# Types de mémoires — ensemble clos (E11-D35 : deux mémoires indépendantes)
# ---------------------------------------------------------------------------

TYPE_CONCEPTION = "conception"
TYPE_DEVELOPPEMENT = "developpement"
TYPES_MEMOIRES: tuple[str, ...] = (TYPE_CONCEPTION, TYPE_DEVELOPPEMENT)


class ErreurMemoire(DomainError):
    """Refus propre au domaine Mémoires (E11-F09).

    Secrets détectés, type de mémoire inconnu, identifiants divergents,
    candidates écrasables : tout ce qui relève d'une règle métier du domaine,
    distinct des erreurs de stockage bas niveau (``StorageError``) et des
    dangers de chemin (``UnsafePathError``).
    """


def verifier_type(type_memoire: str) -> str:
    """Valide un type de mémoire contre l'ensemble clos — refus franc sinon."""
    if type_memoire not in TYPES_MEMOIRES:
        connus = " | ".join(TYPES_MEMOIRES)
        raise ErreurMemoire(
            f"type de mémoire inconnu « {type_memoire} » — ensemble clos : {connus}"
        )
    return type_memoire


# ---------------------------------------------------------------------------
# Primitives d'intégrité partagées (réutilisées par registre.py)
# ---------------------------------------------------------------------------


def dumper_canonique(donnees: Any) -> str:
    """Sérialisation canonique — esprit ADR-073 (clés triées, UTF-8 préservé,
    séparateurs compacts) : toute lecture ultérieure compare des octets stables."""
    return json.dumps(donnees, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def ecrire_json_atomique(chemin: Path, donnees: Any) -> None:
    """Écriture atomique mkstemp + fsync + os.replace (pattern établi E10/E11).

    Le fichier temporaire naît dans le répertoire cible (même système de
    fichiers) ; un crash laisse soit l'ancien contenu, soit le nouveau — jamais
    de demi-écriture visible.
    """
    contenu = dumper_canonique(donnees) + "\n"
    descriptor, nominal = tempfile.mkstemp(
        prefix=f".{chemin.name}-", suffix=".tmp", dir=str(chemin.parent)
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(contenu)
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(nominal, chemin)
    except BaseException:
        with suppress(OSError):
            os.unlink(nominal)
        raise


def ajouter_ligne_jsonl(chemin: Path, donnees: Any) -> None:
    """Append-only : une ligne canonique + flush + fsync (esprit ADR-073)."""
    if chemin.is_symlink():
        raise UnsafePathError(f"flux refusé — lien symbolique : {chemin} (§11.3)")
    ligne = dumper_canonique(donnees) + "\n"
    with chemin.open("a", encoding="utf-8") as flux:
        flux.write(ligne)
        flux.flush()
        os.fsync(flux.fileno())


def empreinte_fichier(chemin: Path) -> str:
    """SHA-256 en flux (mémoire bornée quelle que soit la taille du fichier)."""
    hachage = hashlib.sha256()
    try:
        with chemin.open("rb") as flux:
            for bloc in iter(lambda: flux.read(1 << 20), b""):
                hachage.update(bloc)
    except OSError as exc:
        raise StorageError(
            f"fichier illisible : {chemin} ({exc.strerror or exc.__class__.__name__})"
        ) from exc
    return hachage.hexdigest()


# ---------------------------------------------------------------------------
# Règles de constitution des corpus (fichier versionné — ARB-F09 adoptés)
# ---------------------------------------------------------------------------


class MotifSecret(BaseModel):
    """Motif de détection de secret par contenu (identifiant stable, jamais la valeur)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    motif: str = Field(min_length=1)


class CorpusRegles(BaseModel):
    """Inclusions/exclusions d'un type de corpus (styles glob, comme ``src/**/*.py``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    inclusions: list[str] = Field(default_factory=list)
    exclusions: list[str] = Field(default_factory=list)


class ReglesCorpus(BaseModel):
    """Règles complètes chargées depuis ``configuration/corpus-memoires.yaml``.

    Clés inconnues refusées partout (doctrine D7) : une frappe comme
    ``concpetion:`` doit bloquer le chargement, jamais retomber sur le vide.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = Field(ge=1)
    conception: CorpusRegles
    developpement: CorpusRegles
    denylist: list[str] = Field(default_factory=list)
    motifs_secret: list[MotifSecret] = Field(default_factory=list)

    def regles_pour(self, type_memoire: str) -> CorpusRegles:
        verifier_type(type_memoire)
        if type_memoire == TYPE_CONCEPTION:
            return self.conception
        return self.developpement


def chemin_regles_defaut() -> Path:
    """Emplacement versionné du fichier de règles (racine du dépôt)."""
    return REPO_ROOT / "configuration" / "corpus-memoires.yaml"


@lru_cache(maxsize=64)
def _compiler(motif: str) -> re.Pattern[str]:
    """Compilation mémorisée des expressions régulières de détection."""
    return re.compile(motif)


def charger_regles(chemin: Path | None = None) -> ReglesCorpus:
    """Charge et valide le fichier de règles — échec franc à la moindre anomalie.

    Les expressions régulières sont compilées AU CHARGEMENT (pas à la première
    détection) et les identifiants de motifs doivent être uniques : une règle
    cassée bloque tout, jamais un corpus partiellement réglé en silence.
    """
    chemin_effectif = chemin if chemin is not None else chemin_regles_defaut()
    if not chemin_effectif.exists():
        raise FileNotFoundError(
            f"fichier de règles des corpus introuvable : {chemin_effectif}"
        )
    try:
        donnees = yaml.safe_load(chemin_effectif.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(
            f"fichier de règles illisible ({exc.__class__.__name__}) : {chemin_effectif}"
        ) from exc
    if not isinstance(donnees, dict):
        raise ValueError(
            f"le fichier de règles doit contenir une table YAML : {chemin_effectif}"
        )
    try:
        regles = ReglesCorpus.model_validate(donnees)
    except ValidationError as exc:
        raise ValueError(f"règles de corpus invalides : {exc}") from exc

    identifiants_vus: set[str] = set()
    for motif in regles.motifs_secret:
        if motif.id in identifiants_vus:
            raise ValueError(f"identifiant de motif dupliqué : {motif.id}")
        identifiants_vus.add(motif.id)
        try:
            _compiler(motif.motif)
        except re.error as exc:
            raise ValueError(
                f"expression régulière invalide pour « {motif.id} » : {exc}"
            ) from exc
    return regles


# ---------------------------------------------------------------------------
# Collecte des sources d'un corpus
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceCorpus:
    """Une source retenue : chemin relatif au dépôt + taille en octets."""

    chemin_relatif: str
    taille: int


def _dans_denylist(relatif: str, denylist: list[str]) -> bool:
    """Un motif de la denylist couvre le chemin entier OU son nom de fichier.

    ``fnmatch`` translate ``*`` y compris les séparateurs : « *.pem » couvre
    donc aussi bien « server.pem » que « certs/server.pem ».
    """
    nom = Path(relatif).name
    return any(fnmatch.fnmatch(relatif, motif) or fnmatch.fnmatch(nom, motif)
               for motif in denylist)


def _refuser_liens_symboliques(chemin: Path, depot: Path) -> None:
    """Refus §11.3 : aucun maillon de la chaîne (fichier puis parents jusqu'au
    dépôt inclus) ne doit être un lien symbolique."""
    for composant in (chemin, *chemin.parents):
        if composant == depot.parent:
            break
        if composant.is_symlink():
            raise UnsafePathError(
                f"lien symbolique refusé dans la chaîne du corpus : {composant} (§11.3)"
            )


def collecter_sources(
    depot: Path, regles: ReglesCorpus, *, type_memoire: str
) -> list[SourceCorpus]:
    """Collecte déterministe (tri par chemin relatif) des sources d'un corpus.

    Inclusions appliquées dans l'ordre du fichier, exclusions et denylist
    retranchées, doublons inter-inclusions dédupliqués, liens symboliques
    refusés. Un dépôt sans fichier correspondant rend une liste vide — corpus
    légitimement vide, distinct d'une source illisible (qui lève, §11).
    """
    verifier_type(type_memoire)
    corpus = regles.regles_pour(type_memoire)
    retenues: dict[str, SourceCorpus] = {}
    for patron in corpus.inclusions:
        for chemin in sorted(depot.glob(patron)):
            try:
                relatif = chemin.relative_to(depot).as_posix()
            except ValueError:  # pragma: no cover — glob borné au dépôt
                continue
            if not chemin.is_file():
                continue
            if _dans_denylist(relatif, regles.denylist):
                continue
            if any(fnmatch.fnmatch(relatif, exclusion)
                   for exclusion in corpus.exclusions):
                continue
            _refuser_liens_symboliques(chemin, depot)
            if relatif in retenues:
                continue  # chevauchement d'inclusions — une seule entrée
            retenues[relatif] = SourceCorpus(relatif, chemin.stat().st_size)
    return [retenues[relatif] for relatif in sorted(retenues)]


# ---------------------------------------------------------------------------
# Scanner de secrets (ARB-F09-08 — détection bloquante, valeur jamais rejouée)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DetectionSecret:
    """Détection tracée : où et quel motif — JAMAIS la valeur elle-même."""

    chemin_relatif: str
    numero_ligne: int
    id_motif: str


def scanner_fichier(
    chemin: Path, relatif: str, regles: ReglesCorpus
) -> list[DetectionSecret]:
    """Scanne un fichier ligne à ligne (décodage tolerant — binaire compris).

    Un fichier illisible lève ``StorageError`` franc : un secret ne peut pas
    se cacher derrière une erreur de lecture avalée (§11).
    """
    try:
        texte = chemin.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise StorageError(
            f"fichier du corpus illisible : {relatif} ({exc.strerror or ''})".strip()
        ) from exc
    detections: list[DetectionSecret] = []
    for numero, ligne in enumerate(texte.splitlines(), 1):
        for motif in regles.motifs_secret:
            if _compiler(motif.motif).search(ligne):
                detections.append(DetectionSecret(relatif, numero, motif.id))
    return detections


def scanner_corpus(
    depot: Path, sources: list[SourceCorpus], regles: ReglesCorpus
) -> list[DetectionSecret]:
    """Agrégat trié des détections sur tout le corpus (chemin, ligne, motif)."""
    toutes: list[DetectionSecret] = []
    for source in sources:
        toutes.extend(
            scanner_fichier(depot / source.chemin_relatif, source.chemin_relatif, regles)
        )
    return sorted(toutes, key=lambda d: (d.chemin_relatif, d.numero_ligne, d.id_motif))


# ---------------------------------------------------------------------------
# Instantanés immuables — manifeste, empreintes, identifiant par contenu
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EntreeManifeste:
    """Ligne du manifeste : source du corpus, taille, empreinte SHA-256."""

    chemin_relatif: str
    taille: int
    sha256: str


def calculer_empreinte_globale(entrees: list[EntreeManifeste]) -> str:
    """SHA-256 du concaténé canonique « chemin:taille:sha256 » trié par chemin.

    Stable pièce par pièce : modifier UNE source change l'empreinte globale,
    qui change l'identifiant de l'instantané (adressage par contenu).
    """
    hachage = hashlib.sha256()
    for entree in sorted(entrees, key=lambda e: e.chemin_relatif):
        ligne = f"{entree.chemin_relatif}:{entree.taille}:{entree.sha256}\n"
        hachage.update(ligne.encode("utf-8"))
    return hachage.hexdigest()


def lire_manifeste(dossier_instantane: Path) -> dict[str, Any]:
    """Relit un manifeste d'instantané — refus franc sur Lien/corruption (§11)."""
    if dossier_instantane.is_symlink():
        raise UnsafePathError(
            f"lien symbolique refusé : {dossier_instantane} (§11.3)"
        )
    chemin = dossier_instantane / "manifeste.json"
    if not chemin.is_file():
        raise StorageError(f"manifeste absent de l'instantané : {dossier_instantane}")
    try:
        brut = chemin.read_text(encoding="utf-8")
    except OSError as exc:
        raise StorageError(f"manifeste illisible : {exc}") from exc
    try:
        manifeste = json.loads(brut)
    except json.JSONDecodeError as exc:
        raise CorruptProjectDataError(
            f"manifeste non conforme à la ligne 1 — replay impossible : {exc.msg}"
        ) from exc
    if not isinstance(manifeste, dict) or "empreinte_globale" not in manifeste:
        raise CorruptProjectDataError(
            "manifeste invalide — champ « empreinte_globale » absent"
        )
    return manifeste


@dataclass(frozen=True)
class InstantaneCree:
    """Résultat d'une création d'instantané (tout ou rien, jamais partiel)."""

    identifiant: str  # inst-<empreinte:16>, adressé par le contenu
    dossier: Path
    empreinte_globale: str
    nb_sources: int
    horodatage: str
    de_duplique: bool  # True : un instantané identique existait déjà (réutilisé)


def creer_instantane(
    racine_memoires: Path,
    depot: Path,
    regles: ReglesCorpus,
    *,
    slug: str,
    type_memoire: str,
    maintenant: str | None = None,
) -> InstantaneCree:
    """Construit un instantané immuable du corpus d'un projet × type.

    Séquence STRICTE (conception §4.1/§4.7, E11-D41/D42) :
    1. collecte des sources (liens symboliques refusés, denylist retranchée) ;
    2. scan des secrets — toute détection BLOQUE avant tout effet de bord ;
    3. empreintes des sources, identifiant adressé par contenu ;
    4. copie en répertoire temporaire voisin, revérification octet à octet ;
    5. manifeste canonique écrit, puis promotion atomique par ``os.rename``.

    Un crash ou une copie altérée laissent le dépôt d'origine intact : le
    répertoire temporaire est nettoyé, aucun instantané partiel n'existe.
    """
    verifier_type(type_memoire)
    sources = collecter_sources(depot, regles, type_memoire=type_memoire)

    detections = scanner_corpus(depot, sources, regles)
    if detections:
        exemples = "; ".join(
            f"{d.chemin_relatif}:{d.numero_ligne} [{d.id_motif}]"
            for d in detections[:5]
        )
        raise ErreurMemoire(
            f"{len(detections)} détection(s) de secret(s) bloquent l'instantané "
            f"« {type_memoire} » du projet « {slug} » — aucune copie effectuée. "
            f"Premiers motifs : {exemples}. Les valeurs ne sont jamais "
            f"reproduites (conception F09 §4.10)."
        )

    entrees = [
        EntreeManifeste(
            source.chemin_relatif,
            source.taille,
            empreinte_fichier(depot / source.chemin_relatif),
        )
        for source in sources
    ]
    empreinte = calculer_empreinte_globale(entrees)
    identifiant = f"inst-{empreinte[:16]}"
    horizon = maintenant if maintenant is not None else horodatage_courant()

    dossier_snapshots = racine_memoires / slug / type_memoire / "snapshots"
    dossier_final = dossier_snapshots / identifiant
    if dossier_final.exists():
        manifeste_existant = lire_manifeste(dossier_final)
        if manifeste_existant.get("empreinte_globale") == empreinte:
            return InstantaneCree(
                identifiant=identifiant,
                dossier=dossier_final,
                empreinte_globale=empreinte,
                nb_sources=len(entrees),
                horodatage=str(manifeste_existant.get("horodatage", horizon)),
                de_duplique=True,
            )
        raise ErreurMemoire(
            f"instantané {identifiant} déjà présent mais d'empreinte divergente — "
            "anomalie d'intégrité affichée, jamais corrigée en silence (§11)"
        )

    dossier_snapshots.mkdir(parents=True, exist_ok=True)
    provisoire = Path(
        tempfile.mkdtemp(prefix=".instantane-", dir=str(dossier_snapshots))
    )
    try:
        for entree in entrees:
            destination = provisoire / entree.chemin_relatif
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(depot / entree.chemin_relatif, destination)
            if empreinte_fichier(destination) != entree.sha256:
                raise StorageError(
                    f"copie altérée détectée pour {entree.chemin_relatif} — "
                    "instantané abandonné, dépôt d'origine intact"
                )
        manifeste = {
            "version_regle": regles.version,
            "horodatage": horizon,
            "slug": slug,
            "type_memoire": type_memoire,
            "sources": [
                {
                    "chemin_relatif": e.chemin_relatif,
                    "taille": e.taille,
                    "sha256": e.sha256,
                }
                for e in entrees
            ],
            "empreinte_globale": empreinte,
        }
        ecrire_json_atomique(provisoire / "manifeste.json", manifeste)
        os.rename(provisoire, dossier_final)
    except BaseException:
        shutil.rmtree(provisoire, ignore_errors=True)
        raise
    return InstantaneCree(
        identifiant=identifiant,
        dossier=dossier_final,
        empreinte_globale=empreinte,
        nb_sources=len(entrees),
        horodatage=horizon,
        de_duplique=False,
    )


def inventorier_instantanes(racine_memoires: Path, slug: str, type_memoire: str) -> Iterator[str]:
    """Identifiants d'instantanés présents pour un projet × type (tri direct)."""
    verifier_type(type_memoire)
    dossier = racine_memoires / slug / type_memoire / "snapshots"
    if not dossier.is_dir():
        return
    for enfant in sorted(dossier.iterdir()):
        if enfant.is_dir() and not enfant.is_symlink() and enfant.name.startswith("inst-"):
            yield enfant.name
