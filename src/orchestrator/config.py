"""Chargement de la configuration applicative (`configuration/application.yaml`).

Les chemins relatifs déclarés dans le YAML sont résolués depuis la racine du
dépôt, afin que l'application se comporte de façon identique quel que soit le
répertoire courant de lancement.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from dataclasses import field as _dataclass_field
from enum import StrEnum
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from orchestrator.features.controles import CONTROLES_DETERMINISTES
from orchestrator.features.graph import (
    ARCS_PAR_DEFAUT,
    Arc,
    depuis_paires,
    motifs_graphe_inexecutable,
    motifs_validation_arcs,
)
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.features.recipes import motif_libelle, motif_nom_bundle
from orchestrator.models.project import ProjectId

#: Racine du dépôt (…/software-factory), déduite de l'emplacement de ce fichier.
REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_CONFIG_PATH = REPO_ROOT / "configuration" / "application.yaml"

#: Variable d'environnement désignant un fichier de configuration alternatif
#: (démonstrations isolées, déploiements) — prioritaire sur le chemin par défaut.
CONFIG_ENV_VAR = "SOFTWARE_FACTORY_CONFIG"


class ConfigurationError(RuntimeError):
    """Configuration ou emplacement de stockage inutilisable (jalon E8.3).

    Levée au démarrage de façon explicite : l'application ne bascule jamais
    silencieusement vers un répertoire de stockage inattendu.
    """


class ServerSettings(BaseModel):
    """Paramètres d'écoute du serveur HTTP (clés inconnues refusées, décision D7)."""

    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = 8000


class StorageSettings(BaseModel):
    """Emplacements sur le filesystem (source de vérité métier).

    Clés inconnues refusées (décision D7) : une frappe comme `storages:` doit bloquer
    le démarrage, jamais rediriger le stockage vers les valeurs par défaut.
    """

    model_config = ConfigDict(extra="forbid")

    projects_root: Path = Path("projects")
    #: Stock atelier de Recipes (D46/ADR-046) — version unique partagée par tous les
    #: projets ; chemin relatif ancré sur la racine du dépôt comme ``projects_root``.
    recipes_root: Path = Path("recipes")
    #: Racine des Memory Models par projet (E11-F09, conception §3.2/§4.4 —
    #: arbitrage propriétaire Q3 du 2026-12-29) : HORS dépôt git, les artefacts
    #: volumineux n'y sont jamais versionnés ; chemin relatif ancré sur la racine
    #: du dépôt comme ``projects_root`` (défaut : sibling du dépôt).
    memories_root: Path = Path("../software-factory-memoires")


class LoggingSettings(BaseModel):
    """Réglages de journalisation (clés inconnues refusées, décision D7)."""

    model_config = ConfigDict(extra="forbid")

    level: str = "INFO"
    #: Racine du journal global fabrique (D46/ADR-046) — héberge
    #: ``config-changes.jsonl`` ; chemin relatif ancré sur la racine du dépôt.
    root: Path = Path("logs")


# ---------------------------------------------------------------------------
# Software Factory V2 (E10) — section `factory:` (décisions D39 → D44,
# conception technique validée le 2026-12-21). Extension additive : la V1
# continue de tourner sans cette section (valeurs par défaut complètes).
# ---------------------------------------------------------------------------


class ModeValidation(StrEnum):
    """Modes de validation par type de tâche (§7.2, décision D30)."""

    HUMAIN = "humain"
    AUTOMATIQUE = "automatique"
    MIXTE = "mixte"


#: Matrice des modes par défaut (§7.2, ancrée par le §7.4 pour ``delivery``) :
#: les pauses humaines se concentrent là où siège le jugement ; l'automatisme
#: prévaut là où des contrôles mécaniques suffisent.
MODES_PAR_DEFAUT: dict[Position, ModeValidation] = {
    Position.ANALYSIS: ModeValidation.HUMAIN,
    Position.SPECIFICATIONS: ModeValidation.HUMAIN,
    Position.ARCHITECTURE: ModeValidation.HUMAIN,
    Position.DEVELOPMENT: ModeValidation.AUTOMATIQUE,
    Position.TEST: ModeValidation.MIXTE,
    Position.CORRECTION: ModeValidation.AUTOMATIQUE,
    Position.DELIVERY: ModeValidation.HUMAIN,  # ancre §7.4 — jamais supprimée (§7.1)
}


