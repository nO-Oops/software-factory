"""Référentiel qualité strict (E11-F05, ADR-067/ADR-068) — socle commun + ajouts projet.

Deux étages additifs, jamais substitués (:doc:`cahier E11 §4`, spec ``E11-F05``) :

- le **socle commun** ``configuration/qualite-commune.yaml`` — inventaire minimal
  arrêté par l'arbitrage E11-ARB-03 (ADOPTÉ), schéma strict (clés inconnues refusées,
  doctrine D7), empreinte SHA-256 calculée sur la forme canonique ; aucun écran ni
  route ne l'altère et un projet ne peut ni le retirer ni l'affaiblir (REC-016) :
  la fusion réinjecte systématiquement les entrées applicables du socle ;
- les **ajouts projet** — identifiants supplémentaires du catalogue fermé portés par
  la résolution E10 (``ReglesValidation.controles``, §3.4/D44) : strictement
  additifs, dédupliqués contre le socle, refusés bruyamment si leur moteur est
  inconnu (jamais de contrôle libre inventé — D51).

Au lancement d'une Recipe, ``instantaner()`` fige les contrôles applicables de
l'étape dans un :class:`InstantaneQualite` immuable, épinglé dans
``ContexteValidation`` (D50) puis dans ``runs/<run-id>.json`` : une modification du
référentiel pendant le run ne change ni le snapshot ni ses verdicts (REC-015) ; la
migration est douce — un contexte ancien (champ absent) conserve exactement le
comportement E10.

À la validation (``validate_step``), chaque entrée est évaluée par un moteur
propriétaire (jamais délégué à Goose — §7.1) produisant un :class:`VerdictCritere`
avec preuve ou motif explicite ; les états couvrent ``passed`` / ``failed`` /
``not_run`` / ``requires_human`` (≡ ``awaiting_human``, vocabulaire E10 conservé) /
``not_applicable`` (autorisé seulement si le contrôle le déclare — ARB-04 — avec
justification). La porte §9.5 interdit la progression quand un contrôle obligatoire
est en échec ou non exécuté, selon la politique d'échec classée **avant** lancement :
``correction_test`` suit le cycle E10 correction→test via le graphe effectif ;
``intervention_humaine`` et ``non_corrigeable_automatiquement`` imposent le blocage ;
``informatif`` est tracé sans jamais bloquer.

Ce module ne connaît ni Temporal ni FastAPI : il est consommé par ``workflows/``
(épinglage, borne de validation) et par ``web/`` (affichage honnête).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from orchestrator.config import load_settings
from orchestrator.features.controles import (
    CONTROLES_DETERMINISTES,
    VerdictCritere,
    evaluer_controle,
)
from orchestrator.features.positions import ETAPES_EXECUTION, Position

#: Moteur contextuel E11 autorisé par ARB-03 (revérification de l'empreinte épinglée
#: contre le stock atelier) — son évaluation exige le contexte du run, elle vit donc
#: ici plutôt que dans le catalogue fermé E10 (``features/controles.py``, D51).
MOTEUR_EMPREINTE_RECIPE = "empreinte_recipe_verifiee"

#: Identifiants de moteurs réputés connus au chargement du référentiel.
MOTEURS_CONNUES: frozenset[str] = frozenset(CONTROLES_DETERMINISTES) | {
    MOTEUR_EMPREINTE_RECIPE
}

PolitiqueEchec = Literal[
    "correction_test",
    "intervention_humaine",
    "non_corrigeable_automatiquement",
    "informatif",
]

#: Libellés français des politiques d'échec (classification fixée avant lancement,
#: spec E11-F05 §4) — affichés tels quels par l'interface.
POLITIQUES_LIBELLES: dict[str, str] = {
    "correction_test": "Corrigeable par le cycle correction→test (E10)",
    "intervention_humaine": "Nécessite une intervention humaine (blocage avec porte humaine)",
    "non_corrigeable_automatiquement": "Non corrigeable automatiquement (blocage)",
    "informatif": "Informatif — tracé, jamais bloquant",
}

#: Politiques imposant le blocage quel que soit le graphe effectif (§9.5).
_POLITIQUES_BLOQUANTES_HUMAINES = frozenset(
    {"intervention_humaine", "non_corrigeable_automatiquement"}
)


class QualiteError(Exception):
    """Erreur du référentiel qualité — toujours accompagnée d'un motif honnête."""


