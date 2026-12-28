"""Jalon E10.5 — lanceur unique (D12/§6.3) : validation TOCTOU a–e, dispatch par
nature, rename atomique ``pending/ → consumed|rejected`` ; chemins d'intégrité
(§10.1 remise en place, §10.2 reconstruction). Tests unitaires sur filesystem
temporaire avec faux lanceur déterministe — sans serveur Temporal (C1) ; le câblage
réel est testé dans ``test_temporal_integration.py``."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest

from orchestrator.config import (
    ExecutionReglages,
    FactorySettings,
    ProjetInscrit,
    Settings,
    SurchargesProjet,
    resoudre_bornes,
    resoudre_workflow,
)
from orchestrator.features.contract import FeatureYaml, decharger, serialiser
from orchestrator.features.mouvements import ExecutionEnCoursError, localiser
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal, TypeFinExecution
from orchestrator.scanner.intentions import NatureIntention, nouvelle_intention
from orchestrator.workflows.integrite import remise_en_place
from orchestrator.workflows.lancement import (
    ResultatConsommation,
    _workflows_ouverts,
    boucle_lancement,
    consommer_intention,
)
from orchestrator.workflows.taches import DonneesLancement

# -- Aides -------------------------------------------------------------------------


def _reglages(racine: Path, *, surcharges: SurchargesProjet | None = None) -> Settings:
    return Settings(
        factory=FactorySettings(projets={"demo": ProjetInscrit(root=racine, surcharges=surcharges)})
    )


def _projet(tmp_path: Path) -> tuple[Path, Settings]:
    racine = tmp_path / "demo"
    (racine / "states").mkdir(parents=True)  # ADR-045/D45 — positions nestées sous states/
    for position in Position:
        (racine / "states" / str(position)).mkdir()
    (racine / "recipes").mkdir()
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    return racine, _reglages(racine)


def _deposer(
    racine: Path,
    nom: str,
    position: Position,
    *,
    description: str | None = "d",
    criteres: list[str] | None = None,
    pre_blocage: Position | None = None,
) -> Path:
    dossier = racine / "states" / str(position) / nom
    dossier.mkdir()
    document = FeatureYaml(
        description=description,
        criteres_acceptation=criteres if criteres is not None else ["c"],
        position_pre_blocage=pre_blocage,
    )
    (dossier / "feature.yaml").write_text(serialiser(document), encoding="utf-8")
    return dossier


def _intention(
    racine: Path,
    nom: str,
    kind: NatureIntention,
    *,
    source: Position | None = None,
    cible: Position | None = None,
) -> Path:
    intention = nouvelle_intention(
        "demo",
        nom,
        kind,
        position_source=source.value if source is not None else None,
        position_cible=cible.value if cible is not None else None,
        tick_id="tick-test",
    )
    chemin = racine / ".orchestrator" / "intents" / "pending" / f"{intention.intent_id}.json"
    chemin.write_text(intention.vers_json(), encoding="utf-8")
    return chemin


class FauxLanceur:  # LanceurTemporal déterministe — enregistre les appels
    def __init__(
        self,
        *,
        workflow_ouvert: bool = False,
        pannes: int = 0,
        course_deja_ouvert: bool = False,
    ) -> None:
        self.workflow_ouvert = workflow_ouvert
        self.pannes = pannes  # échecs techniques de démarrage simulés (P1-06)
        # P1-R1 : un workflow apparaît entre le signal (false) et le démarrage —
        # ``demarrer`` répond alors ``None`` (exactement-fois natif, D12/D39).
        self.course_deja_ouvert = course_deja_ouvert
        self.demarrages: list[DonneesLancement] = []
        self.signaux: list[tuple[str, str, str, dict[str, str]]] = []

    async def demarrer(self, entree: DonneesLancement) -> str | None:
        self.demarrages.append(entree)
        if self.pannes > 0:
            self.pannes -= 1
            raise RuntimeError("Temporal indisponible (panne simulée)")
        if self.course_deja_ouvert:
            return None
        return None if self.workflow_ouvert else f"{entree.slug}::{entree.fonctionnalite}"

    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        self.signaux.append((slug, nom, signal_name, payload))
        return self.workflow_ouvert


def _consommer(chemin: Path, reglages: Settings, lanceur: FauxLanceur) -> ResultatConsommation:
    return asyncio.run(consommer_intention(chemin, reglages, lanceur))


def _journal(racine: Path) -> list[dict[str, Any]]:
    chemin = racine / ".orchestrator" / "journal" / "events.jsonl"
    if not chemin.exists():
        return []
    lignes = chemin.read_text(encoding="utf-8").splitlines()
    return [json.loads(ligne) for ligne in lignes if ligne.strip()]


def _deplace(racine: Path, nom: str) -> tuple[Position, dict[str, Any]]:
    position, _ = localiser(racine, nom)
    contrat_path = racine / "states" / str(position) / nom / "feature.yaml"
    document = (
        decharger(contrat_path.read_text(encoding="utf-8")) if contrat_path.exists() else None
    )
    charges = document.model_dump() if document is not None else {}
    return position, charges


# -- Élection : ouverture de workflow (§6.3, D12) --------------------------------------


def test_election_ouvre_workflow_et_consomme(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    lanceur = FauxLanceur()

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme" and resultat.workflow_id == "demo::f"
    assert len(lanceur.demarrages) == 1
    entree = lanceur.demarrages[0]
    assert entree.position_initiale is Position.READY
    assert entree.prochaine_etape is Position.ANALYSIS  # graphe effectif à la consommation
    assert (chemin.parent.parent / "consumed" / chemin.name).is_file()  # rename atomique §6.3
    # Correctif §5.1 — mouvement synchrone avant ouverture : dossier déjà en place
    assert _deplace(racine, "f")[0] is Position.ANALYSIS
    deplacements = [e for e in _journal(racine) if e["categorie"] == "Déplacements de dossiers"]
    assert [(e["donnees"]["source"], e["donnees"]["cible"]) for e in deplacements] == [
        ("ready", "analysis")
    ]  # journal d'abord (D24)
    gels = [
        e for e in _journal(racine)
        if e["categorie"] == "Transitions" and "fige" in e.get("donnees", {})
    ]
    assert len(gels) == 1  # D41 — photographie gelée consignée par le lanceur
    assert gels[0]["donnees"]["fige"] == {"description": "d", "criteres_acceptation": ["c"]}


def test_election_workflow_deja_ouvert_consomme_sans_rejet(tmp_path: Path) -> None:
    """P1-06/D57 — exactement-fois natif (D12/D39) : un workflow est déjà ouvert pour
    la fonctionnalité (course concurrente ou démarrage antérieur réussi dont la réponse
    s'est perdue) — le lancement est effectif, l'intention est soldée (``consumed``),
    aucun rejet « intention périmée » n'est consigné."""
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)

    resultat = _consommer(chemin, reglages, FauxLanceur(workflow_ouvert=True))

    assert resultat.statut == "consomme" and "exactement-fois" in (resultat.motif or "")
    assert resultat.workflow_id == "demo::f"
    assert (chemin.parent.parent / "consumed" / chemin.name).is_file()
    rejets = [
        e for e in _journal(racine)
        if e["categorie"] == "Erreurs techniques et fonctionnelles"
        and e.get("donnees", {}).get("nature") == "intention périmée"
    ]
    assert rejets == []  # plus de fausse « intention périmée » (P1-06/D57)
    assert _deplace(racine, "f")[0] is Position.ANALYSIS