def _motifs_transitions(pairs: list[tuple[Position, Position]]) -> list[str]:
    """Valide des paires d'arcs contre les interdictions du §3.6 (D44)."""
    return motifs_validation_arcs(depuis_paires(pairs))


class ReglesValidation(BaseModel):
    """Règles de validation d'une étape (§7.1, D30/D51).

    ``mode`` : absent → matrice par défaut du §7.2 ; ``controles`` : identifiants du
    catalogue fermé des contrôles déterministes exécutables (``features/controles.py``) ;
    ``appreciations`` : dimensions d'appréciation humaine (verdict toujours
    ``requires_human``). Contenu exhaustif = travail de configuration du propriétaire
    (D44 point 9), la Software Factory ne le complète jamais silencieusement : dès que
    ``controles`` ou ``appreciations`` est fourni, **tout** le bloc configuré prime (le
    champ omis vaut liste vide). Critères et modes sont épinglés à chaque lancement
    (D30/D50). La clé historique ``criteres`` (chaînes libres ambiguës) est refusée
    avec un message explicite (D51/ADR-051).
    """

    model_config = ConfigDict(extra="forbid")

    mode: ModeValidation | None = Field(default=None)
    controles: list[str] | None = Field(default=None, max_length=200)
    appreciations: list[str] | None = Field(default=None, max_length=200)

    @model_validator(mode="before")
    @classmethod
    def _refuser_ancienne_cle(cls, donnees: object) -> object:
        if isinstance(donnees, dict) and "criteres" in donnees:
            raise ValueError(
                "clé « criteres » remplacée par « controles » (identifiants du catalogue "
                "fermé) et « appreciations » (dimensions humaines) — D51/ADR-051"
            )
        return donnees


def _moteurs_supplementaires_connus() -> frozenset[str]:
    """Moteurs de contrôle hors catalogue E10 — import paresseux pour éviter le cycle
    ``config`` ↔ ``pilote.qualite`` (qui importe déjà ``config``). Ces identifiants
    (E11-F05/ADR-067) sont applicables à toutes les étapes d'exécution ; leur évaluation
    contextuelle relève du référentiel qualité, pas du catalogue §7.1."""
    from orchestrator.pilote.qualite import MOTEURS_CONNUES

    return MOTEURS_CONNUES - frozenset(CONTROLES_DETERMINISTES)


