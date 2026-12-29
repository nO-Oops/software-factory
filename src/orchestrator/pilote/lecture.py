"""E11-F02 — Modèles de lecture du détail projet (conception §5.1, REC-004/005).

Ce module compose les services existants **sans les dupliquer** (doctrine §5.1) :
les groupes par position viennent du modèle E10 ``web.usine._donnees_projet``
(calculé une seule fois, réinjecté ici tel quel), la chronologie dérive du journal
append-only (§12/D31) et les alertes proviennent du cycle de vie F03
(``pilote.alertes``). Trois principes tiennent l'ensemble :

1. **Fraîcheur honnête (§11)** — chaque source porte son horodatage de relevé UTC
   et son erreur éventuelle ; une source illisible est signalée dans l'onglet
   concerné, jamais présentée comme une liste vide normale (REC-005, CA-6).
2. **Familles closes** — la chronologie d'activité couvre les quatre familles
   nommées par la conception (transitions, exécutions, décisions, constats) ;
   aucune catégorie §12 n'est ajoutée ni réinterprétée (D31).
3. **Aucune règle inventée** — la distribution suit le découpage D03/F01
   (neuf étapes opérationnelles backlog…delivery ; nœuds structurels séparés),
   construite depuis les constantes existantes ``POSITIONS_ENTREE`` +
   ``ETAPES_EXECUTION``. La taxonomie d'un « état global » calculé reste à
   confirmer (F01) : l'en-tête F02 n'affiche que des agrégats factuels.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from orchestrator.config import Settings
from orchestrator.errors import CorruptProjectDataError, StorageError, UnsafePathError
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal, horodatage_courant
from orchestrator.pilote import alertes as pilote_alertes
from orchestrator.pilote.alertes import Alerte

#: Exceptions de lecture rencontrées sur un journal ou un flux illisible — toutes
#: réduites à un motif franc (§11), jamais avalées en silence ni traitées comme vide.
_ERREURS_LECTURE = (OSError, StorageError, CorruptProjectDataError, UnsafePathError)

# -- Fraîcheur par source ------------------------------------------------------------------------


class ModeleFraicheur(BaseModel):
    """Horodatage UTC d'une source au moment du relevé + erreur éventuelle (§11).

    ``erreur`` non nul ⇒ la source n'a pas pu être lue : l'onglet concerné affiche
    le motif au lieu d'une liste vide trompeuse (REC-005).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str
    lu_le: str
    erreur: str | None = None

    def vers_donnees(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "lu_le": self.lu_le,
            "erreur": self.erreur,
        }


def fraicheur(source: str, *, erreur: str | None = None) -> ModeleFraicheur:
    """Fabrique un modeleur horodaté à l'instant courant (UTC, format Z)."""
    return ModeleFraicheur(source=source, lu_le=horodatage_courant(), erreur=erreur)


# -- Chronologie d'activité — quatre familles closes (conception F02) ------------------------------

#: Familles de la chronologie : association catégorie → famille, figée par la
#: conception (« transitions, exécutions, décisions, constats »). Les catégories
#: restantes du journal (§12) ne sont pas représentées ici — le journal complet
#: demeure la source autoritaire, aucune information n'est détruite.
FAMILLES_CATEGORIES: dict[str, frozenset[CategorieJournal]] = {
    "transitions": frozenset(
        {
            CategorieJournal.TRANSITIONS,
            CategorieJournal.DEPLACEMENTS_DOSSIERS,
        }
    ),
    "executions": frozenset({CategorieJournal.DEMARRAGE_FIN_EXECUTIONS}),
    "decisions": frozenset(
        {
            CategorieJournal.DECISIONS_HUMAINES,
            CategorieJournal.REFUS_ET_MOTIFS,
            CategorieJournal.REPRISES,
        }
    ),
}