# -- Validation TOCTOU a–e (§6.3 — solde §14 pt 7) --------------------------------------


def test_toctou_a_position_changee(tmp_path: Path) -> None:
    # L'intention est un indice — le filesystem à la consommation fait autorité
    # (hors reprise de lancement P1-06 : dossier revenu en backlog).
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.BACKLOG)  # déplacée depuis la détection
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)

    lanceur = FauxLanceur()

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "rejete" and "position changée" in (resultat.motif or "")
    assert lanceur.demarrages == []  # aucune ouverture — le refus précède tout lancement


def test_toctou_a_dossier_absent(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)  # aucun dossier — détection périmée
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "dossier absent" in (resultat.motif or "")


def test_toctou_b_contrat_invalide(tmp_path: Path) -> None:
    # §9.4/D7 — clés inconnues : le contrat clos rejette, l'intention est périmée.
    racine, reglages = _projet(tmp_path)
    dossier = _deposer(racine, "f", Position.READY)
    (dossier / "feature.yaml").write_text("description: d\ncle_inconnue: 1\n", encoding="utf-8")
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "non conforme" in (resultat.motif or "")


def test_toctou_b_invariant_violé(tmp_path: Path) -> None:
    # §9.4 — position_pre_blocage non nulle hors blocked : invariant violé à la consommation.
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY, pre_blocage=Position.TEST)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "invariant" in (resultat.motif or "")


def test_toctou_e_sequentialite_etape_occupee(tmp_path: Path) -> None:
    # §5.1 — aucune autre fonctionnalité n'occupe une étape d'exécution (dérivé filesystem)
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    _deposer(racine, "g", Position.ANALYSIS)  # g occupe l'étape
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "séquentialité §5.1" in (resultat.motif or "")


def test_toctou_e_arret_global(tmp_path: Path) -> None:
    # §5.3 — blocked arrête tout le projet jusqu'à intervention humaine explicite
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    _deposer(racine, "g", Position.BLOCKED, pre_blocage=Position.TEST)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "arrêt global" in (resultat.motif or "")


def test_toctou_admission_revérifiée(tmp_path: Path) -> None:
    # §4.2/D27 — le verdict d'admission est recalculé à la consommation, jamais stocké
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY, criteres=[])  # critères vides — non admis
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "non admis" in (resultat.motif or "")


def test_election_compression_graphe_a_la_consommation(tmp_path: Path) -> None:
    # §3.5/D20 — décision prise à la consommation : analysis désactivée → compression
    surcharges = SurchargesProjet(
        enabled_steps=[  # sans ANALYSIS — ready se relie directement à specifications
            Position.SPECIFICATIONS,
            Position.ARCHITECTURE,
            Position.DEVELOPMENT,
            Position.TEST,
            Position.CORRECTION,
            Position.DELIVERY,
        ]
    )
    racine = tmp_path / "demo"
    (racine / "states").mkdir(parents=True)  # ADR-045/D45 — positions nestées sous states/
    for position in Position:
        (racine / "states" / str(position)).mkdir()
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    reglages = _reglages(racine, surcharges=surcharges)
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    lanceur = FauxLanceur()

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme"
    assert lanceur.demarrages[0].prochaine_etape is Position.SPECIFICATIONS
    assert _deplace(racine, "f")[0] is Position.SPECIFICATIONS  # mouvement synchrone (§5.1)


def test_election_une_seule_par_projet_et_par_cycle(tmp_path: Path) -> None:
    # §5.1/§5.2 — au plus une élection par projet et par cycle ; ordre alphabétique
    # des noms de fonctionnalité (le nom de fichier uuid4 ne porte aucun sens d'ordre) ;
    # les autres attendent pending — aucun bruit de rejet.
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "zebre", Position.READY)  # déposées dans le désordre — §5.2 fait foi
    _deposer(racine, "alpha", Position.READY)
    chemin_alpha = _intention(racine, "alpha", NatureIntention.ELECTION, source=Position.READY)
    chemin_zebre = _intention(racine, "zebre", NatureIntention.ELECTION, source=Position.READY)
    arreter = asyncio.Event()
    lanceur = FauxLanceur()

    def obtenir_reglages() -> Settings:
        arreter.set()  # un seul cycle — arrêt gracieux §8.5
        return reglages

    asyncio.run(boucle_lancement(obtenir_reglages, arreter, lanceur))

    assert [entree.fonctionnalite for entree in lanceur.demarrages] == ["alpha"]  # §5.2
    assert (chemin_alpha.parent.parent / "consumed" / chemin_alpha.name).is_file()
    assert chemin_zebre.is_file()  # attend pending — trace du scanner conservée (D40)
    assert _deplace(racine, "alpha")[0] is Position.ANALYSIS  # §5.1 — mouvement synchrone
    assert _deplace(racine, "zebre")[0] is Position.READY  # non élue — séquentialité
    erreurs = [e for e in _journal(racine)
               if e["categorie"] == "Erreurs techniques et fonctionnelles"]
    assert erreurs == []  # aucune trace — pas de bruit (§5.1/§5.3)


def test_election_attend_silencieusement_projet_occupe(tmp_path: Path) -> None:
    # §5.1 — tant qu'une étape est occupée, l'élection attend pending : ni rejet,
    # ni trace « intention périmée » (§6.3 ne trace que les périmées véritables).
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "g", Position.ANALYSIS)  # g occupe l'étape
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    arreter = asyncio.Event()
    lanceur = FauxLanceur()

    def obtenir_reglages() -> Settings:
        arreter.set()  # un seul cycle — projet occupé §5.1
        return reglages

    asyncio.run(boucle_lancement(obtenir_reglages, arreter, lanceur))

    assert chemin.is_file()  # toujours pending — reconsommption au prochain cycle (D40)
    assert lanceur.demarrages == []  # aucune ouverture — séquentialité §5.1
    erreurs = [e for e in _journal(racine)
               if e["categorie"] == "Erreurs techniques et fonctionnelles"]
    assert erreurs == []  # aucune trace — pas de bruit (§5.1/§5.3)


def test_election_consommee_des_que_projet_libere(tmp_path: Path) -> None:
    # §5.1 — dès que l'étape est libérée (g achevée), l'élection pending est consommée.
    racine, reglages = _projet(tmp_path)
    dossier_g = _deposer(racine, "g", Position.ANALYSIS)  # g occupe l'étape
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    lanceur = FauxLanceur()

    premier_arret = asyncio.Event()

    def obtenir_reglages_occupe() -> Settings:
        premier_arret.set()  # un seul cycle — projet occupé §5.1
        return reglages

    asyncio.run(boucle_lancement(obtenir_reglages_occupe, premier_arret, lanceur))
    assert chemin.is_file() and lanceur.demarrages == []  # attend silencieusement

    dossier_g.rename(racine / "states" / "completed" / "g")  # g achevé — étape libérée
    second_arret = asyncio.Event()

    def obtenir_reglages_libre() -> Settings:
        second_arret.set()  # un seul cycle — projet libre §5.1
        return reglages

    asyncio.run(boucle_lancement(obtenir_reglages_libre, second_arret, lanceur))

    assert (chemin.parent.parent / "consumed" / chemin.name).is_file()
    assert len(lanceur.demarrages) == 1 and lanceur.demarrages[0].fonctionnalite == "f"
    assert _deplace(racine, "f")[0] is Position.ANALYSIS  # mouvement synchrone (§5.1)


