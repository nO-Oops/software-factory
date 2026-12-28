"""E11-F03 — Alertes graduées : ouverture, déduplication, résolution vérifiée.

Doctrine (cadrage E11 §7.3, D09/D10 ; ADR-069 ; conception technique §6.3) :

- trois gravités closes — ``critique``, ``avertissement``, ``information`` ;
  notifications **dans l'application uniquement** (aucune notification externe, D10) ;
- une alerte n'est résolue qu'**après vérification effective** de la disparition de
  sa condition (relecture de la source) ; motif consigné ; **jamais de suppression**
  depuis l'interface — l'historique résolu reste consultable ;
- stockage en flux append-only séparés (ADR-073) : ``<projet>/.orchestrator/alertes/
  alertes.jsonl`` par projet et ``logs/alertes-usine.jsonl`` pour les composants ;
  l'état courant est obtenu par **rejeu du flux** (esprit D58 — jamais de fichier
  d'état autoritaire) ;
- déduplication (ARB-05/ADR-069) : clé = empreinte normalisée (catégorie stabilisée +
  sujet + motif) ; une alerte active de même clé n'est pas dupliquée — compteur
  ``occurrences`` et ``derniere_vue`` mis à jour dans le flux ; regroupement temporel
  régi par ``alertes.fenetre_regroupement_s`` (défaut 1 h, bornes [60..86400]).

Sources de dérivation (table de correspondance ``GRILLE_GRAVITES``, figée à la revue
d'implémentation F03 conformément à l'ADR-069 point 1 — catégories existantes
uniquement, aucune invention, doctrine D31 respectée) :

1. constats persistants D31 (clés préfixées du scanner et de la réconciliation) ;
2. événements techniques D25 — fins anormales/forcées d'exécution ;
3. sondes — Temporal injoignable ou non vérifiable (§11 : jamais « sain » supposé) ;
4. seuils temporels — durée d'exécution supérieure à la borne C5 (``max_duration_s``).

Règles de résolution retenues (interprétations documentées, soumises au propriétaire) :

- constats : résolus quand la clé ne figure plus parmi les constats ouverts relus ;
- ``duree-depassee`` : résolue quand le run referme son événement de fin ;
- ``fin-anormale`` / ``fin-forcee`` (faits ponctuels) : résolues quand une exécution
  **normale ultérieure** est observée pour la même fonctionnalité — sinon l'anomalie
  demeure active, jamais de résolution fictive ;
- ``temporal-indisponible`` : résolue quand la sonde revient à ``sain`` (relevé vérifié).

Toute erreur de lecture alimente une liste de motifs honnêtes — jamais un vide
silencieux (§11). Ce module n'écrit que dans les flux d'alertes et ne mute aucun
état métier.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from orchestrator.config import Settings
from orchestrator.errors import CorruptProjectDataError, StorageError
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import (
    CategorieJournal,
    TypeFinExecution,
    horodatage_courant,
)

# ---------------------------------------------------------------------------
# Constantes de flux (ADR-073 — flux append-only séparés)
# ---------------------------------------------------------------------------

SOUS_FLUX_ALERTES_PROJET = Path(".orchestrator") / "alertes"
FLUX_ALERTES_PROJET = SOUS_FLUX_ALERTES_PROJET / "alertes.jsonl"
FLUX_ALERTES_USINE = "alertes-usine.jsonl"

#: Préfixes de constats D31 connus (``scanner/balayage.py``, ``workflows/reconciliation.py``)
#: — documentation vivante de la table de gravité ; une clé inconnue n'est jamais
#: classée « saine » (repli ``avertissement``, §11).
PREFIXES_CONSTATS_CONNUS = (
    "collision-identite:",
    "deplacement-manuel:",
    "dossier-manquant:",
    "nom-invalide:",
    "non-admis:",
    "jumeaux:",
    "reconciliation:",
    "reprise-etape-desactivee:",
)


def chemin_alertes_projet(racine: Path) -> Path:
    """Flux d'alertes d'un projet géré — espace machine ``.orchestrator/``."""
    return racine / FLUX_ALERTES_PROJET


def chemin_alertes_usine(repertoire_logs: Path) -> Path:
    """Flux d'alertes de composants au niveau application (``logs/``)."""
    return repertoire_logs / FLUX_ALERTES_USINE


# ---------------------------------------------------------------------------
# Gravités, états, périodes — ensembles clos (D09/D10)
# ---------------------------------------------------------------------------


class Gravite(StrEnum):
    """Trois gravités closes — aucune autre n'existe (D09)."""

    CRITIQUE = "critique"
    AVERTISSEMENT = "avertissement"
    INFORMATION = "information"


class EtatAlerte(StrEnum):
    """Cycle de vie : ``active`` puis ``resolue`` (jamais supprimée — D09)."""

    ACTIVE = "active"
    RESOLUE = "resolue"


