"""E11-F02 — Détail projet et navigation par onglets (Tier 1, déterministe).

Couvre : coque + quatre onglets avec contexte projet conservé (REC-004), ensemble
clos d'onglets, distribution D03 et douze positions E10 rendues sans réinterprétation,
liste alphabétique avec accès au détail (ancre du journal E10), chronologie datée des
quatre familles closes, erreurs de sources visibles jamais masquées en liste vide
(REC-005, scénarios 2 et 3), alertes du projet via le cycle de vie F03, fragment
d'état autonome et polling configurable (ARB-01/ADR-065). Hermeticité : aucun serveur
Temporal (sonde injectée), horloge factice pour le journal, deux projets temporaires
via ``SOFTWARE_FACTORY_CONFIG`` (§10/D26).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.config import load_settings
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.positions import Position
from orchestrator.journal import ecrivain as ecrivain_module
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal
from orchestrator.pilote import alertes as al
from orchestrator.pilote import sante as sa
from orchestrator.workflows.reconciliation import reinitialiser_reconciliation

_ISO_Z = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")


# -- Outillage ------------------------------------------------------------------------------------


class _Horloge:
    """Horloge factice monotone — les horodatages du journal sont strictement croissants."""

    def __init__(self) -> None:
        self.moment = datetime(2026, 1, 1, 12, tzinfo=UTC)

    def iso(self) -> str:
        return self.moment.strftime("%Y-%m-%dT%H:%M:%SZ")

    def avancer(self, secondes: int = 1) -> None:
        self.moment += timedelta(seconds=secondes)


@pytest.fixture(autouse=True)
def _etat_neutre() -> Iterator[None]:
    """Neutralise les états globaux partagés (réconciliation, cache de sondes)."""
    reinitialiser_reconciliation()
    sa.vider_cache_sondes()
    yield
    reinitialiser_reconciliation()
    sa.vider_cache_sondes()


@pytest.fixture
def horloge(monkeypatch: pytest.MonkeyPatch) -> _Horloge:
    h = _Horloge()
    monkeypatch.setattr(ecrivain_module, "horodatage_courant", h.iso)
    return h


@pytest.fixture
def usine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    """Deux projets gérés isolés (demo + autre), pagination serrée (10/page),
    polling d'en-tête à 30 s — tout sous ``SOFTWARE_FACTORY_CONFIG`` (§10/D26)."""
    racines: dict[str, Path] = {}
    for slug in ("demo", "autre"):
        racine = tmp_path / f"projet-{slug}"
        for position in Position:
            (racine / "states" / str(position)).mkdir(parents=True)
        (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
        racines[slug] = racine
    storage = tmp_path / "storage"
    storage.mkdir()
    logs = tmp_path / "logs"  # journal global hermétisé (D44 pt 8/D46)
    logs.mkdir()
    configuration = {
        "storage": {"projects_root": str(storage)},
        "logging": {"root": str(logs)},
        "factory": {
            "scan_interval_s": 60,
            "affichage": {"elements_par_page": 10},
            "interface": {"intervalle_actualisation_s": 30},
            "projets": {
                "demo": {"root": str(racines["demo"])},
                "autre": {"root": str(racines["autre"])},
            },
        },
    }
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(yaml.safe_dump(configuration), encoding="utf-8")
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    app = create_app()
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client,
            racine=racines["demo"],
            autre_racine=racines["autre"],
            chemin_config=chemin_config,
            logs=logs,
        )


def _deposer(racine: Path, nom: str, position: Position, *, contrat: bool = True) -> None:
    dossier = racine / "states" / str(position) / nom
    dossier.mkdir(parents=True)
    if contrat:
        (dossier / "feature.yaml").write_text(
            serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])),
            encoding="utf-8",
        )


def _semer(
    usine: SimpleNamespace,
    horloge: _Horloge,
    categorie: CategorieJournal,
    fonctionnalite: str | None = None,
    *,
    avance: int = 1,
    **donnees: Any,
) -> None:
    """Un événement journal horodaté par l'horloge factice (ordre déterministe)."""
    horloge.avancer(avance)
    EcrivainJournal(usine.racine).consigner(categorie, fonctionnalite, **donnees)