def _motifs_checklist(validation: dict[Position, ReglesValidation]) -> list[str]:
    """Valide les checklists configurées (§7.1/D51) — identifiants du catalogue fermé,
    applicabilité à l'étape clé, cohérence avec le mode effectif, non-vacuité."""
    motifs: list[str] = []
    for etape, regles in validation.items():
        if etape not in ETAPES_EXECUTION:
            motifs.append(
                "validation configurée hors étapes d'exécution : " + str(etape)
            )
            continue
        if regles.controles is None and regles.appreciations is None:
            continue  # squelette par défaut — rien de configuré pour cette étape
        controles = list(regles.controles or [])
        appreciations = list(regles.appreciations or [])
        if not controles and not appreciations:
            motifs.append(
                f"checklist de validation vide pour « {etape.value} » "
                "(au moins un contrôle ou une appréciation, ou hériter du squelette — D51)"
            )
        if len(set(controles)) != len(controles):
            motifs.append(f"contrôles en double pour « {etape.value} » (D51)")
        for nom in controles:
            controle = CONTROLES_DETERMINISTES.get(nom)
            moteur_contextuel = nom in _moteurs_supplementaires_connus()
            if controle is None and not moteur_contextuel:
                motifs.append(
                    f"contrôle « {nom} » inconnu du catalogue pour « {etape.value} » "
                    "(§7.1, D51)"
                )
            elif controle is not None and etape not in controle.etapes_applicables:
                motifs.append(
                    f"contrôle « {nom} » non applicable à l'étape « {etape.value} » (D51)"
                )
            # Moteur contextuel E11 (empreinte_recipe_verifiee) : son applicabilité est
            # portée par le référentiel qualité (étapes du socle), pas par le catalogue
            # déterministe — aucune vérification d'étape ici (E11-F05/ARB-03).
        if len(set(appreciations)) != len(appreciations):
            motifs.append(f"appréciations en double pour « {etape.value} » (D51)")
        for libelle in appreciations:
            if not libelle.strip():
                motifs.append(f"appréciation vide pour « {etape.value} » (D51)")
        mode_effectif = (
            regles.mode if regles.mode is not None else MODES_PAR_DEFAUT[etape]
        )
        if mode_effectif is ModeValidation.AUTOMATIQUE and appreciations:
            motifs.append(
                f"appréciations incompatibles avec le mode automatique pour "
                f"« {etape.value} » — aucune porte humaine ne peut les recueillir (§7.2, D51)"
            )
    return motifs


def _motif_ancre_delivery(validation: dict[Position, ReglesValidation]) -> str | None:
    """Ancre §7.4 (D30) — la validation humaine obligatoire de ``delivery`` n'est
    jamais supprimée par surcharge : le mode « automatique » ne peut s'y substituer.
    Le mode mixte reste admis (contrôles automatiques puis approbation humaine —
    la validation finale demeure humaine, §7.4)."""
    regles = validation.get(Position.DELIVERY)
    if (
        regles is not None
        and regles.mode is not None
        and regles.mode is ModeValidation.AUTOMATIQUE
    ):
        return (
            "Ancre §7.4 (D30) : la validation de delivery reste obligatoirement "
            "humaine — mode « automatique » interdit (mixte admis : contrôles "
            "automatiques puis approbation humaine)."
        )
    return None


class WorkflowGlobal(BaseModel):
    """Défauts globaux du workflow (§3.4) — surchargeables par projet (D44).

    L'activation porte sur les sept étapes d'exécution ; ``backlog`` et ``ready``
    sont des positions d'entrée structurelles, hors activation (D44). Les arcs
    interdits (§3.6) bloquent le démarrage — défense en profondeur, doctrine D7.
    """

    model_config = ConfigDict(extra="forbid")

    enabled_steps: list[Position] = Field(default_factory=lambda: list(ETAPES_EXECUTION))
    transitions: list[tuple[Position, Position]] | None = Field(default=None)
    recipes: dict[Position, str] = Field(default_factory=dict)
    validation: dict[Position, ReglesValidation] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _valider_etapes_et_arcs(self) -> WorkflowGlobal:
        actives = set(self.enabled_steps)
        if len(actives) != len(self.enabled_steps):
            raise ValueError("Étapes activées en double dans la configuration.")
        hors_execution = sorted(actives.difference(ETAPES_EXECUTION))
        if hors_execution:
            noms = ", ".join(str(p) for p in hors_execution)
            raise ValueError(
                "Étapes activées hors du périmètre d'activation (sept étapes "
                f"d'exécution uniquement, D44) : {noms}."
            )
        if self.transitions is not None:
            motifs = _motifs_transitions(self.transitions)
            if motifs:
                raise ValueError("Transitions interdites (§3.6) : " + " ; ".join(motifs))
        motif = _motif_ancre_delivery(self.validation)
        if motif is not None:
            raise ValueError(motif)
        motifs_checklist = _motifs_checklist(self.validation)
        if motifs_checklist:
            raise ValueError(
                "Checklist de validation invalide (§7.1, D51) : " + " ; ".join(motifs_checklist)
            )
        return self


