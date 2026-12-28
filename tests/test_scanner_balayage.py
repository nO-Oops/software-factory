"""Jalon E10.4 — Scanner périodique (spécification 03 §10, D12/D31/D40).

Vérifie le détecteur pur : sept passes déterministes (inventaire §9.1, noms et
jumeaux §4.1/D28, admission §4.2/D7, cohérence position/graphe §3.5/§9.4/§11.1,
suppressions §11.2/D24, reprises §8.4, élection §§5.1–5.3), contrat d'intentions
clos C4 (conception §6.3) avec déduplication par couple et création exclusive
(D40), constats persistants consignés une fois jusqu'à résolution (§12/D31 —
sonde de non-répétition), single-flight « missed tick » (D40) et relecture de la
configuration à chaque cycle (§15/D26 — l'intervalle s'applique au tick suivant).
Critères §15 : changement d'intervalle appliqué au tick suivant ; dossier déposé
directement en ``ready`` sans informations complètes ni électible, ni perdu ; noms
invalides ou jumeaux détectés et tracés.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import os
import shutil
import unicodedata
from pathlib import Path

import pytest
from pydantic import ValidationError

from orchestrator.config import FactorySettings, ProjetInscrit, Settings, WorkflowResolu
from orchestrator.errors import StorageError
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.creation import creer_fonctionnalite
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal, TypeFinExecution
from orchestrator.scanner.balayage import (
    RapportBalayage,
    VerrouScannerOccupeError,
    balayer_projet,
    balayer_si_libre,
    lire_curseur,
    verrou_scanner,
)
from orchestrator.scanner.boucle import boucle_scanner
from orchestrator.scanner.intentions import (
    Intention,
    NatureIntention,
    chemin_pending,
    emettre,
    nouvelle_intention,
)

TICK = "tick-test-0001"


def _workflow(actifs: frozenset[Position] | None = None) -> WorkflowResolu:
    return WorkflowResolu(etapes_activees=frozenset(ETAPES_EXECUTION) if actifs is None else actifs)


def _projet(tmp_path: Path, nom: str = "demo") -> Path:
    racine = tmp_path / nom
    for position in Position:  # les douze répertoires de position (§9.1)
        (racine / "states" / str(position)).mkdir(parents=True)
    return racine


def _deposer(
    racine: Path,
    nom: str,
    position: Position,
    *,
    description: str | None = None,
    criteres: list[str] | None = None,
    pre_blocage: Position | None = None,
) -> Path:
    dossier = racine / "states" / str(position) / nom
    dossier.mkdir(parents=True, exist_ok=True)
    if description is not None or criteres is not None or pre_blocage is not None:
        document = FeatureYaml(
            description=description, criteres_acceptation=criteres, position_pre_blocage=pre_blocage
        )
        (dossier / "feature.yaml").write_text(serialiser(document), encoding="utf-8")
    return dossier


def _mouvement(racine: Path, nom: str, source: str, cible: str) -> None:
    """Consigne un mouvement — convention E10.5 : catégorie « Déplacements de dossiers »,
    charge utile ``source``/``cible``."""
    EcrivainJournal(racine).consigner(
        CategorieJournal.DEPLACEMENTS_DOSSIERS, fonctionnalite=nom, source=source, cible=cible
    )


def _autorisation_deblocage(racine: Path, nom: str) -> None:
    """Consigne l'autorisation humaine de débllocage — convention E10.8 (§8.4)."""
    EcrivainJournal(racine).consigner(
        CategorieJournal.REPRISES, fonctionnalite=nom, autorisation="deblocage"
    )


def _especes(rapport: RapportBalayage) -> set[NatureIntention]:
    return {intention.kind for intention in rapport.intentions}


def _cles(rapport: RapportBalayage) -> set[str]:
    return {constat.cle for constat in rapport.constats}


def _journal(racine: Path) -> list[dict[str, object]]:
    chemin = racine / ".orchestrator" / "journal" / "events.jsonl"
    if not chemin.exists():
        return []
    lignes = chemin.read_text(encoding="utf-8").splitlines()
    return [json.loads(ligne) for ligne in lignes if ligne.strip()]


def _formes_jumeaux_distinctes(base: Path) -> tuple[str, str] | None:
    """Sonde filesystem : deux formes équivalentes (NFC/NFD) peuvent-elles coexister
    comme dossiers distincts ? Sur un filesystem insensible à la casse et à la
    normalisation (macOS par défaut), les jumeaux physiques sont impossibles — la
    détection reste couverte au niveau pur (E10.1, ``test_features_noms``)."""
    sonde = base / "sonde-jumeaux"
    sonde.mkdir()
    forme_nfc = unicodedata.normalize("NFC", "Café")
    forme_nfd = unicodedata.normalize("NFD", "Café")
    (sonde / forme_nfc).mkdir()
    try:
        (sonde / forme_nfd).mkdir()
    except FileExistsError:
        shutil.rmtree(sonde)
        return None
    shutil.rmtree(sonde)
    return forme_nfc, forme_nfd


