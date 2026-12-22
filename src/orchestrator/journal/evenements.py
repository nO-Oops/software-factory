"""Événements du journal (§12) — catégories, criticité, sérialisation canonique.

Les onze catégories du §12 sont closes : aucune catégorie nouvelle n'est créée
(D31 point 5 — la règle d'écriture des constats est une règle d'écriture, non un
type d'événement). Les catégories critiques sont portées synchrones (D24/D25) :
« Transitions » et « Déplacements de dossiers » — l'événement de journal précède
tout mouvement de dossier, aucun mouvement n'existe sans son événement ;
« Démarrage et fin des exécutions » — aucune exécution ne démarre sans son
événement de démarrage, toute terminaison porte son événement de fin.

Sérialisation : un objet JSON par ligne (JSONL), UTF-8, Unicode non échappé,
ordre de clés fixe (:attr:`EvenementJournal.horodatage`, ``categorie``,
``fonctionnalite``, ``donnees``), horodatages UTC ISO-8601 suffixés ``Z`` à la
seconde (convention V1 — source unique :func:`utc_now`).
"""

from __future__ import annotations

import json
import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from orchestrator.models.project import utc_now

_FORMAT_HORODATAGE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class CategorieJournal(StrEnum):
    """Les onze catégories du journal (§12) — ensemble clos, sans ajout (D31)."""

    DEMARRAGE_FIN_EXECUTIONS = "Démarrage et fin des exécutions"
    RESULTATS_RECETTES = "Résultats des Recipes"
    ERREURS_TECHNIQUES_FONCTIONNELLES = "Erreurs techniques et fonctionnelles"
    RESULTATS_VALIDATIONS = "Résultats des validations"
    LIVRAISONS = "Livraisons"
    DECISIONS_HUMAINES = "Décisions humaines"
    REFUS_ET_MOTIFS = "Refus et motifs"
    REPRISES = "Reprises"
    TRANSITIONS = "Transitions"
    DEPLACEMENTS_DOSSIERS = "Déplacements de dossiers"
    MODIFICATIONS_CONFIGURATION = "Modifications de configuration"


#: Catégories critiques (§12, D24/D25) — écrites de façon synchrone (fsync),
#: l'événement précède tout mouvement, aucune exécution sans démarrage/fin.
CATEGORIES_CRITIQUES: frozenset[CategorieJournal] = frozenset(
    {
        CategorieJournal.TRANSITIONS,
        CategorieJournal.DEPLACEMENTS_DOSSIERS,
        CategorieJournal.DEMARRAGE_FIN_EXECUTIONS,
    }
)


class TypeFinExecution(StrEnum):
    """Types de terminaison (§8.5/D25) — normale, anormale ou forcée."""

    NORMALE = "normale"
    ANORMALE = "anormale"
    FORCEE = "forcée"


def horodatage_courant() -> str:
    """Horodatage UTC courant à la seconde, suffixe ``Z`` (convention V1)."""
    return utc_now().isoformat(timespec="seconds").replace("+00:00", "Z")


class EvenementJournal(BaseModel):
    """Un événement du journal — contrat clos (doctrine D7), ligne canonique."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    horodatage: str
    categorie: CategorieJournal
    #: Nom de dossier (identifiant §4.1) — ``None`` pour un événement global au projet.
    fonctionnalite: str | None = None
    #: Charge utile propre à la catégorie (``run_id``/``phase`` pour D25,
    #: ``constat`` pour D31…) — écrite par le code de la SF en ordre fixe.
    donnees: dict[str, Any] = Field(default_factory=dict)

    @field_validator("horodatage")
    @classmethod
    def _verifier_horodatage(cls, valeur: str) -> str:
        if not _FORMAT_HORODATAGE.match(valeur):
            raise ValueError("horodatage attendu en ISO-8601 UTC à la seconde, suffixe Z")
        return valeur

    @field_validator("fonctionnalite")
    @classmethod
    def _verifier_fonctionnalite(cls, valeur: str | None) -> str | None:
        if valeur is None:
            return None
        nom = valeur.strip()
        if not nom or "/" in nom or nom in (".", ".."):
            raise ValueError("fonctionnalité attendue comme nom de dossier simple (§4.1)")
        return nom

    def vers_ligne(self) -> str:
        """Ligne JSONL canonique — ordre de clés fixe, Unicode non échappé."""
        return json.dumps(
            self.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":")
        )

    @classmethod
    def depuis_ligne(cls, ligne: str) -> EvenementJournal:
        """Parse une ligne canonique — lève :class:`ValueError` si non conforme."""
        return cls.model_validate(json.loads(ligne))
