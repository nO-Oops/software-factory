"""E11-F08 — Console de configuration centralisée (couche service).

Paramètres E11 stricts, application immédiate (E11-D27), historique consultatif
seulement (D28) et confirmation renforcée des paramètres sensibles (D29). La
discipline mécanique hérite directement du patron E10 établi par
``web/usine.py::reglage_intervalle`` (§10/D26, ADR-020) : édition chirurgicale du
fichier YAML préservant les commentaires, verrou fichier, écriture atomique
(mkstemp + fsync + replace), vérification intégrale par relecture avec retour
arrière, consignation au journal global ``logs/config-changes.jsonl`` (ADR-015/
ADR-046) — rien n'est réinventé ici.

Spécificités E11 (conception §5.4, ADR-065…ADR-076) :

- périmètre limité aux paramètres E11 (sections ``interface``, ``conservation``,
  ``qualite``, ``diagnostic``, ``alertes``, ``affichage``, toutes imbriquées sous
  ``factory:``) ; les paramètres E10 existants restent gérés selon leur schéma et
  leurs règles propres (D26 — aucune seconde configuration contradictoire) ;
- validation **avant** écriture : le texte candidat est parsé puis validé par
  ``Settings.model_validate`` (types, bornes, clés inconnues refusées — doctrine
  D7) ; un rejet ne produit aucun effet partiel (REC-025) ;
- paramètres sensibles (``conservation``, ``qualite``, ``diagnostic`` — D29) :
  application seulement après confirmation explicite portant sur la valeur
  actuelle, la nouvelle valeur, les conséquences et les risques ; annuler ou
  fermer la confirmation n'a aucun effet métier ;
- historique : lecture seule du journal global, tolérant aux lignes corrompues
  (signalées honnêtement, jamais masquées ni « réparées »).
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import ValidationError

from orchestrator.config import (
    CONFIG_ENV_VAR,
    DEFAULT_CONFIG_PATH,
    FactorySettings,
    Settings,
    load_settings,
)
from orchestrator.errors import StorageError
from orchestrator.features.publication import consigner_changement_global
from orchestrator.journal.evenements import horodatage_courant

TypeParametre = Literal["entier", "booleen", "chemin"]

#: Statuts d'une tentative de modification (ensemble clos).
STATUT_APPLIQUE = "applique"
STATUT_CONFIRMATION_REQUISE = "confirmation_requise"
STATUT_REFUSE = "refuse"

#: Sections E11 éditables depuis la console — ordre d'affichage (E11-D26) et
#: caractère sensible (D29 : socle qualité, conservation, diagnostic/réconciliation).
SECTIONS: tuple[tuple[str, str, bool], ...] = (
    ("interface", "Actualisation de l'interface", False),
    ("conservation", "Conservation et purge des logs techniques", True),
    ("qualite", "Référentiel qualité commun", True),
    ("diagnostic", "Paramètres de diagnostic", True),
    ("alertes", "Alertes", False),
    ("affichage", "Préférences d'affichage", False),
)


@dataclass(frozen=True)
class DescripteurParametre:
    """Contrat d'édition d'un paramètre E11 — données de présentation comprises
    (conséquences/risques affichés dans la confirmation sensible, D29)."""

    section: str
    cle: str
    libelle: str
    type_: TypeParametre
    sensible: bool
    consequence: str
    risque: str

    @property
    def chemin_cle(self) -> str:
        return f"{self.section}.{self.cle}"


#: Inventaire exhaustif des paramètres E11 éditables — toute clé absente de cette
#: table est refusée (doctrine D7 : pas de repli silencieux, pas d'édition aveugle).
PARAMETRES: tuple[DescripteurParametre, ...] = (
    DescripteurParametre(
        section="interface",
        cle="intervalle_actualisation_s",
        libelle="Intervalle d'actualisation automatique (secondes)",
        type_="entier",
        sensible=False,
        consequence=(
            "Rythme de rafraîchissement automatique de toutes les vues E11 "
            "(polling HTMX, décision E11-D05/D06 — ADR-065)."
        ),
        risque=(
            "Valeur trop basse : charge inutile du serveur ; valeur trop haute : "
            "détection visuellement lente des changements."
        ),
    ),
    DescripteurParametre(
        section="conservation",
        cle="jours_conservation_logs",
        libelle="Durée de conservation des logs techniques (jours)",
        type_="entier",
        sensible=True,
        consequence=(
            "Durée pendant laquelle les journaux techniques détaillés (captures "
            "d'exécution) restent consultables avant purge (E11-D12 — ADR-066)."
        ),
        risque=(
            "Durée courte : perte rapide du détail technique nécessaire au "
            "diagnostic ; durée longue : occupation disque accrue."
        ),
    ),
    DescripteurParametre(
        section="conservation",
        cle="purge_a_la_lecture",
        libelle="Purge paresseuse activée",
        type_="booleen",
        sensible=True,
        consequence=(
            "Active la purge déclenchée au démarrage de l'application puis au plus "
            "une fois par heure à la lecture (ADR-066)."
        ),
        risque=(
            "Désactivée : les logs techniques s'accumulent jusqu'à une purge "
            "manuelle — la purge reste bannie du journal métier et des preuves."
        ),
    ),
    DescripteurParametre(
        section="qualite",
        cle="fichier_socle",
        libelle="Fichier du socle qualité commun",
        type_="chemin",
        sensible=True,
        consequence=(
            "Emplacement du fichier YAML strict décrivant les contrôles communs "
            "obligatoires, empreinté à chaque instantané d'étape (E11-D13/D16 — "
            "ADR-067)."
        ),
        risque=(
            "Chemin erroné : socle introuvable — le démarrage sera bloqué "
            "explicitement (aucun repli silencieux vers un autre socle)."
        ),
    ),
    DescripteurParametre(
        section="diagnostic",
        cle="delai_sonde_temporal_s",
        libelle="Délai des sondes Temporal (secondes)",
        type_="entier",
        sensible=True,
        consequence=(
            "Timeout maximal des vérifications de disponibilité et de "
            "communication de Temporal (E11-D21 — ADR-071)."
        ),
        risque=(
            "Trop bas : faux « indisponible » sous charge ; trop haut : écrans de "
            "santé lents à se mettre à jour."
        ),
    ),
    DescripteurParametre(
        section="diagnostic",
        cle="tolerance_ecarts_orchestration",
        libelle="Tolérance aux écarts d'orchestration (runs)",
        type_="entier",
        sensible=True,
        consequence=(
            "Nombre d'écarts entre workflows Temporal ouverts et runs ouverts au "
            "journal tolérés avant de signaler l'orchestration « dégradée » "
            "(ADR-071)."
        ),
        risque=(
            "Tolérance haute : des écarts réels peuvent passer inaperçus ; "
            "tolérance nulle : bruit possible pendant les transitions en cours."
        ),
    ),
    DescripteurParametre(
        section="alertes",
        cle="fenetre_regroupement_s",
        libelle="Fenêtre de regroupement des alertes (secondes)",
        type_="entier",
        sensible=False,
        consequence=(
            "Fenêtre pendant laquelle une alerte active absorbe ses récurrences "
            "(compteur d'occurrences) au lieu d'en créer une nouvelle "
            "(E11-D09 — ADR-069)."
        ),
        risque=(
            "Fenêtre courte : proliferation d'alertes semblables ; fenêtre "
            "longue : visibilité retardée de récurrences distinctes."
        ),
    ),
    DescripteurParametre(
        section="affichage",
        cle="elements_par_page",
        libelle="Éléments par page (listes)",
        type_="entier",
        sensible=False,
        consequence=(
            "Volume paginé côté serveur des listes E11 (fonctionnalités, "
            "activité, alertes, catalogue — ADR-074)."
        ),
        risque="Page très grande : rendu lourd ; page très petite : navigation fastidieuse.",
    ),
    DescripteurParametre(
        section="affichage",
        cle="lignes_logs_affichees",
        libelle="Lignes de logs techniques affichées par défaut",
        type_="entier",
        sensible=False,
        consequence=(
            "Plafond de lignes de logs techniques affichées, avec navigation par "
            "plages au-delà (ADR-074 — aucune lecture intégrale en mémoire)."
        ),
        risque=(
            "Plafond haut : rendu plus lourd ; plafond bas : consultations "
            "fragmentées."
        ),
    ),
)

_PAR_CHEMIN: dict[str, DescripteurParametre] = {p.chemin_cle: p for p in PARAMETRES}


@dataclass(frozen=True)
class ResultatModification:
    """Issue d'une tentative de modification — ``statut`` ∈ STATUT_*."""

    statut: str
    message: str
    descripteur: DescripteurParametre | None = None
    valeur_courante: object | None = None
    valeur_proposee: object | None = None


