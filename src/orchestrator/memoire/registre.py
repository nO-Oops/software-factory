"""Registre des Memory Models par projet (E11-F09) — lot 9.1 « socle registre ».

Emplacements normalisés sous ``storage.memories_root`` (HORS dépôt git —
arbitrage propriétaire Q3 du 2026-12-29), enregistrement de candidates liées
à leur instantané immuable, journal auditable append-only par type de mémoire,
vérification d'intégrité par rejeu des empreintes du manifeste, pointeur de
version active écrit atomiquement et résolution CONFINÉE (E11-D36 : ne jamais
résoudre une mémoire à partir d'un identifiant non rattaché au projet courant).

Ce module ne publie RIEN tout seul : la bascule de version active exige l'acte
humain d'approbation (E11-D40, lot 9.3). Les primitives mécaniques écrites ici
(``ecrire_pointeur_actif``, ``enregistrer_candidate``) seront appelées par le
circuit de publication complet après le spike comparatif (E11-D45).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from orchestrator.errors import (
    CorruptProjectDataError,
    StorageError,
    UnsafePathError,
)
from orchestrator.journal.evenements import horodatage_courant
from orchestrator.memoire.corpus import (
    TYPES_MEMOIRES,
    ErreurMemoire,
    InstantaneCree,
    ajouter_ligne_jsonl,
    ecrire_json_atomique,
    empreinte_fichier,
    lire_manifeste,
    verifier_type,
)

# ---------------------------------------------------------------------------
# Identifiants — slugs et versions (ensembles fermés, refus francs)
# ---------------------------------------------------------------------------

#: Slug de projet accepté : même esprit que les registres E10 (minuscules,
#: chiffres, points, tirets ; premier caractère alphanumérique). Toute autre
#: forme est refusée AVANT tout accès filesystem (injection de chemin bloquée).
_SLUG_VALIDE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")

#: Format d'identifiant de version publié : v<N> strict, N ≥ 1 sans zéro initial.
_VERSION_VALIDE = re.compile(r"^v[1-9][0-9]*$")


def verifier_slug(slug: str) -> str:
    """Valide un slug de projet contre le format fermé — refus franc sinon."""
    if not _SLUG_VALIDE.match(slug):
        raise ValueError(
            f"slug de projet invalide « {slug} » — format attendu : "
            "minuscules, chiffres, points, tirets (premier caractère alphanumérique)"
        )
    return slug


def verifier_version(version: str) -> str:
    """Valide un identifiant de version publié (``v<N>``, N ≥ 1) — refus franc."""
    if not _VERSION_VALIDE.match(version):
        raise ValueError(
            f"identifiant de version invalide « {version} » — format attendu : v<N> "
            "avec N ≥ 1 (ex. v1, v42)"
        )
    return version


# ---------------------------------------------------------------------------
# Emplacements normalisés (conception F09 §3.2)
# ---------------------------------------------------------------------------


def _sans_lien(chemin: Path) -> Path:
    """Refus §11.3 sur la chaîne complète d'un chemin existant ou prospective."""
    for composant in (chemin, *reversed(chemin.parents)):
        if composant.is_symlink():
            raise UnsafePathError(
                f"lien symbolique refusé dans la chaîne : {composant} (§11.3)"
            )
    return chemin


def chemin_projet(racine_memoires: Path, slug: str) -> Path:
    """Racine mémoire d'un projet — confinement vérifié, lien refusé."""
    verifier_slug(slug)
    base = racine_memoires / slug
    try:
        base.relative_to(racine_memoires)
    except ValueError as exc:  # pragma: no cover — garde défense en profondeur
        raise UnsafePathError(f"chemin hors racine mémoires refusé : {base}") from exc
    return _sans_lien(base)


def chemin_type(racine_memoires: Path, slug: str, type_memoire: str) -> Path:
    """Racine mémoire d'un projet × type (ensemble clos E11-D35)."""
    verifier_type(type_memoire)
    return chemin_projet(racine_memoires, slug) / type_memoire


def chemin_snapshots(racine_memoires: Path, slug: str, type_memoire: str) -> Path:
    return chemin_type(racine_memoires, slug, type_memoire) / "snapshots"


def chemin_candidats(racine_memoires: Path, slug: str, type_memoire: str) -> Path:
    return chemin_type(racine_memoires, slug, type_memoire) / "candidats"


def chemin_actifs(racine_memoires: Path, slug: str, type_memoire: str) -> Path:
    return chemin_type(racine_memoires, slug, type_memoire) / "actifs"