ORDRE_GRAVITES: tuple[Gravite, ...] = (
    Gravite.CRITIQUE,
    Gravite.AVERTISSEMENT,
    Gravite.INFORMATION,
)

#: Ensemble clos des gravités acceptées en filtre local (D09 — aucune autre).
GRAVITES_VALIDES: frozenset[str] = frozenset(gravite.value for gravite in ORDRE_GRAVITES)

LIBELLES_GRAVITES: dict[Gravite, str] = {
    Gravite.CRITIQUE: "Critique",
    Gravite.AVERTISSEMENT: "Avertissement",
    Gravite.INFORMATION: "Information",
}

TONS_GRAVITES: dict[Gravite, str] = {
    Gravite.CRITIQUE: "bg-rouge-doux text-rouge",
    Gravite.AVERTISSEMENT: "bg-orange-doux text-orange",
    Gravite.INFORMATION: "bg-ligne text-gris",
}

#: Périodes de filtrage local (relatives à l'instant du relevé) — ``None`` = tout.
PERIODES: dict[str, int | None] = {"tout": None, "24h": 8_640, "7j": 604_800, "30j": 2_592_000}

#: Table de correspondance gravité ← catégorie (ADR-069 point 1 — figée à la revue
#: d'implémentation F03 ; catégories existantes uniquement, aucune invention D31).
GRILLE_GRAVITES: dict[str, Gravite] = {
    # Constats persistants D31
    "collision-identite": Gravite.CRITIQUE,  # identité ambiguë — disposition humaine D60
    "reconciliation": Gravite.CRITIQUE,  # blocage sûr D54 — run laissé ouvert
    "deplacement-manuel": Gravite.AVERTISSEMENT,  # mouvement hors workflow tracé
    "dossier-manquant": Gravite.AVERTISSEMENT,
    "nom-invalide": Gravite.INFORMATION,
    "non-admis": Gravite.INFORMATION,
    "jumeaux": Gravite.INFORMATION,
    "reprise-etape-desactivee": Gravite.INFORMATION,  # notification de changement (D56)
    # Événements techniques D25
    "fin-anormale": Gravite.AVERTISSEMENT,
    "fin-forcee": Gravite.INFORMATION,  # arrêt volontaire D53 — tracé, pas une alarme
    # Sondes et seuils
    "temporal-indisponible": Gravite.CRITIQUE,  # orchestration down — rien n'avance
    "duree-depassee": Gravite.AVERTISSEMENT,  # borne C5 dépassée sur un run ouverte
}

#: Gravité de repli honnête — une catégorie inconnue n'est jamais classée « saine ».
GRAVITE_DEFAUT = Gravite.AVERTISSEMENT


def gravite_pour(categorie: str) -> Gravite:
    """Gravité d'une catégorie stabilisée — repli ``avertissement`` si inconnue."""
    return GRILLE_GRAVITES.get(categorie, GRAVITE_DEFAUT)


def prefixe_categorie(cle_constat: str) -> str:
    """Catégorie stabilisée d'une clé de constat D31 (partie avant « : »)."""
    if ":" in cle_constat:
        return cle_constat.split(":", 1)[0]
    return cle_constat


# ---------------------------------------------------------------------------
# Modèle d'alerte (contrat §6.3 — champs minimum du cadrage)
# ---------------------------------------------------------------------------


