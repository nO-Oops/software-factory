"""Activités prédéfinies (D39 pt 4 / conception §7.3 — catalogue clos du §13).

Aucune activité Git : aucune étape du cadrage courant n'en assigne (§13, conditionnel
prospectif de D32). Chaque activité **relit la configuration à chaque appel** (§3.5/D20 —
seule la dernière configuration effective s'applique ; les bornes d'étape rechargent le
graphe effectif et épinglent critères/Recipes).

Classification des erreurs (§8.1) : les défaillances techniques transitoires deviennent
des ``ApplicationError`` **avec rejeu** (Temporal rejoue dans l'étape — interdiction 5 :
un retry technique n'est pas une transition, §8.3 aucun état partiel sauvé) ; les refus
légitimes (mouvement interdit, configuration incomplète) sont **non rejouables** — le
workflow échoue visiblement, l'intervention humaine relève du §8.4 (E10.6+). Les messages
n'exposent jamais de chemins filesystem (convention V1 E8.1).
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError
from temporalio import activity
from temporalio.exceptions import ApplicationError

from orchestrator.config import MODES_PAR_DEFAUT, ModeValidation, load_settings, resoudre_workflow
from orchestrator.executors.contrat import (
    NATURE_TECHNIQUE,
    ErreurExecution,
    ExecuteurRecipe,
    ResultatExecution,
)
from orchestrator.executors.factice import LIVRABLE_MARQUEUR, ExecuteurFactice
from orchestrator.executors.goose import ExeciteurGoose, resoudre_reference
from orchestrator.features.contract import decharger
from orchestrator.features.controles import VerdictCritere, evaluer_controles
from orchestrator.features.criteres import contexte_validation
from orchestrator.features.graph import (
    Arc,
    construire_graphe_effectif,
    prochaine_etape,
)
from orchestrator.features.mouvements import (
    FonctionnaliteIntrouvableError,
    MouvementRefuseError,
    VerrouIndisponibleError,
    deplacer_vers,
    localiser,
)
from orchestrator.features.positions import Position, chemin_position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import (
    CategorieJournal,
    TypeFinExecution,
    horodatage_courant,
)
from orchestrator.workflows.integrite import (
    reconstruire,
    remise_en_place,
    traces_positions,
)
from orchestrator.workflows.taches import ContexteValidation, ExecutionTask, nouvelle_tache

#: Emplacement factice — défaut Tier 1 CI (D38) : scénarios testables sans Goose.
#: Conservé tel quel pour l'injection déterministe des tests (monkeypatch).
EXECUTEUR: ExecuteurRecipe = ExecuteurFactice()

#: Exécuteur réel (E10.7 — porte G2 levée le 22 décembre 2026) : cycle de vie
#: complet, groupe de processus dédié, escalade §8.5 (D38/D43).
EXECUTEUR_GOOSE: ExecuteurRecipe = ExeciteurGoose()


def _executeur_en_service(reglages_factory: Any) -> ExecuteurRecipe:
    """Moteur en service — sélection par configuration ``factory.execution.moteur``
    (D38), relue à chaque appel (§3.5/D20). Le défaut ``factice`` conserve
    l'emplacement ``EXECUTEUR`` (Tier 1 CI) ; ``goose`` bascule vers l'exécuteur
    réel derrière la porte G2."""
    if reglages_factory.execution.moteur == "goose":
        return EXECUTEUR_GOOSE
    return EXECUTEUR


def _reglages_factory() -> Any:
    """Configuration relue à chaque appel (§3.5/D20) — jamais mise en cache."""
    return load_settings().factory


def _racine(slug: str) -> Path:
    projet = _reglages_factory().projets.get(slug)  # type: ignore[arg-type]
    if projet is None or not Path(projet.root).is_dir():
        raise ApplicationError(
            f"projet « {slug} » absent du registre ou racine manquante (D44)",
            non_retryable=True,
        )
    return Path(projet.root)


def _contrat(racine: Path, position: Position, nom: str) -> Any:
    """Lit et valide ``feature.yaml`` à la position observée.

    Absent ou non conforme : **erreur technique** — la disparition d'un dossier sous
    exécution se manifeste ainsi (§10.2, retry Temporal dans l'étape) ; un contrat corrompu
    est signalé par le scanner (constat D31) et réparé par l'humain, les rejeux restent
    visibles en attendant.
    """
    chemin = chemin_position(racine, position) / nom / "feature.yaml"
    try:
        texte = chemin.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ApplicationError(
            "feature.yaml illisible — erreur technique (§10.2, rejeu dans l'étape)"
        ) from exc
    try:
        return decharger(texte)
    except (ValidationError, yaml.YAMLError) as exc:
        raise ApplicationError(
            "feature.yaml non conforme au contrat clos (§9.4) — erreur technique"
        ) from exc


def _empreinte_recipe(reference: str, racine_recettes: Path) -> str | None:
    """Empreinte du manifeste canonique au lancement — **best effort** (D50) : la
    référence est résolue depuis le stock atelier (refus des liens symboliques,
    revérification du ``#<sha256>`` éventuel, D42/D46) ; en cas de résolution
    impossible (référence absente, exécuteur factice sans stock), ``None`` est
    consigné et l'exécuteur conserve le classement fonctionnel/technique de l'échec."""
    try:
        _chemin, empreinte = resoudre_reference(reference, racine_recettes)
    except ErreurExecution:
        return None
    return empreinte


def _ecrire_run(racine: Path, tache: ExecutionTask) -> None:
    """``runs/<run-id>.json`` — suivi technique jetable (§8.2/D43) ; écriture atomique
    (temporaire + fsync + ``os.replace``, protections §11.3). La mémoire indépendante
    demeure le journal (événements critiques D25) ; ``runs/`` n'est qu'un suivi."""
    dossier = racine / ".orchestrator" / "runs"
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{tache.run_id}.json"
    descriptor, temporaire = tempfile.mkstemp(dir=str(dossier), prefix=".run-", suffix=".json")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(tache.vers_runs_json())
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, chemin)
    except BaseException:
        Path(temporaire).unlink(missing_ok=True)
        raise


# -- JournalWrite ---------------------------------------------------------------


@activity.defn
async def journal_write(
    slug: str, categorie: str, fonctionnalite: str | None, donnees: dict[str, Any]
) -> None:
    """Écriture JSONL générique (§12) — catégories critiques synchrones + fsync (D24/D25).
    Ensemble clos : aucune catégorie neuve (D31 pt 5)."""

    def _impl() -> None:
        racine = _racine(slug)
        try:
            categorie_journal = CategorieJournal(categorie)
        except ValueError as exc:
            raise ApplicationError(
                f"catégorie « {categorie} » inconnue (§12 — ensemble clos, D31)",
                non_retryable=True,
            ) from exc
        EcrivainJournal(racine).consigner(categorie_journal, fonctionnalite, **donnees)

    await asyncio.to_thread(_impl)


# -- MoveFolder ------------------------------------------------------------------


def deplacer_fonctionnalite(
    racine: Path,
    fonctionnalite: str,
    cible: Position,
    arcs: frozenset[Arc],
    *,
    raison: str | None = None,
) -> dict[str, Any]:
    """Primitive de mouvement **journal d'abord** (D24) avec gel D41 — partagée par
    l'activité MoveFolder et le lanceur (correctif §5.1 : mouvement synchrone avant
    l'ouverture du workflow, la garde TOCTOU (e) devient infaillible dans le même cycle).

    Les erreurs du domaine sont levées telles quelles : l'activité MoveFolder les
    classe (§8.1), le lanceur trace le rejet (§6.3). **Idempotente** : dossier déjà à
    la position cible → no-op sans trace (D40 — le rejeu d'activité et le mouvement
    synchrone du lanceur ne doivent jamais entrer en conflit ; ``deplacer_vers`` refuse
    le mouvement vers la position courante, ce refus reste verrouillé par test)."""
    source, _ = localiser(racine, fonctionnalite)  # garde-fous §11.3 — autorité à l'exécution
    if source is cible:
        return {"source": source.value, "cible": cible.value}  # idempotence — aucun mouvement
    ecrivain = EcrivainJournal(racine)
    # Journal d'abord (D24) — charge utile source/cible (convention de rejeu E10.4).
    ecrivain.consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS,
        fonctionnalite,
        source=source.value,
        cible=cible.value,
    )
    # D41/§4.3 — gel : photographie des exigences consignée sous « Transitions »
    # à l'entrée dans analysis (source de la reconstruction §10.2).
    if cible is Position.ANALYSIS:
        contrat = _contrat(racine, source, fonctionnalite)
        ecrivain.consigner(
            CategorieJournal.TRANSITIONS,
            fonctionnalite,
            source=source.value,
            cible=cible.value,
            fige={
                "description": contrat.description,
                "criteres_acceptation": list(contrat.criteres_acceptation or []),
            },
        )
    # §12 — « Livraisons » : l'arc unique vers ``completed`` suit l'approbation
    # humaine de la livraison (§7.4/D30 — verrou D17) ; l'événement précède le
    # mouvement (convention D24), charge utile source/cible.
    if cible is Position.COMPLETED:
        ecrivain.consigner(
            CategorieJournal.LIVRAISONS, fonctionnalite, source=source.value, cible=cible.value
        )
    nouvelle = deplacer_vers(racine, fonctionnalite, cible, arcs, raison_blocage=raison)
    return {"source": source.value, "cible": nouvelle.value}


@activity.defn
async def move_folder(
    slug: str, fonctionnalite: str, cible: str, raison: str | None = None
) -> dict[str, Any]:
    """Primitive de mouvement détenue exclusivement par la SF (§9.3/D21) — **journal
    d'abord** (D24 : aucun mouvement sans trace), puis ``rename`` atomique sous verrou
    projet. L'entrée dans ``analysis`` consigne la photographie gelée (D41/§4.3).
    Idempotente : dossier déjà à la position cible → no-op (rejeu d'activité, ou
    mouvement synchrone déjà effectué par le lanceur — correctif §5.1)."""

    def _impl() -> dict[str, Any]:
        racine = _racine(slug)
        workflow_resolu = resoudre_workflow(_reglages_factory(), slug)  # borne d'étape (§3.5/D20)
        arcs = construire_graphe_effectif(workflow_resolu.etapes_activees, workflow_resolu.arcs)
        try:
            position_cible = Position(cible)
        except ValueError as exc:
            raise ApplicationError(
                f"position cible « {cible} » inconnue (§3.1)", non_retryable=True
            ) from exc
        try:
            return deplacer_fonctionnalite(
                racine, fonctionnalite, position_cible, arcs, raison=raison
            )
        except FonctionnaliteIntrouvableError as exc:  # disparition sous exécution — technique
            raise ApplicationError(
                "dossier absent — erreur technique (§10.2, rejeu dans l'étape)"
            ) from exc
        except VerrouIndisponibleError as exc:  # contention transitoire — technique, rejeu
            raise ApplicationError(
                "verrou projet indisponible — erreur technique (§8.1)"
            ) from exc
        except MouvementRefuseError as exc:  # refus légitime — non rejouable (§8.4, E10.6+)
            raise ApplicationError(f"mouvement refusé : {exc}", non_retryable=True) from exc

    return await asyncio.to_thread(_impl)


# -- RunRecipe -------------------------------------------------------------------


@activity.defn
async def run_recipe(slug: str, fonctionnalite: str, etape: str) -> dict[str, Any]:
    """Cycle de vie complet d'un lancement via le contrat d'exécuteur (§8.1/D43) —
    référence épinglée et critères/mode épinglés au lancement (D29/D30/§7.4), événements
    critiques de démarrage et fin (D25 — aucune exécution sans eux), suivi technique
    ``runs/<run-id>.json`` (§8.2).

    Échec **technique** : ``ApplicationError`` avec rejeu — l'étape entière est rejouée
    (§8.3), aucun état partiel sauvé, interdiction 5 (un retry n'est pas une transition).
    Échec **fonctionnel** : résultat retourné au workflow pour acheminement §8.4
    (correction si l'étape est ``test``, sinon ``blocked``)."""

    def _impl() -> dict[str, Any]:
        racine = _racine(slug)
        reglages = _reglages_factory()  # §3.5/D20 — relue à chaque appel
        workflow_resolu = resoudre_workflow(reglages, slug)  # épinglage au lancement
        executeur = _executeur_en_service(reglages)  # moteur D38 — factice par défaut
        try:
            etape_pos = Position(etape)
        except ValueError as exc:
            raise ApplicationError(
                f"étape « {etape} » inconnue (§3.1)", non_retryable=True
            ) from exc
        reference = workflow_resolu.recipes.get(etape_pos)
        if not reference:
            raise ApplicationError(
                f"référence de Recipe absente pour l'étape « {etape} » (§6.2) — "
                "configuration incomplète",
                non_retryable=True,
            )
        mode = workflow_resolu.modes.get(etape_pos, MODES_PAR_DEFAUT[etape_pos])
        # D50/ADR-050 — instantané immuable épinglé au début de l'étape : référence,
        # empreinte (best effort), mode, checklist effective et squelette (§7.1/D30).
        contexte = contexte_validation(
            etape_pos,
            recipe_reference=reference,
            empreinte_recipe=_empreinte_recipe(
                reference, Path(load_settings().storage.recipes_root)
            ),
            mode=mode,
            controles=workflow_resolu.controles.get(etape_pos),
            appreciations=workflow_resolu.appreciations.get(etape_pos),
        )
        try:
            position, dossier = localiser(racine, fonctionnalite)  # garde-fous §11.3
        except FonctionnaliteIntrouvableError as exc:  # disparition sous exécution — §10.2
            raise ApplicationError(
                "dossier absent — erreur technique (§10.2, rejeu dans l'étape)"
            ) from exc
        contrat = _contrat(racine, position, fonctionnalite)

        tache = nouvelle_tache(
            projet=slug,
            fonctionnalite=fonctionnalite,
            etape=etape_pos,
            recipe_reference=reference,
            # Critères d'acceptation gelés (§4.3) — épinglés au lancement (D30).
            criteres=list(contrat.criteres_acceptation or []),
            mode=mode,
            executer=executeur.nom,  # identité D38 — version Goose consignée par le réel (§8.2)
            contexte_validation=contexte,
        )
        tache.debut = horodatage_courant()
        _ecrire_run(racine, tache)

        ecrivain = EcrivainJournal(racine)
        # Démarrage critique (D25 — aucune exécution sans lui), tâche sérialisée (§7.4).
        ecrivain.consigner_demarrage_execution(
            tache.run_id, fonctionnalite=fonctionnalite, etape=etape,
            recipe_reference=reference, mode=mode.value,
            empreinte_recipe=contexte.empreinte_recipe,
            controles_validation=contexte.controles,
            appreciations_validation=contexte.appreciations,
            criteres_source=contexte.criteres_source,
        )

        # Cycle de vie réel (E10.7) — bornes C5 épinglées à la source du lanceur
        # (D43) et stock atelier de Recipes pour la résolution D46 ; le factice
        # ignore ces clés supplémentaires (contrat §8.1 inchangé).
        parametres = {
            "reference": reference,
            "racine_recettes": str(load_settings().storage.recipes_root),
            "borne_execution_s": str(reglages.execution.max_duration_s),
            "grace_period_s": str(reglages.execution.grace_period_s),
        }
        try:
            handle = executeur.lancer(reference, dossier, parametres)
        except ErreurExecution as exc:  # échec d'amorçage classé §8.1 — aucun processus
            resultat = ResultatExecution(succes=False, nature=exc.nature, motif=exc.motif)
        else:
            lecteur = getattr(executeur, "metadonnees", None)  # §8.2 — suivi technique
            if callable(lecteur):
                meta = lecteur(handle) or {}
                tache.pid, tache.pgid = meta.get("pid"), meta.get("pgid")
                tache.goose_version = meta.get("goose_version")
                _ecrire_run(racine, tache)  # pid/pgid/version épinglés — jetable (§8.2)
            resultat = executeur.surveiller(handle)  # borné — C5 (max_duration_s + escalade)

        tache.fin = horodatage_courant()
        issue = TypeFinExecution.NORMALE if resultat.succes else TypeFinExecution.ANORMALE
        tache.type_terminaison = issue.value
        _ecrire_run(racine, tache)  # suivi technique mis à jour — jetable (§8.2)
        ecrivain.consigner_fin_execution(tache.run_id, issue, fonctionnalite=fonctionnalite)
        ecrivain.consigner(
            CategorieJournal.RESULTATS_RECETTES,
            fonctionnalite,
            run_id=tache.run_id,
            etape=etape,
            succes=resultat.succes,
            motif=resultat.motif,
        )

        if not resultat.succes and resultat.nature == NATURE_TECHNIQUE:
            # Erreur technique (§8.1) — rejeu de l'étape entière (§8.3), aucun état
            # partiel sauvé ; la borne n'est pas un comptateur de tentatives (§8.2).
            raise ApplicationError(f"échec technique de la Recipe : {resultat.motif}")
        return {
            "run_id": tache.run_id,
            "succes": resultat.succes,
            "nature": resultat.nature,
            "motif": resultat.motif,
            # D50/ADR-050 — contexte épinglé transporté par le workflow (durable dans
            # l'historique Temporal) et transmis tel quel à validate_step.
            "contexte": contexte.model_dump(mode="json"),
        }

    return await asyncio.to_thread(_impl)


# -- ValidateStep ------------------------------------------------------------------


@activity.defn
async def validate_step(
    slug: str,
    fonctionnalite: str,
    etape: str,
    succes_recipe: bool,
    contexte: dict[str, Any],
) -> dict[str, Any]:
    """Validation d'une étape (§7.1/D51, ADR-051) — contrôles **jamais délégués à
    Goose** (« celui qui exécute le travail ne juge pas son résultat »).

    **Contexte épinglé (D50/ADR-050)** : ``contexte`` est l'instantané immuable produit
    par ``run_recipe`` au début de l'étape — mode, contrôles, appréciations, source de
    la checklist et drapeaux du squelette ne sont plus relus dans la configuration ici.
    Seul le **graphe effectif** est rechargé à la borne (§3.5/D20) pour le routage : une
    modification de configuration faite pendant la Recipe s'applique à l'étape suivante.

    **Critères évalués critère par critère (D51/ADR-051)** :

    - le **plancher** §3.1 (Recipe conclue + marqueur ``livrable.md`` présent) conditionne
      le verdict global mais ne rend **aucun** critère satisfait ;
    - chaque **contrôle déterministe** épinglé est évalué sur des faits observables
      (filesystem, contrat gelé) → ``passed`` / ``failed`` / ``not_applicable`` avec
      preuve ou motif ;
    - chaque **dimension d'appréciation** épinglée vaut ``requires_human`` — jamais
      ``passed`` par la machine ; elle est recueillie à la porte humaine (mode
      humain/mixte, §7.2) et affichée à l'interface.

    Retourne le mode épinglé (le workflow attend les signaux humains pour ``humain`` et
    ``mixte``, matrice §7.2 — l'ancre humaine de ``delivery`` est non supprimable, D30)."""

    def _impl() -> dict[str, Any]:
        racine = _racine(slug)
        try:
            etape_pos = Position(etape)
        except ValueError as exc:
            raise ApplicationError(
                f"étape « {etape} » inconnue (§3.1)", non_retryable=True
            ) from exc
        try:
            ctx = ContexteValidation.model_validate(contexte)
        except ValidationError as exc:
            raise ApplicationError(
                "contexte de validation absent ou non conforme (D50/ADR-050)",
                non_retryable=True,
            ) from exc
        if ctx.etape is not etape_pos:
            raise ApplicationError(
                f"contexte de validation de « {ctx.etape.value} » incompatible avec "
                f"l'étape « {etape} » (D50/ADR-050)",
                non_retryable=True,
            )

        livrable = chemin_position(racine, etape_pos) / fonctionnalite / LIVRABLE_MARQUEUR
        dossier = livrable.parent

        # 1. Plancher §3.1 — Recipe conclue + marqueur livrable présent (fait observable).
        #    Le plancher ne rend AUCUN critère satisfait : chaque contrôle est évalué
        #    pour lui-même (D51, audit P1-04).
        plancher_ok = bool(succes_recipe) and livrable.is_file() and not livrable.is_symlink()

        # 2. Contrôles déterministes épinglés — un verdict par critère, preuve ou motif.
        verdicts = evaluer_controles(etape_pos, ctx.controles, dossier)

        # 3. Dimensions d'appréciation épinglées — toujours requires_human, jamais passed.
        for index, libelle in enumerate(ctx.appreciations, start=1):
            verdicts.append(
                VerdictCritere(
                    id=f"appreciation:{index}",
                    nature="appreciation",
                    libelle=libelle,
                    verdict="requires_human",
                )
            )

        echecs = [
            v for v in verdicts if v.nature == "controle" and v.verdict == "failed"
        ]
        appreciations_en_automatique = (
            bool(ctx.appreciations) and ctx.mode is ModeValidation.AUTOMATIQUE
        )
        deterministe = plancher_ok and not echecs and not appreciations_en_automatique

        motif_echec: str | None = None
        if not plancher_ok:
            motif_echec = (
                "plancher §3.1 non tenu : Recipe en échec"
                if not succes_recipe
                else "plancher §3.1 non tenu : marqueur livrable absent"
            )
        elif echecs:
            motif_echec = "contrôles en échec : " + " ; ".join(
                f"{v.id} — {v.motif}" if v.motif else v.id for v in echecs
            )
        elif appreciations_en_automatique:
            motif_echec = (
                "appréciations en mode automatique — aucune porte humaine (§7.2, D51)"
            )

        # Seul le graphe de routage est relu à la borne (§3.5/D20) — la nouvelle
        # configuration s'applique à l'étape suivante (D50/ADR-050).
        workflow_resolu = resoudre_workflow(_reglages_factory(), slug)
        graphe = construire_graphe_effectif(
            workflow_resolu.etapes_activees, workflow_resolu.arcs
        )
        # D49/ADR-049 (P1-02) — règle de routage unique et pure (features/graph.py) :
        # test concluant → successeur effectif hors correction ; test non concluant →
        # correction si l'arc effectif existe, sinon blocked (§8.4) ; delivery → None
        # (ancre humaine D17, completed géré par le workflow). Jamais de codage en dur.
        prochaine: Position | None = prochaine_etape(etape_pos, deterministe, graphe)

        criteres_json = [verdict.model_dump(mode="json") for verdict in verdicts]
        donnees: dict[str, Any] = {
            "etape": etape,
            "mode": ctx.mode.value,
            "deterministe_valide": deterministe,
            "criteres": criteres_json,
            "criteres_source": ctx.criteres_source,
            "recipe_reference": ctx.recipe_reference,
            "empreinte_recipe": ctx.empreinte_recipe,
        }
        if echecs:
            donnees["controles_en_echec"] = [v.id for v in echecs]
        if motif_echec is not None:
            donnees["motif_echec"] = motif_echec
        EcrivainJournal(racine).consigner(
            CategorieJournal.RESULTATS_VALIDATIONS, fonctionnalite, **donnees
        )
        return {
            "mode": ctx.mode.value,
            "deterministe_valide": deterministe,
            "prochaine_etape": prochaine.value if prochaine is not None else None,
            "criteres": criteres_json,  # verdicts structurés — interface E10.10 (D51)
            "criteres_source": ctx.criteres_source,
            "requires_human": any(
                verdict.verdict == "requires_human" for verdict in verdicts
            ),
        }

    return await asyncio.to_thread(_impl)


# -- RestoreMisplacedFolder / ReconstructFeature (catalogue D39 pt 4 — complétude) ----


@activity.defn
async def restore_misplaced_folder(slug: str, fonctionnalite: str, cible: str) -> dict[str, Any]:
    """§10.1/§11.1 — remise en place tracée (identité établie par la trace du journal,
    scanner) ;Abstention sinon — jamais de mouvement arbitraire. Enveloppes du chemin
    d'intégrité exécuté par le lanceur sous verrou (primitives §9.3)."""

    def _impl() -> dict[str, Any]:
        racine = _racine(slug)
        try:
            cible_pos = Position(cible)
        except ValueError as exc:
            raise ApplicationError(
                f"position cible « {cible} » inconnue (§3.1)", non_retryable=True
            ) from exc
        try:
            remise_en_place(racine, fonctionnalite, cible_pos)
        except (MouvementRefuseError, FonctionnaliteIntrouvableError) as exc:
            raise ApplicationError(f"remise en place refusée : {exc}", non_retryable=True) from exc
        return {"cible": cible}

    return await asyncio.to_thread(_impl)


@activity.defn
async def reconstruct_feature(
    slug: str, fonctionnalite: str, cible: str | None = None
) -> dict[str, Any]:
    """§10.2/§11.2 (D24) — reconstruction du squelette depuis le journal, sans invention
    de contenu ; régime non-électible jusqu'à complétion humaine (§4.2)."""

    def _impl() -> dict[str, Any]:
        racine = _racine(slug)
        cible_pos: Position | None = None
        if cible is not None:
            try:
                cible_pos = Position(cible)
            except ValueError as exc:
                raise ApplicationError(
                    f"position cible « {cible} » inconnue (§3.1)", non_retryable=True
                ) from exc
        else:  # sans cible fournie — la dernière trace du journal fait foi (D24)
            cible_pos = traces_positions(EcrivainJournal(racine).lire_evenements()).get(
                fonctionnalite
            )
        ok, motif = reconstruire(racine, fonctionnalite, cible_pos)
        if not ok:
            raise ApplicationError(f"reconstruction impossible : {motif}", non_retryable=True)
        return {"motif": motif}

    return await asyncio.to_thread(_impl)