# -- Verrou et écriture atomique ---------------------------------------------------------------
#
# Le contrat de verrouillage DOIT rester identique à celui de `web/usine.py`
# (_verrou_configuration / _ecrire_configuration) : les deux éditeurs ciblent le
# même fichier `configuration/application.yaml` et doivent sérialiser leurs
# éditions mutuelles (même dérivé sha256 → même fichier de verrou système).
# Duplication assumée pour ne pas importer la couche web dans le service ; les
# deux implémentations évoluent ensemble (cf. conception E11 §5.2).

_ATTENTE_VERROU_S = 5.0
_SONDAGE_VERROU_S = 0.05
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


@contextlib.contextmanager
def _verrou_configuration(chemin: Path, *, attente_s: float | None = None) -> Iterator[None]:
    """Sérialise les éditions de ``chemin`` — ``fcntl.flock`` sur un verrou
    système dérivé du chemin résolu (jamais dans le dépôt) ; crash-safe."""
    delai = _ATTENTE_VERROU_S if attente_s is None else attente_s
    cle = hashlib.sha256(str(chemin.resolve()).encode("utf-8")).hexdigest()[:16]
    verrou = Path(tempfile.gettempdir()) / f"software-factory-config-{cle}.lock"
    try:
        descripteur = os.open(verrou, os.O_CREAT | os.O_RDWR | _O_NOFOLLOW, 0o600)
    except OSError as exc:
        raise StorageError("ouverture du verrou de configuration impossible") from exc
    echeance = time.monotonic() + delai
    try:
        while True:
            try:
                fcntl.flock(descripteur, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= echeance:
                    raise StorageError(
                        "verrou de configuration non acquis dans le délai imparti"
                    ) from None
                time.sleep(_SONDAGE_VERROU_S)
        yield
    finally:
        os.close(descripteur)  # la fermeture libère le flock — crash-safe


def _ecrire_atomique(chemin: Path, contenu: str) -> None:
    """Écriture atomique (§11.3 — mkstemp + fsync + replace), jamais ``write_text`` nu."""
    descriptor, temporaire = tempfile.mkstemp(dir=str(chemin.parent), suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(contenu)
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, chemin)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporaire)
        raise


