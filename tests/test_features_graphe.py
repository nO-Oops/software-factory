"""Jalon E10.1 — Graphe des transitions (§3.6) : arcs, interdictions, graphe effectif.

Vérifie la représentation retenue en conception (D13/D44) : arcs configurés sur
les nœuds du catalogue, nœuds structurels jamais en configuration, sept
interdictions en invariants code (la validation de configuration rejette au
démarrage tout arc interdit), graphe effectif dérivé par sous-graphe induit et
compression des sauts (``blocked`` hors chaîne, ``correction`` embranchement).
"""

from __future__ import annotations

import pytest

from orchestrator.features.graph import (
    ARCS_PAR_DEFAUT,
    ORIGINES_BLOCAGE,
    Arc,
    construire_graphe_effectif,
    depuis_paires,
    motifs_validation_arcs,
    voisins,
)
from orchestrator.features.positions import ETAPES_EXECUTION, Position

TOUTES_ACTIVÉES = frozenset(ETAPES_EXECUTION)


# ---------------------------------------------------------------------------
# Arcs par défaut (§3.2 parcours nominal, §3.3 boucle de correction, D14)
# ---------------------------------------------------------------------------


def test_arcs_par_defaut_complets() -> None:
    assert len(ARCS_PAR_DEFAUT) == 9
    attendus = {
        (Position.BACKLOG, Position.READY),  # décision manuelle (D14)
        (Position.READY, Position.ANALYSIS),  # élection §5.1/§5.2
        (Position.ANALYSIS, Position.SPECIFICATIONS),
        (Position.SPECIFICATIONS, Position.ARCHITECTURE),
        (Position.ARCHITECTURE, Position.DEVELOPMENT),
        (Position.DEVELOPMENT, Position.TEST),
        (Position.TEST, Position.DELIVERY),  # test concluant
        (Position.TEST, Position.CORRECTION),  # test non concluant (§3.3)
        (Position.CORRECTION, Position.TEST),  # retour obligatoire (§3.3)
    }
    assert {(a.source, a.cible) for a in ARCS_PAR_DEFAUT} == attendus


def test_arc_completed_structurel_absent_de_la_configuration() -> None:
    # delivery → completed : verrou humain (D17), géré par le code — jamais en config.
    assert Arc(Position.DELIVERY, Position.COMPLETED) not in ARCS_PAR_DEFAUT


def test_depuis_paires() -> None:
    assert depuis_paires([(Position.TEST, Position.DELIVERY)]) == (
        Arc(Position.TEST, Position.DELIVERY),
    )


# ---------------------------------------------------------------------------
# Validation de configuration — les sept interdictions en invariants code (D44)
# ---------------------------------------------------------------------------


def test_arcs_nominaux_acceptes() -> None:
    assert motifs_validation_arcs(ARCS_PAR_DEFAUT) == []


@pytest.mark.parametrize(
    "arc",
    [
        Arc(Position.DELIVERY, Position.COMPLETED),  # nœud structurel (cible)
        Arc(Position.BLOCKED, Position.ANALYSIS),  # nœud structurel (source)
        Arc(Position.DEVELOPMENT, Position.CANCELLED),  # nœud structurel (cible)
    ],
)
def test_noeuds_structurels_jamais_en_configuration(arc: Arc) -> None:
    motifs = motifs_validation_arcs([arc])
    assert any("nœud structurel" in m for m in motifs)


def test_aucun_arc_ne_cible_backlog() -> None:
    # §3.6 Entrées : l'arrivée dans le workflow n'est pas un arc (dépôt manuel, §4.1).
    motifs = motifs_validation_arcs([Arc(Position.READY, Position.BACKLOG)])
    assert any("n'est pas un arc" in m for m in motifs)


def test_depuis_backlog_seul_l_arc_de_decision() -> None:
    motifs = motifs_validation_arcs([Arc(Position.BACKLOG, Position.ANALYSIS)])
    assert any("D14" in m for m in motifs)


def test_ready_non_cible_hors_decision() -> None:
    # ready s'atteint par décision explicite depuis backlog ou dépôt direct (§3.6).
    motifs = motifs_validation_arcs([Arc(Position.DEVELOPMENT, Position.READY)])
    assert any("décision explicite" in m for m in motifs)


def test_interdiction_1_correction_vers_delivery() -> None:
    # §3.3 : les corrections retournent toujours en test — jamais directement en delivery.
    motifs = motifs_validation_arcs([Arc(Position.CORRECTION, Position.DELIVERY)])
    assert any("interdiction 1" in m for m in motifs)