# ---------------------------------------------------------------------------
# Contrat d'intentions C4 (conception §6.3) — clos, dédupliqué, exclusif
# ---------------------------------------------------------------------------


def test_contrat_intention_cles_conformes_design(tmp_path: Path) -> None:
    intention = nouvelle_intention(
        "demo", "export-csv", NatureIntention.ELECTION, position_source="ready", tick_id=TICK
    )
    objet = json.loads(intention.vers_json())
    assert set(objet) == {
        "intent_id",
        "project",
        "feature",
        "kind",
        "from",
        "to",
        "issued_at",
        "tick_id",
    }  # contrat clos §6.3 — clés canoniques
    assert objet["from"] == "ready" and objet["to"] is None
    assert Intention.model_validate(objet) == intention  # aller-retour canonical JSON
    with pytest.raises(ValidationError):  # doctrine D7 — clés inconnues refusées
        Intention.model_validate({**objet, "cle_inconnue": 1})


def test_six_natures_du_contrat_clos() -> None:
    assert {nature.value for nature in NatureIntention} == {
        "election",
        "reprise_bloquee",
        "desactivation_etape",
        "remise_en_place",
        "reconstruction",
        "retour_backlog",  # humaine (§4.2/D14) — jamais émise par le scanner
    }


def test_reconstruction_sans_position_constatee() -> None:
    # §11.2 — dossier absent : position constatée nécessairement nulle (§6.3).
    with pytest.raises(ValidationError):
        nouvelle_intention(
            "demo", "f", NatureIntention.RECONSTRUCTION, position_source="ready", tick_id=TICK
        )
    intention = nouvelle_intention("demo", "f", NatureIntention.RECONSTRUCTION, tick_id=TICK)
    assert intention.position_source is None


