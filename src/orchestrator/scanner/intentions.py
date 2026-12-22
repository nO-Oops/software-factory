"""Intentions (contrat C4, D40) — fichiers JSON dans ``.orchestrator/intents/pending/``.

Le scanner est un détecteur pur (§10/D12) : il ne lance jamais un traitement lui-
même, il émet des intentions — le lanceur côté worker Temporal (seul lanceur) les
consomme sous verrou projet, revérifie l'autorité filesystem au lancement (mitigation
TOCTOU) puis les renomme atomiquement ``pending/ → consumed|rejected/`` (E10.5).
Aucune base applicative : le filesystem est le support (décision C4).

Contrat clos (conception technique §6.3) — un fichier par intention :
``intent_id`` (uuid4), ``project`` (slug du registre, D33/D44 — l'usine ne parcourt
jamais le dossier parent), ``feature`` (nom de dossier NFC §4.1 — identifiant
unique), ``kind``, ``from`` (position constatée ; nulle seulement pour la
reconstruction §11.2 — dossier absent), ``to`` (position cible ou nulle : l'élection
dérive sa première étape du graphe effectif à la consommation — D20/D40 ; la
reconstruction prend la dernière position connue au journal), ``issued_at`` (UTC
ISO-8601 suffixé ``Z``, convention V1) et ``tick_id``.

Idempotence (D40/D27) : pas deux intentions pending pour le même couple
(projet, fonctionnalité) — émission à création exclusive après vérification du
couple ; le scanner ne supprime ni ne réécrit jamais un fichier pending (le rename
de consommation appartient au lanceur E10.5, sous verrou projet).

``retour_backlog`` (remède du §4.2 — décision humaine explicite, D14) fait partie
du contrat clos mais n'est **jamais** émises par le scanner : il relève de la
décision humaine (interface E10.8/E10.10), jamais d'une détection automatique.
"""

from __future__ import annotations

import json
import os
import uuid
from enum import StrEnum
from pathlib import Path

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from orchestrator.errors import StorageError
from orchestrator.journal.evenements import horodatage_courant

_DOSSIER_MACHINE = ".orchestrator"


class NatureIntention(StrEnum):
    """Les six natures du contrat clos (conception §6.3) — ensemble sans ajout."""

    ELECTION = "election"
    REPRISE_BLOQUEE = "reprise_bloquee"
    DESACTIVATION_ETAPE = "desactivation_etape"
    REMISE_EN_PLACE = "remise_en_place"
    RECONSTRUCTION = "reconstruction"
    RETOUR_BACKLOG = "retour_backlog"  # humaine (§4.2/D14) — jamais émise par le scanner


class Intention(BaseModel):
    """Une intention — contrat clos §6.3 (C4/D40), sérialisation JSON canonique."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    intent_id: str
    project: str  # slug du registre (D33/D44) — jamais de parcours du dossier parent
    feature: str  # nom de dossier NFC (§4.1 — identifiant unique)
    kind: NatureIntention
    position_source: str | None = Field(
        default=None,
        validation_alias=AliasChoices("from", "position_source"),
        serialization_alias="from",
    )
    position_cible: str | None = Field(
        default=None,
        validation_alias=AliasChoices("to", "position_cible"),
        serialization_alias="to",
    )
    issued_at: str  # UTC ISO-8601 suffixé Z (convention V1)
    tick_id: str

    @model_validator(mode="after")
    def _coherence_position_source(self) -> Intention:
        """La position constatée est requise (§6.3), sauf reconstruction : dossier absent."""
        if self.kind is NatureIntention.RECONSTRUCTION:
            if self.position_source is not None:
                raise ValueError(
                    "reconstruction (§11.2) : dossier absent — position constatée "
                    "nécessairement nulle"
                )
        elif self.position_source is None:
            raise ValueError("position constatée requise (§6.3) — sauf pour une reconstruction")
        return self

    def vers_json(self) -> str:
        """JSON canonique — clés ``from``/``to`` du contrat §6.3, Unicode non échappé."""
        return json.dumps(
            self.model_dump(mode="json", by_alias=True), ensure_ascii=False, indent=2
        )


def nouvelle_intention(
    project: str,
    feature: str,
    kind: NatureIntention,
    *,
    position_source: str | None = None,
    position_cible: str | None = None,
    tick_id: str,
) -> Intention:
    """Fabrique une intention — ``intent_id`` uuid4, ``issued_at`` horodatage courant."""
    return Intention(
        intent_id=str(uuid.uuid4()),
        project=project,
        feature=feature,
        kind=kind,
        position_source=position_source,
        position_cible=position_cible,
        issued_at=horodatage_courant(),
        tick_id=tick_id,
    )


def chemin_pending(racine: Path) -> Path:
    """Dossier des intentions en attente (conception §3.1 — espace machine)."""
    return racine / _DOSSIER_MACHINE / "intents" / "pending"


def _couple_deja_pendant(pending: Path, project: str, feature: str) -> bool:
    """D40 — pas deux intentions pending pour le même couple (projet, fonctionnalité)."""
    if not pending.is_dir():
        return False
    for chemin in sorted(pending.glob("*.json")):  # ordre déterministe
        try:
            brut = json.loads(chemin.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # fichier pending illisible — la consommation revérifie (E10.5)
        if (
            isinstance(brut, dict)
            and brut.get("project") == project
            and brut.get("feature") == feature
        ):
            return True
    return False


def emettre(racine: Path, intention: Intention) -> bool:
    """Création exclusive dans ``pending/`` — ``False`` si le couple est déjà pending.

    Confinement (§11.3, durcissement E8.1) : lien symbolique sur l'espace machine,
    le dossier ``intents`` ou ``pending`` → refus, jamais suivi. Écriture unique
    (atomicité des petites lignes) ; le scanner ne supprime ni ne réécrit jamais —
    la consommation (rename atomique sous verrou projet) relève du lanceur E10.5.
    """
    machine = racine / _DOSSIER_MACHINE
    if machine.is_symlink():
        raise StorageError("espace machine traversé par lien symbolique — émission refusée (§11.3)")
    dossier_intents = machine / "intents"
    if dossier_intents.is_symlink():
        raise StorageError("dossier intents lié par lien symbolique — émission refusée (§11.3)")
    pending = dossier_intents / "pending"
    try:
        pending.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StorageError("dossier pending non créable") from exc
    if pending.is_symlink():
        raise StorageError("dossier pending lié par lien symbolique — émission refusée (§11.3)")
    if _couple_deja_pendant(pending, intention.project, intention.feature):
        return False  # idempotence D40 — une seule intention pending par couple
    descripteur = os.open(
        pending / f"{intention.intent_id}.json",
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,  # création exclusive (D40)
        0o644,
    )
    try:
        os.write(descripteur, (intention.vers_json() + "\n").encode("utf-8"))
    finally:
        os.close(descripteur)
    return True