def _sonde(etat: sa.EtatSante) -> Callable[[Any], sa.SondeResultat]:
    """Sonde Temporal injectée — hermeticité Tier 1 (aucun socket réel)."""

    def sonder(reglages: Any) -> sa.SondeResultat:
        del reglages
        if etat is sa.EtatSante.SAIN:
            return sa.SondeResultat("Temporal", sa.EtatSante.SAIN, preuve="handshake simulé")
        return sa.SondeResultat("Temporal", etat, motif="panne simulée")

    return sonder


def _deriver() -> dict[str, Any]:
    """Dérivation des alertes depuis les constats semés (sonde saine injectée)."""
    return al.derive_alertes(load_settings(), sonde_temporal=_sonde(sa.EtatSante.SAIN))


# -- Navigation et coque (REC-004, scénario 1) ---


def test_coque_ouverte_onglet_workflow_par_defaut(usine: SimpleNamespace) -> None:
    _deposer(usine.racine, "alpha", Position.ANALYSIS)

    corps = usine.client.get("/usine/demo").text

    assert "Projet « demo »" in corps  # identité du projet
    assert "aria-current=\"page\"" in corps  # onglet actif marqué
    assert "Distribution du flux (D03)" in corps  # contenu Workflow par défaut
    assert 'id="etat-projet"' in corps  # en-tête d'état persistant présent


@pytest.mark.parametrize(
    "onglet", ["workflow", "fonctionnalites", "activite", "alertes"]
)
def test_quatre_onglets_accessibles_contexte_conserve(
    usine: SimpleNamespace, onglet: str
) -> None:
    """REC-004 — les quatre onglets sont accessibles et conservent le contexte projet :
    fil d'Ariane, en-tête d'état et navigation communs à chaque vue."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)

    corps = usine.client.get(f"/usine/demo/{onglet}").text

    assert "projet « demo »" in corps  # fil d'Ariane
    assert 'id="etat-projet"' in corps  # en-tête persistant
    assert f'href="/usine/demo/{onglet}"' in corps
    assert "journal opérationnel (actions E10)" in corps  # lien vers l'écran E10


def test_onglet_inconnu_refuse_franchement(usine: SimpleNamespace) -> None:
    """Ensemble clos F02 — tout autre segment est refusé avec franchise, sans rendu."""
    reponse = usine.client.get("/usine/demo/suppression", follow_redirects=False)

    assert reponse.status_code == 303 and "erreur=" in reponse.headers["location"]
    message = unquote(reponse.headers["location"])
    assert "inconnu" in message and "ensemble clos F02" in message


def test_projet_absent_refuse_d44(usine: SimpleNamespace) -> None:
    """D44 — un slug hors registre ne reçoit jamais de page projet (y compris le fragment)."""
    for url in ("/usine/absent", "/usine/absent/workflow", "/usine/absent/etat"):
        reponse = usine.client.get(url, follow_redirects=False)
        assert reponse.status_code == 303, url
        assert "erreur=" in reponse.headers["location"], url
        assert "absent du registre" in unquote(reponse.headers["location"]), url


def test_routes_e10_priment_sur_le_motif_generique(usine: SimpleNamespace) -> None:
    """Montage après ``web_usine`` : /journal et /modifier restent servis par E10,
    jamais capturés par ``{onglet}`` (non-régression totale)."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)

    journal = usine.client.get("/usine/demo/journal")
    modifier = usine.client.get("/usine/demo/modifier")
    administration = usine.client.get("/usine/administration")

    assert journal.status_code == 200 and "Liste des états" in journal.text
    assert modifier.status_code == 200
    # Garde documentée E10 (docstring de la route journal) : la route nue
    # /usine/{slug} ne doit jamais masquer /usine/administration.
    assert administration.status_code == 200


def test_registre_offre_le_detail_par_onglets(usine: SimpleNamespace) -> None:
    """Point d'entrée discoverable depuis le registre (/usine)."""
    corps = usine.client.get("/usine").text

    assert 'href="/usine/demo"' in corps  # lien « Détail par onglets »
    assert "Détail par onglets" in corps