def test_emission_exclusive_et_deduplication_par_couple(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    election = NatureIntention.ELECTION
    premiere = nouvelle_intention("demo", "f", election, position_source="ready", tick_id=TICK)
    seconde = nouvelle_intention("demo", "f", election, position_source="ready", tick_id=TICK)
    autre = nouvelle_intention("demo", "g", election, position_source="ready", tick_id=TICK)
    assert emettre(racine, premiere) is True  # création exclusive (D40)
    assert emettre(racine, seconde) is False  # même couple — pas deux pending
    assert emettre(racine, autre) is True  # couple distinct
    fichiers = sorted(chemin_pending(racine).glob("*.json"))
    assert len(fichiers) == 2


# ---------------------------------------------------------------------------
# Passe 1 — inventaire de la racine (§9.1/§10 : signalé, jamais supprimé)
# ---------------------------------------------------------------------------


def test_inventaire_element_inattendu_signale(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    (racine / "poubelle").mkdir()  # élément hors structure §9.1
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert _cles(rapport) == {"element-inattendu:poubelle"}  # les attendus ne sont pas signalés
    assert (racine / "poubelle").is_dir()  # jamais supprimé


def test_fichier_dans_repertoire_d_etape_signale(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    (racine / "states" / "analysis" / "notes.txt").write_text("bruit", encoding="utf-8")
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert _cles(rapport) == {"fichier-en-position:analysis/notes.txt"}


# ---------------------------------------------------------------------------
# Passe 2 — noms et jumeaux (§4.1/D28, au niveau du répertoire)
# ---------------------------------------------------------------------------


def test_nom_invalide_en_backlog_constate(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    (racine / "states" / "backlog" / ".cache").mkdir()  # point interdit partout (§4.1)
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert _cles(rapport) == {"nom-invalide:backlog/.cache"}
    assert rapport.intentions == ()  # détecté et tracé — aucune intention


def test_jumeaux_du_meme_repertoire_traces_et_non_admis(tmp_path: Path) -> None:
    formes = _formes_jumeaux_distinctes(tmp_path)
    if formes is None:  # macOS : casse et normalisation insensibles — sonde échouée
        pytest.skip(
            "formes équivalentes indistinguables — jumeaux couverts au niveau pur (E10.1)"
        )
    nom_a, nom_b = formes  # équivalents NFC/NFD (§4.1) — dossiers distincts sur ce filesystem
    racine = _projet(tmp_path)
    for nom in (nom_a, nom_b):
        _deposer(racine, nom, Position.READY, description="d", criteres=["c"])
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert _cles(rapport) == {
        f"jumeaux:ready/{nom_a}",
        f"jumeaux:ready/{nom_b}",
        f"non-admis:{nom_a}",  # disposition humaine requise — ni admis, ni perdus
        f"non-admis:{nom_b}",
    }
    assert NatureIntention.ELECTION not in _especes(rapport)


# ---------------------------------------------------------------------------
# Passe 3 — admission recalculée (§4.2/D7, D27) et passe 7 — élection (§§5.1–5.3)
# ---------------------------------------------------------------------------


def test_depot_direct_en_ready_sans_informations_ni_electible_ni_perdu(tmp_path: Path) -> None:
    # Critère §15 — déposé directement en ready sans informations complètes :
    # constaté (D31), ni électible, ni perdu — il attend une disposition humaine.
    racine = _projet(tmp_path)
    dossier = _deposer(racine, "incomplet", Position.READY)  # sans feature.yaml
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert _cles(rapport) == {"non-admis:incomplet"}
    assert rapport.intentions == ()  # pas d'élection (§5.2 — non admis)
    assert dossier.is_dir()  # ni perdu : intact en place


def test_election_du_dossier_admis(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _deposer(racine, "export-csv", Position.READY, description="d", criteres=["c"])
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert rapport.constats == ()
    (intention,) = rapport.intentions
    assert intention.kind is NatureIntention.ELECTION
    assert intention.position_source == "ready"
    # cible nulle : le consommateur dérive la première étape du graphe effectif (D20/D40)
    assert intention.position_cible is None


def test_election_ordre_alphabetique_des_points_de_code(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    for nom in ("zebre", "alpha"):  # §5.2 — ordre alphabétique des points de code
        _deposer(racine, nom, Position.READY, description="d", criteres=["c"])
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert [i.feature for i in rapport.intentions] == ["alpha", "zebre"]


def test_election_refusee_si_une_etape_occupee(tmp_path: Path) -> None:
    # §5.1 — séquentialité stricte : aucune élection tant qu'une étape est occupée
    # (garde dérivée du filesystem, aucune lecture d'état Temporal).
    racine = _projet(tmp_path)
    _deposer(racine, "en-cours", Position.ANALYSIS, description="d", criteres=["c"])
    _mouvement(racine, "en-cours", "ready", "analysis")
    _deposer(racine, "candidat", Position.READY, description="d", criteres=["c"])
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert NatureIntention.ELECTION not in _especes(rapport)


def test_election_refusee_si_arret_global(tmp_path: Path) -> None:
    # §5.3 — blocked arrête tout le projet jusqu'à intervention humaine explicite.
    racine = _projet(tmp_path)
    _deposer(
        racine,
        "suspendue",
        Position.BLOCKED,
        description="d",
        criteres=["c"],
        pre_blocage=Position.TEST,
    )
    _mouvement(racine, "suspendue", "test", "blocked")
    _deposer(racine, "candidat", Position.READY, description="d", criteres=["c"])
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert NatureIntention.ELECTION not in _especes(rapport)


# ---------------------------------------------------------------------------
# Passe 4 — cohérence position/graphe (§3.5, invariants §9.4, §11.1)
# ---------------------------------------------------------------------------


def test_etape_desactivee_occupee_intention_blocage(tmp_path: Path) -> None:
    # §3.5 — étape désactivée abandonnée immédiatement : intention vers blocked,
    # la position pré-blocage sera écrite par le consommateur avant mouvement (D21).
    racine = _projet(tmp_path)
    workflow = _workflow(frozenset(ETAPES_EXECUTION) - {Position.SPECIFICATIONS})
    _deposer(racine, "f", Position.SPECIFICATIONS, description="d", criteres=["c"])
    _mouvement(racine, "f", "analysis", "specifications")
    rapport = balayer_projet(racine, "demo", workflow, tick_id=TICK)
    (intention,) = rapport.intentions
    assert intention.kind is NatureIntention.DESACTIVATION_ETAPE
    assert (intention.position_source, intention.position_cible) == ("specifications", "blocked")


def test_position_structurelle_jamais_desactivee(tmp_path: Path) -> None:
    # D44 — blocked n'est pas une étape d'exécution : hors mécanisme d'activation.
    racine = _projet(tmp_path)
    workflow = _workflow(frozenset({Position.ANALYSIS}))  # six étapes désactivées
    _deposer(
        racine, "f", Position.BLOCKED, description="d", criteres=["c"], pre_blocage=Position.TEST
    )
    _mouvement(racine, "f", "test", "blocked")
    rapport = balayer_projet(racine, "demo", workflow, tick_id=TICK)
    assert rapport.intentions == ()


def test_contrat_manquant_en_position_execution_constate(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _deposer(racine, "f", Position.ANALYSIS)  # sans feature.yaml (§9.4)
    _mouvement(racine, "f", "ready", "analysis")  # trace cohérente — pas de §11.1
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert _cles(rapport) == {"contrat-invalide:f"}  # clé par fonctionnalité (§9.4)


def test_invariant_contrat_non_conforme_constate(tmp_path: Path) -> None:
    # §9.4 — position_pre_blocage nulle hors blocked : invariants vérifiés à chaque passe.
    racine = _projet(tmp_path)
    _deposer(
        racine, "f", Position.READY, description="d", criteres=["c"], pre_blocage=Position.TEST
    )
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert "invariant-contrat:f" in _cles(rapport)  # clé par fonctionnalité (§9.4)


def test_deplacement_manuel_identifie_remis_en_place(tmp_path: Path) -> None:
    # §11.1 — dossier connu déplacé manuellement hors arcs : identifié par le
    # journal, remis en place (intention), correction tracée.
    racine = _projet(tmp_path)
    _deposer(racine, "f", Position.TEST, description="d", criteres=["c"])
    _mouvement(racine, "f", "ready", "analysis")  # le journal dit analysis…
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)  # …trouvé en test
    assert "deplacement-manuel:f" in _cles(rapport)
    (intention,) = [i for i in rapport.intentions if i.kind is NatureIntention.REMISE_EN_PLACE]
    assert (intention.position_source, intention.position_cible) == ("test", "analysis")


def test_deplacement_manuel_non_identifie_jamais_mouvement_arbitraire(tmp_path: Path) -> None:
    # §11.1 — identité non établie (aucune trace au journal) : abstention, constat
    # seul — jamais de mouvement arbitraire.
    racine = _projet(tmp_path)
    _deposer(racine, "f", Position.ANALYSIS, description="d", criteres=["c"])  # sans trace
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert _cles(rapport) == {"deplacement-manuel:f"}
    assert rapport.intentions == ()


def test_depot_sans_trace_en_position_entree_normal(tmp_path: Path) -> None:
    # §4.1/§4.2 — dépôt manuel en backlog ou direct en ready : légitime sans trace
    # au journal (les positions d'entrée ne relèvent pas du §11.1).
    racine = _projet(tmp_path)
    _deposer(racine, "f", Position.BACKLOG)
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert rapport == RapportBalayage(tick_id=TICK)


# ---------------------------------------------------------------------------
# Passe 5 — suppressions (§11.2 : le journal est la mémoire indépendante, D24)
# ---------------------------------------------------------------------------


def test_suppression_d_un_dossier_connu_reconstruction(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _mouvement(racine, "f2", "ready", "analysis")  # identité et dernière position au journal
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)  # dossier absent
    assert "dossier-manquant:f2" in _cles(rapport)
    (intention,) = rapport.intentions
    assert intention.kind is NatureIntention.RECONSTRUCTION
    assert intention.position_source is None  # dossier absent — position constatée nulle (§6.3)
    assert intention.position_cible == "analysis"  # dernière position connue au journal (D24)


def test_deplacement_vers_racine_investigation_prime_pas_reconstruction(
    tmp_path: Path,
) -> None:
    # §10.2/§11.2 — investigation d'abord : un dossier connu absent des positions mais
    # présent à la racine n'est pas présumé supprimé → aucune reconstruction
    # (duplication), constat persistant, disposition humaine — rien n'est jamais
    # supprimé automatiquement (§11).
    racine = _projet(tmp_path)
    _mouvement(racine, "f2", "ready", "analysis")  # identité et dernière position au journal
    (racine / "f2").mkdir()  # déplacé à la racine — absent de toute position
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert NatureIntention.RECONSTRUCTION not in [i.kind for i in rapport.intentions]
    assert "investigation-hors-positions:f2" in _cles(rapport)
    assert (racine / "f2").is_dir()  # jamais supprimé (§11)


def test_deplacement_vers_sous_dossier_inattendu_investigation_prime(tmp_path: Path) -> None:
    # Même investigation — dossier dans un sous-dossier non position (parcours borné à
    # la racine du projet, D33) : aucune reconstruction, constat persistant.
    racine = _projet(tmp_path)
    _mouvement(racine, "f2", "ready", "analysis")
    (racine / "boite" / "perdue").mkdir(parents=True)
    (racine / "boite" / "perdue" / "f2").mkdir()
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert NatureIntention.RECONSTRUCTION not in [i.kind for i in rapport.intentions]
    assert "investigation-hors-positions:f2" in _cles(rapport)


def test_suppression_d_un_dossier_inconnu_sans_memoire(tmp_path: Path) -> None:
    # D24 — le journal est la mémoire indépendante : sans trace, pas de détection
    # (un dossier jamais connu n'a aucune identité à restaurer).
    racine = _projet(tmp_path)
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert rapport == RapportBalayage(tick_id=TICK)


# ---------------------------------------------------------------------------
# Passe 6 — reprises autorisées (§8.4 : événements de journal non soldés)
# ---------------------------------------------------------------------------


def test_reprise_bloquee_apres_autorisation_humaine(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _deposer(
        racine,
        "f",
        Position.BLOCKED,
        description="d",
        criteres=["c"],
        pre_blocage=Position.DEVELOPMENT,
    )
    _mouvement(racine, "f", "development", "blocked")  # trace cohérente
    _autorisation_deblocage(racine, "f")  # autorisation humaine explicite (§3.6/D21)
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    (intention,) = rapport.intentions
    assert intention.kind is NatureIntention.REPRISE_BLOQUEE
    assert (intention.position_source, intention.position_cible) == ("blocked", "development")


def test_reprise_sans_autorisation_humaine(tmp_path: Path) -> None:
    # §3.6 — sortie unique de blocked sous autorisation humaine explicite seule.
    racine = _projet(tmp_path)
    _deposer(
        racine,
        "f",
        Position.BLOCKED,
        description="d",
        criteres=["c"],
        pre_blocage=Position.DEVELOPMENT,
    )
    _mouvement(racine, "f", "development", "blocked")  # aucune autorisation consignée
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert NatureIntention.REPRISE_BLOQUEE not in _especes(rapport)


def test_reprise_soldee_par_mouvement_ulterieur(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _autorisation_deblocage(racine, "f")
    _mouvement(racine, "f", "blocked", "development")  # solde : la reprise a eu lieu
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert NatureIntention.REPRISE_BLOQUEE not in _especes(rapport)


def test_reprise_refusee_si_pas_physiquement_en_blocked(tmp_path: Path) -> None:
    # Autorité filesystem (D40/TOCTOU) : l'autorisation non soldée ne suffit pas —
    # le dossier doit encore siéger en blocked pour qu'une reprise soit émise.
    racine = _projet(tmp_path)
    _deposer(racine, "f", Position.ANALYSIS, description="d", criteres=["c"])
    _mouvement(racine, "f", "ready", "analysis")  # trace cohérente…
    _autorisation_deblocage(racine, "f")  # …mais autorisation postérieure, non soldée
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert NatureIntention.REPRISE_BLOQUEE not in _especes(rapport)


@pytest.mark.parametrize(
    "position", [Position.BACKLOG, Position.READY, Position.COMPLETED, Position.CANCELLED]
)
def test_reprise_sans_objet_cellules_na_de_la_table_84(
    tmp_path: Path, position: Position
) -> None:
    # E10.6 — §8.4 table, cellules « sans objet » : backlog/ready (non engagées),
    # completed/cancelled (terminaux). Une autorisation non soldée hors blocked ne
    # déclenche jamais de reprise — l'autorité filesystem reste blocked (D40/TOCTOU).
    # En ready, la cellule « redevient électible au prochain tick » relève de la
    # passe 7 (élection), jamais d'une intention REPRISE_BLOQUEE.
    racine = _projet(tmp_path)
    _deposer(racine, "f", position, description="d", criteres=["c"])
    _autorisation_deblocage(racine, "f")  # autorisation non soldée…
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert NatureIntention.REPRISE_BLOQUEE not in _especes(rapport)


def test_reprise_etape_pre_blocage_desactivee_sans_intention(tmp_path: Path) -> None:
    # D55/ADR-055 — §3.6/D21 : étape pré-blocage désactivée ⇒ reprise non admise ;
    # aucune intention n'est émise, le motif est constaté (constat persistant D31,
    # catégorie « Refus et motifs ») et le dossier demeure en blocked.
    racine = _projet(tmp_path)
    _deposer(
        racine,
        "f",
        Position.BLOCKED,
        description="d",
        criteres=["c"],
        pre_blocage=Position.DEVELOPMENT,
    )
    _mouvement(racine, "f", "development", "blocked")
    _autorisation_deblocage(racine, "f")  # autorisation en attente, non soldée
    actives = frozenset(ETAPES_EXECUTION) - {Position.DEVELOPMENT}

    rapport = balayer_projet(racine, "demo", _workflow(actives), tick_id=TICK)

    assert NatureIntention.REPRISE_BLOQUEE not in _especes(rapport)
    assert _cles(rapport) == {"reprise-etape-desactivee:f"}
    (constat,) = rapport.constats
    assert "désactivée" in constat.message and "development" in constat.message
    assert "blocked" in constat.message
    assert (racine / "states" / "blocked" / "f").is_dir()  # aucun déplacement
    au_journal = [
        e
        for e in _journal(racine)
        if e["categorie"] == "Refus et motifs"
        and e.get("donnees", {}).get("constat", {}).get("cle")
        == "reprise-etape-desactivee:f"
    ]
    assert len(au_journal) == 1  # motif affiché (D31)


def test_reprise_etape_reactivee_intention_emise_et_constat_resolu(tmp_path: Path) -> None:
    # D55/ADR-055 — à la réactivation de l'étape, la reprise redevient possible :
    # l'intention est émise et le constat « étape désactivée » est résolu.
    racine = _projet(tmp_path)
    _deposer(
        racine,
        "f",
        Position.BLOCKED,
        description="d",
        criteres=["c"],
        pre_blocage=Position.DEVELOPMENT,
    )
    _mouvement(racine, "f", "development", "blocked")
    _autorisation_deblocage(racine, "f")
    actives = frozenset(ETAPES_EXECUTION) - {Position.DEVELOPMENT}
    premier = balayer_projet(racine, "demo", _workflow(actives), tick_id="tick-1")
    assert _cles(premier) == {"reprise-etape-desactivee:f"}

    second = balayer_projet(racine, "demo", _workflow(), tick_id="tick-2")  # étape réactivée

    (intention,) = second.intentions
    assert intention.kind is NatureIntention.REPRISE_BLOQUEE
    assert (intention.position_source, intention.position_cible) == ("blocked", "development")
    assert "reprise-etape-desactivee:f" in second.constats_resolus


# ---------------------------------------------------------------------------
# Constats persistants (§12/D31) — une fois jusqu'à résolution, sans répétition
# ---------------------------------------------------------------------------


def test_constat_non_repete_aux_ticks(tmp_path: Path) -> None:
    # ADR-031 — sonde de non-répétition : condition persistante ⇒ une seule entrée
    # au journal, quel que soit le nombre de ticks.
    racine = _projet(tmp_path)
    _deposer(racine, "incomplet", Position.READY)  # non admis — persistant
    premier = balayer_projet(racine, "demo", _workflow(), tick_id="tick-1")
    assert "non-admis:incomplet" in _cles(premier)
    for numero in range(2, 6):  # cinq ticks supplémentaires (D26)
        suivant = balayer_projet(racine, "demo", _workflow(), tick_id=f"tick-{numero}")
        assert suivant.constats == ()  # déjà consigné — pas de répétition (D31)
    assert len(_journal(racine)) == 1


def test_resolution_du_constat_des_que_la_condition_disparait(tmp_path: Path) -> None:
    # §12/D31 — la résolution est toute transformation mettant fin au constat :
    # complétion des informations ⇒ résolution tracée, puis élection possible.
    racine = _projet(tmp_path)
    dossier = _deposer(racine, "incomplet", Position.READY)
    balayer_projet(racine, "demo", _workflow(), tick_id="tick-1")
    (dossier / "feature.yaml").write_text(  # complétion en place (§4.2 — remède)
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id="tick-2")
    assert rapport.constats_resolus == ("non-admis:incomplet",)  # tuple — contrat du rapport
    marqueurs = []
    for entree in _journal(racine):
        donnees = entree.get("donnees")
        if isinstance(donnees, dict) and "constat" in donnees:
            marqueurs.append(donnees["constat"])
    assert marqueurs == [
        {"cle": "non-admis:incomplet", "resolu": False},
        {"cle": "non-admis:incomplet", "resolu": True},
    ]
    assert NatureIntention.ELECTION in _especes(rapport)  # admis → électible


def test_idempotence_des_intentions_pending(tmp_path: Path) -> None:
    # D40 — pas deux intentions pending pour le même couple : deux balayages,
    # un seul fichier (le consommateur E10.5 renomme sous verrou projet).
    racine = _projet(tmp_path)
    _deposer(racine, "export-csv", Position.READY, description="d", criteres=["c"])
    balayer_projet(racine, "demo", _workflow(), tick_id="tick-1")
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id="tick-2")
    assert rapport.intentions == ()  # rien de nouveau — déduplication par couple
    assert len(list(chemin_pending(racine).glob("*.json"))) == 1


# ---------------------------------------------------------------------------
# Curseur de journal (D40) — cache recalculable, jamais une vérité concurrente
# ---------------------------------------------------------------------------


def test_curseur_recalculable(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _deposer(racine, "incomplet", Position.READY)  # constat → journal existant
    balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    curseur = lire_curseur(racine)
    assert curseur is not None and curseur["tick_id"] == TICK
    chemin_journal = racine / ".orchestrator" / "journal" / "events.jsonl"
    assert curseur["octets"] == chemin_journal.stat().st_size
    curseur = racine / ".orchestrator" / "scanner" / "curseur.json"
    curseur.unlink()  # cache perdu — sans conséquence (§11.2)
    assert lire_curseur(racine) is None
    balayer_projet(racine, "demo", _workflow(), tick_id="tick-2")  # recomputé (§11.2)
    assert lire_curseur(racine) is not None


# ---------------------------------------------------------------------------
# Single-flight (D40) — « missed tick » sûr par idempotence (§10)
# ---------------------------------------------------------------------------


def test_single_flight_verrou_occupe_tick_saute(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    premier = balayer_si_libre(racine, "demo", _workflow(), tick_id=TICK)
    assert premier is not None  # premier balayage — crée le verrou (D40)
    descripteur = os.open(racine / ".orchestrator" / "locks" / "scanner.lock", os.O_RDWR)
    fcntl.flock(descripteur, fcntl.LOCK_EX | fcntl.LOCK_NB)  # scanner « en cours » ailleurs
    try:
        assert balayer_si_libre(racine, "demo", _workflow(), tick_id=TICK) is None  # missed tick
        with pytest.raises(VerrouScannerOccupeError), verrou_scanner(racine):
            pass  # ne doit jamais être atteint
    finally:
        fcntl.flock(descripteur, fcntl.LOCK_UN)
        os.close(descripteur)
    final = balayer_si_libre(racine, "demo", _workflow(), tick_id=TICK)
    assert final is not None  # après libération du verrou


# ---------------------------------------------------------------------------
# Boucle périodique (§10/D26) — relecture à chaque cycle, arrêt gracieux
# ---------------------------------------------------------------------------


def test_boucle_arret_prealable_aucun_tick(tmp_path: Path) -> None:
    arreter = asyncio.Event()
    arreter.set()

    def obtenir_reglages() -> Settings:
        raise AssertionError("la configuration ne doit pas être relue après arrêt")

    asyncio.run(boucle_scanner(obtenir_reglages, arreter))  # rendu propre — §8.5


def test_boucle_relit_la_configuration_a_chaque_cycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # §15/D26 — l'intervalle (et toute modification) s'applique au tick suivant :
    # la configuration est relue à chaque cycle, sans révision.
    racine = _projet(tmp_path)
    _deposer(racine, "incomplet", Position.READY)  # constat dès le premier tick
    reglages = Settings(factory=FactorySettings(projets={"demo": ProjetInscrit(root=racine)}))
    arreter = asyncio.Event()
    appels = {"n": 0}

    def obtenir_reglages() -> Settings:
        appels["n"] += 1
        if appels["n"] >= 3:
            arreter.set()  # arrêt gracieux après deux ticks complets
        return reglages

    async def timeout_immediat(*args: object, **kwargs: object) -> None:
        for argument in args:  # cadence comprimée pour le test — la boucle reste identique
            if asyncio.iscoroutine(argument):
                argument.close()  # évite « coroutine jamais attendue » (RuntimeWarning)
        raise TimeoutError

    monkeypatch.setattr(asyncio, "wait_for", timeout_immediat)
    asyncio.run(boucle_scanner(obtenir_reglages, arreter))  # doit rendre la main proprement
    assert appels["n"] >= 2  # relecture à chaque cycle (§15/D26)
    assert len(_journal(racine)) >= 1  # les ticks ont réellement balayé (constat D31)


def test_boucle_registre_vide_sans_effet(monkeypatch: pytest.MonkeyPatch) -> None:
    arreter = asyncio.Event()
    appels = {"n": 0}

    def obtenir_reglages() -> Settings:
        appels["n"] += 1
        if appels["n"] >= 2:
            arreter.set()
        return Settings(factory=FactorySettings())  # registre vide (D44) — aucun projet

    async def timeout_immediat(*args: object, **kwargs: object) -> None:
        for argument in args:  # cadence comprimée pour le test — la boucle reste identique
            if asyncio.iscoroutine(argument):
                argument.close()  # évite « coroutine jamais attendue » (RuntimeWarning)
        raise TimeoutError

    monkeypatch.setattr(asyncio, "wait_for", timeout_immediat)
    asyncio.run(boucle_scanner(obtenir_reglages, arreter))  # ticks sans effet — rendu propre
    assert appels["n"] >= 2


# ---------------------------------------------------------------------------
# Confinement (§11.3, durcissement E8.1) et racines
# ---------------------------------------------------------------------------


def test_espace_machine_par_lien_symbolique_refuse(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    exeriee = tmp_path / "exterieure"
    exeriee.mkdir()
    (racine / ".orchestrator").symlink_to(exeriee, target_is_directory=True)
    with pytest.raises(StorageError, match="lien symbolique"):  # jamais suivi (§11.3)
        balayer_projet(racine, "demo", _workflow(), tick_id=TICK)


def test_racine_absente_refusee(tmp_path: Path) -> None:
    with pytest.raises(StorageError, match="racine"):
        balayer_projet(tmp_path / "absente", "demo", _workflow(), tick_id=TICK)


def test_lien_symbolique_dans_position_refuse_jamais_suivi(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    cible = _deposer(racine, "vraie", Position.BACKLOG, description="d", criteres=["c"])
    (racine / "states" / "ready" / "copie").symlink_to(cible, target_is_directory=True)
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert "lien-symbolique:ready/copie" in _cles(rapport)  # signalé, jamais suivi
    assert NatureIntention.ELECTION not in _especes(rapport)  # le lien n'est pas électible


# ---------------------------------------------------------------------------
# P1-07 — collision d'identité entre positions ; P1-08 — réparation différée
# ---------------------------------------------------------------------------


def test_p1_07_collision_identite_entre_positions_sans_intention(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _deposer(racine, "f", Position.READY, description="d", criteres=["c"])
    _deposer(racine, "f", Position.COMPLETED, description="d", criteres=["c"])

    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)

    assert "collision-identite:f" in _cles(rapport)
    assert rapport.intentions == ()  # aucune intention pour ce nom (élection comprise)
    assert (racine / "states" / "ready" / "f").is_dir()  # aucune copie déplacée
    assert (racine / "states" / "completed" / "f").is_dir()

    # Résolution : une copie retirée → constat résolu au tick suivant
    shutil.rmtree(racine / "states" / "completed" / "f")
    suivant = balayer_projet(racine, "demo", _workflow(), tick_id="tick-test-0002")
    assert "collision-identite:f" in suivant.constats_resolus


def test_p1_07_collision_blocked_completed_aucune_reprise(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _deposer(
        racine,
        "f",
        Position.BLOCKED,
        description="d",
        criteres=["c"],
        pre_blocage=Position.ANALYSIS,
    )
    _deposer(racine, "f", Position.COMPLETED, description="d", criteres=["c"])
    _autorisation_deblocage(racine, "f")  # une reprise serait émise sans la collision
    _mouvement(racine, "f", "ready", "analysis")

    rapport = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)

    assert "collision-identite:f" in _cles(rapport)
    assert not any(i.feature == "f" for i in rapport.intentions)
    assert (racine / "states" / "blocked" / "f").is_dir()
    assert (racine / "states" / "completed" / "f").is_dir()


def test_p1_08_reparation_differee_pendant_execution_puis_emise(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _deposer(racine, "f", Position.TEST, description="d", criteres=["c"])
    _mouvement(racine, "f", "ready", "analysis")  # le journal dit analysis, trouvé en test
    ecrivain = EcrivainJournal(racine)
    ecrivain.consigner_demarrage_execution("run-1", fonctionnalite="f")

    pendant = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)

    assert "deplacement-manuel:f" in _cles(pendant)
    assert not any(i.kind is NatureIntention.REMISE_EN_PLACE for i in pendant.intentions)
    constat = next(c for c in pendant.constats if c.cle == "deplacement-manuel:f")
    assert "réparation différée" in constat.message

    ecrivain.consigner_fin_execution("run-1", TypeFinExecution.NORMALE, fonctionnalite="f")
    apres = balayer_projet(racine, "demo", _workflow(), tick_id="tick-test-0002")

    (intention,) = [i for i in apres.intentions if i.kind is NatureIntention.REMISE_EN_PLACE]
    assert (intention.position_source, intention.position_cible) == ("test", "analysis")


def test_d62_creation_interface_tracee_puis_supprimee_intention_reconstruction(
    tmp_path: Path,
) -> None:
    # D62 (§4.1) — la création depuis l'interface est tracée (source nulle, cible backlog) :
    # l'identité est connue du journal, une suppression ultérieure est reconstruite (§11.2).
    racine = _projet(tmp_path)
    cree = creer_fonctionnalite(racine, "nouvelle")

    sain = balayer_projet(racine, "demo", _workflow(), tick_id=TICK)
    assert sain.constats == () and sain.intentions == ()  # dépôt en entry — constat nul

    shutil.rmtree(cree)
    rapport = balayer_projet(racine, "demo", _workflow(), tick_id="tick-test-0002")

    (intention,) = [
        i for i in rapport.intentions if i.kind is NatureIntention.RECONSTRUCTION
    ]
    assert intention.feature == "nouvelle" and intention.position_cible == "backlog"
    assert "dossier-manquant:nouvelle" in _cles(rapport)
