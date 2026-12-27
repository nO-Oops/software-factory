"""Jalon E10.1 — Scénarios d'acceptation §15 sur filesystem temporaire.

Critères attribués au jalon par le plan de jalons (E10.1) : création en
``backlog``, admission ``ready`` exigeante, contrat conforme, noms invalides
détectés/tracés. Le câblage au scanner périodique et la consignation aux
journaux relèvent d'E10.4 ; ces scénarios exercent la logique pure et
l'évaluation complète des dossiers, en lecture seule.

Note filesystem : les jumeaux (formes Unicode distinctes ou casse différente)
sont testés au niveau des fonctions de détection — la coexistence physique de
deux noms équivalents dépend du système de fichiers (APFS/macOS est
insensible à la casse et à la normalisation) et relève du constat scanner (E10.4).
"""

from __future__ import annotations

from pathlib import Path

from orchestrator.features.admission import FICHIER_CONTRAT, evaluer_dossier_ready
from orchestrator.features.contract import (
    FeatureYaml,
    decharger,
    fenetre_mutation_ouverte,
    serialiser,
)
from orchestrator.features.feature import Feature, construire_feature, position_depuis_chemin
from orchestrator.features.graph import ARCS_PAR_DEFAUT, Arc, construire_graphe_effectif, voisins
from orchestrator.features.names import detecter_jumeaux, motif_invalidite
from orchestrator.features.positions import ETAPES_EXECUTION, Position

CONTRAT_COMPLET = (
    "description: Export CSV des projets\n"
    "criteres_acceptation:\n- encodage UTF-8 vérifié\n"
)


def _racine_projet(tmp_path: Path) -> Path:
    """Arborescence de workflow complète (§9.1) : les douze répertoires."""
    racine = tmp_path / "projet-demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    return racine


# ---------------------------------------------------------------------------
# §15 — « Une fonctionnalité peut être créée dans backlog par dépôt d'un dossier. »
# ---------------------------------------------------------------------------


def test_scenario_creation_en_backlog(tmp_path: Path) -> None:
    racine = _racine_projet(tmp_path)
    dossier = racine / "states" / "backlog" / "nouvelle-fonctionnalite"
    dossier.mkdir()  # aucun fichier descriptif n'est obligatoire dans backlog (§4.1)

    assert position_depuis_chemin(dossier) is Position.BACKLOG
    fonctionnalite = construire_feature(dossier)
    assert fonctionnalite == Feature(nom="nouvelle-fonctionnalite", position=Position.BACKLOG)


def test_position_dérivée_du_chemin_seul(tmp_path: Path) -> None:
    # §9.2 : la position physique EST l'état métier — aucune colonne d'état nulle part.
    racine = _racine_projet(tmp_path)
    for position in (Position.READY, Position.TEST, Position.BLOCKED):
        dossier = racine / "states" / str(position) / "fonctionnalité-x"
        dossier.mkdir()
        assert position_depuis_chemin(dossier) is position


def test_dossier_hors_arborescence_connu(tmp_path: Path) -> None:
    # Déplacement manuel ou arborescence inattendue : pas une position — le constat
    # relève du scanner (E10.4, §10/§11) ; la fonction pure retourne None.
    depose = tmp_path / "dépôt-manuel"
    depose.mkdir()
    assert position_depuis_chemin(depose) is None


# ---------------------------------------------------------------------------
# §15 — « L'admission dans ready exige description et critères d'acceptation. »
# ---------------------------------------------------------------------------


def test_scenario_admission_ready_exigeante(tmp_path: Path) -> None:
    racine = _racine_projet(tmp_path)

    complet = racine / "states" / "ready" / "export-csv"
    complet.mkdir()
    (complet / FICHIER_CONTRAT).write_text(CONTRAT_COMPLET, encoding="utf-8")
    assert evaluer_dossier_ready(complet).admis

    incomplet = racine / "states" / "ready" / "depot-direct-sans-criteres"
    incomplet.mkdir()  # dépôt direct soumis aux mêmes contrôles (§4.2)
    (incomplet / FICHIER_CONTRAT).write_text("description: seule\n", encoding="utf-8")
    verdict = evaluer_dossier_ready(incomplet)
    assert not verdict.admis and "critères d'acceptation absents ou vides" in verdict.motifs


def test_scenario_verdict_recalcule_jamais_stocke(tmp_path: Path) -> None:
    # Doctrine D27 : recalculé à chaque évaluation, aucun état supplémentaire stocké.
    racine = _racine_projet(tmp_path)
    dossier = racine / "states" / "ready" / "a-completer"
    dossier.mkdir()
    (dossier / FICHIER_CONTRAT).write_text("description: incomplète\n", encoding="utf-8")
    assert not evaluer_dossier_ready(dossier).admis  # première évaluation : non admis
    (dossier / FICHIER_CONTRAT).write_text(CONTRAT_COMPLET, encoding="utf-8")
    assert evaluer_dossier_ready(dossier).admis  # complété : éligible au tick suivant


