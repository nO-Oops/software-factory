"""Jalon E10.2 — Moteur de déplacements contrôlés (spécification 03 §9.3, §11).

Vérifie les primitives détenues exclusivement par la Software Factory : arc
validé contre le graphe effectif (§3.6) ou les arcs structurels (D14, D17,
§4.5/D22), position pré-blocage écrite avant tout mouvement vers ``blocked``
(D21) et nullifiée à la sortie (invariant §9.4), atomicité du ``rename`` sous
verrou projet, confinement et refus des liens symboliques (§11.3), retour en
``backlog`` réservé aux dossiers jamais admis (§4.2/D27). Critères §15 :
position physique comme référence métier, déplacements tenus par la SF seule.
"""

from __future__ import annotations

import fcntl
from pathlib import Path

import pytest

from orchestrator.errors import StorageError, UnsafePathError
from orchestrator.features.admission import FICHIER_CONTRAT
from orchestrator.features.contract import decharger, verifier_invariants
from orchestrator.features.feature import construire_feature
from orchestrator.features.graph import (
    ARCS_PAR_DEFAUT,
    Arc,
    construire_graphe_effectif,
)
from orchestrator.features.mouvements import (
    FonctionnaliteAmbigueError,
    FonctionnaliteIntrouvableError,
    MouvementRefuseError,
    RepriseEtapeDesactiveeError,
    VerrouIndisponibleError,
    deplacer_vers,
    localiser,
    localiser_unique,
    positions_du_nom,
    revenir_en_backlog,
)
from orchestrator.features.positions import ETAPES_EXECUTION, Position

ARCS_DEFAUT = frozenset(ARCS_PAR_DEFAUT)  # arcs par défaut (§3.2/§3.3 + décision D14)
CONTRAT_COMPLET = "description: Décrire\ncriteres_acceptation:\n- critère un\n"


def _racine(tmp_path: Path) -> Path:
    """Racine de projet — douze positions sous ``states/`` (§9.1 amendé, ADR-045)."""
    racine = tmp_path / "projet-demo"
    (racine / "states").mkdir(parents=True)
    for position in Position:
        (racine / "states" / str(position)).mkdir()
    return racine


def _deposer(racine: Path, nom: str, position: Position, contrat: str | None = None) -> Path:
    dossier = racine / "states" / str(position) / nom
    dossier.mkdir(parents=True)
    if contrat is not None:
        (dossier / FICHIER_CONTRAT).write_text(contrat, encoding="utf-8")
    return dossier


# ---------------------------------------------------------------------------
# Déplacement nominal et validation d'arcs (§3.6)
# ---------------------------------------------------------------------------