# -- Reprise bloquée (§8.4/D21) ----------------------------------------------------------


def test_reprise_signal_workflow_ouvert(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    lanceur = FauxLanceur(workflow_ouvert=True)

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme" and not lanceur.demarrages
    slug, nom, signal_name, payload = lanceur.signaux[0]
    assert (slug, nom, signal_name) == ("demo", "f", "reprise")
    assert payload["intent_id"]  # déduplication par intent_id (D40)


def test_reprise_redemarrage_defensif(tmp_path: Path) -> None:
    # Aucun workflow ouvert (historique perdu) — nouvelle ouverture depuis la position consignée
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    lanceur = FauxLanceur(workflow_ouvert=False)

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme"
    entree = lanceur.demarrages[0]
    assert entree.position_initiale is Position.BLOCKED and entree.pre_blocage is Position.ANALYSIS


def test_reprise_sans_position_consignee_refusee(tmp_path: Path) -> None:
    # D21 — sortie unique de blocked sous autorisation ; sans position consignée, rien
    racine, reglages = _projet(tmp_path)
    dossier = _deposer(racine, "f", Position.BLOCKED)  # pre_blocage null — incohérent…
    document = decharger((dossier / "feature.yaml").read_text(encoding="utf-8"))
    assert document.position_pre_blocage is None  # …mais l'invariant §9.4 le refusera d'abord
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    resultat = _consommer(chemin, reglages, FauxLanceur(workflow_ouvert=True))
    assert resultat.statut == "rejete"  # (b) invariant — puis jamais de signal


def test_reprise_consignee_aux_journaux_voie_signal(tmp_path: Path) -> None:
    # E10.6 — §8.4 traçabilité : chaque reprise est journalisée (« Reprises »), avec
    # la date et la nature, sans identité d'acteur (D16). Aucune clé ``autorisation`` :
    # l'événement **constate** la reprise consommée, il ne l'autorise pas — la passe 6
    # du scanner (détection de l'autorisation de l'interface) ne le redétectera pas.
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    lanceur = FauxLanceur(workflow_ouvert=True)

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme"
    (reprise,) = [e for e in _journal(racine) if e["categorie"] == "Reprises"]
    assert reprise["fonctionnalite"] == "f"  # traçabilité par fonctionnalité (§12)
    assert reprise["donnees"]["nature"] == "deblocage"  # la nature de l'interruption (§8.4)
    assert reprise["donnees"]["intent_id"]  # traçabilité jusqu'à l'intention consommée
    assert "autorisation" not in reprise["donnees"]  # constate, n'autorise pas


def test_reprise_consignee_voie_redemarrage(tmp_path: Path) -> None:
    # Voie du redémarrage défensif (historique perdu — §8.4) : même traçabilité,
    # consignée après l'ouverture réussie du workflow (jamais sur un rejet).
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    lanceur = FauxLanceur(workflow_ouvert=False)

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme" and len(lanceur.demarrages) == 1
    reprises = [e for e in _journal(racine) if e["categorie"] == "Reprises"]
    assert len(reprises) == 1 and reprises[0]["donnees"]["nature"] == "deblocage"


def test_reprise_redemarrage_temporal_indisponible_differe(tmp_path: Path) -> None:
    """P1-R1 — panne Temporal au redémarrage défensif : état transitoire, jamais un
    rejet. L'intention reste pending (autorisation de reprise non consommée, aucun
    rejet tracé) ; au cycle suivant, succès sans double workflow ni double événement."""
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    lanceur = FauxLanceur(workflow_ouvert=False, pannes=1)

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "differe"
    assert chemin.exists()  # toujours pending — aucune consommation, aucun rejet
    assert not [e for e in _journal(racine) if e["categorie"] == "Reprises"]

    # Cycle suivant — environnement réparé : la reprise aboutit une seule fois.
    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme"
    assert len(lanceur.demarrages) == 2  # un essai en panne, un réussi — jamais doublé
    reprises = [e for e in _journal(racine) if e["categorie"] == "Reprises"]
    assert len(reprises) == 1  # traçabilité §8.4 unique
    assert not chemin.exists()  # renommée consumed/ par la consommation


def test_reprise_workflow_deja_ouvert_consomme_et_consigne(tmp_path: Path) -> None:
    """P1-R1 — sémantique unifiée avec l'élection : ``None`` (workflow déjà ouvert,
    exactement-fois natif D12/D39) solde l'intention ET conserve la traçabilité §8.4
    (auparavant « rejete » sans événement « Reprises » — perte de l'autorisation)."""
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    lanceur = FauxLanceur(course_deja_ouvert=True)  # signaler false puis demarrer → None

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme"
    assert "exactement-fois" in (resultat.motif or "")
    assert len(lanceur.demarrages) == 1
    assert not chemin.exists()  # intention soldée (consumed/)
    reprises = [e for e in _journal(racine) if e["categorie"] == "Reprises"]
    assert len(reprises) == 1  # §8.4 conservée même sur la voie exactement-fois


# -- D55/ADR-055 — reprise d'une étape désactivée (audit P0-03, §3.6/D21) -----------------


def _surcharges_sans(*exclues: Position) -> SurchargesProjet:
    return SurchargesProjet(
        enabled_steps=[etape for etape in ETAPES_EXECUTION if etape not in exclues]
    )


def test_reprise_etape_pre_blocage_desactivee_refusee(tmp_path: Path) -> None:
    # P0-03 — étape pré-blocage désactivée avant la consommation : reprise non admise
    # (§3.6/D21), intention rejetée avec motif clair, aucun signal, aucun démarrage de
    # workflow, aucune reprise consommée (pas d'événement « Reprises »), dossier en blocked.
    racine, _ = _projet(tmp_path)
    reglages = _reglages(racine, surcharges=_surcharges_sans(Position.ANALYSIS))
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    lanceur = FauxLanceur(workflow_ouvert=True)

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "rejete"
    assert "désactivée" in (resultat.motif or "") and "analysis" in (resultat.motif or "")
    assert lanceur.signaux == [] and lanceur.demarrages == []  # aucun signal, aucun workflow
    assert _deplace(racine, "f")[0] is Position.BLOCKED  # aucun déplacement hors blocked
    assert not [e for e in _journal(racine) if e["categorie"] == "Reprises"]
    assert (chemin.parent.parent / "rejected" / chemin.name).is_file()  # rejet tracé (§6.3)
    traces = [
        e
        for e in _journal(racine)
        if "désactivée" in str(e.get("donnees", {}).get("motif", ""))
    ]
    assert traces  # motif clair consigné (nature « intention périmée »)


def test_reprise_etape_desactivee_entre_emission_et_consommation(tmp_path: Path) -> None:
    # P0-03 — l'étape est active à l'émission de l'intention, désactivée avant sa
    # consommation (configuration relue au chargement, D20) : l'intention est périmée.
    racine, _ = _projet(tmp_path)
    reglages_emission = _reglages(racine)
    actives_emission = resoudre_workflow(reglages_emission.factory, "demo").etapes_activees
    assert Position.ANALYSIS in actives_emission  # active au moment de l'émission
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    reglages_consommation = _reglages(racine, surcharges=_surcharges_sans(Position.ANALYSIS))
    lanceur = FauxLanceur(workflow_ouvert=False)

    resultat = _consommer(chemin, reglages_consommation, lanceur)

    assert resultat.statut == "rejete" and "désactivée" in (resultat.motif or "")
    assert lanceur.signaux == [] and lanceur.demarrages == []
    assert _deplace(racine, "f")[0] is Position.BLOCKED


def test_reprise_etape_reactivee_avant_consommation_permise(tmp_path: Path) -> None:
    # P0-03 — étape réactivée avant la consommation : la configuration effective
    # gouverne la décision, la reprise est admise et l'autorisation est consommée.
    racine, _ = _projet(tmp_path)
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    reglages = _reglages(racine)  # toutes les étapes actives — étape réactivée
    lanceur = FauxLanceur(workflow_ouvert=True)

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme"
    assert len(lanceur.signaux) == 1 and lanceur.signaux[0][2] == "reprise"
    reprises = [e for e in _journal(racine) if e["categorie"] == "Reprises"]
    assert len(reprises) == 1 and reprises[0]["donnees"]["nature"] == "deblocage"


def test_reprise_etape_reactivee_sans_workflow_rouvre_vers_pre_blocage(tmp_path: Path) -> None:
    # Voie du redémarrage (aucun workflow ouvert) : la reprise n'est admise que si
    # l'étape pré-blocage est active — le workflow est rouvert depuis blocked.
    racine, _ = _projet(tmp_path)
    _deposer(racine, "f", Position.BLOCKED, pre_blocage=Position.DEVELOPMENT)
    chemin = _intention(racine, "f", NatureIntention.REPRISE_BLOQUEE, source=Position.BLOCKED)
    lanceur = FauxLanceur(workflow_ouvert=False)

    resultat = _consommer(chemin, _reglages(racine), lanceur)

    assert resultat.statut == "consomme" and len(lanceur.demarrages) == 1
    entree = lanceur.demarrages[0]
    assert entree.position_initiale is Position.BLOCKED
    assert entree.pre_blocage is Position.DEVELOPMENT


# -- Désactivation d'étape (§3.5/D21) ------------------------------------------------------


def test_desactivation_sans_workflow_mouvement_direct(tmp_path: Path) -> None:
    surcharges = SurchargesProjet(
        enabled_steps=[  # sans ANALYSIS — l'étape occupée est abandonnée (D21)
            Position.SPECIFICATIONS,
            Position.ARCHITECTURE,
            Position.DEVELOPMENT,
            Position.TEST,
            Position.CORRECTION,
            Position.DELIVERY,
        ]
    )
    racine = tmp_path / "demo"
    (racine / "states").mkdir(parents=True)  # ADR-045/D45 — positions nestées sous states/
    for position in Position:
        (racine / "states" / str(position)).mkdir()
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    reglages = _reglages(racine, surcharges=surcharges)
    _deposer(racine, "f", Position.ANALYSIS)
    chemin = _intention(
        racine, "f", NatureIntention.DESACTIVATION_ETAPE,
        source=Position.ANALYSIS, cible=Position.BLOCKED,
    )

    resultat = _consommer(chemin, reglages, FauxLanceur(workflow_ouvert=False))

    assert resultat.statut == "consomme"
    position, charges = _deplace(racine, "f")
    assert position is Position.BLOCKED
    assert charges["position_pre_blocage"] == "analysis"  # D21 — écrite avant le mouvement
    assert "désactivée" in str(charges["raison_blocage"])
    deplacements = [e for e in _journal(racine) if e["categorie"] == "Déplacements de dossiers"]
    assert any(e.get("donnees", {}).get("cible") == "blocked" for e in deplacements)  # D24


def test_desactivation_workflow_ouvert_signal(tmp_path: Path) -> None:
    # §3.5 — blocage après terminaison normale d'une Recipe en cours : le workflow décide
    surcharges = SurchargesProjet(
        enabled_steps=[Position.SPECIFICATIONS, Position.ARCHITECTURE, Position.DEVELOPMENT,
                       Position.TEST, Position.CORRECTION, Position.DELIVERY]
    )
    racine = tmp_path / "demo"
    (racine / "states").mkdir(parents=True)  # ADR-045/D45 — positions nestées sous states/
    for position in Position:
        (racine / "states" / str(position)).mkdir()
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    reglages = _reglages(racine, surcharges=surcharges)
    _deposer(racine, "f", Position.ANALYSIS)
    chemin = _intention(
        racine, "f", NatureIntention.DESACTIVATION_ETAPE,
        source=Position.ANALYSIS, cible=Position.BLOCKED,
    )
    lanceur = FauxLanceur(workflow_ouvert=True)

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme"
    assert lanceur.signaux[0][2] == "desactivation"  # aucun mouvement direct — le workflow gère
    assert localiser(racine, "f")[0] is Position.ANALYSIS


def test_desactivation_etape_reaktivee_perimee(tmp_path: Path) -> None:
    # §3.5 — étape réactivée entre la détection et la consommation : intention périmée
    racine, reglages = _projet(tmp_path)  # configuration par défaut — toutes les étapes actives
    _deposer(racine, "f", Position.ANALYSIS)
    chemin = _intention(
        racine, "f", NatureIntention.DESACTIVATION_ETAPE,
        source=Position.ANALYSIS, cible=Position.BLOCKED,
    )
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "réactivée" in (resultat.motif or "")


# -- Remise en place (§10.1/§11.1) ----------------------------------------------------------


def test_remise_en_place_tracée(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    EcrivainJournal(racine).consigner(  # trace du journal — identité établie (D24)
        CategorieJournal.DEPLACEMENTS_DOSSIERS, "f", source="ready", cible="analysis"
    )
    _deposer(racine, "f", Position.DEVELOPMENT)  # déplacé à la main hors arcs
    chemin = _intention(
        racine, "f", NatureIntention.REMISE_EN_PLACE, source=Position.DEVELOPMENT,
        cible=Position.ANALYSIS,
    )

    resultat = _consommer(chemin, reglages, FauxLanceur())

    assert resultat.statut == "consomme"
    assert localiser(racine, "f")[0] is Position.ANALYSIS  # remis en place, tracé
    deplacements = [e for e in _journal(racine) if e["categorie"] == "Déplacements de dossiers"]
    assert any(
        e.get("donnees", {}).get("source") == "development"
        and e.get("donnees", {}).get("cible") == "analysis"
        for e in deplacements
    )


def test_remise_en_place_deja_en_place_perimee(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    EcrivainJournal(racine).consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS, "f", source="ready", cible="analysis"
    )
    _deposer(racine, "f", Position.ANALYSIS)  # déjà en place — rien à corriger
    chemin = _intention(
        racine, "f", NatureIntention.REMISE_EN_PLACE, source=Position.ANALYSIS,
        cible=Position.ANALYSIS,
    )
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "déjà en place" in (resultat.motif or "")


# -- Reconstruction (§10.2/§11.2, D24) --------------------------------------------------------


def test_reconstruction_pre_gel_yaml_vide_non_electible(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    EcrivainJournal(racine).consigner(  # dernière trace : ready — jamais atteint analysis
        CategorieJournal.DEPLACEMENTS_DOSSIERS, "f", source="backlog", cible="ready"
    )
    chemin = _intention(racine, "f", NatureIntention.RECONSTRUCTION, cible=Position.READY)

    resultat = _consommer(chemin, reglages, FauxLanceur())

    assert resultat.statut == "consomme"
    contrat = racine / "states" / "ready" / "f" / "feature.yaml"
    assert contrat.is_file()  # squelette reconstruit — nom et position d'origine (§10.2)
    document = decharger(contrat.read_text(encoding="utf-8"))
    assert document.description is None and document.criteres_acceptation == []  # cas pré-gel
    assert "reconstruite:f" in (racine / ".orchestrator" / "journal" / "events.jsonl").read_text(
        encoding="utf-8"
    )  # régime non-électible signalé aux journaux seulement (D31/D5)
    deplacements = [e for e in _journal(racine) if e["categorie"] == "Déplacements de dossiers"]
    assert any(  # journal d'abord (D24) — source nulle, reconstruction tracée
        e.get("donnees", {}).get("reconstruction") is True for e in deplacements
    )


def test_reconstruction_exigences_gelees_restaurtees_telles_quelles(tmp_path: Path) -> None:
    # §4.3/D41 — description et critères tels qu'au gel (photographie « Transitions »)
    racine, reglages = _projet(tmp_path)
    ecrivain = EcrivainJournal(racine)
    ecrivain.consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS, "f", source="ready", cible="analysis"
    )
    ecrivain.consigner(
        CategorieJournal.TRANSITIONS,
        "f",
        source="ready",
        cible="analysis",
        fige={"description": "d gelée", "criteres_acceptation": ["c1", "c2"]},
    )
    chemin = _intention(racine, "f", NatureIntention.RECONSTRUCTION, cible=Position.ANALYSIS)

    resultat = _consommer(chemin, reglages, FauxLanceur())

    assert resultat.statut == "consomme"
    document = decharger(
        (racine / "states" / "analysis" / "f" / "feature.yaml").read_text(encoding="utf-8")
    )
    assert document.description == "d gelée"  # jamais réécrit, aucun contenu inventé (D24)
    assert document.criteres_acceptation == ["c1", "c2"]


def test_reconstruction_dossier_present_sans_objet(tmp_path: Path) -> None:
    # (a inversée) — le dossier est réapparu : ce n'est plus une suppression (§10.2)
    racine, reglages = _projet(tmp_path)
    EcrivainJournal(racine).consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS, "f", source="ready", cible="analysis"
    )
    _deposer(racine, "f", Position.ANALYSIS)  # réapparu entre-temps
    chemin = _intention(racine, "f", NatureIntention.RECONSTRUCTION, cible=Position.ANALYSIS)
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "sans objet" in (resultat.motif or "")


def test_reconstruction_investigation_racine_rejetee(tmp_path: Path) -> None:
    # §10.2 — investigation d'abord à la consommation (TOCTOU) : un dossier présent à
    # la racine n'est pas supprimé → reconstruction rejetée, aucune duplication (§11.2),
    # rien n'est jamais supprimé automatiquement (§11).
    racine, reglages = _projet(tmp_path)
    EcrivainJournal(racine).consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS, "f", source="ready", cible="analysis"
    )
    (racine / "f").mkdir()  # présent à la racine — absent de toute position
    chemin = _intention(racine, "f", NatureIntention.RECONSTRUCTION, cible=Position.ANALYSIS)
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete" and "investigation" in (resultat.motif or "")
    assert (racine / "f").is_dir()  # jamais supprimé (§11)
    assert not (racine / "states" / "analysis" / "f").exists()  # aucune duplication


