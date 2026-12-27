"""Intégrité — remises en place (§10.1/§11.1) et reconstruction depuis le journal
(§10.2/§11.2, D24).

Exécutées par le lanceur après validation TOCTOU (primitives §9.3 détenues exclusivement
par la Software Factory — ce ne sont pas des lancements de fonctionnalité, D12) ; les
enveloppes d'activité ``RestoreMisplacedFolder``/``ReconstructFeature`` partagent ces
implémentations (catalogue D39 pt 4 — complétude, utilisables depuis un workflow en E10.9).

Le journal fait foi comme mémoire indépendante (D24) : identité, dernière position connue
et exigences gelées s'y relisent ; la position physique demeure la source de vérité (§9.2)
et le registre de détection du scanner n'est qu'un cache recalculable (§11.2).
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.mouvements import (
    ExecutionEnCoursError,
    deplacer_vers,
    localiser_unique,
    rechercher_dossier,
    verrou_projet,
)
from orchestrator.features.positions import Position, chemin_position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal, EvenementJournal


def traces_positions(journal: list[EvenementJournal]) -> dict[str, Position]:
    """Dernière position connue par fonctionnalité — miroit du rejeu du scanner
    (``balayage._traces_deplacements``) : cible du dernier événement « Déplacements de
    dossiers » (charge utile ``source``/``cible``, convention E10.4)."""
    traces: dict[str, Position] = {}
    for evenement in journal:  # ordre append-only — la dernière cible l'emporte
        if evenement.categorie is not CategorieJournal.DEPLACEMENTS_DOSSIERS:
            continue
        cible = evenement.donnees.get("cible")
        if evenement.fonctionnalite is None or not isinstance(cible, str):
            continue
        try:
            traces[evenement.fonctionnalite] = Position(cible)
        except ValueError:
            continue  # cible inconnue — trace non exploitable (anomalie d'intégrité)
    return traces


def fige_analysis(
    journal: list[EvenementJournal], nom: str
) -> tuple[str | None, list[str] | None]:
    """Photographie gelée à l'entrée dans ``analysis`` (D41/§4.3) — événement
    « Transitions » portant la charge utile ``fige`` (consignée par l'activité
    ``MoveFolder``, journal d'abord).

    Retourne ``(None, None)`` si la fonctionnalité n'a jamais atteint ``analysis`` —
    cas pré-gel du §10.2 : YAML vide conforme + régime non-électible (§4.2).
    """
    for evenement in journal:  # ordre append-only — le dernier gel l'emporte
        if (
            evenement.categorie is not CategorieJournal.TRANSITIONS
            or evenement.fonctionnalite != nom
        ):
            continue
        fige = evenement.donnees.get("fige")
        if isinstance(fige, dict):
            description = fige.get("description")
            criteres = fige.get("criteres_acceptation")
            return (
                description if isinstance(description, str) else None,
                [str(critere) for critere in criteres] if isinstance(criteres, list) else None,
            )
    return None, None


def remise_en_place(racine: Path, nom: str, cible: Position) -> None:
    """§10.1/§11.1 — remise en place tracée vers la position d'origine (identité établie
    par la trace du journal, déterminée par le scanner — jamais de mouvement arbitraire).

    Journal d'abord (D24), puis mouvement sous verrou — chemin de correction : aucun arc
    n'est exigé (§10.1 est une remise en place d'intégrité, pas une transition du
    workflow) ; tous les autres garde-fous sont maintenus (verrou, liens symboliques
    §11.3, destination occupée refusée). Idempotent : déjà en place → sans effet
    (reconsommation sûre, D40).
    """
    ecrivain = EcrivainJournal(racine)
    source, _ = localiser_unique(racine, nom)  # garde-fous §11.3 + identité non ambiguë
    if source is cible:
        return  # déjà en place — idempotence (reconsommation sûre, D40)
    if nom in ecrivain.fonctionnalites_en_execution():
        # P1-08 — jamais de déplacement pendant qu'une Recipe Goose peut encore écrire
        # dans le dossier (elle ne détient pas le verrou de mouvement) : la réparation
        # attend une borne sûre (fin d'exécution consignée au journal, §8.5/D25).
        raise ExecutionEnCoursError(
            f"« {nom} » — exécution Goose en cours : remise en place différée jusqu'à la fin "
            "de la Recipe (§8.5)"
        )
    ecrivain.consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS, nom, source=source.value, cible=cible.value
    )
    deplacer_vers(racine, nom, cible, frozenset(), correction_integrite=True)


def reconstruire(racine: Path, nom: str, cible: Position | None) -> tuple[bool, str]:
    """§10.2/§11.2 (D24) — reconstruction du squelette depuis le journal, sans invention
    de contenu. Retourne ``(ok, motif)``.

    Nom d'origine et position d'avant suppression (journal critique) ; ``feature.yaml``
    conforme — description et critères **tels qu'au gel** (§4.3, photographie de l'événement
    « Transitions » d'entrée dans ``analysis``, D41) ; cas pré-gel → YAML vide conforme +
    régime non-électible (§4.2) jusqu'à complétion humaine ; livrables **régénérés** par le
    jeu normal des Recipes (§8.3), jamais recopiés ; tout tracé, visibilité journal/interface
    seules (D5/D16). La reconstruction n'emprunte **aucun arc de transition** (§10.2) :
    l'événement « Déplacements de dossiers » porte ``source: null`` et ``reconstruction: true``.
    """
    if cible is None:
        return False, "aucune trace au journal — identité non établie (§10.2)"
    with verrou_projet(racine):
        # Le dossier doit être absent — sinon ce n'est pas une suppression (intention
        # périmée ; l'investigation §10.1 prime et le scanner redétectera la condition).
        for position in Position:
            chemin = chemin_position(racine, position) / nom
            if chemin.exists() or chemin.is_symlink():
                return (
                    False,
                    f"dossier présent en « {position.value} » — reconstruction sans objet (§10.2)",
                )
        # §10.2 — investigation d'abord (défense en profondeur) : un dossier présent
        # hors positions n'est pas supprimé ; la reconstruction dupliquerait l'identité.
        hors = rechercher_dossier(racine, nom)
        if hors is not None:
            relative = hors.relative_to(racine)
            return (
                False,
                f"dossier présent en « {relative} » — investigation §10.1 prime (§11.2)",
            )
        dossier_cible = chemin_position(racine, cible)
        if not dossier_cible.is_dir() or dossier_cible.is_symlink():
            return False, f"répertoire de position « {cible.value} » absent ou non sûr (§11.3)"
        ecrivain = EcrivainJournal(racine)
        # Journal d'abord (D24 — aucun mouvement sans trace ; reconstruction : source nulle).
        ecrivain.consigner(
            CategorieJournal.DEPLACEMENTS_DOSSIERS,
            nom,
            source=None,
            cible=cible.value,
            reconstruction=True,
        )
        description, criteres = fige_analysis(ecrivain.lire_evenements(), nom)
        if description is None and criteres is None:
            # Cas pré-gel (§10.2) — YAML vide conforme ; le régime non-électible découle
            # du §4.2 (l'admission échoue sur des critères vides, doctrine D27 — l'admission
            # traite None et [] identiquement). Liste vide explicite : forme cohérente avec
            # la branche gel (toujours une liste), squelette prêt pour la complétion humaine.
            document = FeatureYaml(criteres_acceptation=[])
        else:
            # Tels qu'au gel (§4.3) — jamais réécrits, aucun contenu inventé (D24).
            document = FeatureYaml(
                description=description, criteres_acceptation=criteres or []
            )
        (dossier_cible / nom).mkdir()
        _ecrire_contrat_atomique(dossier_cible / nom / "feature.yaml", document)
        # Régime non-électible signalé aux journaux seulement (D31 — aucun champ ajouté au
        # contrat clos §9.4 ; visibilité journal/interface seules, D5/D16).
        ecrivain.consigner_constat(
            f"reconstruite:{nom}",
            fonctionnalite=nom,
            motif=(
                "fonctionnalité reconstruite depuis le journal (§10.2/D24) — régime "
                "non-électible jusqu'à complétion humaine (§4.2)"
            ),
        )
        if description is not None:
            return (
                True,
                f"reconstruite en « {cible.value} » — exigences gelées "
                "restaurées telles quelles (§4.3)",
            )
        return True, f"reconstruite en « {cible.value} » — cas pré-gel : YAML vide conforme (§10.2)"


def _ecrire_contrat_atomique(chemin: Path, document: FeatureYaml) -> None:
    """Écriture atomique — temporaire + fsync + ``os.replace`` (protections §11.3/E8)."""
    descriptor, temporaire = tempfile.mkstemp(
        dir=str(chemin.parent), prefix=".feature-", suffix=".yaml"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(serialiser(document))
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, chemin)
    except BaseException:
        Path(temporaire).unlink(missing_ok=True)
        raise
