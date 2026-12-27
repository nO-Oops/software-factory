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
    motifs_graphe_inexecutable,
    motifs_validation_arcs,
    prochaine_etape,
    successeur_de_succes,
    successeurs_effectifs,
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


def test_arc_sortant_de_delivery_refuse() -> None:
    # D48/ADR-048 — seul delivery → completed existe (structurel, D17) : aucun arc
    # sortant de delivery n'est admis en configuration.
    motifs = motifs_validation_arcs([Arc(Position.DELIVERY, Position.TEST)])
    assert any("aucun arc sortant de delivery" in m for m in motifs)


def test_arc_arriere_refuse_hors_boucle_correction() -> None:
    # D48/ADR-048 (amende §3.5) : un arc vers une étape antérieure forme un cycle non
    # exécutable — seul le retour obligatoire correction → test (§3.3) est admis.
    for arc in (
        Arc(Position.SPECIFICATIONS, Position.ANALYSIS),
        Arc(Position.DEVELOPMENT, Position.ANALYSIS),
        Arc(Position.DELIVERY, Position.TEST),
    ):
        assert any("arc arrière" in m for m in motifs_validation_arcs([arc]))
    assert motifs_validation_arcs([Arc(Position.CORRECTION, Position.TEST)]) == []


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


# ---------------------------------------------------------------------------
# Graphe exécutable — invariants D48/ADR-048 (validés au chargement)
# ---------------------------------------------------------------------------


def test_graphe_par_defaut_valide() -> None:
    assert motifs_graphe_inexecutable(TOUTES_ACTIVÉES, ARCS_PAR_DEFAUT) == []


def test_graphe_minimal_delivery_seule_valide() -> None:
    # Toutes les étapes sauf delivery désactivées : la compression relie ready → delivery.
    assert motifs_graphe_inexecutable({Position.DELIVERY}, ARCS_PAR_DEFAUT) == []


def test_graphe_sans_etape_activee_refuse() -> None:
    motifs = motifs_graphe_inexecutable(frozenset(), ARCS_PAR_DEFAUT)
    assert any("aucune étape d'exécution activée" in m for m in motifs)


def test_delivery_desactivee_refusee() -> None:
    # G1 — l'ancre humaine de delivery (§7.4/D30) ne se désactive pas.
    actives = TOUTES_ACTIVÉES - {Position.DELIVERY}
    motifs = motifs_graphe_inexecutable(actives, ARCS_PAR_DEFAUT)
    assert any("« delivery » ne peut pas être désactivée" in m for m in motifs)


def test_ready_sans_successeur_refuse() -> None:
    # G2 — transitions partielles : l'arc ready → analysis a disparu.
    arcs = tuple(a for a in ARCS_PAR_DEFAUT if a != Arc(Position.READY, Position.ANALYSIS))
    motifs = motifs_graphe_inexecutable(TOUTES_ACTIVÉES, arcs)
    assert any("successeur effectif de « ready » non unique" in m for m in motifs)


def test_etape_sans_successeur_refusee() -> None:
    # G3 — chaîne rompue : analysis sans successeur effectif (impasse).
    arcs = tuple(
        a for a in ARCS_PAR_DEFAUT if a != Arc(Position.ANALYSIS, Position.SPECIFICATIONS)
    )
    motifs = motifs_graphe_inexecutable(TOUTES_ACTIVÉES, arcs)
    assert any("« analysis » : aucun successeur effectif (impasse)" in m for m in motifs)


def test_branche_test_sans_delivery_refusee() -> None:
    # G4 — le succès de test doit mener à delivery (§3.3).
    arcs = tuple(a for a in ARCS_PAR_DEFAUT if a != Arc(Position.TEST, Position.DELIVERY))
    motifs = motifs_graphe_inexecutable(TOUTES_ACTIVÉES, arcs)
    assert any("branche « test » incohérente" in m for m in motifs)


def test_boucle_correction_incomplete_refusee() -> None:
    # G4 — correction → test est le retour obligatoire (§3.3).
    arcs = tuple(a for a in ARCS_PAR_DEFAUT if a != Arc(Position.CORRECTION, Position.TEST))
    motifs = motifs_graphe_inexecutable(TOUTES_ACTIVÉES, arcs)
    assert any("« correction → test » obligatoire" in m for m in motifs)


