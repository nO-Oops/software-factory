"""Création d'une fonctionnalité depuis l'interface (§4.1, décision D62).

L'arrivée d'une fonctionnalité dans le workflow n'est pas un arc (§3.6) : ``backlog``
s'atteint par dépôt manuel ou par création depuis l'interface (§4.1). Ce module porte la
primitive contrôlée de la seconde voie — mêmes garanties que les mouvements (§9.3/§11.3) :
confinement des chemins, refus des liens symboliques, verrou projet, écriture atomique,
aucun écrasement.

Garde-fous en amont (§4.1), appréciés **avant toute écriture et toute trace** :
nom valide (D28, ``names.motif_invalidite``) ; unicité au sein du projet sur la forme
canonique NFC avec repli de casse (D28) — l'unicité est contrôlée sur l'index global
nom → positions (D60, P1-07), une collision entre positions n'est jamais aggravée par une
création ; aucun départage automatique, aucun renommage (§4.1).

Description facultative : renseignée, elle est écrite dans ``feature.yaml`` (contrat clos
§9.4, quatre clés canoniques D41, critères d'acceptation nuls — l'admission §4.2 reste à
compléter) ; vide, le dossier est nu (aucun fichier descriptif obligatoire en ``backlog``,
§4.1).

Trace : la création est journalisée dans la catégorie existante « Déplacements de
dossiers » (§12 — aucune catégorie nouvelle, D31) avec ``source: null`` et
``cible: backlog`` (convention de la reconstruction §11.2, comme ``reconstruction: true``)
et ``creation: true``. Ordre retenu : **dossier d'abord, trace ensuite** — la création
n'est pas un mouvement (D24 vise « tout mouvement de dossier ») ; un dossier sans trace
est strictement équivalent à un dépôt manuel légitime (§4.1), tandis qu'une trace sans
dossier déclencherait au tick suivant une reconstruction fantôme (§11.2).
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from pathlib import Path

from pydantic import ValidationError

from orchestrator.errors import DomainError, StorageError, UnsafePathError
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal

from .admission import FICHIER_CONTRAT
from .contract import FeatureYaml, serialiser
from .mouvements import verrou_projet
from .names import motif_invalidite, repli_casse
from .positions import Position, chemin_position


class CreationRefuseeError(DomainError):
    """Création d'une fonctionnalité refusée par les règles du §4.1 (nom invalide,
    unicité, répertoire cible absent) — aucune écriture, aucune trace."""


def _noms_equivalents(racine: Path, nom: str) -> list[tuple[Position, str]]:
    """Index global nom → positions (D60) : toute entrée (dossier, fichier ou lien) dont
    la forme canonique NFC + repli de casse égale celle de ``nom`` (D28).

    Les liens symboliques ne sont jamais suivis (§11.3) mais leurs noms comptent :
    créer un doublon sur un lien existant aggraverait l'ambiguïté d'identité."""
    cle = repli_casse(nom)
    equivalents: list[tuple[Position, str]] = []
    for position in Position:  # ordre de déclaration — déterministe
        dossier_position = chemin_position(racine, position)
        if dossier_position.is_symlink():
            raise UnsafePathError(
                "lien symbolique sur un répertoire de position — traversée refusée (§11.3)"
            )
        if not dossier_position.is_dir():
            continue
        for entree in sorted(dossier_position.iterdir(), key=lambda e: e.name):
            if repli_casse(entree.name) == cle:
                equivalents.append((position, entree.name))
    return equivalents


def _ecrire_contrat_atomique(chemin: Path, document: FeatureYaml) -> None:
    """Écriture atomique — temporaire + ``fsync`` + ``os.replace`` (§11.3/E8)."""
    descripteur, temporaire = tempfile.mkstemp(
        dir=str(chemin.parent), prefix=".feature-", suffix=".yaml"
    )
    try:
        with os.fdopen(descripteur, "w", encoding="utf-8") as flux:
            flux.write(serialiser(document))
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, chemin)
    except BaseException:
        Path(temporaire).unlink(missing_ok=True)
        raise


def creer_fonctionnalite(racine: Path, nom: str, *, description: str | None = None) -> Path:
    """Crée ``states/backlog/<nom>`` depuis l'interface (§4.1/D62) — retourne le chemin.

    Lève :class:`CreationRefuseeError` (nom invalide, nom déjà porté — identique ou
    équivalent — dans une position, répertoire ``backlog`` absent, destination occupée),
    :class:`~orchestrator.errors.UnsafePathError` (lien symbolique §11.3),
    :class:`~orchestrator.errors.StorageError` (écriture impossible) ou
    :class:`~orchestrator.features.mouvements.VerrouIndisponibleError` (verrou projet)."""
    motif = motif_invalidite(nom)
    if motif is not None:
        raise CreationRefuseeError(f"nom invalide (§4.1/D28) : {motif}")
    texte = description.strip() if isinstance(description, str) else ""
    document: FeatureYaml | None = None
    if texte:
        try:
            document = FeatureYaml(description=texte)  # critères nuls — admission §4.2 à venir
        except ValidationError as exc:
            erreurs = exc.errors()
            premier = erreurs[0].get("msg", "invalide") if erreurs else "invalide"
            raise CreationRefuseeError(f"description non conforme (§9.4) : {premier}") from exc
    with verrou_projet(racine):
        dossier_backlog = chemin_position(racine, Position.BACKLOG)
        if dossier_backlog.is_symlink():
            raise UnsafePathError(
                "lien symbolique sur le répertoire « backlog » — création refusée (§11.3)"
            )
        if not dossier_backlog.is_dir():
            raise CreationRefuseeError("répertoire « backlog » absent du projet (§9.1)")
        equivalents = _noms_equivalents(racine, nom)
        if equivalents:
            position, existant = equivalents[0]
            nature = "nom identique" if existant == nom else "nom équivalent (NFC/casse)"
            raise CreationRefuseeError(
                f"« {nom} » — {nature} déjà porté par « {existant} » en « {position.value} » "
                "(unicité §4.1) : aucune création"
            )
        cible = dossier_backlog / nom
        try:
            cible.mkdir()  # exclusif — aucun écrasement possible (§11.3)
        except FileExistsError as exc:
            raise CreationRefuseeError(
                "destination déjà occupée — aucun écrasement automatique (§11.3)"
            ) from exc
        except OSError as exc:
            raise StorageError("création du dossier de fonctionnalité impossible") from exc
        try:
            if document is not None:
                _ecrire_contrat_atomique(cible / FICHIER_CONTRAT, document)
        except BaseException:
            # Création interrompue avant la trace : le dossier est vide (contrat jamais
            # partiellement visible, §11.3) — retrait du dossier que nous venons de créer.
            with contextlib.suppress(OSError):
                cible.rmdir()
            raise
        EcrivainJournal(racine).consigner(
            CategorieJournal.DEPLACEMENTS_DOSSIERS,
            nom,
            source=None,
            cible=Position.BACKLOG.value,
            creation=True,
        )
    return cible


__all__ = ["CreationRefuseeError", "creer_fonctionnalite"]