#: Libellés français des quatre familles — ensemble clos pour le filtre local.
LIBELLES_FAMILLES: dict[str, str] = {
    "transitions": "Transitions",
    "executions": "Exécutions",
    "decisions": "Décisions",
    "constats": "Constats",
}

FAMILLES_VALIDES: frozenset[str] = frozenset(LIBELLES_FAMILLES)

#: Marqueur D31 d'un constat dans la charge d'un événement (``ecrivain.py``).
CLE_MARQUEUR_CONSTAT = "constat"


class EntreeChronologie(BaseModel):
    """Une entrée datée de la chronologie — contrat de présentation clos."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    horodatage: str
    famille: str
    categorie: str
    fonctionnalite: str | None
    resume: str


@dataclass(frozen=True)
class LectureJournal:
    """Résultat d'une lecture de journal : entrées triées + motifs d'erreur."""

    entrees: tuple[EntreeChronologie, ...]
    motifs: tuple[str, ...]


def _tronquer(valeur: Any, longueur: int = 8) -> str:
    """Représentation courte sûre d'un identifiant (jamais d'exception de rendu)."""
    if isinstance(valeur, str) and valeur:
        return valeur[:longueur]
    return "?"


def _position_nommee(valeur: Any) -> str:
    """Nom lisible d'une position venue du journal — rendue sans réinterprétation."""
    if isinstance(valeur, str) and valeur:
        try:
            return str(Position(valeur)).replace("_", " ")
        except ValueError:
            return valeur  # valeur hors catalogue — affichée telle quelle (§11)
    return "—"


def construire_resume(evenement: Any) -> str:
    """Résumé français défensif d'un événement du journal — n'échoue jamais.

    Toute clé absente ou inattendue retombe sur un libellé générique : la
    chronologie reste lisible même devant un charge utile inconnu (un événement
    non conforme lève ``CorruptProjectDataError`` en amont, il n'arrive pas ici).
    """
    donnees: dict[str, Any] = getattr(evenement, "donnees", {}) or {}
    categorie = getattr(evenement, "categorie", None)

    # Constats D31 — marqueur prioritaire sur la catégorie porteuse.
    marqueur = donnees.get(CLE_MARQUEUR_CONSTAT)
    if isinstance(marqueur, dict) and marqueur.get("cle"):
        etat = "résolu" if marqueur.get("resolu") else "ouvert"
        return f"constat « {_tronquer(str(marqueur['cle']), 40)} » {etat} (D31)"

    if categorie is CategorieJournal.TRANSITIONS:
        source = _position_nommee(donnees.get("source"))
        cible = _position_nommee(donnees.get("cible"))
        gel = " — exigences gelées (D41)" if donnees.get("fige") else ""
        return f"transition {source} → {cible}{gel}"

    if categorie is CategorieJournal.DEPLACEMENTS_DOSSIERS:
        cible = _position_nommee(donnees.get("cible"))
        if donnees.get("creation"):
            return f"création dans {cible} (§4.1/D62)"
        origine = donnees.get("source")
        if origine is None:
            return f"arrivée dans {cible}"
        return f"déplacement {_position_nommee(origine)} → {cible}"

    if categorie is CategorieJournal.DEMARRAGE_FIN_EXECUTIONS:
        run = _tronquer(donnees.get("run_id"))
        if donnees.get("phase") == "fin":
            issue = str(donnees.get("issue", "?"))
            return f"exécution {run} terminée — issue {issue} (§8.5/D25)"
        return f"exécution {run} démarrée (§8.5/D25)"

    if categorie is CategorieJournal.DECISIONS_HUMAINES:
        decision = donnees.get("decision")
        livraison = donnees.get("livraison")
        if decision:
            gate = _tronquer(donnees.get("gate_id"))
            return (
                f"décision « {decision} » — gate {gate}, "
                f"livraison {livraison or '?'} (D52/D58)"
            )
        if livraison:
            commande = _tronquer(donnees.get("decision_id"))
            return f"accusé de livraison « {livraison} » (décision {commande})"
        if donnees.get("autorisation"):
            pre_blocage = _position_nommee(donnees.get("position_pre_blocage"))
            detail = f" — retour vers {pre_blocage}" if pre_blocage != "—" else ""
            return f"déblocage autorisé (§8.4/D55){detail}"
        return "événement de décision humaine"

    if categorie is CategorieJournal.REFUS_ET_MOTIFS:
        motif = donnees.get("motif")
        if isinstance(motif, str) and motif.strip():
            court = motif.strip()[:80]
            return f"refus consigné — {court}"
        return "refus consigné (§7.3)"

    if categorie is CategorieJournal.REPRISES:
        pre_blocage = _position_nommee(donnees.get("position_pre_blocage"))
        detail = f" — retour vers {pre_blocage}" if pre_blocage != "—" else ""
        return f"reprise autorisée (§8.4/D55){detail}"

    libelle = getattr(categorie, "value", str(categorie))
    return f"événement — {libelle}"