def test_correction_activee_sans_test_refusee() -> None:
    # G4 + G5 — correction activée sans test : boucle sans objet et étape inatteignable.
    actives = TOUTES_ACTIVÉES - {Position.TEST}
    motifs = motifs_graphe_inexecutable(actives, ARCS_PAR_DEFAUT)
    assert any("« correction » activée sans « test »" in m for m in motifs)
    assert any("« correction » activée mais inatteignable" in m for m in motifs)


def test_successeur_de_succes_suit_le_graphe() -> None:
    graphe = construire_graphe_effectif(TOUTES_ACTIVÉES, ARCS_PAR_DEFAUT)
    assert successeur_de_succes(graphe, Position.TEST) is Position.DELIVERY
    assert successeur_de_succes(graphe, Position.DEVELOPMENT) is Position.TEST
    # Sans successeur de succès unique (test → correction seul) : None en défense.
    arcs = tuple(a for a in ARCS_PAR_DEFAUT if a != Arc(Position.TEST, Position.DELIVERY))
    assert successeur_de_succes(
        construire_graphe_effectif(TOUTES_ACTIVÉES, arcs), Position.TEST
    ) is None


def test_successeurs_effectifs_excluent_les_fermetures() -> None:
    graphe = frozenset(
        {
            Arc(Position.ANALYSIS, Position.BLOCKED),
            Arc(Position.ANALYSIS, Position.SPECIFICATIONS),
        }
    )
    assert successeurs_effectifs(graphe, Position.ANALYSIS) == frozenset(
        {Position.SPECIFICATIONS}
    )


# ---------------------------------------------------------------------------
# D49/ADR-049 — règle de routage de `test` (fonction pure `prochaine_etape`)
# ---------------------------------------------------------------------------


def test_prochaine_etape_graphe_par_defaut() -> None:
    graphe = construire_graphe_effectif(TOUTES_ACTIVÉES, ARCS_PAR_DEFAUT)
    # Test concluant → successeur de succès (delivery par défaut, jamais codé en dur).
    assert prochaine_etape(Position.TEST, True, graphe) is Position.DELIVERY
    # Correction nécessaire → boucle obligatoire §3.3.
    assert prochaine_etape(Position.TEST, False, graphe) is Position.CORRECTION
    # Hors test : succès → unique successeur effectif ; échec → blocked (§8.4).
    assert prochaine_etape(Position.ANALYSIS, True, graphe) is Position.SPECIFICATIONS
    assert prochaine_etape(Position.CORRECTION, True, graphe) is Position.TEST
    assert prochaine_etape(Position.ANALYSIS, False, graphe) is None
    # Ancre humaine D17 : delivery ne produit aucune cible (completed par le workflow).
    assert prochaine_etape(Position.DELIVERY, True, graphe) is None


def test_prochaine_etape_suit_un_successeur_personnalise() -> None:
    # Preuve d'absence de codage en dur : avec un graphe personnalisé dont le succès
    # de test mène ailleurs (refusé au chargement par D48), le routeur suit le graphe.
    graphe = frozenset({Arc(Position.TEST, Position.ARCHITECTURE)})
    assert prochaine_etape(Position.TEST, True, graphe) is Position.ARCHITECTURE


def test_prochaine_etape_sans_correction_route_vers_blocked() -> None:
    # Correction désactivée : l'arc test → correction disparaît du graphe effectif ;
    # un test non concluant n'a plus de cible → blocked (§8.4).
    actives = TOUTES_ACTIVÉES - {Position.CORRECTION}
    graphe = construire_graphe_effectif(actives, ARCS_PAR_DEFAUT)
    assert prochaine_etape(Position.TEST, False, graphe) is None
    assert prochaine_etape(Position.TEST, True, graphe) is Position.DELIVERY


def test_prochaine_etape_ambiguite_ou_absence_defense() -> None:
    # Défense en profondeur : succès sans successeur unique → None (blocked).
    ambigu = frozenset(
        {Arc(Position.TEST, Position.DELIVERY), Arc(Position.TEST, Position.ARCHITECTURE)}
    )
    assert prochaine_etape(Position.TEST, True, ambigu) is None
    # Test en échec sans arc test → correction : aucune cible.
    sans_correction = frozenset({Arc(Position.TEST, Position.DELIVERY)})
    assert prochaine_etape(Position.TEST, False, sans_correction) is None
    # Étape sans successeur.
    assert prochaine_etape(Position.DEVELOPMENT, True, frozenset()) is None