class ExecutionReglages(BaseModel):
    """Bornes d'exécution (C5, décisions D43/D44) — valeurs provisoires.

    Calées sur les observations du spike G2 (règle D36 point 7) ; toute révision
    passera par un ADR technique — jamais par une modification silencieuse ici.
    """

    model_config = ConfigDict(extra="forbid")

    #: Moteur d'exécution (D38) — « factice » déterministe (Tier 1 CI, défaut),
    #: « goose » réel : cycle de vie complet, porte G2 levée (E10.7).
    moteur: Literal["factice", "goose"] = "factice"

    #: Borne de durée par lancement (§8.5) — au-delà : erreur technique (D25).
    max_duration_s: int = Field(default=7_200, ge=1)
    #: Délai entre signal gracieux et terminaison forcée (escalade §8.5).
    grace_period_s: int = Field(default=60, ge=0)
    #: Plafond global de parallélisme (§12/D44 pt 7) — appliqué **côté lanceur** (avis
    #: G6, `docs/rapport-spike-g6.md`) : comptage filesystem dérivé des workflows
    #: ouverts, élections reportées silencieusement à saturation. Valeur provisoire —
    #: calibrage sous charge Goose réelle à la recette Tier 3 (E10.11).
    max_concurrent_workflows: int = Field(default=4, ge=1)


class TemporalReglages(BaseModel):
    """Connexion au serveur Temporal (C1/D39) — serveur de dev local en recette."""

    model_config = ConfigDict(extra="forbid")

    address: str = "localhost:7233"
    namespace: str = "default"
    task_queue: str = "software-factory"


# ---------------------------------------------------------------------------
# E11 (pilotage opérationnel) — sections additives validées le 2026-12-28
# (arbitrages E11-ARB-01…12, ADR-065 à ADR-076). Doctrine D7 : clés inconnues
# refusées à tous les étages ; valeurs bornées ; aucun repli silencieux.
# ---------------------------------------------------------------------------


class InterfaceReglages(BaseModel):
    """E11-F08 / D05-D06 — actualisation de l'interface (ADR-065).

    Intervalle global unique pour toutes les vues E11, indépendant de l'intervalle
    de scan E10 (ADR-026 inchangé). Les bornes [2..300] empêchent tout polling
    abusif comme tout rafraîchissement inutilisablement lent.
    """

    model_config = ConfigDict(extra="forbid")

    intervalle_actualisation_s: int = Field(default=10, ge=2, le=300)


class ConservationReglages(BaseModel):
    """E11-F08 / D12 — conservation des logs techniques (ADR-066).

    Purge seule, planifiée paresseusement (démarrage puis au plus 1×/heure à la
    lecture). La purge ne touche jamais l'historique métier, les suivis de runs,
    les instantanés qualité ni les preuves durables. Paramètres sensibles (D29).
    """

    model_config = ConfigDict(extra="forbid")

    jours_conservation_logs: int = Field(default=30, ge=1, le=3650)
    purge_a_la_lecture: bool = True


class QualiteReglages(BaseModel):
    """E11-F08 / D13-D16 — pointeur du socle qualité commun (ADR-067).

    Le socle vit dans son propre fichier YAML à schéma strict, empreinté
    indépendamment d'``application.yaml`` (l'instantané d'étape embarque sa
    version/empreinte — D16). Chemin relatif ancré sur la racine du dépôt (même
    doctrine que ``storage:``). Paramètre sensible (D29).
    """

    model_config = ConfigDict(extra="forbid")

    fichier_socle: Path = Path("configuration/qualite-commune.yaml")


class DiagnosticReglages(BaseModel):
    """E11-F08 / D21-D24 — paramètres de diagnostic (ADR-071). Sensibles (D29)."""

    model_config = ConfigDict(extra="forbid")

    #: Délai maximum (secondes) des sondes de connexion Temporal.
    delai_sonde_temporal_s: int = Field(default=3, ge=1, le=30)
    #: Tolérance (nombre de runs) aux écarts workflows ouverts ↔ runs ouverts.
    tolerance_ecarts_orchestration: int = Field(default=0, ge=0, le=100)