def famille_de(evenement: Any) -> str | None:
    """Famille de chronicisation d'un événement — ``None`` si hors quatre familles."""
    donnees: dict[str, Any] = getattr(evenement, "donnees", {}) or {}
    if isinstance(donnees.get(CLE_MARQUEUR_CONSTAT), dict):
        return "constats"  # marqueur D31 prioritaire sur la catégorie porteuse
    categorie = getattr(evenement, "categorie", None)
    for famille, categories in FAMILLES_CATEGORIES.items():
        if categorie in categories:
            return famille
    return None


def lire_chronologie(racine: Path) -> LectureJournal:
    """Lit le journal du projet et construit la chronologie des quatre familles.

    Tri : plus récent d'abord (ordre stable — à horodatage égal, l'ordre
    d'écriture conserve sa place relative). Une lecture impossible produit un
    motif franc et **aucune entrée** : l'appelant affiche l'erreur, jamais une
    liste vide normale (REC-005).
    """
    try:
        bruts = list(EcrivainJournal(racine).lire_evenements())
    except _ERREURS_LECTURE as exc:
        return LectureJournal(entrees=(), motifs=(f"journal illisible : {exc}",))

    entrees: list[EntreeChronologie] = []
    for evenement in bruts:
        famille = famille_de(evenement)
        if famille is None:
            continue  # catégorie hors chronologie F02 — le journal demeure autoritaire
        entrees.append(
            EntreeChronologie(
                horodatage=str(getattr(evenement, "horodatage", "?")),
                famille=famille,
                categorie=str(getattr(evenement.categorie, "value", "?")),
                fonctionnalite=getattr(evenement, "fonctionnalite", None),
                resume=construire_resume(evenement),
            )
        )
    entrees.sort(key=lambda entree: entree.horodatage, reverse=True)
    return LectureJournal(entrees=tuple(entrees), motifs=())


def runs_ouverts(racine: Path) -> tuple[list[str], str | None]:
    """Runs démarrés sans fin consignée (§8.5/D25) — ``(identifiants, motif)``.

    S'appuie sur la primitive propriétaire du journal (pas de duplication de la
    logique d'appariement démarrage/fin) ; une lecture impossible vaut motif franc.
    """
    try:
        return list(EcrivainJournal(racine).executions_sans_termine()), None
    except _ERREURS_LECTURE as exc:
        return [], f"journal illisible : {exc}"


# -- Distribution D03 — neuf étapes opérationnelles, nœuds structurels séparés --------------------

#: Neuf étapes opérationnelles (backlog…delivery) — backlog et ready dans leur
#: ordre de déclaration E10, suivis des sept étapes d'exécution (constante existante).
#: Aucun ordre inventé : le découpage D03/F01 sépare ces neuf nœuds des trois
#: structurels (completed/blocked/cancelled), affichés séparément.
POSITIONS_OPERATIONNELLES: tuple[Position, ...] = (
    Position.BACKLOG,
    Position.READY,
    *ETAPES_EXECUTION,
)