def test_fil_ariane_retour_tableau_de_bord(usine: SimpleNamespace) -> None:
    """Scénario 1 — retour au tableau de bord depuis n'importe quel onglet."""
    corps = usine.client.get("/usine/demo/activite").text

    assert '<a href="/usine"' in corps  # fil d'Ariane vers l'accueil usine


# -- Onglet Workflow (CA-2) ---


def test_workflow_positions_et_distribution(usine: SimpleNamespace) -> None:
    """CA-2 — positions (douze, ordre E10) et distribution des neuf étapes opérationnelles ;
    les nœuds structurels sont séparés (D03)."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)
    _deposer(usine.racine, "beta", Position.READY)
    _deposer(usine.racine, "gamma", Position.BLOCKED)

    corps = usine.client.get("/usine/demo/workflow").text

    assert "Distribution du flux (D03)" in corps
    assert "width: 33%" in corps  # 1/3 sur les deux étapes opérationnelles peuplées
    assert corps.count('class="py-2 pr-4 text-left font-semibold') == 12  # douze positions
    for position in Position:
        assert f">{position.value}<" in corps  # chaque position rendue, ordre E10
    assert "Nœuds structurels" in corps
    assert "alpha" in corps and "beta" in corps and "gamma" in corps


def test_workflow_projet_vide_explicite(usine: SimpleNamespace) -> None:
    """Projet sans fonctionnalité — état vide explicite, jamais une division masquée."""
    corps = usine.client.get("/usine/demo/workflow").text

    assert "ne comporte encore aucune fonctionnalité" in corps
    assert "Aucune exécution ouverte au relevé courant." in corps


def test_workflow_runs_ouverts_lies_a_leur_fiche(usine: SimpleNamespace, horloge: _Horloge) -> None:
    """Exécutions ouvertes (démarrage sans fin, §8.5/D25) liées à la fiche F04 existante."""
    horloge.avancer()
    EcrivainJournal(usine.racine).consigner_demarrage_execution(
        "run-sans-fin-1", fonctionnalite="alpha"
    )

    corps = usine.client.get("/usine/demo/workflow").text

    assert "/usine/demo/executions/run-sans-fin-1" in corps
    assert "démarrée sans fin consignée" in corps
    etat = usine.client.get("/usine/demo/etat").text
    assert re.search(r"<strong>1</strong> exécution ouverte", etat)


# -- Onglet Fonctionnalités (CA-3) ---


def test_fonctionnalites_ordre_alphabetique_global(usine: SimpleNamespace) -> None:
    """Ordre alphabétique « défini par E10 » (cahier §4) — aplati toutes positions confondues."""
    _deposer(usine.racine, "gamma", Position.ANALYSIS)
    _deposer(usine.racine, "alpha", Position.READY)
    _deposer(usine.racine, "beta", Position.BACKLOG)

    corps = usine.client.get("/usine/demo/fonctionnalites").text

    positions = [corps.index(f"#fonctionnalite-{nom}") for nom in ("alpha", "beta", "gamma")]
    assert positions == sorted(positions)  # alpha avant beta avant gamma
    assert "3 affichées sur 3" in corps


def test_acces_detail_ancre_vers_journal_e10(usine: SimpleNamespace) -> None:
    """CA-3 — « accès au détail » : deep-link vers la carte opérationnelle du journal E10
    (ancre additive — l'écran E10 garde ses actions)."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)

    liste = usine.client.get("/usine/demo/fonctionnalites").text
    journal = usine.client.get("/usine/demo/journal").text

    assert "/usine/demo/journal#fonctionnalite-alpha" in liste
    assert 'id="fonctionnalite-alpha"' in journal  # ancre présente côté E10


def test_filtre_position_local_et_avis_franc(usine: SimpleNamespace) -> None:
    """Filtre LOCAL clos (douze positions) — valeur inconnue ignorée avec franchise,
    aucune recherche transversale (interdit E11)."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)
    _deposer(usine.racine, "beta", Position.READY)

    filtre = usine.client.get("/usine/demo/fonctionnalites?position=analysis").text
    assert "#fonctionnalite-alpha" in filtre and "#fonctionnalite-beta" not in filtre

    inconnu = usine.client.get("/usine/demo/fonctionnalites?position=pourpre").text
    assert "inconnue — filtre ignoré" in inconnu
    assert "#fonctionnalite-alpha" in inconnu and "#fonctionnalite-beta" in inconnu


def test_fonctionnalites_pagination_filtre_conserve(usine: SimpleNamespace) -> None:
    """Pagination ordinaire ARB-11 (10/page ici) — le filtre effectif est
    rapporté dans les liens de pagination."""
    for indice in range(12):
        _deposer(usine.racine, f"f{indice:02d}", Position.READY)

    page_un = usine.client.get("/usine/demo/fonctionnalites").text
    assert "page 1 / 2" in page_un
    assert page_un.count("#fonctionnalite-f") == 10  # première page pleine

    page_deux = usine.client.get("/usine/demo/fonctionnalites?page=2").text
    assert "page 2 / 2" in page_deux
    assert page_deux.count("#fonctionnalite-f") == 2

    filtree = usine.client.get("/usine/demo/fonctionnalites?position=ready&page=2").text
    assert "&position=ready" in filtree  # filtre conservé dans la pagination


# -- Onglet Activité (CA-4, REC-005, scénarios 2 et 3) ---


def test_chronologie_quatre_familles_ordatee_decroissante(
    usine: SimpleNamespace, horloge: _Horloge
) -> None:
    """CA-4 — chronologie datée des quatre familles closes, plus récent d'abord."""
    _semer(usine, horloge, CategorieJournal.TRANSITIONS, "alpha",
           source="ready", cible="analysis")
    horloge.avancer()
    EcrivainJournal(usine.racine).consigner_demarrage_execution(
        "run-demo-01", fonctionnalite="alpha"
    )
    _semer(usine, horloge, CategorieJournal.DECISIONS_HUMAINES, "alpha",
           decision="approbation", gate_id="analysis#run-1", livraison="livree")
    EcrivainJournal(usine.racine).consigner_constat(
        "collision-identite:alpha", fonctionnalite="alpha"
    )

    corps = usine.client.get("/usine/demo/activite").text

    assert "transition ready → analysis" in corps
    assert "exécution run-demo démarrée" in corps  # run_id tronqué à 8 caractères
    assert "décision « approbation »" in corps
    assert "constat « collision-identite:alpha » ouvert (D31)" in corps
    for libelle in ("Transitions", "Exécutions", "Décisions", "Constats"):
        assert libelle in corps  # badge de famille
    # Ordre décroissant : le constat (dernier semé) précède le démarrage (premier semé).
    assert corps.index("constat «") < corps.index("exécution run-demo")
    assert _ISO_Z.search(corps)  # horodatages présents


def test_categories_hors_chronologie_exclues(usine: SimpleNamespace, horloge: _Horloge) -> None:
    """Les catégories §12 hors des quatre familles nommées par la conception ne sont pas
    représentées — le journal demeure la source autoritaire, rien n'est détruit."""
    _semer(usine, horloge, CategorieJournal.RESULTATS_RECETTES, "alpha",
           jeton="RECETTE-EXCLUE-1")
    _semer(usine, horloge, CategorieJournal.LIVRAISONS, "alpha",
           jeton="LIVRAISON-EXCLUE-2")
    _semer(usine, horloge, CategorieJournal.MODIFICATIONS_CONFIGURATION, None,
           jeton="CONFIG-EXCLUE-3")

    corps = usine.client.get("/usine/demo/activite").text

    assert "RECETTE-EXCLUE-1" not in corps
    assert "LIVRAISON-EXCLUE-2" not in corps
    assert "CONFIG-EXCLUE-3" not in corps
    assert "Aucune activité consignée" in corps  # état vide explicite, pas d'erreur


def test_filtre_famille_clos_et_avis_franc(usine: SimpleNamespace, horloge: _Horloge) -> None:
    _semer(usine, horloge, CategorieJournal.TRANSITIONS, "alpha",
           source="ready", cible="analysis")
    _semer(usine, horloge, CategorieJournal.REPRISES, "beta", autorisation="deblocage")

    filtre = usine.client.get("/usine/demo/activite?famille=decisions").text
    assert "reprise autorisée" in filtre
    assert "transition ready" not in filtre

    inconnu = usine.client.get("/usine/demo/activite?famille=inventee").text
    assert "inconnue — filtre ignoré" in inconnu
    assert "transition ready" in inconnu and "reprise autorisée" in inconnu


def test_journal_corrompu_visible_point_de_liste_vide(
    usine: SimpleNamespace, horloge: _Horloge
) -> None:
    """REC-005 / scénario 3 — un événement illisible casse la lecture : l'onglet affiche
    l'erreur en panneau dédié, jamais une liste vide normale."""
    _semer(usine, horloge, CategorieJournal.TRANSITIONS, "alpha",
           source="ready", cible="analysis")
    journal = usine.racine / ".orchestrator" / "journal" / "events.jsonl"
    with journal.open("a", encoding="utf-8") as flux:
        flux.write('{"ligne": "tronquée"\n')  # JSON invalide — ligne non conforme

    corps = usine.client.get("/usine/demo/activite").text

    assert "Historique illisible" in corps
    assert "ceci n'est pas une liste vide normale" in corps
    assert "Aucune activité consignée" not in corps  # pas d'état vide trompeur
    # L'en-tête honnête aussi : les exécutions ouvertes ne peuvent être certifiées.
    etat = usine.client.get("/usine/demo/etat").text
    assert "ne peuvent pas être certifiées" in etat


def test_correctif_annexe_e10_journal_corrompu_survit(
    usine: SimpleNamespace, horloge: _Horloge
) -> None:
    """Correctif annexe de ce lot : ``_constats_ouverts`` (E10) n'interceptait pas
    ``CorruptProjectDataError`` — un journal corrompu faisait tomber le registre
    entier. La clause élargie achève l'intention documentée (« l'écran continue de
    rendre », §12 best-effort) ; les écrans E10 restent servis, pendant que
    l'onglet Activité F02 affiche le motif franc."""
    _semer(usine, horloge, CategorieJournal.TRANSITIONS, "alpha",
           source="ready", cible="analysis")
    journal = usine.racine / ".orchestrator" / "journal" / "events.jsonl"
    with journal.open("a", encoding="utf-8") as flux:
        flux.write('{"ligne": "tronquée"\n')

    registre = usine.client.get("/usine")
    assert registre.status_code == 200  # le registre complet ne tombe plus

    # L'écran journal E10 dégradé honnêtement : 303 vers le registre avec bandeau
    # « journal illisible » (comportement existant pour OSError/StorageError, étendu
    # à la conformité §12) — jamais une enveloppe JSON ni une page morte.
    journal_screen = usine.client.get("/usine/demo/journal", follow_redirects=False)
    assert journal_screen.status_code == 303
    assert "journal illisible" in unquote(journal_screen.headers["location"])


def test_journal_symlink_refuse_visible(usine: SimpleNamespace) -> None:
    """§11.3 — un journal remplacé par un lien symbolique est refusé : erreur visible,
    pas de lecture contournée ni d'état vide."""
    cible = usine.racine.parent / "victime.txt"
    cible.write_text("{}", encoding="utf-8")
    journal = usine.racine / ".orchestrator" / "journal" / "events.jsonl"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.symlink_to(cible)

    corps = usine.client.get("/usine/demo/activite").text

    assert "Historique illisible" in corps
    assert "Aucune activité consignée" not in corps


def test_activite_projet_sans_activite_explicite(usine: SimpleNamespace) -> None:
    """Scénario 2 — projet sans historique : état vide explicite nommant les familles."""
    corps = usine.client.get("/usine/demo/activite").text

    assert "Aucune activité consignée dans les quatre familles" in corps
    assert "le journal demeure la source autoritaire" in corps


def test_activite_historique_volumineux_pagine(
    usine: SimpleNamespace, horloge: _Horloge
) -> None:
    """Scénario 2 — historique volumineux : pagination ordinaire, filtres conservés."""
    for indice in range(60):
        _semer(usine, horloge, CategorieJournal.TRANSITIONS, "alpha",
               source="ready", cible="analysis", indice=indice, avance=0)

    corps = usine.client.get("/usine/demo/activite?page=3").text

    assert "page 3 / 6" in corps  # 60 entrées, 10 par page
    assert corps.count("<code class=\"shrink-0 text-xs text-gris\">") == 10


# -- Onglet Alertes (CA-5, via le cycle de vie F03) ---


def test_alertes_tab_scope_projet(usine: SimpleNamespace) -> None:
    """CA-5 — alertes actives ET résolues du projet uniquement : le constat d'un autre
    projet inscrit ne filtre jamais dans cet onglet."""
    EcrivainJournal(usine.racine).consigner_constat(
        "collision-identite:locale", fonctionnalite="alpha"
    )
    EcrivainJournal(usine.autre_racine).consigner_constat(
        "dossier-manquant:externe", fonctionnalite="gamma"
    )
    _deriver()

    corps = usine.client.get("/usine/demo/alertes").text

    assert "collision-identite:locale" in corps
    assert "dossier-manquant:externe" not in corps
    assert "Alertes actives" in corps and "Historique résolu" in corps


def test_alertes_resolues_consultation_seule(usine: SimpleNamespace) -> None:
    """D09 — la résolution découle de la vérification effective (constat refermé +
    re-dérivation) ; l'historique est consultable, aucune suppression n'est offerte."""
    ecrivain = EcrivainJournal(usine.racine)
    ecrivain.consigner_constat("collision-identite:locale", fonctionnalite="alpha")
    _deriver()
    assert "collision-identite:locale" in usine.client.get("/usine/demo/alertes").text

    ecrivain.resoudre_constat("collision-identite:locale")
    _deriver()
    corps = usine.client.get("/usine/demo/alertes").text

    assert "refermé au journal" in corps  # motif de résolution vérifiée
    assert 'method="post"' not in corps  # aucune mutation possible depuis cet onglet
    assert "supprimer" not in corps.lower()


def test_alertes_filtre_periode_clos(usine: SimpleNamespace) -> None:
    """Filtre local clos (périodes D09) — valeur inconnue ignorée avec franchise."""
    EcrivainJournal(usine.racine).consigner_constat(
        "collision-identite:locale", fonctionnalite="alpha"
    )
    _deriver()

    inconnu = usine.client.get("/usine/demo/alertes?periode=siecle").text
    assert "période « siecle » inconnue" in inconnu
    assert "collision-identite:locale" in inconnu  # liste non filtrée malgré tout

    valide = usine.client.get("/usine/demo/alertes?periode=24h").text
    assert "collision-identite:locale" in valide


# -- Fragment d'état et polling (ARB-01/ADR-065) ---


def test_fragment_etat_autonome_sans_page_complete(usine: SimpleNamespace) -> None:
    """Le fragment servi seul est un morceau de section — jamais une page complète."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)

    corps = usine.client.get("/usine/demo/etat").text

    assert corps.lstrip().startswith("<section")
    assert "<html" not in corps and "<!doctype" not in corps.lower()
    assert 'hx-get="/usine/demo/etat"' in corps  # autonomisant : il se repolle lui-même
    assert re.search(r"<strong>1</strong> fonctionnalité", corps)
    assert "Relevé de :" in corps


def test_polling_a_linervalle_configure(usine: SimpleNamespace) -> None:
    """ARB-01 — l'intervalle vient de ``factory.interface.intervalle_actualisation_s``
    (ici 30 s) ; zéro JavaScript maison, bibliothèque vendorisée seule (D3)."""
    coque = usine.client.get("/usine/demo").text
    fragment = usine.client.get("/usine/demo/etat").text

    assert 'hx-trigger="every 30s"' in coque
    assert 'hx-trigger="every 30s"' in fragment
    assert "hx-swap=\"outerHTML\"" in fragment
    assert "<script" not in fragment  # le fragment n'introduit aucun script


def test_releve_fraicheur_par_source_horodate(usine: SimpleNamespace) -> None:
    """§11 — fraîcheur honnête : chaque source porte son horodatage UTC de relevé."""
    corps = usine.client.get("/usine/demo/etat").text

    assert "filesystem" in corps and "journal" in corps and "alertes" in corps
    horodatages = _ISO_Z.findall(corps)
    assert len(horodatages) >= 3  # une date par source au moins