# -- Déscription, coercion, valeurs courantes ---------------------------------------------------


def descripteur(section: str, cle: str) -> DescripteurParametre | None:
    """Retourne le descripteur du paramètre demandé, ou ``None`` si inconnu
    (section ou clé hors inventaire — refusé, doctrine D7)."""
    return _PAR_CHEMIN.get(f"{section}.{cle}")


def _reprresenter(valeur: object) -> str:
    """Représentation canonique d'une valeur pour les champs de saisie :
    entiers décimaux, booléens ``true``/``false``, chemins en texte brut."""
    if isinstance(valeur, bool):
        return "true" if valeur else "false"
    if isinstance(valeur, Path):
        return str(valeur)
    return str(valeur)


#: Alias public — présentation d'une valeur effective pour l'interface (D29).
representer = _reprresenter


def sections_avec_valeurs(reglages: FactorySettings) -> list[dict[str, object]]:
    """Structure de présentation de la console : sections ordonnées (E11-D26)
    avec leurs paramètres et leurs valeurs effectives courantes."""
    resultat: list[dict[str, object]] = []
    for nom, titre, sensible_section in SECTIONS:
        bloc = getattr(reglages, nom)
        parametres = [
            {
                "descripteur": descr,
                "valeur": _reprresenter(getattr(bloc, descr.cle)),
            }
            for descr in PARAMETRES
            if descr.section == nom
        ]
        resultat.append(
            {"nom": nom, "titre": titre, "sensible": sensible_section,
             "parametres": parametres}
        )
    return resultat