class AlertesReglages(BaseModel):
    """E11-F03 / D09 — regroupement des alertes (ADR-069). Paramètre ordinaire."""

    model_config = ConfigDict(extra="forbid")

    #: Fenêtre pendant laquelle une alerte active absorbe ses récurrences.
    fenetre_regroupement_s: int = Field(default=3600, ge=60, le=86400)


class AffichageReglages(BaseModel):
    """E11-F08 / D33 + ARB-10 — préférences d'affichage (ADR-074). Ordinaires."""

    model_config = ConfigDict(extra="forbid")

    #: Éléments par page des listes paginées côté serveur.
    elements_par_page: int = Field(default=50, ge=10, le=200)
    #: Lignes de logs techniques affichées par défaut (navigation par plages).
    lignes_logs_affichees: int = Field(default=200, ge=20, le=2000)


class SurchargesProjet(BaseModel):
    """Surcharges par projet (§3.4, D44) — héritage dynamique du global.

    ``enabled_steps`` et ``transitions`` se remplacent entièrement quand elles sont
    surchargées ; ``recipes`` et ``validation`` fusionnent clé par clé (la propriété
    non surchargée hérite — §3.4). Les bornes d'exécution C5 sont surchargeables
    par projet (ADR-043). Les « règles de reprise » ne sont PAS surchargeables :
    la table du §8.4 (D19) est un invariant code — arbitrage O2, D44 point 3.
    """

    model_config = ConfigDict(extra="forbid")

    enabled_steps: list[Position] | None = Field(default=None)
    transitions: list[tuple[Position, Position]] | None = Field(default=None)
    recipes: dict[Position, str] | None = Field(default=None)
    validation: dict[Position, ReglesValidation] | None = Field(default=None)
    max_duration_s: int | None = Field(default=None, ge=1)
    grace_period_s: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _valider(self) -> SurchargesProjet:
        if self.enabled_steps is not None:
            actives = set(self.enabled_steps)
            if len(actives) != len(self.enabled_steps):
                raise ValueError("Étapes activées en double dans les surcharges projet.")
            hors_execution = sorted(actives.difference(ETAPES_EXECUTION))
            if hors_execution:
                noms = ", ".join(str(p) for p in hors_execution)
                raise ValueError(
                    "Étapes activées hors du périmètre d'activation (D44) : " + noms
                )
        if self.transitions is not None:
            motifs = _motifs_transitions(self.transitions)
            if motifs:
                raise ValueError("Transitions interdites (§3.6) : " + " ; ".join(motifs))
        if self.validation is not None:
            hors = sorted(set(self.validation).difference(ETAPES_EXECUTION))
            if hors:
                raise ValueError(
                    "Validation configurée pour des positions hors étapes d'exécution : "
                    + ", ".join(str(p) for p in hors)
                )
            motif = _motif_ancre_delivery(self.validation)
            if motif is not None:
                raise ValueError(motif)  # ancre §7.4 (D30) — jamais supprimée par surcharge
            motifs_checklist = _motifs_checklist(self.validation)
            if motifs_checklist:
                raise ValueError(
                    "Checklist de validation invalide (§7.1, D51) : "
                    + " ; ".join(motifs_checklist)
                )
        return self


class ProjetInscrit(BaseModel):
    """Entrée du registre de projets (D44) — racine + surcharges optionnelles.

    L'usine connaît ses projets par registre, jamais par parcours du dossier parent
    (D33). Aucun fichier n'est créé à la racine d'un projet géré : le registre vit
    dans la configuration applicative.
    """

    model_config = ConfigDict(extra="forbid")

    root: Path
    surcharges: SurchargesProjet | None = Field(default=None)