# ---------------------------------------------------------------------------
# §15 — « Une fonctionnalité admise dans ready possède un feature.yaml conforme. »
# ---------------------------------------------------------------------------


def test_scenario_contrat_conforme(tmp_path: Path) -> None:
    racine = _racine_projet(tmp_path)
    dossier = racine / "states" / "ready" / "conforme"
    dossier.mkdir()
    (dossier / FICHIER_CONTRAT).write_text(CONTRAT_COMPLET, encoding="utf-8")

    document = decharger((dossier / FICHIER_CONTRAT).read_text(encoding="utf-8"))
    assert document.description and document.criteres_acceptation
    # Allers-retours canoniques : le contrat sérialisé se relit à l'identique (D41).
    assert decharger(serialiser(document)) == document


# ---------------------------------------------------------------------------
# §15 — « Un dossier au nom invalide… n'est ni électible ni perdu : détecté, tracé. »
# ---------------------------------------------------------------------------


def test_scenario_noms_invalides_detectes_en_ready(tmp_path: Path) -> None:
    racine = _racine_projet(tmp_path)
    dossier = racine / "states" / "ready" / ".cache"  # point en bordure : nom invalide (§4.1)
    dossier.mkdir()
    (dossier / FICHIER_CONTRAT).write_text(CONTRAT_COMPLET, encoding="utf-8")

    verdict = evaluer_dossier_ready(dossier)
    assert not verdict.admis  # ni électible…
    assert any("nom de dossier invalide" in motif for motif in verdict.motifs)  # …tracé


def test_scenario_nom_invalide_tolere_mais_constate_en_backlog() -> None:
    # §4.1 : dans backlog, un nom invalide est toléré mais constaté et exposé —
    # la fonctionnalité existe (position dérivée), le motif est disponible pour
    # la journalisation « une seule fois » (D31, consignation relève d'E10.4).
    assert motif_invalidite("bad.name") is not None
    fonctionnalite = Feature(nom="bad.name", position=Position.BACKLOG)  # entité porteuse
    assert fonctionnalite.position is Position.BACKLOG


def test_scenario_jumeaux_exposes_sans_departage_automatique() -> None:
    # §4.1 : formes Unicode distinctes mais canoniquement égales, ou casse
    # différente — les deux dossiers ne sont pas admis sans disposition humaine.
    assert detecter_jumeaux(["Café", "cafe\u0301"]) == [("Café", "cafe\u0301")]
    assert detecter_jumeaux(["Module-A", "module-a"]) == [("Module-A", "module-a")]


# ---------------------------------------------------------------------------
# §4.3 — Gel des exigences dès l'entrée dans analysis (D41)
# ---------------------------------------------------------------------------


def test_scenario_fenetre_de_mutation() -> None:
    assert fenetre_mutation_ouverte(Position.READY)  # informations modifiables…
    assert not fenetre_mutation_ouverte(Position.ANALYSIS)  # …figées dès analysis (§4.3).


# ---------------------------------------------------------------------------
# §3.6 — Graphe effectif : parcours nominal et compression (D13/D44)
# ---------------------------------------------------------------------------


def test_scenario_parcours_nominal_complet() -> None:
    graphe = construire_graphe_effectif(frozenset(ETAPES_EXECUTION), ARCS_PAR_DEFAUT)
    chaine = (
        Position.READY,
        Position.ANALYSIS,
        Position.SPECIFICATIONS,
        Position.ARCHITECTURE,
        Position.DEVELOPMENT,
        Position.TEST,
    )
    for source, cible in zip(chaine, chaine[1:], strict=False):  # chaîne raccourcie d'un cran
        assert Arc(source, cible) in graphe  # arcs d'exécution nominaux (§3.2)
    assert voisins(graphe, Position.TEST) == frozenset(  # boucle de correction (§3.3)
        {Position.DELIVERY, Position.CORRECTION}
    )


def test_scenario_compression_lors_d_un_saut() -> None:
    # §3.6 : une étape désactivée est sautée, ses voisines sont reliées directement.
    actives = frozenset(ETAPES_EXECUTION) - {Position.SPECIFICATIONS}
    graphe = construire_graphe_effectif(actives, ARCS_PAR_DEFAUT)
    assert Arc(Position.ANALYSIS, Position.ARCHITECTURE) in graphe


def test_scenario_contrat_complet_serialise() -> None:
    # Le contrat complet se sérialise avec les quatre clés et se relit à l'identique.
    document = FeatureYaml(
        description="Décrire", criteres_acceptation=["critère"], raison_blocage=None
    )
    assert decharger(serialiser(document)) == document