#: Nœuds structurels affichés séparément (D03/F01) — ordre de déclaration E10.
POSITIONS_STRUCTURELLES_AFFICHEES: tuple[Position, ...] = (
    Position.COMPLETED,
    Position.BLOCKED,
    Position.CANCELLED,
)


@dataclass(frozen=True)
class SegmentDistribution:
    """Un segment de la barre de distribution — largeur prête pour le gabarit."""

    position: str
    libelle: str
    valeur: int
    largeur_pct: int


@dataclass(frozen=True)
class Distribution:
    """Barre de distribution complète (D03) — opérationnels + structurels."""

    operationnels: tuple[SegmentDistribution, ...]
    structurels: tuple[SegmentDistribution, ...]
    total: int


def _cartes(groupes: Any) -> list[dict[str, Any]]:
    """Défense mineure : liste de cartes de position sûre sur entrée inattendue."""
    if isinstance(groupes, list):
        return [groupe for groupe in groupes if isinstance(groupe, dict)]
    return []


def _membres(groupe: dict[str, Any]) -> list[dict[str, Any]]:
    """Défense mineure : liste de membres sûre sur entrée inattendue."""
    candidats = groupe.get("membres")
    if isinstance(candidats, list):
        return [membre for membre in candidats if isinstance(membre, dict)]
    return []


def compter_positions(groupes: list[dict[str, Any]]) -> dict[str, int]:
    """Compteurs position ← sortie du modèle E10 ``_donnees_projet`` (sans recopie)."""
    return {
        str(groupe.get("position", "")): len(_membres(groupe)) for groupe in _cartes(groupes)
    }


def construire_distribution(comptes: dict[str, int]) -> Distribution:
    """Construit la barre de distribution — pourcentages entiers, total gardé.

    Largeurs proportionnelles au total (arrondies) ; un projet vide donne des
    largeurs nulles et un total explicite — jamais de division par zéro masquée.
    """
    total = sum(max(0, int(valeur)) for valeur in comptes.values())

    def segments(positions: tuple[Position, ...]) -> tuple[SegmentDistribution, ...]:
        resultat = []
        for position in positions:
            valeur = max(0, int(comptes.get(str(position), 0)))
            largeur = round(valeur * 100 / total) if total else 0
            resultat.append(
                SegmentDistribution(
                    position=str(position),
                    libelle=str(position).replace("_", " "),
                    valeur=valeur,
                    largeur_pct=min(100, largeur),
                )
            )
        return tuple(resultat)

    return Distribution(
        operationnels=segments(POSITIONS_OPERATIONNELLES),
        structurels=segments(POSITIONS_STRUCTURELLES_AFFICHEES),
        total=total,
    )


# -- Listes plates et filtres locaux -------------------------------------------------------------