def chemin_version(
    racine_memoires: Path, slug: str, type_memoire: str, version: str
) -> Path:
    verifier_version(version)
    return chemin_actifs(racine_memoires, slug, type_memoire) / version


def chemin_pointeur_actif(racine_memoires: Path, slug: str, type_memoire: str) -> Path:
    return chemin_type(racine_memoires, slug, type_memoire) / "actif.json"


def chemin_journal(racine_memoires: Path, slug: str, type_memoire: str) -> Path:
    """Journal auditable append-only d'un projet × type (genres closes ci-dessous)."""
    return chemin_type(racine_memoires, slug, type_memoire) / "journal.jsonl"


# ---------------------------------------------------------------------------
# Journal auditable — flux dédiés, catégorie §12 intacte (ARB-F09-03)
# ---------------------------------------------------------------------------

#: Genres clos du journal des mémoires (taxonomie propre au flux, sans aucune
#: catégorie §12 nouvelle — contrainte E11 héritée).
GENRES_JOURNAL: frozenset[str] = frozenset(
    {"instantane_cree", "candidate_cree", "publication", "resolution_refusee",
     "integrite_constatee"}
)


def consigner_evenement(
    racine_memoires: Path,
    *,
    slug: str,
    type_memoire: str,
    genre: str,
    maintenant: str | None = None,
    **donnees: Any,
) -> dict[str, Any]:
    """Consigne un événement auditable (append-only + fsync) et le retourne."""
    if genre not in GENRES_JOURNAL:
        connus = ", ".join(sorted(GENRES_JOURNAL))
        raise ValueError(f"genre de journal inconnu « {genre} » — ensemble clos : {connus}")
    evenement: dict[str, Any] = {
        "horodatage": maintenant if maintenant is not None else horodatage_courant(),
        "genre": genre,
        "slug": slug,
        "type_memoire": type_memoire,
        **donnees,
    }
    journal = chemin_journal(racine_memoires, slug, type_memoire)
    journal.parent.mkdir(parents=True, exist_ok=True)
    ajouter_ligne_jsonl(journal, evenement)
    return evenement


def lire_journal(racine_memoires: Path, slug: str, type_memoire: str) -> list[dict[str, Any]]:
    """Rejoue le journal d'un projet × type — corruption traitée franchement.

    Journal d'audit : une ligne non conforme LÈVE (``CorruptProjectDataError``),
    contrairement aux flux de présentation qui les tracent — ici la confiance
    append-only est critique, le silence serait trompeur (§11).
    """
    journal = chemin_journal(racine_memoires, slug, type_memoire)
    if not journal.exists():
        return []
    if journal.is_symlink():
        raise UnsafePathError(f"journal refusé — lien symbolique : {journal} (§11.3)")
    evenements: list[dict[str, Any]] = []
    try:
        lignes = journal.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise StorageError(f"journal illisible : {exc}") from exc
    for numero, ligne in enumerate(lignes, 1):
        if not ligne.strip():
            continue
        try:
            evenement = json.loads(ligne)
        except json.JSONDecodeError as exc:
            raise CorruptProjectDataError(
                f"journal des mémoires non conforme à la ligne {numero} — "
                f"replay impossible : {exc.msg}"
            ) from exc
        if not isinstance(evenement, dict) or "genre" not in evenement:
            raise CorruptProjectDataError(
                f"journal des mémoires : ligne {numero} sans genre conforme"
            )
        evenements.append(evenement)
    return evenements


# ---------------------------------------------------------------------------
# Candidates — liées à leur instantané, jamais écrasables (E11-D41/D42)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CandidateEnregistree:
    """Trace d'une candidate enregistrée (la construction modèle vient en 9.2)."""

    identifiant: str
    instantane_id: str
    empreinte_corpus: str
    horodatage: str
    dossier: Path