class ReferentielRefuseError(QualiteError):
    """Référentiel (ou ajout projet) refusé : schéma invalide, moteur inconnu,
    tentative d'affaiblissement du socle commun. Jamais de repli silencieux."""


class EntreeReferentiel(BaseModel):
    """Une entrée du socle commun — contrat de production strict (extra="forbid").

    Correspondance avec le modèle conceptuel ``03_referentiels/modele_controle_qualite.md``
    (proposition de conception, pas contrat) : ``id``←``id``, ``libelle``←``name``,
    ``etapes``←``stage``, ``obligatoire``←``mandatory``, ``politique_echec``←
    ``failure_policy``, ``not_applicable_autorise``←``applicability``. Le ``scope``
    n'est pas porté par le fichier (tout ce qui y figure est ``common`` par nature) ;
    ``kind`` reste implicitement ``deterministe`` — les validations humaines passent
    par le canal E10 des appréciations (verdict ``requires_human``, jamais Goose).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    libelle: str
    etapes: tuple[Position, ...]
    obligatoire: bool = True
    politique_echec: PolitiqueEchec = "correction_test"
    not_applicable_autorise: bool = False
    parametres: dict[str, Any] = {}

    @model_validator(mode="after")
    def _coherences(self) -> EntreeReferentiel:
        if not self.id.strip():
            raise ValueError("identifiant de contrôle vide.")
        if not self.libelle.strip():
            raise ValueError(f"contrôle « {self.id} » : définition (libellé) vide.")
        if not self.etapes:
            raise ValueError(f"contrôle « {self.id} » : aucune étape applicable.")
        hors_execution = sorted(e.value for e in self.etapes if e not in ETAPES_EXECUTION)
        if hors_execution:
            raise ValueError(
                f"contrôle « {self.id} » : étapes hors étapes d'exécution : "
                + ", ".join(hors_execution)
            )
        if self.id not in MOTEURS_CONNUES:
            raise ValueError(
                f"contrôle « {self.id} » : moteur inconnu du catalogue fermé (D51) "
                "ni du moteur contextuel E11 (ARB-03) — aucun contrôle libre inventé."
            )
        return self


class SocleQualite(BaseModel):
    """Socle commun chargé et validé — empreinte portée separée du contenu déclaré
    (forme canonique : robuste aux reformattages et commentaires du YAML)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int
    controles: tuple[EntreeReferentiel, ...]
    empreinte: str  # sha256:<hex> de la forme canonique
    chemin: Path | None = None

    def aplicables_a(self, etape: Position) -> tuple[EntreeReferentiel, ...]:
        return tuple(e for e in self.controles if etape in e.etapes)


class EntreeInstantanee(BaseModel):
    """Contrôle tel qu'il a été **figé au lancement** (spec E11-F05 §4, REC-015).

    ``origine`` distingue le socle commun des ajouts projet à hauteur de verdict ;
    les autres champs reprennent ceux de l'entrée déclarée — caractère obligatoire,
    politique d'échec et autorisation de « sans objet » sont congelés avec elle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    libelle: str
    origine: Literal["socle_commun", "ajout_projet"]
    obligatoire: bool
    politique_echec: PolitiqueEchec
    not_applicable_autorise: bool


class InstantaneQualite(BaseModel):
    """Instantané immuable des contrôles d'une étape, épinglé au début du run
    (D50) — transporté par le workflow, persisté dans ``runs/<run-id>.json`` et
    consommé tel quel par ``validate_step``. Une évolution du référentiel pendant
    le run n'a aucun effet sur cet instantané (REC-015)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    etape: Position
    empreinte_socle: str  # sha256 de la forme canonique du socle au lancement
    entrees: tuple[EntreeInstantanee, ...]