def test_reconstruction_livrables_non_recopies(tmp_path: Path) -> None:
    # §10.2/§8.3 — les livrables sont régénérés par le jeu normal des Recipes, jamais
    # recopiés : la reconstruction rétablit identité et contrat gelé (D24), rien d'autre.
    racine, reglages = _projet(tmp_path)
    ecrivain = EcrivainJournal(racine)
    ecrivain.consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS, "f", source="ready", cible="analysis"
    )
    ecrivain.consigner(
        CategorieJournal.TRANSITIONS,
        "f",
        source="ready",
        cible="analysis",
        fige={"description": "d gelée", "criteres_acceptation": ["c1"]},
    )
    chemin = _intention(racine, "f", NatureIntention.RECONSTRUCTION, cible=Position.ANALYSIS)

    resultat = _consommer(chemin, reglages, FauxLanceur())

    assert resultat.statut == "consomme"
    dossier = racine / "states" / "analysis" / "f"
    assert (dossier / "feature.yaml").is_file()  # contrat gelé restauré (§4.3)
    assert not (dossier / "livrable.md").exists()  # livrables régénérés, jamais recopiés (§8.3)


# -- Retour backlog défensif (§4.2/D14 — jamais émise par le scanner) ------------------------


def test_retour_backlog_remède_jamais_admis(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY, criteres=[])  # non admis — remède du §4.2
    chemin = _intention(racine, "f", NatureIntention.RETOUR_BACKLOG, source=Position.READY)

    resultat = _consommer(chemin, reglages, FauxLanceur())

    assert resultat.statut == "consomme"
    assert localiser(racine, "f")[0] is Position.BACKLOG