class FactorySettings(BaseModel):
    """Section V2 ``factory:`` de la configuration applicative (D39 → D44).

    Clés inconnues refusées à tous les étages (doctrine D7) : une frappe comme
    ``factory:scan_intervall_s`` doit bloquer le démarrage, jamais être ignorée.
    """

    model_config = ConfigDict(extra="forbid")

    #: Intervalle de scan (§10, D26) : plancher 5 s, aucune borne haute imposée.
    scan_interval_s: int = Field(default=60, ge=5)
    temporal: TemporalReglages = Field(default_factory=TemporalReglages)
    execution: ExecutionReglages = Field(default_factory=ExecutionReglages)
    # --- E11 (pilotage opérationnel) — additif ; absence = défauts complets -------
    interface: InterfaceReglages = Field(default_factory=InterfaceReglages)
    conservation: ConservationReglages = Field(default_factory=ConservationReglages)
    qualite: QualiteReglages = Field(default_factory=QualiteReglages)
    diagnostic: DiagnosticReglages = Field(default_factory=DiagnosticReglages)
    alertes: AlertesReglages = Field(default_factory=AlertesReglages)
    affichage: AffichageReglages = Field(default_factory=AffichageReglages)
    workflow: WorkflowGlobal = Field(default_factory=WorkflowGlobal)
    #: Registre de projets (D44) — clés = identifiants slug du projet.
    projets: dict[ProjectId, ProjetInscrit] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _valider_recettes_et_ancrer_racines(self) -> FactorySettings:
        if not self.qualite.fichier_socle.is_absolute():
            # E11/ADR-067 — ancrage sur la racine du dépôt, même doctrine que
            # `storage:` et le registre de projets (jamais le répertoire courant).
            self.qualite.fichier_socle = (REPO_ROOT / self.qualite.fichier_socle).resolve()
        for position, reference in self.workflow.recipes.items():
            motifs = _motifs_reference_recipe(position, reference)
            if motifs:
                raise ValueError(" ; ".join(motifs))
        for slug, projet in self.projets.items():
            if projet.surcharges is not None:
                for position, reference in (projet.surcharges.recipes or {}).items():
                    motifs = _motifs_reference_recipe(position, reference)
                    if motifs:
                        raise ValueError(f"Projet {slug!r} : " + " ; ".join(motifs))
            if not projet.root.is_absolute():
                # Ancrage sur la racine du dépôt — même doctrine que `storage:` en V1.
                projet.root = (REPO_ROOT / projet.root).resolve()
        # D48/ADR-048 — invariants d'un graphe exécutable, validés sur le workflow
        # **résolu** (défauts seuls, puis chaque projet avec ses surcharges : une
        # surcharge partielle ne peut être jugée seule, elle hérite de l'autre niveau).
        self._valider_graphes_executables()
        return self

    def _valider_graphes_executables(self) -> None:
        """Refuse au chargement (doctrine D7) tout graphe non exécutable (D48/ADR-048).

        Le motif d'erreur nomme le niveau fautif (défauts globaux ou projet) et joint
        tous les motifs du graphe effectif — aucune configuration non exécutable n'est
        découverte à l'exécution.
        """
        # Slug sentinelle impossible dans le registre (ProjectId : minuscules/chiffres/
        # tirets) — résolution des seuls défauts globaux.
        niveaux = [("défauts globaux", resoudre_workflow(self, "__defauts__"))] + [
            (f"projet « {slug} »", resoudre_workflow(self, str(slug)))
            for slug in self.projets
        ]
        for libelle, resolu in niveaux:
            motifs = motifs_graphe_inexecutable(resolu.etapes_activees, resolu.arcs)
            if motifs:
                raise ValueError(
                    f"Graphe de transition non exécutable ({libelle}) : " + " ; ".join(motifs)
                )