class SujetAlerte(BaseModel):
    """Sujet d'une alerte — toutes clés optionnelles, clés inconnues refusées."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    projet: str | None = None
    fonctionnalite: str | None = None
    composant: str | None = None
    run_id: str | None = None

    def vers_champ_unique(self) -> str:
        """Forme normalisée pour la clé de déduplication (ordre fixe, sans vide)."""
        morceaux = [
            f"projet={self.projet or ''}",
            f"fct={self.fonctionnalite or ''}",
            f"comp={self.composant or ''}",
            f"run={self.run_id or ''}",
        ]
        return "|".join(morceaux)


class Alerte(BaseModel):
    """Une alerte — contrat clos (clés inconnues refusées), immutable (doctrine E10)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    alerte_id: str
    gravite: Gravite
    categorie: str
    sujet: SujetAlerte
    description: str
    ouverture: str  # ISO-8601 UTC secondes, suffixe Z
    etat: EtatAlerte = EtatAlerte.ACTIVE
    resolution: str | None = None  # date ISO de résolution vérifiée
    motif_resolution: str | None = None  # motif vérifié (relecture de la source)
    empreinte_dedup: str
    references: tuple[str, ...] = ()  # preuves (clés de constat, run_id, événements…)
    occurrences: int = Field(default=1, ge=1)
    derniere_vue: str  # ISO-8601 UTC — dernier occurrence/regroupement vu

    def vers_donnes(self) -> dict[str, Any]:
        """Sérialisation canonique (charge complète d'une ouverture)."""
        return {
            "alerte_id": self.alerte_id,
            "gravite": self.gravite.value,
            "categorie": self.categorie,
            "sujet": self.sujet.model_dump(exclude_none=True),
            "description": self.description,
            "ouverture": self.ouverture,
            "etat": self.etat.value,
            "resolution": self.resolution,
            "motif_resolution": self.motif_resolution,
            "empreinte_dedup": self.empreinte_dedup,
            "references": list(self.references),
            "occurrences": self.occurrences,
            "derniere_vue": self.derniere_vue,
        }

    @classmethod
    def desdepuis_donnes(cls, donnees: dict[str, Any]) -> Alerte:
        """Reconstruction défensive — toute donnée manquante est une anomalie tracée."""
        sujet = donnees.get("sujet") or {}
        return cls(
            alerte_id=str(donnees["alerte_id"]),
            gravite=Gravite(str(donnees["gravite"])),
            categorie=str(donnees["categorie"]),
            sujet=SujetAlerte(**sujet) if isinstance(sujet, dict) else SujetAlerte(),
            description=str(donnees["description"]),
            ouverture=str(donnees["ouverture"]),
            etat=EtatAlerte(str(donnees.get("etat", EtatAlerte.ACTIVE.value))),
            resolution=donnees.get("resolution"),
            motif_resolution=donnees.get("motif_resolution"),
            empreinte_dedup=str(donnees["empreinte_dedup"]),
            references=tuple(str(item) for item in donnees.get("references") or ()),
            occurrences=int(donnees.get("occurrences", 1)),
            derniere_vue=str(donnees.get("derniere_vue", donnees["ouverture"])),
        )