def test_retour_backlog_dossier_admis_refuse(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)  # admis — le retour n'est pas une transition (§4.2/D27)
    chemin = _intention(racine, "f", NatureIntention.RETOUR_BACKLOG, source=Position.READY)
    resultat = _consommer(chemin, reglages, FauxLanceur())
    assert resultat.statut == "rejete"  # MouvementRefuseError → rejet tracé (§6.3)
    assert localiser(racine, "f")[0] is Position.READY


# -- Rejets structurels (§6.3) -----------------------------------------------------------------


def test_intention_illisible_rejetee(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    chemin = racine / ".orchestrator" / "intents" / "pending" / "poubelle.json"
    chemin.write_text("{pas du JSON", encoding="utf-8")

    resultat = _consommer(chemin, reglages, FauxLanceur())

    assert resultat.statut == "rejete" and "illisible" in (resultat.motif or "")
    assert (chemin.parent.parent / "rejected" / chemin.name).is_file()


def test_projet_hors_registre_rejete(tmp_path: Path) -> None:
    # D44/D33 — registre du fichier de configuration ; jamais de parcours du dossier parent
    racine, reglages = _projet(tmp_path)
    intention = nouvelle_intention(
        "inconnu", "f", NatureIntention.ELECTION, position_source="ready", tick_id="tick-test"
    )
    chemin = racine / ".orchestrator" / "intents" / "pending" / f"{intention.intent_id}.json"
    chemin.write_text(intention.vers_json(), encoding="utf-8")

    resultat = _consommer(chemin, reglages, FauxLanceur())

    assert resultat.statut == "rejete" and "registre" in (resultat.motif or "")


# -- Boucle du lanceur -----------------------------------------------------------------------------


def test_boucle_consomme_au_moins_un_cycle(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    arreter = asyncio.Event()
    lanceur = FauxLanceur()
    appels = {"n": 0}

    def obtenir_reglages() -> Settings:
        appels["n"] += 1
        arreter.set()  # un seul cycle — arrêt gracieux §8.5
        return reglages

    asyncio.run(boucle_lancement(obtenir_reglages, arreter, lanceur))

    assert appels["n"] == 1 and len(lanceur.demarrages) == 1
    assert (chemin.parent.parent / "consumed" / chemin.name).is_file()


# -- §12/D44 pt 7 — plafond global (avis G6) + surcharges projet C5 ------------------


def _projet_multi(tmp_path: Path, *, cap: int = 4) -> tuple[dict[str, Path], Settings]:
    """Trois projets inscrits (D44) — le plafond global porte sur tout le registre."""
    racines: dict[str, Path] = {}
    inscrits: dict[str, ProjetInscrit] = {}
    for slug in ("alpha", "bravo", "charlie"):
        racine = tmp_path / slug
        (racine / "states").mkdir(parents=True)  # ADR-045/D45
        for position in Position:
            (racine / "states" / str(position)).mkdir()
        (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
        racines[slug] = racine
        inscrits[slug] = ProjetInscrit(root=racine)
    reglages = Settings(
        factory=FactorySettings(
            execution=ExecutionReglages(max_concurrent_workflows=cap), projets=inscrits
        )
    )
    return racines, reglages


def _intention_multi(
    racine: Path,
    slug: str,
    nom: str,
    kind: NatureIntention,
    *,
    source: Position | None = None,
    cible: Position | None = None,
) -> Path:
    intention = nouvelle_intention(
        slug,
        nom,
        kind,
        position_source=source.value if source is not None else None,
        position_cible=cible.value if cible is not None else None,
        tick_id="tick-test",
    )
    chemin = racine / ".orchestrator" / "intents" / "pending" / f"{intention.intent_id}.json"
    chemin.write_text(intention.vers_json(), encoding="utf-8")
    return chemin


def _un_cycle(reglages: Settings, lanceur: FauxLanceur) -> None:
    """Un cycle de la boucle du lanceur — arrêt déterministe (première lecture)."""
    arreter = asyncio.Event()

    def obtenir_reglages() -> Settings:
        arreter.set()  # un seul cycle — arrêt gracieux §8.5 (motif E10.5)
        return reglages

    asyncio.run(boucle_lancement(obtenir_reglages, arreter, lanceur))


def test_plafond_atteint_election_reportee_silencieusement(tmp_path: Path) -> None:
    """§12/D44 pt 7 (avis G6) — à saturation, les élections attendent pending
    silencieusement : ni rejet, ni trace ; le dossier occupé (bravo) compte au total."""
    racines, reglages = _projet_multi(tmp_path, cap=1)
    _deposer(racines["bravo"], "occupee", Position.TEST)  # workflow ouvert — comptage FS
    _deposer(racines["alpha"], "f-alpha", Position.READY)
    chemin = _intention_multi(
        racines["alpha"], "alpha", "f-alpha", NatureIntention.ELECTION, source=Position.READY
    )
    lanceur = FauxLanceur()

    _un_cycle(reglages, lanceur)

    assert lanceur.demarrages == []  # plafond atteint — aucune ouverture
    assert chemin.exists()  # pending conservé — ni rejet, ni trace (§5.1/§12)
    assert (racines["alpha"] / "states" / "ready" / "f-alpha").is_dir()  # intact


def test_plafond_libere_une_election(tmp_path: Path) -> None:
    """Une place libre (cap=2, ouverts=1) : l'élection est consommée — mouvement
    synchrone §5.1/§5.2 ; le comptage du plafond tient compte de l'occupation
    immédiatement (§12/G6)."""
    racines, reglages = _projet_multi(tmp_path, cap=2)
    _deposer(racines["bravo"], "occupee", Position.TEST)  # ouverts=1 < cap
    _deposer(racines["alpha"], "f-alpha", Position.READY)
    chemin = _intention_multi(
        racines["alpha"], "alpha", "f-alpha", NatureIntention.ELECTION, source=Position.READY
    )
    lanceur = FauxLanceur()

    _un_cycle(reglages, lanceur)

    (entree,) = lanceur.demarrages
    assert entree.slug == "alpha" and entree.fonctionnalite == "f-alpha"
    assert not chemin.exists()  # consommée → renamed (D40)
    assert (racines["alpha"] / "states" / "analysis" / "f-alpha").is_dir()  # mouvement synchrone


def test_plafond_ne_garde_que_les_elections(tmp_path: Path) -> None:
    """§12 — seules les élections sont gardées : la reprise (travail déjà compté,
    ``blocked/`` entre dans le compte) est consommée même à saturation (avis G6 —
    voie signal)."""
    racines, reglages = _projet_multi(tmp_path, cap=1)
    _deposer(racines["charlie"], "bloque", Position.BLOCKED, pre_blocage=Position.TEST)
    chemin = _intention_multi(
        racines["charlie"], "charlie", "bloque", NatureIntention.REPRISE_BLOQUEE,
        source=Position.BLOCKED, cible=Position.TEST,
    )
    lanceur = FauxLanceur(workflow_ouvert=True)  # voie signal — workflow ouvert

    _un_cycle(reglages, lanceur)

    assert not chemin.exists()  # consommée — le plafond ne garde pas les reprises
    (slug, nom, signal_name, payload) = lanceur.signaux[0]
    assert (slug, nom, signal_name) == ("charlie", "bloque", "reprise")
    assert payload["intent_id"]


def test_comptage_workflows_ouverts(tmp_path: Path) -> None:
    """§12 — comptage filesystem dérivé (avis G6) : sept étapes d'exécution +
    ``blocked/`` ; positions structurelles et terminales exclues ; liens symboliques
    jamais suivis (§11.3)."""
    racines, reglages = _projet_multi(tmp_path)
    assert _workflows_ouverts(reglages) == 0
    _deposer(racines["alpha"], "a", Position.ANALYSIS)  # +1
    _deposer(racines["alpha"], "b", Position.DELIVERY)  # +1
    _deposer(racines["bravo"], "c", Position.BLOCKED)  # +1 — attente durable §8.4
    assert _workflows_ouverts(reglages) == 3
    for nom, position in (
        ("d", Position.READY),
        ("e", Position.COMPLETED),
        ("f", Position.BACKLOG),
        ("g", Position.CANCELLED),
    ):
        _deposer(racines["charlie"], nom, position)  # non comptés — structurels/terminaux
    assert _workflows_ouverts(reglages) == 3
    os.symlink(racines["alpha"], racines["bravo"] / "states" / "analysis" / "lien")  # §11.3
    assert _workflows_ouverts(reglages) == 3


def test_resoudre_bornes_heritage_dynamique() -> None:
    """§3.4/ADR-043 — surcharges C5 (avis G6 — câblage) : remplacement clé par clé,
    sinon héritage ; un projet absent du registre reçoit les défauts globaux."""
    assert resoudre_bornes(FactorySettings(), "inconnu") == (7_200, 60)
    reglages = FactorySettings(
        projets={
            "avec": ProjetInscrit(
                root=Path("/x"), surcharges=SurchargesProjet(max_duration_s=3_600)
            ),
            "sans": ProjetInscrit(root=Path("/x")),
        }
    )
    assert resoudre_bornes(reglages, "avec") == (3_600, 60)  # surcharge clé par clé (§3.4)
    assert resoudre_bornes(reglages, "sans") == (7_200, 60)  # héritage


def test_dispatch_epingle_bornes_surchargees_projet(tmp_path: Path) -> None:
    """C5 épinglée au lancement (D43) — la surcharge projet se résout dans
    ``DonneesLancement`` (câblage avis G6)."""
    racine, _ = _projet(tmp_path)
    reglages = Settings(
        factory=FactorySettings(
            projets={
                "demo": ProjetInscrit(
                    root=racine, surcharges=SurchargesProjet(max_duration_s=3_600)
                )
            }
        )
    )
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    lanceur = FauxLanceur()

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme"
    (entree,) = lanceur.demarrages
    assert entree.borne_execution_s == 3_600 + 60


def test_dispatch_epingle_bornes_globales_par_defaut(tmp_path: Path) -> None:
    """Sans surcharge — défauts globaux (D43 : 7200 + 60, provisoires jusqu'à Tier 3)."""
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    lanceur = FauxLanceur()

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "consomme"
    (entree,) = lanceur.demarrages
    assert entree.borne_execution_s == 7_200 + 60


# -- P1-06/D57 — protocole durable de démarrage (mouvement + start_workflow) ----------


def _rejets_perimes(racine: Path) -> list[dict[str, Any]]:
    return [
        e
        for e in _journal(racine)
        if e["categorie"] == "Erreurs techniques et fonctionnelles"
        and e.get("donnees", {}).get("nature") == "intention périmée"
    ]


def _mouvements(racine: Path) -> list[tuple[str, str]]:
    return [
        (e["donnees"]["source"], e["donnees"]["cible"])
        for e in _journal(racine)
        if e["categorie"] == "Déplacements de dossiers"
    ]


def test_p1_06_echec_demarrage_conserve_pending_sans_rejet_puis_reprise(
    tmp_path: Path,
) -> None:
    """P1-06/D57 — panne de démarrage Temporal injectée **entre le mouvement et
    l'ouverture** : l'intention reste pending (statut ``differe``), aucun rejet
    « intention périmée » n'est consigné ; la consommation suivante reprend le
    lancement sans rejouer le mouvement ni dupliquer le workflow."""
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    lanceur = FauxLanceur(pannes=1)

    premier = _consommer(chemin, reglages, lanceur)

    assert premier.statut == "differe" and "Temporal" in (premier.motif or "")
    assert chemin.is_file()  # intention conservée pending
    assert not (chemin.parent.parent / "rejected").exists()
    assert not (chemin.parent.parent / "consumed").exists()
    assert _rejets_perimes(racine) == []  # ce n'est pas une intention périmée
    assert _deplace(racine, "f")[0] is Position.ANALYSIS  # mouvement déjà effectué
    assert _mouvements(racine) == [("ready", "analysis")]
    assert len(lanceur.demarrages) == 1  # première tentative de démarrage

    second = _consommer(chemin, reglages, lanceur)

    assert second.statut == "consomme" and second.workflow_id == "demo::f"
    assert (chemin.parent.parent / "consumed" / chemin.name).is_file()
    assert len(lanceur.demarrages) == 2
    (reprise,) = lanceur.demarrages[1:]
    assert reprise.position_initiale is Position.READY
    assert reprise.prochaine_etape is Position.ANALYSIS  # position courante du dossier
    assert _mouvements(racine) == [("ready", "analysis")]  # mouvement non rejoué
    assert _deplace(racine, "f")[0] is Position.ANALYSIS


class _Crash(BaseException):
    """Sonde de crash — interrompt la consommation entre le mouvement et start_workflow."""


class _LanceurCrash(FauxLanceur):
    async def demarrer(self, entree: DonneesLancement) -> str | None:
        self.demarrages.append(entree)
        raise _Crash  # crash brutal : ni rename, ni trace de rejet


def test_p1_06_sonde_crash_entre_mouvement_et_ouverture_temporal(tmp_path: Path) -> None:
    """P1-06/D57 — sonde de crash **entre le mouvement ``ready → étape`` et l'ouverture
    Temporal** : le dossier est dans l'étape, l'intention reste pending ; la reprise
    au redémarrage ouvre le workflow depuis la position courante sans second mouvement."""
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)

    with pytest.raises(_Crash):
        _consommer(chemin, reglages, _LanceurCrash())

    assert _deplace(racine, "f")[0] is Position.ANALYSIS  # le mouvement a eu lieu
    assert _mouvements(racine) == [("ready", "analysis")]
    assert chemin.is_file()  # pas de rename — l'intention est le journal de bord

    lanceur = FauxLanceur()
    resultat = _consommer(chemin, reglages, lanceur)  # reprise après redémarrage

    assert resultat.statut == "consomme" and resultat.workflow_id == "demo::f"
    (entree,) = lanceur.demarrages
    assert entree.position_initiale is Position.READY
    assert entree.prochaine_etape is Position.ANALYSIS
    assert _mouvements(racine) == [("ready", "analysis")]  # aucun double mouvement
    assert (chemin.parent.parent / "consumed" / chemin.name).is_file()


class _LanceurReponsePerdue(FauxLanceur):
    """Temporal a ouvert le workflow mais la réponse se perd (timeout côté client)."""

    async def demarrer(self, entree: DonneesLancement) -> str | None:
        self.demarrages.append(entree)
        if not self.workflow_ouvert:
            self.workflow_ouvert = True  # le serveur a bien créé le workflow
            raise RuntimeError("timeout après ouverture")
        return None  # exactement-fois natif : déjà ouvert → None


def test_p1_06_demarrage_reussi_reponse_perdue_retry_sans_doublon(tmp_path: Path) -> None:
    """P1-06/D57 — démarrage réussi côté Temporal dont la réponse est perdue : le retry
    retrouve le workflow ouvert (exactement-fois natif, ``None``) — l'intention est
    soldée, aucun second workflow, la fonctionnalité n'est pas perdue."""
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    lanceur = _LanceurReponsePerdue()

    premier = _consommer(chemin, reglages, lanceur)
    assert premier.statut == "differe" and chemin.is_file()

    second = _consommer(chemin, reglages, lanceur)
    assert second.statut == "consomme" and "exactement-fois" in (second.motif or "")
    assert second.workflow_id == "demo::f"
    assert len(lanceur.demarrages) == 2  # 1 création + 1 tentative retrouvant l'ouvert
    assert _mouvements(racine) == [("ready", "analysis")]


def test_p1_06_boucle_reprend_une_election_deja_deplacee_meme_au_plafond(
    tmp_path: Path,
) -> None:
    """P1-06/D57 — la boucle du lanceur réconcilie une élection pending dont le dossier
    occupe déjà sa première étape (sans workflow ouvert) : la séquence §5.1 et le
    plafond global (déjà compté par le dossier) ne la bloquent pas."""
    racines, reglages = _projet_multi(tmp_path, cap=1)
    racine = racines["alpha"]
    _deposer(racine, "f", Position.ANALYSIS)  # déjà déplacée, sans workflow ouvert
    chemin = _intention_multi(
        racine, "alpha", "f", NatureIntention.ELECTION, source=Position.READY
    )
    lanceur = FauxLanceur()

    _un_cycle(reglages, lanceur)

    assert (chemin.parent.parent / "consumed" / chemin.name).is_file()
    (entree,) = lanceur.demarrages
    assert entree.slug == "alpha" and entree.prochaine_etape is Position.ANALYSIS
    assert _rejets_perimes(racine) == []


def test_p1_06_reprise_lancement_etape_desactivee_rejetee(tmp_path: Path) -> None:
    """P1-06/D57 + D21 — dossier déjà déplacé mais étape devenue désactivée : le
    lancement est périmé (rejet tracé) ; le scanner émettra l'intention de
    désactivation au tick suivant (aucun workflow lancé dans une étape désactivée)."""
    racine, _ = _projet(tmp_path)
    reglages = Settings(
        factory=FactorySettings(
            projets={
                "demo": ProjetInscrit(
                    root=racine,
                    surcharges=SurchargesProjet(
                        enabled_steps=[e for e in ETAPES_EXECUTION if e is not Position.ANALYSIS]
                    ),
                )
            }
        )
    )
    _deposer(racine, "f", Position.ANALYSIS)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    lanceur = FauxLanceur()

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "rejete"
    assert "désactivée" in (resultat.motif or "") and "lancement périmé" in (resultat.motif or "")
    assert lanceur.demarrages == []
    assert (chemin.parent.parent / "rejected" / chemin.name).is_file()


def test_p1_06_reprise_lancement_autre_occupant_attend_silencieusement(
    tmp_path: Path,
) -> None:
    """P1-06/D57 — un autre occupant (ou un arrêt global) est apparu entre la panne et
    la reprise : attente silencieuse, l'intention reste pending (ni rejet, ni perte)."""
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.ANALYSIS)  # dossier déjà déplacé (reprise en attente)
    _deposer(racine, "g", Position.TEST)  # autre occupant apparu entre-temps
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)
    lanceur = FauxLanceur()

    resultat = _consommer(chemin, reglages, lanceur)

    assert resultat.statut == "differe" and "occupée" in (resultat.motif or "")
    assert chemin.is_file() and lanceur.demarrages == []
    assert _rejets_perimes(racine) == []