def empreinte_canonique(version: int, controles: Sequence[BaseModel]) -> str:
    """SHA-256 de la forme canonique (JSON trié, sans espaces) — stable face aux
    reformattages, commentaires et ordres de clés du fichier YAML."""
    corps = {
        "version": version,
        "controles": [c.model_dump(mode="json") for c in controles],
    }
    canonique = json.dumps(corps, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(canonique.encode("utf-8")).hexdigest()


def chemin_socle_defaut() -> Path:
    """Chemin du socle commun résolu depuis la configuration effective
    (``factory.qualite.fichier_socle``, ancré sur le dépôt — ADR-067)."""
    return load_settings().factory.qualite.fichier_socle


def charger_socle(chemin: Path | None = None) -> SocleQualite:
    """Charge et valide strictement le socle commun.

    Toute défaillance (fichier absent, YAML invalide, clé inconnue, moteur inconnu,
    doublon, étape hors execution) lève :class:`ReferentielRefuseError` avec la
    liste complète des motifs — **jamais** de socle vide ni de repli silencieux
    (contrainte d'intégration E11 : une erreur de lecture n'est jamais traitée
    comme « sain » ou « vide»).
    """
    cible = chemin if chemin is not None else chemin_socle_defaut()
    try:
        brut = yaml.safe_load(cible.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ReferentielRefuseError(
            f"socle qualité introuvable ({cible}) — le référentiel commun est "
            "obligatoire (E11-F05) ; aucun repli silencieux."
        ) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ReferentielRefuseError(
            f"socle qualité illisible ({cible}) : {type(exc).__name__}"
        ) from exc
    if not isinstance(brut, dict):
        raise ReferentielRefuseError(
            f"socle qualité ({cible}) : structure attendue (mapping racine), obtenue : "
            f"{type(brut).__name__}."
        )
    try:
        version = brut["version"]
        lignes = brut["controles"]
        if not isinstance(version, int) or isinstance(version, bool):
            raise ValueError("'version' doit être un entier.")
        if not isinstance(lignes, list) or not lignes:
            raise ValueError("'controles' doit être une liste non vide.")
        entrees = tuple(EntreeReferentiel.model_validate(ligne) for ligne in lignes)
    except KeyError as exc:
        raise ReferentielRefuseError(
            f"socle qualité ({cible}) : champ requis manquant {exc}."
        ) from exc
    except (TypeError, ValueError, ValidationError) as exc:
        raise ReferentielRefuseError(
            f"socle qualité ({cible}) refusé : {_motif_pydantic_ou_valueerror(exc)}"
        ) from exc
    ids = [e.id for e in entrees]
    doublons = sorted({i for i in ids if ids.count(i) > 1})
    if doublons:
        raise ReferentielRefuseError(
            f"socle qualité ({cible}) : identifiants en double : {', '.join(doublons)}."
        )
    return SocleQualite(
        version=version,
        controles=entrees,
        empreinte=empreinte_canonique(version, entrees),
        chemin=cible,
    )


def _motif_pydantic_ou_valueerror(exc: object) -> str:
    if isinstance(exc, ValidationError):
        premier = exc.errors()[0]
        local = ".".join(str(part) for part in premier.get("loc", ())) or "racine"
        return f"{local} : {premier.get('msg', 'invalide')}"
    return str(exc)


def instantaner(
    etape: Position,
    socle: SocleQualite,
    controles_effectifs: Sequence[str] | None,
) -> InstantaneQualite:
    """Fige au lancement les contrôles applicables de ``etape`` (spec E11-F05 §4).

    Fusion strictement additive : les entrées du socle applicables à l'étape sont
    **toujours** présentes (REC-016 — un projet ne peut ni retirer ni affaiblir le
    socle, même en configurant une checklist réduite) ; les identifiants projet
    supplémentaires s'y ajoutent avec l'origine ``ajout_projet``. Un identifiant
    projet déjà couvert par le socle est dédupliqué (l'entrée du socle prime). Un
    identifiant projet sans moteur connu est refusé bruyamment (doctrine D7 —
    jamais de contrôle libre inventé, D51).
    """
    du_socle = socle.aplicables_a(etape)
    ids_socle = {e.id for e in du_socle}
    entrees: list[EntreeInstantanee] = [
        EntreeInstantanee(
            id=e.id,
            libelle=e.libelle,
            origine="socle_commun",
            obligatoire=e.obligatoire,
            politique_echec=e.politique_echec,
            not_applicable_autorise=e.not_applicable_autorise,
        )
        for e in du_socle
    ]
    for identifiant in controles_effectifs or ():
        if identifiant in ids_socle:
            continue  # déduplication — le socle prime (additivité seule)
        if identifiant not in MOTEURS_CONNUES:
            raise ReferentielRefuseError(
                f"ajout projet refusé pour « {etape.value} » : contrôle « {identifiant} » "
                "sans moteur connu du catalogue fermé (D51) ni du moteur contextuel E11 "
                "(ARB-03) — aucun contrôle libre inventé."
            )
        moteur = CONTROLES_DETERMINISTES.get(identifiant)
        entrees.append(
            EntreeInstantanee(
                id=identifiant,
                libelle=moteur.libelle if moteur is not None else identifiant,
                origine="ajout_projet",
                # Posture stricte par défaut : un ajout projet est contraignant
                # (classification corrigeable par le cycle E10) — l'assouplissement
                # revient au propriétaire via le socle ou la configuration.
                obligatoire=True,
                politique_echec="correction_test",
                not_applicable_autorise=False,
            )
        )
    return InstantaneQualite(
        etape=etape,
        empreinte_socle=socle.empreinte,
        entrees=tuple(entrees),
    )


@dataclass(frozen=True)
class PorteeProgression:
    """Résultat de la porte §9.5 sur les verdicts d'un instantané.

    - ``bloquant`` : au moins un contrôle **obligatoire** en échec ou non exécuté
      avec une politique autre qu'``informatif`` — la progression est interdite ;
    - ``imposer_blocage_humain`` : parmi les échecs bloquants, au moins un relève
      d'``intervention_humaine`` ou de ``non_corrigeable_automatiquement`` — le
      routage par graphe effectif (cycle correction→test) est court-circuité vers
      ``blocked`` ;
    - ``motifs_bloquants`` / ``informatifs`` : traces honnêtes (journal, interface).
    """

    bloquant: bool
    imposer_blocage_humain: bool
    motifs_bloquants: tuple[str, ...]
    informatifs: tuple[str, ...]


def porte_progression(
    verdicts: Sequence[VerdictCritere], instantane: InstantaneQualite
) -> PorteeProgression:
    """Applique la porte §9.5 : obligatoire + (échec OU non exécuté) + politique
    non informative ⇒ progression interdite. Les appréciations humaines (canal E10)
    ne sont pas évaluées ici — leur collecte relève des modes humain/mixte (§7.2)."""
    par_id = {e.id: e for e in instantane.entrees}
    motifs: list[str] = []
    informatifs: list[str] = []
    humain = False
    for verdict in verdicts:
        if verdict.nature != "controle":
            continue
        entree = par_id.get(verdict.id)
        obligatoire = entree.obligatoire if entree is not None else True
        politique = entree.politique_echec if entree is not None else "correction_test"
        if verdict.verdict in ("failed", "not_run") and obligatoire:
            trace = f"{verdict.id} — {verdict.motif or verdict.verdict}"
            if politique == "informatif":
                informatifs.append(trace + " (informatif — non bloquant)")
                continue
            motifs.append(trace)
            if politique in _POLITIQUES_BLOQUANTES_HUMAINES:
                humain = True
        elif verdict.verdict == "not_run":
            informatifs.append(f"{verdict.id} — non exécuté (non obligatoire) : tracé")
    return PorteeProgression(
        bloquant=bool(motifs),
        imposer_blocage_humain=humain,
        motifs_bloquants=tuple(motifs),
        informatifs=tuple(informatifs),
    )


def _verifier_empreinte_recipe(
    entree: EntreeInstantanee, recipe_reference: str, empreinte_epinglee: str | None
) -> VerdictCritere:
    """Moteur contextuel ARB-03 : revérifie l'empreinte SHA-256 épinglée au lancement
    contre le stock atelier courant (write-once D46 — toute divergence signale une
    altération depuis l'épinglage). Imports paresseux : ce moteur est le seul à
    dépendre de la résolution de Recipes (``executors/``)."""
    from orchestrator.executors.contrat import ErreurExecution
    from orchestrator.executors.goose import resoudre_reference

    libelle = entree.libelle
    if empreinte_epinglee is None:
        return VerdictCritere(
            id=entree.id,
            nature="controle",
            libelle=libelle,
            verdict="not_run",
            motif=(
                "empreinte épinglée indisponible au lancement (best effort D50) — "
                "comparaison impossible ; fait honnêtement consigné, jamais supposé bon"
            ),
        )
    racine_recettes = load_settings().storage.recipes_root
    try:
        _, empreinte_courante = resoudre_reference(recipe_reference, racine_recettes)
    except ErreurExecution as exc:
        return VerdictCritere(
            id=entree.id,
            nature="controle",
            libelle=libelle,
            verdict="failed",
            motif=(
                f"Recipe « {recipe_reference} » irrésoluble dans le stock atelier "
                f"(altération ou disparition depuis l'épinglage — D46) : {exc}"
            ),
        )
    if empreinte_courante == empreinte_epinglee:
        return VerdictCritere(
            id=entree.id,
            nature="controle",
            libelle=libelle,
            verdict="passed",
            preuve={
                "reference": recipe_reference,
                "empreinte_epinglee": empreinte_epinglee,
                "empreinte_stock": empreinte_courante,
            },
        )
    return VerdictCritere(
        id=entree.id,
        nature="controle",
        libelle=libelle,
        verdict="failed",
        motif=(
            f"divergence d'empreinte pour « {recipe_reference} » : épinglée "
            f"{empreinte_epinglee} ≠ stock {empreinte_courante} — altération possible "
            "du stock depuis l'épinglage (write-once D46)"
        ),
    )


def evaluer_instantane(
    instantane: InstantaneQualite,
    dossier: Path,
    *,
    recipe_reference: str,
    empreinte_recipe: str | None,
) -> list[VerdictCritere]:
    """Évalue les entrées FIGÉES de l'instantané — un verdict par contrôle, preuve ou
    motif explicite (spec E11-F05 §4/§5.7). Les moteurs restent propriétaires (jamais
    délégués à Goose — §7.1) ; un moteur absent du catalogue produit ``not_run``
    motivé (jamais un ``passed`` par défaut) ; une exception d'évaluation devient un
    ``failed`` motivé (défense E10 conservée)."""
    verdicts: list[VerdictCritere] = []
    for entree in instantane.entrees:
        try:
            if entree.id == MOTEUR_EMPREINTE_RECIPE:
                verdict = _verifier_empreinte_recipe(
                    entree, recipe_reference, empreinte_recipe
                )
            elif entree.id in CONTROLES_DETERMINISTES:
                verdict = evaluer_controle(entree.id, dossier)
                verdict = _normaliser_sans_objet(entree, verdict)
            else:
                verdict = VerdictCritere(
                    id=entree.id,
                    nature="controle",
                    libelle=entree.libelle,
                    verdict="not_run",
                    motif=(
                        "moteur d'évaluation absent du catalogue fermé (D51) — "
                        "contrôle figé au lancement mais non exécutable : non exécuté, "
                        "jamais supposé réussi"
                    ),
                )
        except Exception as exc:  # défense : un contrôle ne fait jamais planter la borne
            verdict = VerdictCritere(
                id=entree.id,
                nature="controle",
                libelle=entree.libelle,
                verdict="failed",
                motif=f"évaluation impossible ({type(exc).__name__})",
            )
        verdicts.append(verdict)
    return verdicts


def _normaliser_sans_objet(
    entree: EntreeInstantanee, verdict: VerdictCritere
) -> VerdictCritere:
    """ARB-04 : « sans objet » n'existe que si le contrôle le déclare ET qu'une
    justification accompagne le verdict ; sinon conversion honnête en échec motivé
    (jamais de blanchiment silencieux d'un contrôle obligatoire)."""
    if verdict.verdict != "not_applicable":
        return verdict
    if entree.not_applicable_autorise and (verdict.justification or "").strip():
        return verdict
    raison = (
        "« sans objet » non autorisé par ce contrôle (ARB-04/E11-F05)"
        if not entree.not_applicable_autorise
        else "« sans objet » prononcé sans justification (ARB-04)"
    )
    return verdict.model_copy(update={"verdict": "failed", "motif": raison})


# -- Affichage (écran projet, E11-F05 parcours 1) ---------------------------------------------


@dataclass(frozen=True)
class ResumeControles:
    """Vue d'affichage honnête des contrôles applicables par étape — socle commun et
    ajouts projet confondus, avec empreinte du socle. En cas de source illisible,
    ``motif`` porte l'erreur : l'interface affiche le motif, jamais une liste vide
    trompeuse (contrainte d'intégration E11)."""

    empreinte_socle: str | None
    par_etape: dict[str, tuple[EntreeInstantanee, ...]]
    motif: str | None = None


def resume_pour_affichage(
    reglages_factory: Any, slug: str, socle: SocleQualite | None = None
) -> ResumeControles:
    """Compose, pour un projet inscrit, les contrôles effectifs de chaque étape
    d'exécution (socle + résolution E10 des surcharges projet). Pure lecture."""
    from orchestrator.config import resoudre_workflow

    try:
        charge = socle if socle is not None else charger_socle()
        resolu = resoudre_workflow(reglages_factory, slug)
        par_etape: dict[str, tuple[EntreeInstantanee, ...]] = {}
        for etape in ETAPES_EXECUTION:
            instantane = instantaner(etape, charge, resolu.controles.get(etape))
            par_etape[etape.value] = instantane.entrees
        return ResumeControles(
            empreinte_socle=charge.empreinte, par_etape=par_etape
        )
    except (QualiteError, ValidationError) as exc:
        return ResumeControles(empreinte_socle=None, par_etape={}, motif=str(exc))