def _motifs_reference_recipe(position: Position, reference: str) -> list[str]:
    """Valide une référence ``bundle@libellé`` (sélection §6.1, agencement D42)."""
    motifs: list[str] = []
    if position not in ETAPES_EXECUTION:
        motifs.append(
            f"Recipe configurée pour « {position} » hors étapes d'exécution (D42)."
        )
    bundle, separateur, libelle = reference.partition("@")
    if not separateur:
        motifs.append(
            f"Recipe « {reference} » : format attendu <bundle>@<libellé> (D42)."
        )
    else:
        motif_bundle = motif_nom_bundle(bundle)
        if motif_bundle is not None:
            motifs.append(f"Recipe « {reference} » : bundle — {motif_bundle}.")
        motif_version = motif_libelle(libelle)
        if motif_version is not None:
            motifs.append(f"Recipe « {reference} » : libellé — {motif_version}.")
    return motifs


@dataclass(frozen=True)
class WorkflowResolu:
    """Workflow effectif d'un projet — fusion globale + surcharges (§3.4, D44).

    Sémantique d'héritage dynamique : ``enabled_steps`` et ``transitions`` se
    remplacent entièrement quand la surcharge les porte ; ``recipes``, modes de
    validation et checklists fusionnent clé par clé (projet > global > matrice par défaut
    §7.2) ; contenu des critères = configuration (§7.1/D44 pt 9 — la SF ne complète
    jamais silencieusement).
    """

    etapes_activees: frozenset[Position]
    arcs: tuple[Arc, ...] = _dataclass_field(default=ARCS_PAR_DEFAUT)
    recipes: dict[Position, str] = _dataclass_field(default_factory=dict)
    modes: dict[Position, ModeValidation] = _dataclass_field(default_factory=dict)
    controles: dict[Position, list[str]] = _dataclass_field(default_factory=dict)
    appreciations: dict[Position, list[str]] = _dataclass_field(default_factory=dict)


def resoudre_workflow(reglages: FactorySettings, slug_projet: str) -> WorkflowResolu:
    """Résout le workflow effectif d'un projet inscrit au registre (D44).

    Un projet absent du registre reçoit les défauts globaux sans surcharge. La
    résolution est pure : elle ne touche ni le filesystem ni Temporal ; les jalons
    E10.4/E10.5 la consomment à chaque tick et à chaque borne d'étape (§3.5/D20 —
    seule la dernière configuration effective s'applique).
    """
    projet = reglages.projets.get(slug_projet)  # type: ignore[arg-type]
    surcharges = projet.surcharges if projet is not None else None

    etapes = (
        frozenset(surcharges.enabled_steps)
        if surcharges is not None and surcharges.enabled_steps is not None
        else frozenset(reglages.workflow.enabled_steps)
    )

    pairs: list[tuple[Position, Position]] | None = None
    if surcharges is not None and surcharges.transitions is not None:
        pairs = surcharges.transitions  # remplacement intégral (§3.4)
    elif reglages.workflow.transitions is not None:
        pairs = reglages.workflow.transitions
    arcs = depuis_paires(pairs) if pairs is not None else ARCS_PAR_DEFAUT

    recipes = dict(reglages.workflow.recipes)
    validation_globale = reglages.workflow.validation
    if surcharges is not None:
        recipes.update(surcharges.recipes or {})  # fusion clé par clé (§3.4)
        validation_globale = {**validation_globale, **(surcharges.validation or {})}

    modes: dict[Position, ModeValidation] = {}
    controles: dict[Position, list[str]] = {}
    appreciations: dict[Position, list[str]] = {}
    for etape in ETAPES_EXECUTION:
        regles = validation_globale.get(etape)
        if regles is not None and regles.mode is not None:
            modes[etape] = regles.mode  # surcharge projet > global (§3.4)
        else:
            modes[etape] = MODES_PAR_DEFAUT[etape]  # matrice §7.2 (D30)
        if regles is not None and (
            regles.controles is not None or regles.appreciations is not None
        ):
            # Bloc de checklist configuré = configuration (§7.1/D44 pt 9) — le champ
            # omis vaut liste vide, jamais complété silencieusement ; absent → le
            # squelette s'applique (checklist_effective, D51).
            controles[etape] = list(regles.controles or [])
            appreciations[etape] = list(regles.appreciations or [])

    return WorkflowResolu(
        etapes_activees=etapes, arcs=tuple(arcs), recipes=recipes, modes=modes,
        controles=controles, appreciations=appreciations,
    )