# -- P1-09/D58 — réconciliation des commandes humaines par le lanceur ----------------


def test_p1_09_boucle_reconcilie_une_commande_humaine_en_attente(tmp_path: Path) -> None:
    """P1-09/D58 — une décision consignée ``en_attente`` (Temporal injoignable ou accusé
    non consigné avant redémarrage) est livrée par la boucle du lanceur, puis accusée."""
    from orchestrator.workflows.commandes import (
        STATUT_EN_ATTENTE,
        STATUT_LIVREE,
        commandes_en_attente,
        consigner_commande,
    )

    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.ANALYSIS)
    commande = consigner_commande(
        racine,
        fonctionnalite="f",
        decision="approbation",
        gate_id="analysis#run-1",
        etape="analysis",
        run_id="run-1",
    )
    assert [c.decision_id for c in commandes_en_attente(racine)] == [commande.decision_id]
    assert any(
        e["categorie"] == "Décisions humaines"
        and e["donnees"].get("livraison") == STATUT_EN_ATTENTE
        for e in _journal(racine)
    )
    lanceur = FauxLanceur(workflow_ouvert=True)

    _un_cycle(reglages, lanceur)

    assert lanceur.signaux == [
        (
            "demo",
            "f",
            "approbation",
            {"gate_id": "analysis#run-1", "decision_id": commande.decision_id},
        )
    ]
    assert commandes_en_attente(racine) == []  # accusée
    accuses = [
        e for e in _journal(racine)
        if e["donnees"].get("decision_id") == commande.decision_id
        and e["donnees"].get("livraison") == STATUT_LIVREE
    ]
    assert len(accuses) == 1 and accuses[0]["categorie"] == "Décisions humaines"