def aplatir_positions(groupes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aplati les groupes E10 en une liste unique triée alphabétiquement.

    Ordre alphabétique « défini par E10 » (cahier F02 §4) : les groupes sont
    déjà triés par nom dans leur position ; l'aplatissement re-trie globalement
    pour la liste Fonctionnalités. Chaque membre reçoit sa ``position``.
    """
    plats: list[dict[str, Any]] = []
    for groupe in _cartes(groupes):
        position = str(groupe.get("position", ""))
        for membre in _membres(groupe):
            copie = dict(membre)
            copie["position"] = position
            plats.append(copie)
    plats.sort(key=lambda membre: str(membre.get("nom", "")))
    return plats


def filtrer_par_position(
    plats: list[dict[str, Any]], *, position: str
) -> tuple[list[dict[str, Any]], str | None]:
    """Filtre local clos (douze positions E10) — avis franc si valeur inconnue."""
    if not position:
        return plats, None
    try:
        valide = str(Position(position))
    except ValueError:
        return plats, f"position « {position} » inconnue — filtre ignoré (douze positions E10)"
    return [membre for membre in plats if membre.get("position") == valide], None


def paginer(elements: list[Any], page: int, par_page: int) -> tuple[list[Any], int, int]:
    """Pagination ordinaire ARB-11 — ``(page_courante, total_pages, elements)``.

    Bornes gardées : page ramenée dans [1..total_pages], par_page ≥ 1.
    """
    taille = max(1, int(par_page))
    total_pages = max(1, math.ceil(len(elements) / taille))
    page_eff = min(max(1, int(page)), total_pages)
    depart = (page_eff - 1) * taille
    return elements[depart : depart + taille], total_pages, page_eff


# -- Agrégats d'en-tête (factuels — aucune taxonomie d'état global inventée) ----------------------


def alertes_du_projet(
    reglages: Settings, slug: str
) -> tuple[list[Alerte], list[Alerte], tuple[str, ...]]:
    """Alertes du projet (actives, résolues) via le cycle de vie F03 — filtres purs.

    Le relevé rejoue les flux append-only (état courant = rejeu, ADR-073) ; les
    motifs de lecture illisible remontent tels quels pour affichage franc.
    """
    toutes, motifs = pilote_alertes.collecter_toutes(reglages)
    selection = pilote_alertes.filtrer(toutes, projet=slug)
    actives: list[Alerte] = []
    resolues: list[Alerte] = []
    for alerte in selection:
        if getattr(alerte.etat, "value", str(alerte.etat)) == "active":
            actives.append(alerte)
        else:
            resolues.append(alerte)
    return actives, resolues, motifs


def agreges_en_tete(
    reglages: Settings,
    *,
    slug: str,
    racine: Path,
    donnees_projet: dict[str, Any],
) -> dict[str, Any]:
    """Agrégats factuels de l'en-tête projet — calculés une fois par visite.

    Contient : totaux E10 (réutilisés tels quels), runs ouverts (journal),
    alertes du projet (flux F03) et la fraîcheur de chaque source. Aucun jugement
    global n'est calculé : la taxonomie d'état consolidé reste à confirmer (F01).
    """
    moments: dict[str, ModeleFraicheur] = {}

    # Source filesystem — le modèle E10 vient d'être calculé par l'appelant.
    moments["filesystem"] = fraicheur("filesystem")

    # Source journal — chronologie et runs ouverts partagent le même relevé.
    chronologie = lire_chronologie(racine)
    identifiants_runs, motif_runs = runs_ouverts(racine)
    moments["journal"] = fraicheur(
        "journal", erreur=chronologie.motifs[0] if chronologie.motifs else motif_runs
    )

    # Source alertes — rejeu des flux F03.
    try:
        actives, resolues, motifs_alertes = alertes_du_projet(reglages, slug)
        erreur_alertes = "; ".join(motifs_alertes) if motifs_alertes else None
    except _ERREURS_LECTURE as exc:
        actives, resolues = [], []
        erreur_alertes = f"flux d'alertes illisible : {exc}"
    moments["alertes"] = fraicheur("alertes", erreur=erreur_alertes)

    # Ordre déterministe (tuple ordonné, pas de frozenset) — affichage stable D27.
    comptes_gravites: dict[str, int] = dict.fromkeys(pilote_alertes.ORDRE_GRAVITES, 0)
    for alerte in actives:
        cle = str(getattr(alerte.gravite, "value", alerte.gravite))
        if cle in comptes_gravites:
            comptes_gravites[cle] += 1

    return {
        "total": int(donnees_projet.get("total", 0)),
        "nb_bloquees": int(donnees_projet.get("nb_bloquees", 0)),
        "constats": list(donnees_projet.get("constats", [])),
        "runs_ouverts": identifiants_runs,
        "motif_runs": motif_runs,
        "actives": actives,
        "resolues": resolues,
        "comptes_gravites": comptes_gravites,
        "moments": moments,
        "chronologie": chronologie.entrees,
        "motifs_chronologie": chronologie.motifs,
    }
