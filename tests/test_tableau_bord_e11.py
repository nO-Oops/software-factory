"""E11-F01 — Tableau de bord global (Tier 1, déterministe).

Couvre : tous les projets inscrits visibles avec compteurs exacts dérivés des
dossiers ``states/`` (REC-001), nœuds structurels séparés et exclus de la barre de
distribution (REC-002), source filesystem indisponible marquée « périmée » ou
« indisponible » jamais fabriquée en zéros (REC-003, scénarios 2 à 4), manifeste
invalide signalé, collision d'identité signalée sans attribution arbitraire,
lecture seule garantie (CA-6), trois horodatages séparés (cahier F01 §4) et
continuité des formes E10 (corbeille, formulaire d'intervalle, silences du projet
vide). Hermeticité : aucun serveur Temporal (sonde injectée), deux projets
temporaires via ``SOFTWARE_FACTORY_CONFIG``, mémoire des cartes vidée par test.
"""

from __future__ import annotations

import hashlib
import html
import os
import shutil
import stat
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.config import load_settings
from orchestrator.features.positions import Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal
from orchestrator.pilote import alertes as al
from orchestrator.pilote import lecture as pl
from orchestrator.pilote import sante as sa
from orchestrator.pilote.diagnostics import TickScan, consigner_tick_scan
from orchestrator.workflows.reconciliation import reinitialiser_reconciliation

MANIFESTE_VALIDE = (
    "id: demo\n"
    "name: Projet de démonstration\n"
    "description: Éprouvette du tableau de bord\n"
    "status: draft\n"
    "created_at: '2026-12-28T10:00:00Z'\n"
    "updated_at: '2026-12-28T10:00:00Z'\n"
    "metadata: {}\n"
)


# -- Outillage ------------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _etat_neutre() -> Iterator[None]:
    """Neutralise les états globaux partagés — dont la mémoire éphémère des cartes
    (ARB-11) : chaque test repart d'un processus vierge (§11)."""
    reinitialiser_reconciliation()
    sa.vider_cache_sondes()
    pl.oublier_memoire_cartes()
    yield
    reinitialiser_reconciliation()
    sa.vider_cache_sondes()
    pl.oublier_memoire_cartes()