def enregistrer_candidate(
    racine_memoires: Path,
    *,
    slug: str,
    type_memoire: str,
    instantane: InstantaneCree,
    maintenant: str | None = None,
) -> CandidateEnregistree:
    """Enregistre une candidate STRICTEMENT liée à son instantané immuable.

    La candidate porte la référence de l'instantané (identifiant + empreinte
    globale) et naît avec sa situation « en_construction » : aucun modèle n'y
    est encore engagé (technologie gelée après spike, E11-D45). Un dossier de
    candidate existant n'est JAMAIS écrasé — l'immutable prime (E11-D42).
    """
    verifier_slug(slug)
    verifier_type(type_memoire)
    horodatage = maintenant if maintenant is not None else horodatage_courant()
    compact = re.sub(r"[^0-9]", "", horodatage)
    identifiant = f"cand-{compact}-{instantane.empreinte_globale[:12]}"

    dossier = chemin_candidats(racine_memoires, slug, type_memoire) / identifiant
    if dossier.exists() or dossier.is_symlink():
        raise ErreurMemoire(
            f"candidate « {identifiant} » déjà présente pour {slug}/{type_memoire} — "
            "jamais écrasée (immutable, E11-D42) ; une reconstruction produit "
            "une nouvelle candidate"
        )
    dossier.mkdir(parents=True, exist_ok=False)
    (dossier / "modele").mkdir()  # espace réservé aux artefacts (lot 9.2+)

    reference = {
        "slug": slug,
        "type_memoire": type_memoire,
        "candidate": identifiant,
        "instantane_id": instantane.identifiant,
        "empreinte_corpus": instantane.empreinte_globale,
        "horodatage": horodatage,
        "situation": "en_construction",
        "manifeste_snapshot": (
            f"{slug}/{type_memoire}/snapshots/{instantane.identifiant}/manifeste.json"
        ),
    }
    ecrire_json_atomique(dossier / "reference.json", reference)
    consigner_evenement(
        racine_memoires,
        slug=slug,
        type_memoire=type_memoire,
        genre="candidate_cree",
        maintenant=horodatage,
        candidate=identifiant,
        instantane=instantane.identifiant,
        empreinte_corpus=instantane.empreinte_globale,
    )
    return CandidateEnregistree(
        identifiant=identifiant,
        instantane_id=instantane.identifiant,
        empreinte_corpus=instantane.empreinte_globale,
        horodatage=horodatage,
        dossier=dossier,
    )


# ---------------------------------------------------------------------------
# Intégrité — rejeu des empreintes du manifeste, anomalies affichées jamais réparées
# ---------------------------------------------------------------------------


def verifier_integrite(dossier_version: Path) -> list[str]:
    """Revérifie un dossier de version pièce par pièce contre son manifeste.

    Retourne la liste des motifs francs (manquant, taille altérée, empreinte
    altérée, fichier inattendu, lien symbolique) — liste vide = intégrité
    confirmée. Rien n'est JAMAIS corrigé ici (§11) : le constat appartient à
    l'opérateur, la réparation est une décision humaine explicite.
    """
    if dossier_version.is_symlink():
        raise UnsafePathError(
            f"lien symbolique refusé : {dossier_version} (§11.3)"
        )
    manifeste = lire_manifeste(dossier_version)
    sources = manifeste.get("sources")
    if not isinstance(sources, list):
        raise CorruptProjectDataError("manifeste sans liste « sources » conforme")

    motifs: list[str] = []
    attends: set[str] = {"manifeste.json"}
    for entree in sources:
        if not isinstance(entree, dict) or "chemin_relatif" not in entree:
            raise CorruptProjectDataError("entrée de manifeste sans chemin conforme")
        relatif = str(entree["chemin_relatif"])
        attends.add(relatif)
        chemin = dossier_version / relatif
        if chemin.is_symlink():
            motifs.append(f"lien symbolique inattendu : {relatif}")
            continue
        if not chemin.is_file():
            motifs.append(f"source manquante : {relatif}")
            continue
        taille_attendue = entree.get("taille")
        if isinstance(taille_attendue, int) and chemin.stat().st_size != taille_attendue:
            motifs.append(f"taille altérée : {relatif}")
            continue
        sha_attendu = str(entree.get("sha256", ""))
        if empreinte_fichier(chemin) != sha_attendu:
            motifs.append(f"empreinte altérée : {relatif}")

    for enfant in sorted(dossier_version.rglob("*")):
        if enfant.is_file():
            relatif = enfant.relative_to(dossier_version).as_posix()
            if relatif not in attends:
                motifs.append(f"fichier inattendu : {relatif}")
    return sorted(motifs)


# ---------------------------------------------------------------------------
# Pointeur de version active — mécanique atomique (l'acte humain vient en 9.3)
# ---------------------------------------------------------------------------

_CHAMPS_POINTEUR = ("version", "publie_le", "approuve_par", "empreinte_corpus")