def _coercer(
    descr: DescripteurParametre, texte_brut: str
) -> tuple[object, str | None]:
    """Convertit la saisie en valeur typée — ``(valeur, None)`` ou ``(None, motif)``.
    Conversion stricte : aucune interprétation approximative (doctrine D7)."""
    texte = texte_brut.strip()
    if descr.type_ == "entier":
        if not re.fullmatch(r"-?\d+", texte):
            return None, "valeur entière attendue (nombre, sans unité)."
        return int(texte), None
    if descr.type_ == "booleen":
        normalise = texte.casefold()
        if normalise in {"true", "vrai", "oui", "1"}:
            return True, None
        if normalise in {"false", "faux", "non", "0"}:
            return False, None
        return None, "valeur booléenne attendue (true/false, vrai/faux, oui/non, 1/0)."
    # chemin
    if not texte or "\n" in texte:
        return None, "chemin attendu : non vide, sur une seule ligne."
    return texte, None


def _valeur_courante(chemin_config: Path, descr: DescripteurParametre) -> object:
    """Valeur effective courante du paramètre : lue dans le fichier ciblé ; à
    défaut (section/clé absentes du fichier), le défaut du modèle strict fait foi
    (mêmes valeurs que ``load_settings()``, sans dépendre de l'environnement)."""
    try:
        brut = yaml.safe_load(chemin_config.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        brut = {}
    if not isinstance(brut, dict):
        brut = {}
    factory = brut.get("factory")
    section = factory.get(descr.section) if isinstance(factory, dict) else None
    if isinstance(section, dict) and descr.cle in section:
        return section[descr.cle]
    return getattr(getattr(FactorySettings(), descr.section), descr.cle)


def _normaliser_comparison(valeur: object) -> object:
    if isinstance(valeur, (bool, int)):
        return valeur
    if isinstance(valeur, Path):
        return str(valeur)
    if isinstance(valeur, str):
        return valeur.strip()
    return valeur


def _represente_yaml(valeur: object) -> str:
    """Sérialisation YAML d'une valeur normalisée : entiers nus, booléens
    ``true``/``false``, chaînes entre guillemets doubles (échappements JSON —
    scalaires YAML 1.2 valides)."""
    if isinstance(valeur, bool):
        return "true" if valeur else "false"
    if isinstance(valeur, int):
        return str(valeur)
    return json.dumps(str(valeur), ensure_ascii=False)


# -- Édition chirurgicale du YAML (commentaires et indentation préservés) -----------------------


def _definir_cle(contenu: str, section: str, cle: str, representation: str) -> str:
    """Pose ``factory: → section: → cle: representation`` dans le texte YAML en
    préservant tout le reste octet pour octet (commentaires compris).

    Quatre cas couverts : clé présente (remplacement de la valeur, commentaire de
    fin de ligne conservé) ; section présente sans la clé (insertion en tête de
    bloc) ; ``factory:`` présent sans la section (insertion en fin de bloc
    ``factory``) ; ``factory:`` absent (bloc complet ajouté en fin de fichier).
    """
    lignes = contenu.splitlines(keepends=True)

    def _fin_de_bloc(indice_depart: int, indentation_parent: int) -> int:
        """Index de la première ligne suivant le bloc (clause de garde commune)."""
        j = indice_depart
        while j < len(lignes):
            nue = lignes[j].rstrip("\n")
            saigne = nue.strip()
            if saigne and not saigne.startswith("#"):
                indentation = len(nue) - len(nue.lstrip())
                if indentation <= indentation_parent:
                    return j
            j += 1
        return len(lignes)

    # 1. Repérage de la ligne « factory: » (niveau 0).
    indice_factory: int | None = None
    for indice, ligne in enumerate(lignes):
        if re.match(r"^factory:[ \t]*(?:#.*)?$", ligne.rstrip("\n")):
            indice_factory = indice
            break
    if indice_factory is None:
        prefixe = contenu if contenu.endswith("\n") or not contenu else contenu + "\n"
        return (
            f"{prefixe}factory:\n  {section}:\n    {cle}: {representation}\n"
        )
    fin_factory = _fin_de_bloc(indice_factory + 1, 0)

    # 2. Repérage de la sous-section dans le bloc factory (indentation ≥ 1).
    indice_section: int | None = None
    indentation_section = 0
    for k in range(indice_factory + 1, fin_factory):
        trouve = re.match(
            r"^( +)" + re.escape(section) + r":[ \t]*(?:#.*)?$", lignes[k].rstrip("\n")
        )
        if trouve:
            indice_section = k
            indentation_section = len(trouve.group(1))
            break
    if indice_section is None:
        # Section absente : insertion en fin de bloc factory, avant la ligne gardienne.
        indentation_insertion = "  "
        nouvelles = (
            f"{indentation_insertion}{section}:\n"
            f"{indentation_insertion}  {cle}: {representation}\n"
        )
        avant = "".join(lignes[:fin_factory])
        apres = "".join(lignes[fin_factory:])
        separateur = "" if (not avant or avant.endswith("\n")) else "\n"
        return avant + separateur + nouvelles + apres

    # 3. Clé présente dans la sous-section ? (indentation strictement supérieure).
    fin_section = _fin_de_bloc(indice_section + 1, indentation_section)
    motif_cle = re.compile(
        r"^( +)" + re.escape(cle) + r":[ \t]*([^#\n]*?)([ \t]*(?:#[^\n]*)?)$"
    )
    for k in range(indice_section + 1, fin_section):
        trouve = motif_cle.match(lignes[k].rstrip("\n"))
        if trouve and len(trouve.group(1)) > indentation_section:
            indentation = len(trouve.group(1))
            commentaire = trouve.group(3)
            final = "\n" if lignes[k].endswith("\n") else ""
            lignes[k] = (
                f"{' ' * indentation}{cle}: {representation}{commentaire}{final}"
            )
            return "".join(lignes)

    # 4. Clé absente de la sous-section : insertion en tête de bloc.
    nouvelle = f"{' ' * (indentation_section + 2)}{cle}: {representation}\n"
    lignes.insert(indice_section + 1, nouvelle)
    return "".join(lignes)


# -- Application -------------------------------------------------------------------------------


def appliquer(
    chemin_config: Path,
    section: str,
    cle: str,
    valeur_brute: str,
    *,
    confirmer: bool = False,
) -> ResultatModification:
    """Applique (ou planifie) la modification d'un paramètre E11.

    Ordre strict : déscription → coercion → comparaison avec la valeur effective
    → garde de confirmation si sensible (D29) → sous verrou : édition chirurgicale,
    validation intégrale du texte candidat (``Settings.model_validate`` — REC-025 :
    rejet atomique sans effet partiel), écriture atomique, relecture de
    vérification avec retour arrière, consignation au journal global (D28/ADR-015).
    """
    descr = descripteur(section, cle)
    if descr is None:
        return ResultatModification(
            STATUT_REFUSE,
            f"paramètre « {section}.{cle} » inconnu de la console E11 — édition "
            "refusée (clés inconnues refusées, doctrine D7). Les paramètres E10 "
            "existants restent gérés selon leur propre schéma (E11-D26).",
        )
    valeur, motif = _coercer(descr, valeur_brute)
    if motif is not None:
        return ResultatModification(
            STATUT_REFUSE, f"« {descr.chemin_cle} » : {motif}", descr
        )
    assert valeur is not None
    courant = _valeur_courante(chemin_config, descr)
    if _normaliser_comparison(courant) == _normaliser_comparison(valeur):
        return ResultatModification(
            STATUT_APPLIQUE,
            f"« {descr.chemin_cle} » : valeur identique à la valeur courante "
            f"({_reprresenter(courant)}) — aucune modification consignée.",
            descr,
            courant,
            valeur,
        )
    if descr.sensible and not confirmer:
        return ResultatModification(
            STATUT_CONFIRMATION_REQUISE,
            f"« {descr.chemin_cle} » est un paramètre sensible (E11-D29) — "
            "confirmation détaillée requise avant application.",
            descr,
            courant,
            valeur,
        )
    try:
        with _verrou_configuration(chemin_config):
            try:
                texte_original = chemin_config.read_text(encoding="utf-8")
            except OSError as exc:
                return ResultatModification(
                    STATUT_REFUSE, f"fichier de configuration illisible — {exc}", descr
                )
            candidat = _definir_cle(
                texte_original, descr.section, descr.cle, _represente_yaml(valeur)
            )
            # Validation AVANT écriture : aucun effet partiel sur disque (REC-025).
            try:
                brut = yaml.safe_load(candidat)
                Settings.model_validate(brut if isinstance(brut, dict) else {})
            except (yaml.YAMLError, ValueError, ValidationError) as exc:
                detail = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
                return ResultatModification(
                    STATUT_REFUSE,
                    f"« {descr.chemin_cle} » rejeté par la configuration — aucune "
                    f"modification écrite ({detail}).",
                    descr,
                    courant,
                    valeur,
                )
            try:
                _ecrire_atomique(chemin_config, candidat)
            except OSError as exc:
                return ResultatModification(
                    STATUT_REFUSE, f"écriture impossible — {exc}", descr
                )
            try:  # vérification intégrale post-écriture sur LE fichier édité — filet
                load_settings(chemin_config)
            except Exception as exc:  # dérive inattendue → retour arrière atomique
                with contextlib.suppress(OSError):
                    _ecrire_atomique(chemin_config, texte_original)
                return ResultatModification(
                    STATUT_REFUSE,
                    f"« {descr.chemin_cle} » rejeté à la relecture — retour arrière "
                    f"({type(exc).__name__}).",
                    descr,
                    courant,
                    valeur,
                )
    except (OSError, StorageError) as exc:
        return ResultatModification(
            STATUT_REFUSE, f"modification impossible — {exc}", descr
        )
    echec_journal = _consigner(chemin_config, descr, courant, valeur)
    if echec_journal is not None:
        return ResultatModification(
            STATUT_APPLIQUE,
            f"« {descr.chemin_cle} » passé à {_reprresenter(valeur)} mais changement "
            f"non consigné — {echec_journal}.",
            descr,
            courant,
            valeur,
        )
    return ResultatModification(
        STATUT_APPLIQUE,
        f"« {descr.chemin_cle} » : {_reprresenter(courant)} → "
        f"{_reprresenter(valeur)} — appliqué immédiatement (E11-D27) et consigné "
        "au journal global (D28).",
        descr,
        courant,
        valeur,
    )


def _consigner(
    chemin_config: Path, descr: DescripteurParametre, avant: object, apres: object
) -> str | None:
    """Consigne la modification au journal global ``config-changes.jsonl``
    (mécanisme ADR-015/ADR-046 étendu aux sections E11 — ADR-073). Retourne un
    motif d'échec honnête, ou ``None`` si la consignation a réussi."""
    payload: dict[str, object] = {
        "horodatage": horodatage_courant(),
        "nature": "modification de configuration (E11)",
        "cle": descr.chemin_cle,
        "avant": _normaliser_comparison(avant),
        "apres": _normaliser_comparison(apres),
        "perimetre": "e11",
        "resultat": "applique",
    }
    try:
        consigner_changement_global(
            payload, repertoire_logs=load_settings(chemin_config).logging.root
        )
    except OSError as exc:
        return f"journal global inaccessible ({type(exc).__name__})"
    return None


# -- Historique consultatif (E11-D28) ------------------------------------------------------------


def chemin_journal_global() -> Path:
    """Journal global des modifications de configuration (ADR-015/ADR-046)."""
    return load_settings().logging.root / "config-changes.jsonl"


def historique(
    chemin_journal: Path,
) -> tuple[list[dict[str, object]], str | None, int]:
    """Relit le journal global en lecture seule — ``(entrées récentes d'abord,
    motif d'inaccessibilité, nombre de lignes corrompues)``.

    Aucune restauration n'est possible ni proposée (D28) : le retour arrière se
    fait par une nouvelle modification. Un journal absent vaut historique vide ;
    un journal illisible est signalé honnêtement, jamais masqué ni « réparé ».
    """
    if not chemin_journal.exists():
        return [], None, 0
    try:
        texte = chemin_journal.read_text(encoding="utf-8")
    except OSError as exc:
        return [], f"journal global illisible — {exc}", 0
    entrees: list[dict[str, object]] = []
    corrompues = 0
    for ligne in texte.splitlines():
        if not ligne.strip():
            continue
        try:
            charge = json.loads(ligne)
        except json.JSONDecodeError:
            corrompues += 1
            continue
        if not isinstance(charge, dict):
            corrompues += 1
            continue
        entrees.append(charge)
    entrees.reverse()  # les plus récentes d'abord (flux append-only)
    return entrees, None, corrompues


def chemin_configuration_defaut() -> Path:
    """Chemin du fichier de configuration effectif (variable d'environnement
    prioritaire — même résolution que ``load_settings()``)."""
    return Path(os.environ.get(CONFIG_ENV_VAR, str(DEFAULT_CONFIG_PATH)))
