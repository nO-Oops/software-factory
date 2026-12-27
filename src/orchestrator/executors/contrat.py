"""Contrat d'exécuteur de Recipe (conception §8.1 — porte G2 et Tier 1 CI, D38/D43).

Contrat minimal en trois temps : ``lancer`` → handle opaque ; ``surveiller`` →
résultat classé (§8.1 : erreur **technique** vs échec **fonctionnel**) ;
``arreter`` → terminaison assurée (l'escalade gracieuse → forcée du §8.5 est
propriété de l'implémentation réelle, E10.7 — la Software Factory ne met fin à
aucun processus hors de ces activités, D12/§8.5).

Deux implémentations prévues : ``goose.py`` (réel — E10.7, après G2) et
``factice.py`` (déterministe — E10.5, Tier 1).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

#: Natures du résultat — ensemble clos §8.1 (aucune catégorie neuve, esprit D31).
NATURE_TECHNIQUE = "technique"
NATURE_FONCTIONNELLE = "fonctionnel"


@dataclass(frozen=True)
class ResultatExecution:
    """Résultat d'une exécution de Recipe — classification §8.1/D25.

    ``nature`` vaut ``"technique"`` (rejeu de l'étape entière, retry Temporal —
    interdiction 5 : un retry technique n'est pas une transition) ou
    ``"fonctionnel"`` (acheminement §8.4 : correction si l'étape est ``test``,
    sinon ``blocked``). ``None`` en cas de succès.

    ``forcee`` marque une terminaison **forcée** (§8.5/D25 — arrêt demandé ou borne
    de durée dépassée : escalade d'arrêt appliquée) : le type de terminaison
    consigné au journal est alors ``forcée`` au lieu de ``anormale`` (D53/ADR-053).
    """

    succes: bool
    nature: str | None = None
    motif: str | None = None
    forcee: bool = False

    def __post_init__(self) -> None:
        if self.succes and (self.nature is not None or self.motif is not None):
            raise ValueError("un succès ne porte ni nature ni motif (§8.1)")
        if self.succes and self.forcee:
            raise ValueError("un succès ne porte pas de terminaison forcée (§8.5)")
        if not self.succes and self.nature is None:
            raise ValueError("un échec est classé technique ou fonctionnel (§8.1)")


class ErreurExecution(Exception):
    """Échec **au lancement**, classé §8.1 dès l'amorçage — avant tout processus
    (résolution de référence D42, environnement Goose). ``nature`` guide l'acheminement
    aval : technique → rejeu Temporal dans l'étape ; fonctionnel → §8.4 (blocked +
    intervention humaine). Levée par l'exécuteur réel ; le factice n'en a pas besoin
    (ses échecs sont résolus par ``surveiller``)."""

    def __init__(self, motif: str, nature: str) -> None:
        super().__init__(motif)
        self.motif = motif
        self.nature = nature


@runtime_checkable
class ExecuteurRecipe(Protocol):
    """Contrat minimal d'exécuteur (conception §8.1) — implémentations : E10.5 factice,
    E10.7 réel derrière la porte G2."""

    #: Identité consignée aux journaux et à ``runs/<run-id>.json`` (D38 : version
    #: Goose pour l'exécuteur réel ; identité de l'exécuteur factice sinon).
    nom: str

    def lancer(
        self,
        reference: str,
        dossier_fonctionnalite: Path,
        parametres: dict[str, str],
        sur_metadonnees: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        """Amorce l'exécution de la Recipe ``reference`` dans le dossier de la
        fonctionnalité ; retourne un handle opaque suivi par :meth:`surveiller`.

        ``sur_metadonnees`` (D54/ADR-054) est appelé **immédiatement** après la
        création du processus avec les métadonnées §8.2 (``pid``, ``pgid``,
        ``goose_version``) : la fenêtre entre le lancement et la persistance dans
        ``runs/<run-id>.json`` est ainsi réduite au strict minimum."""
        ...

    def surveiller(self, handle: str) -> ResultatExecution:
        """Attend la terminaison (bornée par ``execution.max_duration_s``, C5 —
        E10.7 pour le réel) et retourne le résultat classé §8.1."""
        ...

    def arreter(self, handle: str) -> None:
        """Demande l'arrêt — terminaison assurée (escalade §8.5, E10.7 pour le réel ;
        chaque cran consigné aux journaux sans identité d'acteur, D16)."""
        ...