@pytest.fixture
def usine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    """Deux projets gérés isolés (demo + autre), configuration temporaire."""
    racines: dict[str, Path] = {}
    for slug in ("demo", "autre"):
        racine = tmp_path / f"projet-{slug}"
        for position in Position:
            (racine / "states" / str(position)).mkdir(parents=True)
        (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
        racines[slug] = racine
    storage = tmp_path / "storage"
    storage.mkdir()
    logs = tmp_path / "logs"
    logs.mkdir()
    configuration = {
        "storage": {"projects_root": str(storage)},
        "logging": {"root": str(logs)},
        "factory": {
            "scan_interval_s": 60,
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
            logs=logs,
            chemin_config=chemin_config,
        )


def _deposer(racine: Path, nom: str, position: Position) -> None:
    dossier = racine / "states" / str(position) / nom
    dossier.mkdir(parents=True)
    (dossier / "feature.yaml").write_text(
        "description: d\ncriteres_acceptation:\n- c\n", encoding="utf-8"
    )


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


def _empreinte_arbre(racine: Path) -> list[tuple[str, str]]:
    """Empreinte complète (chemins relatifs + digest SHA-256) — preuve CA-6."""
    entrees: list[tuple[str, str]] = []
    for chemin in sorted(racine.rglob("*")):
        relatif = str(chemin.relative_to(racine))
        if chemin.is_file():
            entrees.append((relatif, hashlib.sha256(chemin.read_bytes()).hexdigest()))
        else:
            entrees.append((relatif + "/", ""))
    return entrees


def _zone_barre(corps: str) -> str:
    """Extrait la zone de la barre de distribution (entre son id et sa fermeture)."""
    return corps.split('id="barre-distribution"', 1)[1].split("</div>", 1)[0]


# -- REC-001 — tous les projets visibles, compteurs exacts ---


def test_rec001_tous_projets_visibles_compteurs_exact(usine: SimpleNamespace) -> None:
    """REC-001 — plusieurs projets aux états variés : tous visibles, compteurs
    exacts dérivés des dossiers ``states/`` (jamais un état stocké)."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)
    _deposer(usine.racine, "beta", Position.ANALYSIS)
    _deposer(usine.racine, "gamma", Position.READY)
    _deposer(usine.racine, "delta", Position.BLOCKED)
    _deposer(usine.autre_racine, "epsilon", Position.COMPLETED)
    _deposer(usine.autre_racine, "zeta", Position.DELIVERY)

    corps = usine.client.get("/usine").text

    assert "Tableau de bord global" in corps
    assert "2 projets inscrits" in corps
    for fragment in ("analysis : 2", "ready : 1", "blocked : 1",
                     "completed : 1", "delivery : 1"):
        assert fragment in corps, fragment


def test_ca5_le_clic_sur_un_projet_ovure_son_detail(usine: SimpleNamespace) -> None:
    """CA-5 — chaque carte mène à la vue détaillée F02 (coque par onglets)."""
    corps = usine.client.get("/usine").text

    assert 'href="/usine/demo"' in corps
    assert 'href="/usine/autre"' in corps


# -- REC-002 — structurels séparés, exclus de la barre ---


def test_rec002_structurels_separes_et_exclus_de_la_barre(usine: SimpleNamespace) -> None:
    """REC-002 — blocked/completed/cancelled portent leurs propres compteurs et
    sont exclus de la barre de distribution (D03)."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)
    _deposer(usine.racine, "delta", Position.BLOCKED)
    _deposer(usine.racine, "omega", Position.COMPLETED)
    _deposer(usine.racine, "retire", Position.CANCELLED)

    corps = usine.client.get("/usine").text
    zone_barre = _zone_barre(corps)

    # La barre ne porte que des étapes opérationnelles peuplées.
    assert 'data-position="analysis"' in zone_barre
    for structurel in ("blocked", "completed", "cancelled"):
        assert f'data-position="{structurel}"' not in zone_barre
    # Les compteurs structurels existent séparément (pastilles + nœuds structurels).
    assert "blocked : 1" in corps and "completed : 1" in corps and "cancelled : 1" in corps
    assert "Nœuds structurels (séparés — D03)" in corps


def test_barre_absente_quand_le_projet_est_vide(usine: SimpleNamespace) -> None:
    """Continuité E10 — un projet vide ne dessine aucune barre ni pastille."""
    corps = usine.client.get("/usine").text

    assert 'id="barre-distribution"' not in corps
    assert "Nœuds structurels" not in corps


# -- REC-003 — source indisponible : périmé ou indisponible, jamais de zéros fabriqués ---


def test_rec003_actualisation_reussie_puis_echec_instantane_perime(
    usine: SimpleNamespace,
) -> None:
    """Scénario 4 — actualisation réussie puis échec : le dernier instantané est
    marqué « périmé » avec son vrai horodatage de relevé, puis revient frais."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)
    frais = usine.client.get("/usine").text
    assert "Données périmées" not in frais

    dossier_states = usine.racine / "states"
    original = stat.S_IMODE(dossier_states.stat().st_mode)
    os.chmod(dossier_states, 0o000)
    try:
        degrade = usine.client.get("/usine").text
    finally:
        os.chmod(dossier_states, original)

    assert "Données périmées" in degrade
    assert "illisible" in degrade  # motif franc de l'échec de sonde
    assert "analysis : 1" in degrade  # dernière donnée connue conservée, marquée comme telle

    restaure = usine.client.get("/usine").text
    assert "Données périmées" not in restaure
    assert "analysis : 1" in restaure


def test_rec003_sans_memoire_preexistante_carte_indisponible(usine: SimpleNamespace) -> None:
    """REC-003 — source indisponible dès le premier relevé : carte « indisponible »,
    aucun compteur fabriqué (la mémoire est vide grâce à la fixture autouse)."""
    dossier_states = usine.racine / "states"
    original = stat.S_IMODE(dossier_states.stat().st_mode)
    os.chmod(dossier_states, 0o000)
    try:
        corps = usine.client.get("/usine").text
    finally:
        os.chmod(dossier_states, original)

    assert "Source indisponible" in corps
    assert "illisible" in corps
    assert "analysis :" not in corps  # aucun chiffre inventé pour ce projet


# -- Scénario 2 — manifeste invalide, lecture partielle ---


def test_manifeste_valide_nom_et_description_affiches(usine: SimpleNamespace) -> None:
    """Nom et description courtes proviennent du manifeste V1 (D34) via le lecteur
    officiel ``features.projet.lire_projet``."""
    (usine.racine / "project.yaml").write_text(MANIFESTE_VALIDE, encoding="utf-8")

    corps = usine.client.get("/usine").text

    assert "Projet de démonstration" in corps
    assert "Éprouvette du tableau de bord" in corps


def test_scenario2_manifeste_invalide_signale_sans_plantage(usine: SimpleNamespace) -> None:
    """Scénario 2 — manifeste invalide : signal franc, repli sur le slug, reste
    de la carte intact (lecture partielle signalée, jamais masquée)."""
    (usine.racine / "project.yaml").write_text("!!! pas du yaml [[[\n", encoding="utf-8")
    _deposer(usine.racine, "alpha", Position.ANALYSIS)

    corps = usine.client.get("/usine").text

    assert "inutilisable" in corps
    assert "analysis : 1" in corps  # l'inventaire filesystem reste exact
    assert "Projet de démonstration" not in corps  # aucun nom inventé


def test_scenario2_journal_casse_lecture_partielle_visible(usine: SimpleNamespace) -> None:
    """Scénario 2 — journal corrompu : la carte reste fraîche côté filesystem et
    porte le motif du journal (les quatre familles ne sont pas certifiées)."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)
    EcrivainJournal(usine.racine).consigner(
        CategorieJournal.TRANSITIONS, "alpha", source="ready", cible="analysis"
    )
    journal = usine.racine / ".orchestrator" / "journal" / "events.jsonl"
    with journal.open("a", encoding="utf-8") as flux:
        flux.write('{"ligne": "tronquée"\n')

    corps = usine.client.get("/usine").text

    assert "Données périmées" not in corps  # le filesystem est sain — carte fraîche
    assert "journal illisible" in corps  # motif franc de la source cassée
    assert "analysis : 1" in corps


# -- Scénario 3 — collision d'identité ---


def test_scenario3_collision_signalee_jamais_attribuee(usine: SimpleNamespace) -> None:
    """Scénario 3 — collision entre positions : le constat D31 est signalé sur la
    carte ; les deux dossiers restent comptés comme faits, sans attribution."""
    _deposer(usine.racine, "doublon", Position.ANALYSIS)
    _deposer(usine.racine, "doublon", Position.READY)
    EcrivainJournal(usine.racine).consigner_constat(
        "collision-identite:doublon", fonctionnalite="doublon"
    )

    corps = usine.client.get("/usine").text

    assert "1 collision d'identité (D31)" in corps
    assert "analysis : 1" in corps and "ready : 1" in corps  # faits conservés


def test_derniere_activite_ne_fuit_les_cles_de_constats(usine: SimpleNamespace) -> None:
    """Doctrine E10 sur le registre synthétique : la dernière activité peut porter
    un fait daté, jamais la clé d'un constat — le détail vit dans l'écran projet."""
    EcrivainJournal(usine.racine).consigner_constat(
        "element-inattendu:zebre", message="élément inattendu à la racine"
    )

    corps = usine.client.get("/usine").text

    assert "element-inattendu:zebre" not in corps
    assert "constat D31 consigné — détail consultable sur la fiche projet" in corps
    assert "1 constat persistant (D31)" in corps  # le comptage, lui, reste exact


# -- CA-6 — lecture seule absolue ---


def test_ca6_aucun_rafraichissement_ne_modifie_rien(usine: SimpleNamespace) -> None:
    """CA-6 — deux visites du tableau de bord ne touchent ni dossier, ni workflow,
    ni Recipe : empreinte complète identique avant/après."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)
    EcrivainJournal(usine.racine).consigner(
        CategorieJournal.TRANSITIONS, "alpha", source="ready", cible="analysis"
    )
    avant_demo = _empreinte_arbre(usine.racine)
    avant_autre = _empreinte_arbre(usine.autre_racine)

    usine.client.get("/usine")
    usine.client.get("/usine")

    assert _empreinte_arbre(usine.racine) == avant_demo
    assert _empreinte_arbre(usine.autre_racine) == avant_autre


# -- Trois horodatages séparés (cahier F01 §4) ---


def test_trois_horodatages_affiches_separement(usine: SimpleNamespace) -> None:
    """Dernière actualisation (requête), dernier scan (flux F07) et dernière
    activité métier (chronologie) sont distincts et chacun horodaté."""
    EcrivainJournal(usine.racine).consigner(
        CategorieJournal.TRANSITIONS, "alpha", source="ready", cible="analysis"
    )
    consigner_tick_scan(
        usine.logs,
        TickScan(horodatage="2026-12-28T12:00:00Z", origine="periodique",
                 tick_id="t-0001", projets=("demo", "autre")),
    )

    corps = usine.client.get("/usine").text

    assert "Dernière actualisation :" in corps
    assert "Dernier scan :" in corps
    assert "2026-12-28T12:00:00Z" in corps  # horodatage du tick historisé
    assert "(periodique)" in corps
    assert "Dernière activité métier :" in corps
    assert "transition ready → analysis" in corps


def test_aucun_scan_historise_state_explicite(usine: SimpleNamespace) -> None:
    """Flux de scans absent — état légitime avant premier tick, dit explicitement
    (jamais une erreur fabriquée ni un silence trompeur)."""
    corps = usine.client.get("/usine").text

    assert "aucun scan historisé pour l'instant" in corps


# -- Agrégats globaux factuels (aucune taxonomie d'état global inventée) ---


def test_agregats_globaux_factuels(usine: SimpleNamespace) -> None:
    """Les puces d'en-tête sont factuelles : blocages cumulés, alertes critiques
    actives, sources en échec — aucun libellé d'état consolidé n'est calculé."""
    _deposer(usine.racine, "delta", Position.BLOCKED)
    _deposer(usine.autre_racine, "sigma", Position.BLOCKED)
    EcrivainJournal(usine.racine).consigner_constat(
        "collision-identite:x", fonctionnalite="x"
    )
    _deriver()  # le constat critique alimente le flux F03
    journal_autre = usine.autre_racine / ".orchestrator" / "journal" / "events.jsonl"
    journal_autre.parent.mkdir(parents=True, exist_ok=True)
    journal_autre.write_text("{cassé\n", encoding="utf-8")

    corps = usine.client.get("/usine").text

    assert "2 à débloquer (§8.4)" in corps
    assert "1 alerte critique" in corps
    assert "1 source en échec" in corps  # journal d'« autre » seul en échec


def test_alertes_par_gravite_sur_la_carte(usine: SimpleNamespace) -> None:
    """La carte porte les compteurs d'alertes actives par gravité (D09), liés à
    l'onglet Alertes du projet."""
    EcrivainJournal(usine.racine).consigner_constat(
        "collision-identite:y", fonctionnalite="y"
    )
    _deriver()

    corps = usine.client.get("/usine").text

    assert "1 critique" in corps
    assert 'href="/usine/demo/alertes"' in corps


def test_runs_ouverts_puce_liee_fiche_executions(usine: SimpleNamespace) -> None:
    """Exécutions ouvertes (§8.5/D25) signalées sur la carte, liées à la liste F04."""
    EcrivainJournal(usine.racine).consigner_demarrage_execution(
        "run-sans-fin-9", fonctionnalite="alpha"
    )

    corps = usine.client.get("/usine").text

    assert "1 exécution ouverte" in corps
    assert 'href="/usine/demo/executions"' in corps


# -- Continuité E10 ---


def test_racine_manquante_erreur_d44_conservee(usine: SimpleNamespace) -> None:
    """Entrée de registre obsolète (racine disparue) : erreur D44 franche et
    corbeille proposée — comportement E10 préservé."""
    shutil.rmtree(usine.racine)

    corps = usine.client.get("/usine").text

    assert "absent du registre ou racine manquante (D44)" in corps
    assert 'action="/usine/demo/suppression"' in corps


def test_projet_vide_silence_e10_conserve(usine: SimpleNamespace) -> None:
    """Garde E10 reproduite sur la page transformée : projet vide, aucun mot
    interdit (« fonctionnalité », positions à zéro), état d'activité explicite."""
    corps = usine.client.get("/usine").text

    for interdit in ("fonctionnalité", "ready", "backlog", "analysis"):
        assert interdit not in corps, interdit
    assert "aucune activité consignée dans les quatre familles" in corps


def test_formes_e10_conservees_sur_le_tableau(usine: SimpleNamespace) -> None:
    """Corbeille à confirmation explicite, formulaire d'intervalle E10 (D26) et
    point d'entrée du détail F02 — toutes les formes précédentes subsistent."""
    corps = usine.client.get("/usine").text

    assert 'action="/usine/demo/suppression"' in corps
    assert 'name="confirmation"' in corps
    assert 'action="/usine/reglage-intervalle"' in corps
    assert "Détail par onglets" in corps
    assert "Réglage de l'intervalle" in corps


def test_permissions_restaurtees_apres_tests(usine: SimpleNamespace) -> None:
    """Garde d'hermeticité : aucun chmod de test REC-003 ne fuit — les deux
    projets restent lisibles et modifiables en fin de session."""
    for racine in (usine.racine, usine.autre_racine):
        droits = stat.S_IMODE((racine / "states").stat().st_mode)
        assert droits & stat.S_IRUSR and droits & stat.S_IWUSR, racine


# -- Option B — état global consolidé (arbitrage propriétaire 2026-12-29) -------------------------

def test_etat_actif_projet_sain(usine: SimpleNamespace) -> None:
    """Niveau « Actif » — projets sains : aucune alerte, aucun blocage, sources
    lues. Le bandeau porte le niveau consolidé, chaque carte son propre badge."""
    corps = usine.client.get("/usine").text

    assert "État global : Actif" in corps
    assert corps.count(">Actif<") == 2  # une carte par projet inscrit


def test_etat_surveillance_fonctionnalite_bloquee(usine: SimpleNamespace) -> None:
    """« Surveillance » — fonctionnalité bloquée (§8.4), fait énuméré et préfixé
    du slug dans le titre explicatif."""
    _deposer(usine.racine, "delta", Position.BLOCKED)

    corps = usine.client.get("/usine").text

    assert "État global : Surveillance" in corps
    assert "demo — 1 fonctionnalité(s) bloquée(s) (§8.4)" in corps
    assert ">Surveillance<" in corps


def test_etat_surveillance_alerte_avertissement(usine: SimpleNamespace) -> None:
    """« Surveillance » aussi pour une alerte d'avertissement active (D09) —
    le constat D31 de déplacement manuel dérive en avertissement."""
    EcrivainJournal(usine.racine).consigner_constat(
        "deplacement-manuel:x", fonctionnalite="x"
    )
    _deriver()

    # Le fait porte une apostrophe, échappée en &#39; dans l'attribut title —
    # la comparaison se fait sur le texte déchapé (pas d'accouplement à Jinja).
    corps = html.unescape(usine.client.get("/usine").text)

    assert "État global : Surveillance" in corps
    assert "1 alerte(s) d'avertissement active(s) (D09)" in corps


def test_etat_attention_alerte_critique(usine: SimpleNamespace) -> None:
    """« Attention requise » — alerte critique active (constat de collision
    d'identité, grille figée F03/ADR-069)."""
    EcrivainJournal(usine.racine).consigner_constat(
        "collision-identite:x", fonctionnalite="x"
    )
    _deriver()

    corps = usine.client.get("/usine").text

    assert "État global : Attention requise" in corps
    assert "1 alerte(s) critique(s) active(s) (D09)" in corps


def test_etat_attention_source_en_echec_puis_retour(usine: SimpleNamespace) -> None:
    """« Attention requise » dès qu'une source est en échec — carte fraîche puis
    carte périmée (REC-003), retour au niveau sain après restauration."""
    _deposer(usine.racine, "alpha", Position.ANALYSIS)
    assert "État global : Actif" in usine.client.get("/usine").text

    dossier_states = usine.racine / "states"
    original = stat.S_IMODE(dossier_states.stat().st_mode)
    os.chmod(dossier_states, 0o000)
    try:
        degrade = usine.client.get("/usine").text
    finally:
        os.chmod(dossier_states, original)

    assert "État global : Attention requise" in degrade
    assert "Données périmées" in degrade
    assert "données indisponibles ou périmées" in degrade
    assert "État global : Actif" in usine.client.get("/usine").text


def test_priorite_pire_niveau_gagne(usine: SimpleNamespace) -> None:
    """Entre projets, le pire niveau gagne l'indicateur global ; chaque carte
    conserve son propre niveau et ses propres faits."""
    _deposer(usine.racine, "delta", Position.BLOCKED)  # demo → Surveillance
    EcrivainJournal(usine.autre_racine).consigner_constat(
        "collision-identite:y", fonctionnalite="y"
    )
    _deriver()  # autre → Attention requise

    corps = usine.client.get("/usine").text

    assert "État global : Attention requise" in corps
    assert corps.count(">Attention requise<") == 1  # carte « autre »
    assert corps.count(">Surveillance<") == 1  # carte « demo »


def test_indicateur_global_pire_entre_projets(usine: SimpleNamespace) -> None:
    """Un seul projet bloqué suffit à hisser l'indicateur global en
    « Surveillance » — les projets sains gardent leur badge « Actif »."""
    _deposer(usine.autre_racine, "sigma", Position.BLOCKED)

    corps = usine.client.get("/usine").text

    assert "État global : Surveillance" in corps
    assert ">Actif<" in corps  # carte « demo » intacte


def test_erreurs_registre_forcent_attention(usine: SimpleNamespace) -> None:
    """Racine manquante (D44) : le projet illisible exige une intervention —
    l'indicateur global passe en « Attention requise », fait énuméré."""
    shutil.rmtree(usine.racine)

    corps = usine.client.get("/usine").text

    assert "État global : Attention requise" in corps
    assert "absent du registre ou racine manquante (D44)" in corps


def test_etats_clos_trois_niveaux_seulement() -> None:
    """Verrou de gouvernance : la taxonomie adoptée compte exactement trois
    niveaux clos — ni quatrième état, ni libellé improvisé."""
    assert set(pl.LIBELLES_ETATS_GLOBAUX.values()) == {
        "Attention requise", "Surveillance", "Actif",
    }
    assert set(pl.TONS_ETATS_GLOBAUX) == set(pl.ORDRE_ETATS_GLOBAUX)
    assert pl.ORDRE_ETATS_GLOBAUX[0] is pl.EtatGlobal.ATTENTION  # priorité
    assert [niveau.value for niveau in pl.ORDRE_ETATS_GLOBAUX] == [
        "attention-requise", "surveillance", "actif",
    ]


def test_carte_indisponible_porte_attention() -> None:
    """Unité — une carte sans données est immédiatement en « Attention requise »
    avec son motif franc énuméré (jamais un niveau neutre trompeur)."""
    carte = pl.carte_indisponible("orphelin", "dossier « states/ » introuvable")

    assert carte.etat is pl.EtatGlobal.ATTENTION
    assert "dossier « states/ » introuvable" in carte.motifs_etat[0]


def test_indicateur_global_sans_projet() -> None:
    """Unité — registre vide : la règle close donne « Actif » (rien à surveiller)
    sans fait déclencheur ; le bandeau affiche alors « 0 projet inscrit »."""
    assert pl.etat_global_usine([], erreurs_registre=[]) == (pl.EtatGlobal.ACTIF, ())