def empreinte_dedup(categorie: str, sujet: SujetAlerte, motif_normalise: str) -> str:
    """Clé ARB-05 : hash normalisé (catégorie stabilisée + sujet + motif)."""
    brut = f"{categorie}|{sujet.vers_champ_unique()}|{motif_normalise.strip().lower()}"
    return hashlib.sha256(brut.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Horodatage — utilitaires ISO-8601 UTC (même format que le journal §12)
# ---------------------------------------------------------------------------


def _parser_horodatage(texte: str) -> datetime:
    nettoye = texte[:-1] + "+00:00" if texte.endswith("Z") else texte
    parsed = datetime.fromisoformat(nettoye)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _duree_secondes(debut: str, fin: str) -> float:
    return (_parser_horodatage(fin) - _parser_horodatage(debut)).total_seconds()


def _epoch(texte: str) -> float:
    return _parser_horodatage(texte).timestamp()


# ---------------------------------------------------------------------------
# Lecture du flux — rejeu pliant l'état courant (esprit D58)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FluxLu:
    """Résultat d'un rejeu : état courant plié + motifs honnêtes de lecture."""

    alertes: tuple[Alerte, ...]
    motifs: tuple[str, ...]


def lire_flux(chemin: Path) -> FluxLu:
    """Rejeu intégral d'un flux d'alertes — lignes corrompues signalées, jamais muettes.

    Genres reconnus : ``ouverture`` (état complet), ``occurrence`` (compteur/vue),
    ``reouverture`` (cycle repris dans la fenêtre de regroupement), ``resolution``
    (date + motif vérifié). Un lien symbolique est refusé (§11.3).
    """
    motifs: list[str] = []
    if not chemin.exists():
        return FluxLu(alertes=(), motifs=tuple(motifs))
    if chemin.is_symlink():
        return FluxLu(
            alertes=(),
            motifs=(f"flux lié par lien symbolique — lecture refusée ({chemin.name}, §11.3)",),
        )
    try:
        texte = chemin.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return FluxLu(alertes=(), motifs=(f"flux illisible ({type(exc).__name__})",))
    etats: dict[str, Alerte] = {}
    ordre: list[str] = []
    for numero, ligne in enumerate(texte.splitlines(), 1):
        if not ligne.strip():
            continue
        try:
            evenement = json.loads(ligne)
            genre = str(evenement["genre"])
            if genre == "ouverture":
                alerte = Alerte.desdepuis_donnes(dict(evenement["alerte"]))
                etats[alerte.alerte_id] = alerte
                ordre.append(alerte.alerte_id)
            elif genre in ("occurrence", "reouverture"):
                base = etats.get(str(evenement["alerte_id"]))
                if base is None:
                    motifs.append(f"ligne {numero} : {genre} sans ouverture préalable")
                    continue
                remplacee = base.model_copy(
                    update={
                        "occurrences": int(evenement.get("occurrences", base.occurrences + 1)),
                        "derniere_vue": str(evenement.get("derniere_vue", base.derniere_vue)),
                    }
                )
                if genre == "reouverture":
                    remplacee = remplacee.model_copy(
                        update={
                            "etat": EtatAlerte.ACTIVE,
                            "resolution": None,
                            "motif_resolution": None,
                        }
                    )
                etats[base.alerte_id] = remplacee
            elif genre == "resolution":
                base = etats.get(str(evenement["alerte_id"]))
                if base is None:
                    motifs.append(f"ligne {numero} : résolution sans ouverture préalable")
                    continue
                etats[base.alerte_id] = base.model_copy(
                    update={
                        "etat": EtatAlerte.RESOLUE,
                        "resolution": str(evenement.get("resolution", "")),
                        "motif_resolution": str(evenement.get("motif_verification", "")),
                    }
                )
            else:
                motifs.append(f"ligne {numero} : genre inconnu « {genre} »")
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            motifs.append(f"ligne {numero} : illisible ({type(exc).__name__})")
    return FluxLu(alertes=tuple(etats[cle] for cle in ordre), motifs=tuple(motifs))


# ---------------------------------------------------------------------------
# Écriture — ajout append-only avec fsync (même discipline que diagnostics.py)
# ---------------------------------------------------------------------------


def _ajouter_ligne(chemin: Path, evenement: dict[str, Any]) -> str | None:
    """Ajout append-only avec fsync — ``None`` si réussi, motif sinon (jamais silencieux)."""
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        ligne = json.dumps(
            evenement, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        with open(chemin, "a", encoding="utf-8") as cours:
            cours.write(ligne + "\n")
            cours.flush()
            os.fsync(cours.fileno())
    except OSError as exc:
        return f"écriture impossible ({type(exc).__name__}) sur {chemin.name}"
    return None


# ---------------------------------------------------------------------------
# Dérivation — conditions présentes, résolutions vérifiées, écritures du flux
# ---------------------------------------------------------------------------

#: Vérificateur de résolution : ``None`` = condition toujours présente (ou non
#: vérifiable — alors l'alerte reste active, §11) ; ``str`` = disparition vérifiée,
#: avec le motif exact à consigner.
VerificateurResolution = Callable[["Alerte"], str | None]


@dataclass(frozen=True)
class Condition:
    """Une condition actuellement présente — matière première d'une alerte."""

    categorie: str
    sujet: SujetAlerte
    description: str
    motif_normalise: str  # composant stable de la clé de déduplication
    references: tuple[str, ...] = ()

    def cle(self) -> str:
        return empreinte_dedup(self.categorie, self.sujet, self.motif_normalise)


@dataclass(frozen=True)
class ResultatDerivation:
    """Issue d'un passage de dérivation — compteurs et motifs honnêtes."""

    ouvertes: int = 0
    mises_a_jour: int = 0
    resolues: int = 0
    motifs_ecriture: tuple[str, ...] = ()
    motifs_lecture: tuple[str, ...] = ()


def _reconcilier_stream(
    chemin: Path,
    *,
    maintenant: str,
    fenetre_regroupement_s: int,
    conditions: Sequence[Condition],
    resolvables: dict[str, VerificateurResolution] | None = None,
    persister: bool = True,
) -> ResultatDerivation:
    """Plie l'état courant du flux sur les conditions présentes et les résolutions.

    ``resolvables`` : mapping ``clé → vérificateur`` — un vérificateur qui renvoie un
    motif constate la disparition vérifiée de la condition (résolution). Les écritures
    suivent un ordre stable : ouvertures/mises à jour d'abord, résolutions ensuite
    (« observé puis vérifié »).
    """
    lu = lire_flux(chemin)
    ouvertes = mises_a_jour = resolues = 0
    motifs_ecriture: list[str] = []
    actifs_par_cle: dict[str, Alerte] = {}
    resolus_par_cle: dict[str, Alerte] = {}
    for alerte in lu.alertes:
        if alerte.etat is EtatAlerte.ACTIVE:
            actifs_par_cle[alerte.empreinte_dedup] = alerte
        else:
            resolus_par_cle.setdefault(alerte.empreinte_dedup, alerte)

    for condition in conditions:
        cle = condition.cle()
        existante = actifs_par_cle.get(cle)
        if existante is not None:
            # Déduplication ARB-05 : une alerte active de même clé n'est jamais
            # dupliquée. Le compteur n'avance que si la fenêtre de regroupement s'est
            # écoulée depuis la dernière vue (« avant nouvelle occurrence distincte »,
            # ADR-069 point 3) — les ticks consécutifs ne gonflent pas le comptage.
            ecart_vue = _duree_secondes(existante.derniere_vue, maintenant)
            if ecart_vue >= fenetre_regroupement_s:
                mises_a_jour += 1
                if persister:
                    motif = _ajouter_ligne(
                        chemin,
                        {
                            "genre": "occurrence",
                            "alerte_id": existante.alerte_id,
                            "occurrences": existante.occurrences + 1,
                            "derniere_vue": maintenant,
                        },
                    )
                    if motif:
                        motifs_ecriture.append(motif)
            continue
        precedente = resolus_par_cle.get(cle)
        age_secondes = (
            _duree_secondes(precedente.resolution or maintenant, maintenant)
            if precedente is not None
            else None
        )
        if (
            precedente is not None
            and age_secondes is not None
            and age_secondes <= fenetre_regroupement_s
        ):
            # Réapparition dans la fenêtre de regroupement : le cycle reprend (mêmes
            # identifiants, compteur prolongé) — pas une nouvelle alerte.
            mises_a_jour += 1
            if persister:
                motif = _ajouter_ligne(
                    chemin,
                    {
                        "genre": "reouverture",
                        "alerte_id": precedente.alerte_id,
                        "occurrences": precedente.occurrences + 1,
                        "derniere_vue": maintenant,
                    },
                )
                if motif:
                    motifs_ecriture.append(motif)
            continue
        nouvelle = Alerte(
            alerte_id=str(uuid.uuid4()),
            gravite=gravite_pour(condition.categorie),
            categorie=condition.categorie,
            sujet=condition.sujet,
            description=condition.description,
            ouverture=maintenant,
            etat=EtatAlerte.ACTIVE,
            empreinte_dedup=cle,
            references=condition.references,
            derniere_vue=maintenant,
        )
        ouvertes += 1
        if persister:
            motif = _ajouter_ligne(chemin, {"genre": "ouverture", "alerte": nouvelle.vers_donnes()})
            if motif:
                motifs_ecriture.append(motif)

    # Résolutions — uniquement après vérification effective (relecture de la source).
    if resolvables:
        for alerte in lu.alertes:
            if alerte.etat is not EtatAlerte.ACTIVE:
                continue
            verifier = resolvables.get(alerte.empreinte_dedup)
            if verifier is None:
                continue
            motif_verification = verifier(alerte)
            if motif_verification is None:
                continue
            resolues += 1
            if persister:
                motif = _ajouter_ligne(
                    chemin,
                    {
                        "genre": "resolution",
                        "alerte_id": alerte.alerte_id,
                        "resolution": maintenant,
                        "motif_verification": motif_verification,
                    },
                )
                if motif:
                    motifs_ecriture.append(motif)
    return ResultatDerivation(
        ouvertes=ouvertes,
        mises_a_jour=mises_a_jour,
        resolues=resolues,
        motifs_ecriture=tuple(motifs_ecriture),
        motifs_lecture=lu.motifs,
    )


# ---------------------------------------------------------------------------
# Collecte des conditions — projections honnêtes du journal et des sondes
# ---------------------------------------------------------------------------


def _lire_journal(racine: Path) -> tuple[list[Any], tuple[str, ...]]:
    """Rejeu du journal d'un projet — ``(événements, motifs)`` honnêtes (§11).

    ``CorruptProjectDataError`` (ligne non conforme §12) joins ``StorageError`` :
    une corruption rend la dérivation impossible sur ce projet — motif franc, jamais
    un vide traité comme « sain » (§11).
    """
    try:
        return EcrivainJournal(racine).lire_evenements(), ()
    except (OSError, StorageError, CorruptProjectDataError) as exc:
        return [], (f"journal illisible ({type(exc).__name__})",)


def _constats_ouverts(evenements: list[Any]) -> dict[str, str]:
    """Clés de constats D31 encore ouverts + premier message connu (relecture D31)."""
    etats: dict[str, bool] = {}
    messages: dict[str, str] = {}
    for evenement in evenements:
        donnees = evenement.donnees if isinstance(evenement.donnees, dict) else {}
        marqueur = donnees.get("constat")
        if not isinstance(marqueur, dict) or not isinstance(marqueur.get("cle"), str):
            continue
        cle = str(marqueur["cle"])
        etats[cle] = not bool(marqueur.get("resolu"))
        message = donnees.get("message")
        if message and cle not in messages:
            messages[cle] = str(message)
    return {cle: messages.get(cle, f"constat {cle}") for cle, actif in etats.items() if actif}


def _conditions_constats(slug: str, constats: dict[str, str]) -> list[Condition]:
    """Conditions issues des constats persistants D31 encore ouverts."""
    conditions: list[Condition] = []
    for cle in sorted(constats):
        conditions.append(
            Condition(
                categorie=prefixe_categorie(cle),
                sujet=SujetAlerte(projet=slug),
                description=constats[cle],
                motif_normalise=cle,
                references=(cle,),
            )
        )
    return conditions


#: Catégories issues des constats persistants D31 (dans la grille figée) — sert à
#: distinguer la famille de résolution « relecture des constats ouverts ».
CATEGORIES_CONSTATS = frozenset(
    categorie
    for categorie in GRILLE_GRAVITES
    if not categorie.startswith(("fin-", "temporal-", "duree-"))
)


def _resolvables_des_alertes(
    actives: Sequence[Alerte],
    *,
    constats_relus: dict[str, str],
    normales_relues: dict[str, str],
    fins_relues: dict[str, str],
) -> dict[str, VerificateurResolution]:
    """Résolveurs indexés par l'``empreinte_dedup`` de chacune des alertes actives.

    Construits depuis **les alertes actives du flux** (et non depuis les conditions
    courantes) : c'est ce qui permet de constater la disparition d'une condition qui
    ne génère plus aucune condition (constat refermé, run clos). Chaque vérificateur
    repose sur une source fraîchement relue ; ``None`` signifie « condition toujours
    présente, ou non vérifiable » — l'alerte reste alors active (§11, pas de
    résolution fictive).
    """
    resolvables: dict[str, VerificateurResolution] = {}
    for alerte in actives:
        reference = alerte.references[0] if alerte.references else ""
        verifiant: VerificateurResolution | None = None
        if alerte.categorie in CATEGORIES_CONSTATS and ":" in reference:
            cle = reference

            def verifier_constat(_alerte: Alerte, ref: str = cle) -> str | None:
                if ref in constats_relus:
                    return None  # toujours ouvert au relevé courant — rien à résoudre
                return (
                    f"constat « {ref} » refermé au journal — "
                    "disparition vérifiée par relecture"
                )

            verifiant = verifier_constat
        elif alerte.categorie == "duree-depassee" and reference:
            run_id = reference

            def verifier_duree(_alerte: Alerte, rid: str = run_id) -> str | None:
                if rid in fins_relues:
                    return f"run « {rid} » refermé au journal (événement de fin observé)"
                return None

            verifiant = verifier_duree
        elif alerte.categorie.startswith("fin-"):
            fonctionnalite = alerte.sujet.fonctionnalite

            def verifier_fin(
                alerte_courante: Alerte, fct: str | None = fonctionnalite
            ) -> str | None:
                if fct is None:
                    return None  # sans fonctionnalité, aucune vérification possible
                derniere = normales_relues.get(fct)
                if derniere is not None and derniere > alerte_courante.ouverture:
                    return (
                        f"exécution normale ultérieure observée pour « {fct} » — "
                        "relecture vérifiée"
                    )
                return None

            verifiant = verifier_fin
        if verifiant is not None:
            resolvables[alerte.empreinte_dedup] = verifiant
    return resolvables


def _conditions_exclusions(
    slug: str, evenements: list[Any], maintenant: str, borne_c5_s: int
) -> tuple[list[Condition], dict[str, str], dict[str, str]]:
    """Conditions « fins anormales/forcées » et « durée > borne C5 » (D25/D53, C5).

    Retourne aussi les deux tables relues (fonctionnalité → dernière fin normale ;
    run → issue) dont se servent les résolveurs de ``_resolvables_des_alertes``.
    """
    demarrages: dict[str, tuple[str, str | None]] = {}  # run_id → (horodatage, fonctionnalité)
    fins: dict[str, str] = {}  # run_id → issue
    normales: dict[str, str] = {}  # fonctionnalité → horodatage de sa dernière fin normale
    conditions: list[Condition] = []
    for evenement in evenements:
        if evenement.categorie is not CategorieJournal.DEMARRAGE_FIN_EXECUTIONS:
            continue
        donnees = evenement.donnees if isinstance(evenement.donnees, dict) else {}
        run_id = donnees.get("run_id")
        if not isinstance(run_id, str):
            continue
        phase = donnees.get("phase")
        fonctionnalite = evenement.fonctionnalite
        if phase == "demarrage":
            demarrages[run_id] = (evenement.horodatage, fonctionnalite)
        elif phase == "fin":
            issue = str(donnees.get("issue", ""))
            fins[run_id] = issue
            if issue == TypeFinExecution.NORMALE.value and fonctionnalite:
                precedent = normales.get(fonctionnalite)
                if precedent is None or evenement.horodatage > precedent:
                    normales[fonctionnalite] = evenement.horodatage
            if issue in (TypeFinExecution.ANORMALE.value, TypeFinExecution.FORCEE.value):
                categorique = (
                    "fin-anormale" if issue == TypeFinExecution.ANORMALE.value else "fin-forcee"
                )
                description = f"exécution « {run_id} » terminée « {issue} »"
                motif_fin = donnees.get("motif")
                if motif_fin:
                    description += f" — {motif_fin}"
                conditions.append(
                    Condition(
                        categorie=categorique,
                        sujet=SujetAlerte(
                            projet=slug, fonctionnalite=fonctionnalite, run_id=run_id
                        ),
                        description=description,
                        motif_normalise=run_id,
                        references=(run_id, issue),
                    )
                )
    for run_id, (debut, fonctionnalite) in sorted(demarrages.items()):
        if run_id in fins:
            continue  # run refermé — plus de condition de durée
        ecoulee = _duree_secondes(debut, maintenant)
        if ecoulee > borne_c5_s:
            heures = int(ecoulee // 3600)
            minutes = int((ecoulee % 3600) // 60)
            conditions.append(
                Condition(
                    categorie="duree-depassee",
                    sujet=SujetAlerte(
                        projet=slug, fonctionnalite=fonctionnalite, run_id=run_id
                    ),
                    description=(
                        f"exécution « {run_id} » ouverte depuis {heures} h {minutes} min — "
                        f"borne C5 ({borne_c5_s} s) dépassée"
                    ),
                    motif_normalise=run_id,
                    references=(run_id,),
                )
            )
    return conditions, normales, fins


# ---------------------------------------------------------------------------
# Point d'entrée — dérivation complète (projets inscrits + composants usine)
# ---------------------------------------------------------------------------


def derive_alertes(
    reglages: Settings,
    *,
    sonde_temporal: Callable[[Settings], Any] | None = None,
    persister: bool = True,
) -> dict[str, Any]:
    """Passe de dérivation : constats, fins anormales/forcées, durée C5, sonde Temporal.

    Appelée best-effort par la boucle du scanner (chaque tick) et exposée aux tests —
    aucune mutation d'état métier, seuls les flux d'alertes sont écrits.
    ``sonde_temporal`` est une couture d'injection (signature : ``(reglages) -> sonde``).
    """
    maintenant = horodatage_courant()
    fenetre = int(reglages.factory.alertes.fenetre_regroupement_s)
    borne_c5 = int(reglages.factory.execution.max_duration_s)
    totales = ResultatDerivation()

    for slug, inscrit in sorted(reglages.factory.projets.items()):
        racine = Path(inscrit.root)
        evenements, motifs_journal = _lire_journal(racine)
        if motifs_journal:
            totales = _accumuler(
                totales,
                ResultatDerivation(),
                motifs_lecture=[f"« {slug} » : {motif}" for motif in motifs_journal],
            )
            continue  # journal illisible — aucune dérivation sur ce projet (§11)
        constats = _constats_ouverts(evenements)
        conditions = _conditions_constats(slug, constats)
        conditions_exclusion, normales, fins = _conditions_exclusions(
            slug, evenements, maintenant, borne_c5
        )
        conditions.extend(conditions_exclusion)
        chemin_projet = chemin_alertes_projet(racine)
        actives = [
            alerte
            for alerte in lire_flux(chemin_projet).alertes
            if alerte.etat is EtatAlerte.ACTIVE
        ]
        resolvables = _resolvables_des_alertes(
            actives,
            constats_relus=constats,
            normales_relues=normales,
            fins_relues=fins,
        )
        resultat = _reconcilier_stream(
            chemin_projet,
            maintenant=maintenant,
            fenetre_regroupement_s=fenetre,
            conditions=conditions,
            resolvables=resolvables,
            persister=persister,
        )
        totales = _accumuler(
            totales,
            resultat,
            motifs_lecture=resultat.motifs_lecture,
        )

    # Composants usine — sonde Temporal (§11 : indisponible ou inconnu ⇒ alerte).
    sonder = sonde_temporal
    if sonder is None:
        from orchestrator.pilote.sante import sonder_temporal

        sonder = sonder_temporal
    resultat_sonde = sonder(reglages)
    etat_brut = getattr(resultat_sonde, "etat", None)
    etat = str(getattr(etat_brut, "value", etat_brut) or "")
    chemin_usine = chemin_alertes_usine(Path(reglages.logging.root))
    conditions_usine: list[Condition] = []
    if etat and etat != "sain":
        motif_sonde = (
            getattr(resultat_sonde, "motif", None)
            or getattr(resultat_sonde, "preuve", None)
            or "sonde non concluante"
        )
        conditions_usine.append(
            Condition(
                categorie="temporal-indisponible",
                sujet=SujetAlerte(composant="Temporal"),
                description=f"Temporal injoignable ou non vérifiable — {motif_sonde}",
                motif_normalise="temporal",
                references=("sonde-temporal",),
            )
        )
    resultat_usine = _reconcilier_stream(
        chemin_usine,
        maintenant=maintenant,
        fenetre_regroupement_s=fenetre,
        conditions=conditions_usine,
        resolvables=None,
        persister=persister,
    )
    totales = _accumuler(totales, resultat_usine)

    # Résolution de l'alerte Temporal quand la sonde revient à « sain » (relevé vérifié).
    if etat == "sain":
        lu = lire_flux(chemin_usine)
        cibles = [
            alerte
            for alerte in lu.alertes
            if alerte.etat is EtatAlerte.ACTIVE
            and alerte.categorie == "temporal-indisponible"
        ]
        if cibles:
            motifs_resolution: list[str] = []
            for alerte in cibles:
                if persister:
                    motif_ecriture = _ajouter_ligne(
                        chemin_usine,
                        {
                            "genre": "resolution",
                            "alerte_id": alerte.alerte_id,
                            "resolution": maintenant,
                            "motif_verification": "sonde Temporal revenue à sain — relevé vérifié",
                        },
                    )
                    if motif_ecriture:
                        motifs_resolution.append(motif_ecriture)
            totales = _accumuler(
                totales,
                ResultatDerivation(
                    resolues=len(cibles) if persister else 0,
                    motifs_ecriture=tuple(motifs_resolution),
                ),
            )
    return {
        "ouvertes": totales.ouvertes,
        "mises_a_jour": totales.mises_a_jour,
        "resolues": totales.resolues,
        "motifs_ecriture": totales.motifs_ecriture,
        "motifs_lecture": totales.motifs_lecture,
        "releve_le": maintenant,
    }


def _accumuler(
    cumul: ResultatDerivation,
    partie: ResultatDerivation,
    *,
    motifs_lecture: Sequence[str] = (),
) -> ResultatDerivation:
    """Addition de deux bilans de dérivation (compteurs + motifs concaténés)."""
    return ResultatDerivation(
        ouvertes=cumul.ouvertes + partie.ouvertes,
        mises_a_jour=cumul.mises_a_jour + partie.mises_a_jour,
        resolues=cumul.resolues + partie.resolues,
        motifs_ecriture=cumul.motifs_ecriture + partie.motifs_ecriture,
        motifs_lecture=cumul.motifs_lecture + tuple(motifs_lecture),
    )


# ---------------------------------------------------------------------------
# Comptage et filtrage — affichage (badges globaux, page Alertes)
# ---------------------------------------------------------------------------


def agreger_actives(reglages: Settings) -> tuple[dict[Gravite, int], tuple[str, ...]]:
    """Nombre d'alertes actives par gravité, tous flux confondus (badge global).

    Retourne aussi les motifs de lecture — un flux illisible n'est jamais compté
    comme « zéro alerte » silencieusement (§11).
    """
    comptes: dict[Gravite, int] = dict.fromkeys(ORDRE_GRAVITES, 0)
    motifs: list[str] = []
    chemins: list[tuple[str, Path]] = [
        ("usine", chemin_alertes_usine(Path(reglages.logging.root)))
    ]
    for slug, inscrit in sorted(reglages.factory.projets.items()):
        chemins.append((str(slug), chemin_alertes_projet(Path(inscrit.root))))
    for etiquette, chemin in chemins:
        lu = lire_flux(chemin)
        motifs.extend(f"{etiquette} : {motif}" for motif in lu.motifs)
        for alerte in lu.alertes:
            if alerte.etat is EtatAlerte.ACTIVE:
                comptes[alerte.gravite] += 1
    return comptes, tuple(motifs)


def collecter_toutes(reglages: Settings) -> tuple[list[Alerte], tuple[str, ...]]:
    """Toutes les alertes connues (actives + résolues), flux projets puis usine."""
    rassemblees: list[Alerte] = []
    motifs: list[str] = []
    sources: list[tuple[str, Path]] = []
    for slug, inscrit in sorted(reglages.factory.projets.items()):
        sources.append((str(slug), chemin_alertes_projet(Path(inscrit.root))))
    sources.append(("usine", chemin_alertes_usine(Path(reglages.logging.root))))
    for etiquette, chemin in sources:
        lu = lire_flux(chemin)
        motifs.extend(f"{etiquette} : {motif}" for motif in lu.motifs)
        rassemblees.extend(lu.alertes)
    return rassemblees, tuple(motifs)


def filtrer(
    alertes: Iterable[Alerte],
    *,
    gravite: str | None = None,
    projet: str | None = None,
    categorie: str | None = None,
    periode: str | None = None,
    maintenant: str | None = None,
) -> list[Alerte]:
    """Filtres locaux purs (page Alertes) — aucune recherche transversale (interdit E11)."""
    reference = maintenant or horodatage_courant()
    duree_maximale = PERIODES.get(periode or "tout")
    selection: list[Alerte] = []
    for alerte in alertes:
        if gravite and alerte.gravite.value != gravite:
            continue
        if projet and alerte.sujet.projet != projet:
            continue
        if categorie and alerte.categorie != categorie:
            continue
        if duree_maximale is not None:
            age = _duree_secondes(alerte.ouverture, reference)
            if age > duree_maximale or age < 0:
                continue
        selection.append(alerte)
    return selection


def trier_affichage(alertes: Iterable[Alerte]) -> list[Alerte]:
    """Ordre d'affichage : actives d'abord, gravité décroissante, puis récence."""
    rang = {gravite: indice for indice, gravite in enumerate(ORDRE_GRAVITES)}
    return sorted(
        alertes,
        key=lambda alerte: (
            0 if alerte.etat is EtatAlerte.ACTIVE else 1,
            rang.get(alerte.gravite, 99),
            -_epoch(alerte.derniere_vue),
        ),
    )