# -- P1-07 — collision d'identité ; P1-08 — remise en place différée pendant une Recipe ----


def test_p1_07_intention_rejetee_identite_en_collision(tmp_path: Path) -> None:
    racine, reglages = _projet(tmp_path)
    _deposer(racine, "f", Position.READY)
    _deposer(racine, "f", Position.BACKLOG)
    chemin = _intention(racine, "f", NatureIntention.ELECTION, source=Position.READY)

    resultat = _consommer(chemin, reglages, FauxLanceur())

    assert resultat.statut == "rejete"
    assert "collision" in (resultat.motif or "")
    assert (racine / "states" / "ready" / "f").is_dir()
    assert (racine / "states" / "backlog" / "f").is_dir()
    rejets = racine / ".orchestrator" / "intents" / "rejected" / chemin.name
    assert rejets.is_file()  # intention tracée rejetée, aucune copie déplacée


def test_p1_08_remise_en_place_differee_puis_appliquee_apres_fin_execution(
    tmp_path: Path,
) -> None:
    racine, reglages = _projet(tmp_path)
    ecrivain = EcrivainJournal(racine)
    ecrivain.consigner(  # trace du journal — identité établie (D24)
        CategorieJournal.DEPLACEMENTS_DOSSIERS, "f", source="ready", cible="analysis"
    )
    ecrivain.consigner_demarrage_execution("run-1", fonctionnalite="f")
    _deposer(racine, "f", Position.DEVELOPMENT)  # déplacé à la main pendant la Recipe
    chemin = _intention(
        racine, "f", NatureIntention.REMISE_EN_PLACE, source=Position.DEVELOPMENT,
        cible=Position.ANALYSIS,
    )

    differe = _consommer(chemin, reglages, FauxLanceur())

    assert differe.statut == "differe"
    assert chemin.is_file()  # intention conservée pending (P1-06/D57)
    assert (racine / "states" / "development" / "f").is_dir()  # aucun mouvement pendant la Recipe

    ecrivain.consigner_fin_execution("run-1", TypeFinExecution.NORMALE, fonctionnalite="f")
    applique = _consommer(chemin, reglages, FauxLanceur())

    assert applique.statut == "consomme"
    assert localiser(racine, "f")[0] is Position.ANALYSIS


def test_p1_08_remise_en_place_directe_refusee_pendant_execution(tmp_path: Path) -> None:
    racine, _ = _projet(tmp_path)
    ecrivain = EcrivainJournal(racine)
    ecrivain.consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS, "f", source="ready", cible="analysis"
    )
    ecrivain.consigner_demarrage_execution("run-1", fonctionnalite="f")
    _deposer(racine, "f", Position.DEVELOPMENT)

    with pytest.raises(ExecutionEnCoursError):
        remise_en_place(racine, "f", Position.ANALYSIS)

    assert (racine / "states" / "development" / "f").is_dir()
    mouvements = [
        e
        for e in ecrivain.lire_evenements()
        if e.categorie is CategorieJournal.DEPLACEMENTS_DOSSIERS
    ]
    assert len(mouvements) == 1  # aucune trace de mouvement parasite (D24)