def test_deplacement_nominal_ready_vers_analysis(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    dossier = _deposer(racine, "export-csv", Position.READY, CONTRAT_COMPLET)
    (dossier / "livrable.txt").write_text("contenu\n", encoding="utf-8")

    assert deplacer_vers(racine, "export-csv", Position.ANALYSIS, ARCS_DEFAUT) is (
        Position.ANALYSIS
    )
    deplace = racine / "states" / "analysis" / "export-csv"
    assert deplace.is_dir() and not dossier.exists()  # atomicité du rename
    assert (deplace / "livrable.txt").read_text(encoding="utf-8") == "contenu\n"


def test_arc_absent_du_graphe_effectif_refuse(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _deposer(racine, "fonctionnalite", Position.READY, CONTRAT_COMPLET)
    with pytest.raises(MouvementRefuseError, match="graphe effectif"):
        deplacer_vers(racine, "fonctionnalite", Position.DELIVERY, ARCS_DEFAUT)
    assert (racine / "states" / "ready" / "fonctionnalite").is_dir()  # rien n'a bougé


def test_arc_interdit_refuse_meme_hors_configuration(tmp_path: Path) -> None:
    # interdiction 1 (§3.3) : correction → delivery — absent des arcs par défaut.
    racine = _racine(tmp_path)
    _deposer(racine, "fonctionnalite", Position.CORRECTION)
    with pytest.raises(MouvementRefuseError):
        deplacer_vers(racine, "fonctionnalite", Position.DELIVERY, ARCS_DEFAUT)


def test_mouvement_vers_position_courante_refuse(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _deposer(racine, "fonctionnalite", Position.READY)
    with pytest.raises(MouvementRefuseError, match="position courante"):
        deplacer_vers(racine, "fonctionnalite", Position.READY, ARCS_DEFAUT)


def test_graphe_effectif_comprime_accepte_le_saut(tmp_path: Path) -> None:
    # §3.6 : specifications désactivée → analysis relie directement architecture.
    racine = _racine(tmp_path)
    _deposer(racine, "fonctionnalite", Position.ANALYSIS)
    arcs = construire_graphe_effectif(
        frozenset(ETAPES_EXECUTION) - {Position.SPECIFICATIONS}, ARCS_DEFAUT
    )
    assert deplacer_vers(racine, "fonctionnalite", Position.ARCHITECTURE, arcs) is (
        Position.ARCHITECTURE
    )


# ---------------------------------------------------------------------------
# Entrée en blocked — position pré-blocage écrite avant le mouvement (D21)
# ---------------------------------------------------------------------------


def test_entree_blocked_ecrit_la_position_pre_blocage(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    dossier = _deposer(racine, "fonctionnalite", Position.TEST, CONTRAT_COMPLET)

    deplacer_vers(
        racine, "fonctionnalite", Position.BLOCKED, ARCS_DEFAUT, raison_blocage="Échec fonctionnel"
    )

    bloque = racine / "states" / "blocked" / "fonctionnalite"
    assert bloque.is_dir() and not dossier.exists()
    document = decharger((bloque / FICHIER_CONTRAT).read_text(encoding="utf-8"))
    assert document.position_pre_blocage is Position.TEST  # D21 — écrit avant le mouvement
    assert document.raison_blocage == "Échec fonctionnel"
    # Invariant §9.4 : conforme en blocked, contenu préservé (gel §4.3).
    assert verifier_invariants(document, Position.BLOCKED) == []
    assert document.description == "Décrire"


def test_entree_blocked_depuis_delivery_refus_humain(tmp_path: Path) -> None:
    # §3.6 : le refus humain en delivery est l'une des trois origines de blocked.
    racine = _racine(tmp_path)
    _deposer(racine, "fonctionnalite", Position.DELIVERY, CONTRAT_COMPLET)
    deplacer_vers(racine, "fonctionnalite", Position.BLOCKED, ARCS_DEFAUT, raison_blocage="Refus")
    assert (racine / "states" / "blocked" / "fonctionnalite").is_dir()


def test_entree_blocked_depuis_backlog_refusee(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _deposer(racine, "fonctionnalite", Position.BACKLOG)
    with pytest.raises(MouvementRefuseError, match="sept étapes"):
        deplacer_vers(racine, "fonctionnalite", Position.BLOCKED, ARCS_DEFAUT)


def test_entree_blocked_sans_contrat_existant_creer_le_minimal(tmp_path: Path) -> None:
    # Dossier d'exécution sans feature.yaml : le contrat minimal conforme est créé
    # (quatre clés, D41) pour porter la position pré-blocage — jamais d'invention.
    racine = _racine(tmp_path)
    _deposer(racine, "fonctionnalite", Position.ANALYSIS)  # sans contrat

    deplacer_vers(racine, "fonctionnalite", Position.BLOCKED, ARCS_DEFAUT)

    document = decharger(
        (
            racine / "states" / "blocked" / "fonctionnalite" / FICHIER_CONTRAT
        ).read_text(encoding="utf-8")
    )
    assert document.position_pre_blocage is Position.ANALYSIS
    assert document.description is None and document.criteres_acceptation is None


def test_ecriture_atomique_sans_residu(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    dossier = _deposer(racine, "fonctionnalite", Position.TEST, CONTRAT_COMPLET)
    deplacer_vers(racine, "fonctionnalite", Position.BLOCKED, ARCS_DEFAUT)
    assert dossier.parent.is_dir()  # la source a quitté test/ — le rename a eu lieu
    restes = list(racine.rglob(".feature-*"))  # préfixe des temporaires mkstemp
    assert restes == []  # §11.3 — jamais d'état partiel visible


# ---------------------------------------------------------------------------
# Sortie de blocked — vers la position consignée uniquement (D21, §3.6)
# ---------------------------------------------------------------------------


def _bloquer(racine: Path, nom: str, pre_blocage: Position) -> Path:
    _deposer(racine, nom, pre_blocage, CONTRAT_COMPLET)
    deplacer_vers(racine, nom, Position.BLOCKED, ARCS_DEFAUT)
    return racine / "states" / "blocked" / nom


def test_sortie_blocked_vers_position_consignee(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _bloquer(racine, "fonctionnalite", Position.TEST)

    assert deplacer_vers(racine, "fonctionnalite", Position.TEST, ARCS_DEFAUT) is Position.TEST

    document = decharger(
        (
            racine / "states" / "test" / "fonctionnalite" / FICHIER_CONTRAT
        ).read_text(encoding="utf-8")
    )
    # Invariant §9.4 hors blocked : champs remis à null, contenu préservé.
    assert document.position_pre_blocage is None and document.raison_blocage is None
    assert verifier_invariants(document, Position.TEST) == []
    assert document.description == "Décrire"


def test_sortie_blocked_vers_autre_position_refusee(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _bloquer(racine, "fonctionnalite", Position.TEST)
    with pytest.raises(MouvementRefuseError, match="position consignée"):
        deplacer_vers(racine, "fonctionnalite", Position.ARCHITECTURE, ARCS_DEFAUT)
    assert (racine / "states" / "blocked" / "fonctionnalite").is_dir()  # rien n'a bougé


def test_sortie_blocked_sans_contrat_refusee(tmp_path: Path) -> None:
    # Anomalie d'intégrité : blocked sans position pré-blocage (D21 violée) —
    # le moteur refuse ; la remise en état relève du scanner (E10.4/E10.9).
    racine = _racine(tmp_path)
    dossier = racine / "states" / "blocked" / "orphelin"
    dossier.mkdir(parents=True)
    with pytest.raises(MouvementRefuseError, match="D21"):
        deplacer_vers(racine, "orphelin", Position.TEST, ARCS_DEFAUT)


def test_sortie_blocked_contrat_invalide_refuse(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    dossier = racine / "states" / "blocked" / "casse"
    dossier.mkdir(parents=True)
    (dossier / FICHIER_CONTRAT).write_text("description: [non fermé\n", encoding="utf-8")
    with pytest.raises(MouvementRefuseError, match="illisible ou non conforme"):
        deplacer_vers(racine, "casse", Position.TEST, ARCS_DEFAUT)


# -- D55/ADR-055 — sortie de blocked refusée si l'étape pré-blocage est désactivée ----------


def test_sortie_blocked_etape_pre_blocage_desactivee_refusee(tmp_path: Path) -> None:
    # §3.6/D21 : la position cible doit figurer dans le graphe effectif ; désactivée
    # ⇒ aucun mouvement, le dossier demeure en blocked avec sa position consignée intacte.
    racine = _racine(tmp_path)
    dossier = _bloquer(racine, "fonctionnalite", Position.TEST)
    actives = frozenset(ETAPES_EXECUTION) - {Position.TEST}

    with pytest.raises(RepriseEtapeDesactiveeError, match="désactivée"):
        deplacer_vers(
            racine, "fonctionnalite", Position.TEST, ARCS_DEFAUT, etapes_activees=actives
        )

    assert dossier.is_dir()  # rien n'a bougé — aucun déplacement hors de blocked
    document = decharger((dossier / FICHIER_CONTRAT).read_text(encoding="utf-8"))
    assert document.position_pre_blocage is Position.TEST  # consignée, non consommée


def test_sortie_blocked_etape_pre_blocage_active_permise(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _bloquer(racine, "fonctionnalite", Position.TEST)

    assert deplacer_vers(
        racine,
        "fonctionnalite",
        Position.TEST,
        ARCS_DEFAUT,
        etapes_activees=frozenset(ETAPES_EXECUTION),  # étape réactivée
    ) is Position.TEST
    assert (racine / "states" / "test" / "fonctionnalite").is_dir()


# ---------------------------------------------------------------------------
# delivery → completed : verrou humain (D17) — hors graphe configurable
# ---------------------------------------------------------------------------


def test_completed_seulement_depuis_delivery(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _deposer(racine, "verrou", Position.DELIVERY, CONTRAT_COMPLET)
    assert deplacer_vers(racine, "verrou", Position.COMPLETED, ARCS_DEFAUT) is (
        Position.COMPLETED
    )

    _deposer(racine, "hors-arc", Position.ANALYSIS)
    with pytest.raises(MouvementRefuseError, match="D17"):
        deplacer_vers(racine, "hors-arc", Position.COMPLETED, ARCS_DEFAUT)


def test_completed_absent_du_graphe_configurable(tmp_path: Path) -> None:
    # Même avec un graphe « permissif », completed ne s'atteint que depuis delivery.
    racine = _racine(tmp_path)
    _deposer(racine, "fonctionnalite", Position.TEST)
    arcs_permissifs = frozenset(ARCS_PAR_DEFAUT) | {Arc(Position.TEST, Position.COMPLETED)}
    with pytest.raises(MouvementRefuseError, match="D17"):
        deplacer_vers(racine, "fonctionnalite", Position.COMPLETED, arcs_permissifs)


# ---------------------------------------------------------------------------
# Annulation (§4.5/D22) — depuis toute position sauf completed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "position", [Position.BACKLOG, Position.READY, Position.TEST, Position.BLOCKED]
)
def test_annulation_depuis_toute_position_sauf_completed(
    tmp_path: Path, position: Position
) -> None:
    racine = _racine(tmp_path)
    contrat = CONTRAT_COMPLET if position is not Position.BACKLOG else None
    _deposer(racine, "annulee", position, contrat)

    assert deplacer_vers(racine, "annulee", Position.CANCELLED, ARCS_DEFAUT) is (
        Position.CANCELLED
    )
    assert (racine / "states" / "cancelled" / "annulee").is_dir()


def test_annulation_depuis_completed_refusee(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    dossier = _deposer(racine, "terminee", Position.COMPLETED, CONTRAT_COMPLET)
    with pytest.raises(MouvementRefuseError, match="§4.5"):
        deplacer_vers(racine, "terminee", Position.CANCELLED, ARCS_DEFAUT)
    assert dossier.is_dir()  # le dossier reste intact dans completed (§4.4)


# ---------------------------------------------------------------------------
# Retour en backlog — remède §4.2 réservé aux dossiers jamais admis (D27)
# ---------------------------------------------------------------------------


def test_retour_backlog_dossier_non_admis(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    dossier = _deposer(racine, "incomplet", Position.READY, "description: seule\n")

    revenir_en_backlog(racine, "incomplet")
    assert (racine / "states" / "backlog" / "incomplet").is_dir() and not dossier.exists()


def test_retour_backlog_dossier_admis_refuse(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _deposer(racine, "complet", Position.READY, CONTRAT_COMPLET)
    with pytest.raises(MouvementRefuseError, match="jamais admis"):
        revenir_en_backlog(racine, "complet")


def test_retour_backlog_depuis_autre_position_refuse(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _deposer(racine, "analysee", Position.ANALYSIS, CONTRAT_COMPLET)
    with pytest.raises(MouvementRefuseError, match="§4.2"):
        revenir_en_backlog(racine, "analysee")


# ---------------------------------------------------------------------------
# Confinement et sécurité (§11.3, durcissement E8.1)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nom", ["a/b", "..", "", "dir\\sous"])
def test_noms_chemin_refuses(tmp_path: Path, nom: str) -> None:
    racine = _racine(tmp_path)
    with pytest.raises(UnsafePathError):
        deplacer_vers(racine, nom, Position.READY, ARCS_DEFAUT)


def test_lien_symbolique_de_fonctionnalite_refuse(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    exeriee = tmp_path / "exterieure"  # hors du projet — jamais touchée
    exeriee.mkdir()
    (racine / "states" / "ready" / "piege").symlink_to(exeriee, target_is_directory=True)

    with pytest.raises(UnsafePathError, match="traversée refusée"):
        deplacer_vers(racine, "piege", Position.ANALYSIS, ARCS_DEFAUT)
    assert exeriee.is_dir()  # le lien n'a jamais été suivi


def test_lien_symbolique_de_repertoire_position_refuse(tmp_path: Path) -> None:
    # Le parcours atteint « blocked » (lié) avant « cancelled » où se trouve le nom.
    racine = _racine(tmp_path)
    (racine / "states" / "blocked").rmdir()
    exeriee = tmp_path / "exterieure"
    exeriee.mkdir()
    (racine / "states" / "blocked").symlink_to(exeriee, target_is_directory=True)
    _deposer(racine, "nom", Position.CANCELLED)

    with pytest.raises(UnsafePathError):
        localiser(racine, "nom")


def test_destination_occupee_refusee_sans_ecrasement(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    source = _deposer(racine, "doublon", Position.READY, CONTRAT_COMPLET)
    _deposer(racine, "doublon", Position.ANALYSIS)

    with pytest.raises(MouvementRefuseError, match="déjà occupée"):
        deplacer_vers(racine, "doublon", Position.ANALYSIS, ARCS_DEFAUT)
    assert source.is_dir()  # la source reste en place


def test_racine_position_absente_refusee(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    (racine / "states" / "cancelled").rmdir()
    _deposer(racine, "fonctionnalite", Position.READY)
    with pytest.raises(MouvementRefuseError, match="répertoire de position"):
        deplacer_vers(racine, "fonctionnalite", Position.CANCELLED, ARCS_DEFAUT)


def test_fonctionnalite_introuvable(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    with pytest.raises(FonctionnaliteIntrouvableError, match="introuvable"):
        deplacer_vers(racine, "fantome", Position.READY, ARCS_DEFAUT)


def test_racine_de_projet_inexistante(tmp_path: Path) -> None:
    with pytest.raises(StorageError, match="racine"):
        deplacer_vers(tmp_path / "absent", "x", Position.READY, ARCS_DEFAUT)


# ---------------------------------------------------------------------------
# Verrou projet — sérialisation des modifications concurrentes (doctrine V1)
# ---------------------------------------------------------------------------


def test_verrou_projet_contention(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    dossier_locks = racine / ".orchestrator" / "locks"
    dossier_locks.mkdir(parents=True)
    chemin_verrou = dossier_locks / "projet.lock"
    chemin_verrou.touch()

    descripteur = chemin_verrou.open("r+")
    fcntl.flock(descripteur.fileno(), fcntl.LOCK_EX)  # verrou détenu extérieurement
    try:
        _deposer(racine, "fonctionnalite", Position.READY)
        with pytest.raises(VerrouIndisponibleError, match="délai"):
            deplacer_vers(racine, "fonctionnalite", Position.ANALYSIS, ARCS_DEFAUT,
                          attente_verrou_s=0.15)
        assert (racine / "states" / "ready" / "fonctionnalite").is_dir()  # rien n'a bougé
    finally:
        descripteur.close()

    # Verrou relâché : le mouvement aboutit normalement.
    assert deplacer_vers(racine, "fonctionnalite", Position.ANALYSIS, ARCS_DEFAUT) is (
        Position.ANALYSIS
    )


# ---------------------------------------------------------------------------
# Scénarios §15 — position physique comme référence métier (E10.2)
# ---------------------------------------------------------------------------


def test_scenario_position_physique_reference_metier(tmp_path: Path) -> None:
    # §9.2 : la position physique EST l'état métier — après le déplacement,
    # l'entité dérivée du chemin porte la nouvelle position ; aucun autre état.
    racine = _racine(tmp_path)
    dossier = _deposer(racine, "export-csv", Position.READY, CONTRAT_COMPLET)

    deplacer_vers(racine, "export-csv", Position.ANALYSIS, ARCS_DEFAUT)

    assert not dossier.exists()
    fonctionnalite = construire_feature(racine / "states" / "analysis" / "export-csv")
    assert fonctionnalite.position is Position.ANALYSIS


def test_localiser_unique_refuse_identite_en_collision(tmp_path: Path) -> None:
    # P1-07 — le nom est l'identifiant unique (§4.1) : deux copies entre positions
    # rendent toute action ambiguë, aucun choix arbitraire n'est fait.
    racine = _racine(tmp_path)
    _deposer(racine, "doublon", Position.READY, CONTRAT_COMPLET)
    _deposer(racine, "doublon", Position.COMPLETED, CONTRAT_COMPLET)

    assert positions_du_nom(racine, "doublon") == [Position.READY, Position.COMPLETED]
    with pytest.raises(FonctionnaliteAmbigueError, match="collision"):
        localiser_unique(racine, "doublon")


def test_deplacer_vers_refuse_identite_en_collision(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    _deposer(racine, "doublon", Position.READY, CONTRAT_COMPLET)
    _deposer(racine, "doublon", Position.COMPLETED, CONTRAT_COMPLET)

    with pytest.raises(FonctionnaliteAmbigueError, match="collision"):
        deplacer_vers(racine, "doublon", Position.BACKLOG, ARCS_DEFAUT)

    assert (racine / "states" / "ready" / "doublon").is_dir()  # aucune copie déplacée
    assert (racine / "states" / "completed" / "doublon").is_dir()


def test_scenario_deplacements_tenus_par_la_sf_seule(tmp_path: Path) -> None:
    # §9.3 : seuls les mouvements contrôlés aboutissent — la chaîne nominale
    # s'exécute pas à pas ; tout arc hors graphe est refusé (déplacement manuel
    # = anomalie d'intégrité détectée au scan, §10/§11.1 — périmètre E10.4).
    racine = _racine(tmp_path)
    _deposer(racine, "chaine", Position.READY, CONTRAT_COMPLET)

    for cible in (
        Position.ANALYSIS,
        Position.SPECIFICATIONS,
        Position.ARCHITECTURE,
        Position.DEVELOPMENT,
        Position.TEST,
    ):
        deplacer_vers(racine, "chaine", cible, ARCS_DEFAUT)
    assert (racine / "states" / "test" / "chaine").is_dir()

    with pytest.raises(MouvementRefuseError):  # arc arrière hors graphe effectif (§3.5)
        deplacer_vers(racine, "chaine", Position.SPECIFICATIONS, ARCS_DEFAUT)