def ecrire_pointeur_actif(
    racine_memoires: Path,
    *,
    slug: str,
    type_memoire: str,
    version: str,
    approuve_par: str,
    empreinte_corpus: str,
    publie_le: str | None = None,
) -> Path:
    """Pose le pointeur ``actif.json`` — écriture atomique mkstemp+fsync+replace.

    Primitive MÉCANIQUE : l'appelant (circuit de publication du lot 9.3) doit
    au préalable obtenir l'approbation humaine explicite (E11-D40). Le pointeur
    ne bouge qu'une fois la version promue écrite et revérifiée — un crash
    laisse toujours l'ancienne version active.
    """
    verifier_version(version)
    pointeur = chemin_pointeur_actif(racine_memoires, slug, type_memoire)
    pointeur.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": version,
        "publie_le": publie_le if publie_le is not None else horodatage_courant(),
        "approuve_par": approuve_par,
        "empreinte_corpus": empreinte_corpus,
    }
    ecrire_json_atomique(pointeur, payload)
    return pointeur


def lire_pointeur_actif(
    racine_memoires: Path, slug: str, type_memoire: str
) -> dict[str, Any] | None:
    """Relit le pointeur actif — ``None`` si absent, refus franc si corrompu."""
    pointeur = chemin_pointeur_actif(racine_memoires, slug, type_memoire)
    if not pointeur.exists():
        return None
    if pointeur.is_symlink():
        raise UnsafePathError(f"pointeur refusé — lien symbolique : {pointeur} (§11.3)")
    try:
        donnees = json.loads(pointeur.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CorruptProjectDataError(f"pointeur actif non conforme : {exc}") from exc
    if not isinstance(donnees, dict) or any(cle not in donnees for cle in _CHAMPS_POINTEUR):
        raise CorruptProjectDataError(
            "pointeur actif invalide — champs attendus : " + ", ".join(_CHAMPS_POINTEUR)
        )
    return donnees


# ---------------------------------------------------------------------------
# Résolution confinée (E11-D36) et inventaire des versions publiées
# ---------------------------------------------------------------------------


def resoudre_version(
    racine_memoires: Path, *, slug: str, type_memoire: str, version: str
) -> Path:
    """Résout le dossier d'une version PUBLIÉE — confinement strict.

    Garde en profondeur : slug et version validés contre leurs formats fermés
    AVANT tout accès filesystem, containment vérifié sous ``racine_memoires``,
    chaîne sans lien symbolique (§11.3). Une mémoire d'un autre projet est
    structurellement injoignable depuis la racine d'un projet (E11-D36 :
    « ne jamais résoudre une mémoire à partir d'un identifiant non rattaché au
    projet courant » — l'appelant ne passe QUE le slug de son projet).
    """
    chemin = chemin_version(racine_memoires, slug, type_memoire, version)
    if not chemin.is_dir():
        raise StorageError(
            f"version « {version} » inexistante pour {slug}/{type_memoire} — "
            "aucune bascule silencieuse vers une autre version (§11)"
        )
    return chemin


def inventorier_versions(racine_memoires: Path, slug: str, type_memoire: str) -> list[str]:
    """Versions publiées d'un projet × type, de la plus récente à la plus ancienne."""
    dossier = chemin_actifs(racine_memoires, slug, type_memoire)
    if not dossier.is_dir():
        return []
    versions = [
        enfant.name
        for enfant in dossier.iterdir()
        if enfant.is_dir() and not enfant.is_symlink() and _VERSION_VALIDE.match(enfant.name)
    ]
    return sorted(versions, key=lambda v: int(v[1:]), reverse=True)


def dumper_registre(racine_memoires: Path, slug: str) -> dict[str, Any]:
    """Photographie factuelle du registre d'un projet (debug/diagnostic futures).

    Ne juge rien : il restitue l'état des lieux (types, versions, pointeurs,
    derniers événements de journal) pour inspection opérateur.
    """
    verifier_slug(slug)
    snapshot: dict[str, Any] = {"slug": slug, "types": {}}
    for type_memoire in TYPES_MEMOIRES:
        try:
            pointeur = lire_pointeur_actif(racine_memoires, slug, type_memoire)
            versions = inventorier_versions(racine_memoires, slug, type_memoire)
            journal = lire_journal(racine_memoires, slug, type_memoire)
        except (StorageError, CorruptProjectDataError, UnsafePathError) as exc:
            snapshot["types"][type_memoire] = {"erreur": str(exc)}
            continue
        snapshot["types"][type_memoire] = {
            "actif": pointeur,
            "versions_publiees": versions,
            "nb_evenements_journal": len(journal),
        }
    return snapshot