@pytest.mark.parametrize(
    "arc",
    [
        Arc(Position.ANALYSIS, Position.DEVELOPMENT),  # saute specifications + architecture
        Arc(Position.READY, Position.TEST),  # saute toute la chaîne d'exécution
        Arc(Position.DEVELOPMENT, Position.CORRECTION),  # saute test (arbranchement)
    ],
)
def test_interdiction_4_contournement_d_etape(arc: Arc) -> None:
    # Le saut n'existe que par désactivation (§3.4) — jamais par arc explicite.
    motifs = motifs_validation_arcs([arc])
    assert any("interdiction 4" in m for m in motifs)


def test_arc_arriere_admis_comme_mutation_de_graphe() -> None:
    # §3.5 : une modification du graphe « peut provoquer un retour vers une étape
    # antérieure » — c'est une mutation du graphe, pas une transition d'exécution.
    assert motifs_validation_arcs([Arc(Position.DELIVERY, Position.TEST)]) == []
    assert motifs_validation_arcs([Arc(Position.SPECIFICATIONS, Position.ANALYSIS)]) == []


def test_arc_vers_soi_meme_refuse() -> None:
    motifs = motifs_validation_arcs([Arc(Position.TEST, Position.TEST)])
    assert any("X → X" in m for m in motifs)


def test_arc_en_double_refuse() -> None:
    motifs = motifs_validation_arcs([Arc(Position.READY, Position.ANALYSIS)] * 2)
    assert any("en double" in m for m in motifs)


# ---------------------------------------------------------------------------
# Graphe effectif — sous-graphe induit + compression des sauts (§3.6)
# ---------------------------------------------------------------------------


def test_tout_active_graphe_complet() -> None:
    effectif = construire_graphe_effectif(TOUTES_ACTIVÉES, ARCS_PAR_DEFAUT)
    assert effectif == frozenset(ARCS_PAR_DEFAUT)


def test_saut_simple_specifications_desactivee() -> None:
    actives = TOUTES_ACTIVÉES - {Position.SPECIFICATIONS}
    effectif = construire_graphe_effectif(actives, ARCS_PAR_DEFAUT)
    # Voisines reliées directement : analysis → architecture.
    assert Arc(Position.ANALYSIS, Position.ARCHITECTURE) in effectif
    # Les arcs de l'étape désactivée disparaissent.
    assert not any(
        a.source is Position.SPECIFICATIONS or a.cible is Position.SPECIFICATIONS
        for a in effectif
    )


def test_desactivations_consecutives_compressent_la_chaine() -> None:
    actives = TOUTES_ACTIVÉES - {Position.SPECIFICATIONS, Position.ARCHITECTURE}
    effectif = construire_graphe_effectif(actives, ARCS_PAR_DEFAUT)
    assert Arc(Position.ANALYSIS, Position.DEVELOPMENT) in effectif
    assert len(effectif) == 7  # 9 − 3 arcs touchés + 1 arc de compression


def test_ready_ancre_gauche_quand_analysis_desactivee() -> None:
    actives = TOUTES_ACTIVÉES - {Position.ANALYSIS}
    effectif = construire_graphe_effectif(actives, ARCS_PAR_DEFAUT)
    assert Arc(Position.READY, Position.SPECIFICATIONS) in effectif


def test_correction_embranchement_sans_compression() -> None:
    # correction est un embranchement de test (§3.3) : sa désactivation supprime
    # ses arcs sans créer d'arc de compression (test → delivery existe déjà).
    actives = TOUTES_ACTIVÉES - {Position.CORRECTION}
    effectif = construire_graphe_effectif(actives, ARCS_PAR_DEFAUT)
    assert not any(
        a.source is Position.CORRECTION or a.cible is Position.CORRECTION for a in effectif
    )
    assert Arc(Position.TEST, Position.DELIVERY) in effectif


def test_test_desactive_comprime_development_vers_delivery() -> None:
    actives = TOUTES_ACTIVÉES - {Position.TEST}
    effectif = construire_graphe_effectif(actives, ARCS_PAR_DEFAUT)
    assert Arc(Position.DEVELOPMENT, Position.DELIVERY) in effectif
    assert not any(a.source is Position.TEST or a.cible is Position.TEST for a in effectif)


def test_voisins() -> None:
    graphe = construire_graphe_effectif(TOUTES_ACTIVÉES, ARCS_PAR_DEFAUT)
    assert voisins(graphe, Position.TEST) == frozenset({Position.DELIVERY, Position.CORRECTION})
    assert voisins(graphe, Position.BACKLOG) == frozenset({Position.READY})


# ---------------------------------------------------------------------------
# Origines de blocage (§3.6 « Mouvements vers blocked ») — helper E10.2/E10.5
# ---------------------------------------------------------------------------


def test_origines_blocage_couvrent_les_sept_etapes() -> None:
    # Échec fonctionnel hors test, refus humain en delivery, désactivation d'une
    # étape occupée : les sept étapes d'exécution peuvent être conduites en blocked.
    assert frozenset(ORIGINES_BLOCAGE) == TOUTES_ACTIVÉES