def resoudre_bornes(reglages: FactorySettings, slug_projet: str) -> tuple[int, int]:
    """Bornes d'exécution C5 (§8.3/ADR-043) — résolution par héritage dynamique :
    la surcharge projet remplace la valeur globale clé par clé (§3.4), même motif que
    ``resoudre_workflow`` (câblage avis G6 — auparavant définies mais non consommées).

    Retourne ``(max_duration_s, grace_period_s)`` effectifs pour le projet ; un projet
    absent du registre reçoit les défauts globaux. Pure : ni filesystem, ni Temporal."""
    projet = reglages.projets.get(slug_projet)  # type: ignore[arg-type]
    surcharges = projet.surcharges if projet is not None else None
    return (
        reglages.execution.max_duration_s
        if surcharges is None or surcharges.max_duration_s is None
        else surcharges.max_duration_s,
        reglages.execution.grace_period_s
        if surcharges is None or surcharges.grace_period_s is None
        else surcharges.grace_period_s,
    )


class Settings(BaseModel):
    """Configuration complète de l'application (clés inconnues refusées,
    décision D7 — rigueur maximale, ala charte des entrées strictes V1).
    """

    model_config = ConfigDict(extra="forbid")

    storage: StorageSettings = Field(default_factory=StorageSettings)
    server: ServerSettings = Field(default_factory=ServerSettings)
    logging: LoggingSettings = Field(default_factory=LoggingSettings)
    #: Section Software Factory V2 (E10, décisions D39 → D44) — optionnelle :
    #: son absence vaut défauts complets, la V1 continue de tourner sans elle.
    factory: FactorySettings = Field(default_factory=FactorySettings)
    #: Chemin du fichier YAML d'où provient cette configuration (traçabilité).
    config_path: Path | None = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def _ancrer_chemins_sur_le_depot(self) -> Settings:
        """Ancle tout chemin relatif sur la racine du dépôt (jamais le CWD).

        Garantit un comportement identique quel que soit le répertoire courant
        de lancement, y compris pour des ``Settings`` construits à la main
        (tests, incorporation) — exigence E8.3.
        """
        root = self.storage.projects_root
        if not root.is_absolute():
            self.storage.projects_root = (REPO_ROOT / root).resolve()
        stock = self.storage.recipes_root
        if not stock.is_absolute():
            self.storage.recipes_root = (REPO_ROOT / stock).resolve()
        memoires = self.storage.memories_root
        if not memoires.is_absolute():
            self.storage.memories_root = (REPO_ROOT / memoires).resolve()
        journal = self.logging.root
        if not journal.is_absolute():
            self.logging.root = (REPO_ROOT / journal).resolve()
        return self


def load_settings(config_path: Path | None = None) -> Settings:
    """Charge et valide la configuration depuis un fichier YAML.

    Args:
        config_path: chemin alternatif ; par défaut ``configuration/application.yaml``
            à la racine du dépôt.

    Raises:
        FileNotFoundError: fichier de configuration absent.
        ValueError: contenu YAML invalide (pas une carte, types inattendu,
            clés inconnues — `pydantic.ValidationError` dérive de `ValueError`).
    """
    if config_path is None:
        depuis_lenvironnement = os.environ.get(CONFIG_ENV_VAR)
        if depuis_lenvironnement:
            config_path = Path(depuis_lenvironnement)
    path = (config_path or DEFAULT_CONFIG_PATH).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Fichier de configuration introuvable : {path}")

    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"La configuration doit être une carte YAML : {path}")

    # Le validateur de Settings ancble désormais les chemins relatifs
    # sur la racine du dépôt (E8.3) : plus de résolution dupliquée ici.
    settings = Settings.model_validate(raw)
    settings.config_path = path
    return settings
