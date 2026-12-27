"""Jalon E10.3 — Journaux et conservation (spécification 03 §12, D24/D25/D31).

Vérifie le journal JSONL append-only par projet : les onze catégories §12 en
ensemble clos (D31 point 5), la criticité portée des catégories « Transitions »,
« Déplacements de dossiers » (D24 — l'événement précède tout mouvement) et
« Démarrage et fin des exécutions » (D25 — aucune exécution sans démarrage/fin),
la conservation sans suppression automatique (§12, indépendante du remplacement
des livrables §8.3), la règle d'écriture des constats persistants consignés une
fois jusqu'à résolution (D31/ADR-031 — sonde de non-répétition) et la séparation
des journaux V1 et V2 (conception §3.1). Critères §15 : journaux jamais
supprimés automatiquement ; déplacements consignés.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from orchestrator.errors import CorruptProjectDataError, StorageError
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import (
    CATEGORIES_CRITIQUES,
    CategorieJournal,
    EvenementJournal,
    TypeFinExecution,
    horodatage_courant,
)

_FORMAT_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

CATEGORIES_ATTENDUES = [  # les onze catégories du §12 — ensemble clos (D31)
    "Démarrage et fin des exécutions",
    "Résultats des Recipes",
    "Erreurs techniques et fonctionnelles",
    "Résultats des validations",
    "Livraisons",
    "Décisions humaines",
    "Refus et motifs",
    "Reprises",
    "Transitions",
    "Déplacements de dossiers",
    "Modifications de configuration",
]


def _racine(tmp_path: Path) -> Path:
    racine = tmp_path / "projet-demo"
    racine.mkdir()
    return racine


def _consigner_n(ecrivain: EcrivainJournal, nombre: int, marqueur: str) -> None:
    for _ in range(nombre):
        ecrivain.consigner(
            CategorieJournal.TRANSITIONS, fonctionnalite="fonctionnalite", marqueur=marqueur
        )


# ---------------------------------------------------------------------------
# Catégories §12 — ensemble clos et criticité (D31 point 5, D24/D25)
# ---------------------------------------------------------------------------


def test_onze_categories_nommees_conformement_a_la_specification() -> None:
    assert [c.value for c in CategorieJournal] == CATEGORIES_ATTENDUES
    assert len(CategorieJournal) == 11


def test_categories_critiques_portees_D24_D25() -> None:
    assert frozenset(
        {
            CategorieJournal.TRANSITIONS,  # D24 — événement avant mouvement
            CategorieJournal.DEPLACEMENTS_DOSSIERS,  # D24 — aucun mouvement sans trace
            CategorieJournal.DEMARRAGE_FIN_EXECUTIONS,  # D25 — démarrage/fin obligatoires
        }
    ) == CATEGORIES_CRITIQUES


def test_horodatage_utc_a_la_seconde_suffixe_Z() -> None:
    assert _FORMAT_Z.match(horodatage_courant())


@pytest.mark.parametrize(
    "mauvais", ["2026-12-22T08:04:00+00:00", "2026-12-22T08:04:00.123Z", "maintenant"]
)
def test_horodatage_non_conforme_refuse(mauvais: str) -> None:
    with pytest.raises(ValidationError):
        EvenementJournal(horodatage=mauvais, categorie=CategorieJournal.TRANSITIONS)


# ---------------------------------------------------------------------------
# Sérialisation canonique JSONL (conception §3.1, doctrine D7)
# ---------------------------------------------------------------------------


def test_ligne_canonique_ordre_cles_et_unicode_non_echappe() -> None:
    evenement = EvenementJournal(
        horodatage=horodatage_courant(),
        categorie=CategorieJournal.REFUS_ET_MOTIFS,
        fonctionnalite="export-csv",
        donnees={"motif": "Échec été — critères absents"},
    )
    ligne = evenement.vers_ligne()
    assert "\n" not in ligne  # une seule ligne (JSONL)
    objet = json.loads(ligne)
    assert list(objet.keys()) == ["horodatage", "categorie", "fonctionnalite", "donnees"]
    assert "Échec été" in ligne  # Unicode non échappé (allow_unicode)


def test_aller_retour_ligne() -> None:
    evenement = EvenementJournal(
        horodatage=horodatage_courant(),
        categorie=CategorieJournal.DEPLACEMENTS_DOSSIERS,
        fonctionnalite="café-crème",
        donnees={"source": "ready", "cible": "analysis"},
    )
    assert EvenementJournal.depuis_ligne(evenement.vers_ligne()) == evenement


def test_evenement_rejette_cle_inconnue() -> None:
    with pytest.raises(ValidationError):  # doctrine D7 — extra="forbid"
        EvenementJournal.model_validate(
            {
                "horodatage": horodatage_courant(),
                "categorie": "Transitions",
                "fonctionnalite": None,
                "donnees": {},
                "cle_inconnue": 1,
            }
        )


@pytest.mark.parametrize("mauvais", ["a/b", "", "..", "  ", "./x"])
def test_fonctionnalite_doit_etre_nom_de_dossier_simple(mauvais: str) -> None:
    with pytest.raises(ValidationError):  # §4.1 — identifiant = nom de dossier
        EvenementJournal(
            horodatage=horodatage_courant(),
            categorie=CategorieJournal.TRANSITIONS,
            fonctionnalite=mauvais,
        )


# ---------------------------------------------------------------------------
# Écriture append-only et conservation sans suppression (§12)
# ---------------------------------------------------------------------------


def test_chemin_journal_normatif(tmp_path: Path) -> None:
    ecrivain = EcrivainJournal(_racine(tmp_path))
    assert (
        ecrivain.chemin_journal == tmp_path / "projet-demo" / ".orchestrator" / "journal"
        / "events.jsonl"
    )


def test_consignation_cree_le_journal(tmp_path: Path) -> None:
    ecrivain = EcrivainJournal(_racine(tmp_path))
    evenement = ecrivain.consigner(
        CategorieJournal.DECISIONS_HUMAINES, fonctionnalite="fonctionnalite", motif="admission"
    )
    assert evenement.categorie is CategorieJournal.DECISIONS_HUMAINES
    lignes = ecrivain.lire_evenements()
    assert len(lignes) == 1 and lignes[0] == evenement


def test_append_only_conserve_l_ordre(tmp_path: Path) -> None:
    ecrivain = EcrivainJournal(_racine(tmp_path))
    _consigner_n(ecrivain, 5, "alpha")
    lignes = ecrivain.lire_evenements()
    assert [e.donnees["marqueur"] for e in lignes] == ["alpha"] * 5
    assert all(e.categorie is CategorieJournal.TRANSITIONS for e in lignes)


def test_aucune_api_de_suppression_exposee() -> None:
    # §12 — conservation sans suppression automatique : ni purge, ni rotation,
    # ni troncature nulle part dans la surface publique du module.
    interdits = ("supprim", "effacer", "purge", "rotat", "tronqu", "delete", "remove")
    import orchestrator.journal.ecrivain as module

    surface = [nom for nom in dir(module) if not nom.startswith("_")]
    surface += [nom for nom in dir(EcrivainJournal) if not nom.startswith("_")]
    assert not [nom for nom in surface if any(mot in nom.lower() for mot in interdits)]


def test_conservation_independante_du_remplacement_des_livrables(tmp_path: Path) -> None:
    # §12 — la conservation des journaux est indépendante du remplacement des
    # livrables (§8.3) : remplacer un livrable ne touche pas une ligne du journal.
    racine = _racine(tmp_path)
    ecrivain = EcrivainJournal(racine)
    dossier = racine / "states" / "ready" / "fonctionnalite"
    dossier.mkdir(parents=True)
    livrable = dossier / "livrable.txt"
    ecrivain.consigner(CategorieJournal.LIVRAISONS, fonctionnalite="fonctionnalite")
    avant = ecrivain.chemin_journal.read_bytes()

    livrable.write_text("premier jeu\n", encoding="utf-8")
    ecrivain.consigner(CategorieJournal.LIVRAISONS, fonctionnalite="fonctionnalite")
    livrable.write_text("livrables remplacés (§8.3)\n", encoding="utf-8")  # remplacement

    apres = ecrivain.chemin_journal.read_bytes()
    assert len(apres) > len(avant)  # le journal n'a que grandi — jamais tronqué
    assert apres.startswith(avant.rsplit(b"\n", 1)[0])  # lignes antérieures intactes


def test_racine_absente_refusee(tmp_path: Path) -> None:
    with pytest.raises(StorageError, match="racine"):
        EcrivainJournal(tmp_path / "absente")


def test_espace_machine_parie_de_lien_symbolique_refuse(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    exeriee = tmp_path / "exterieure"
    exeriee.mkdir()
    (racine / ".orchestrator").symlink_to(exeriee, target_is_directory=True)
    with pytest.raises(StorageError, match="lien symbolique"):  # §11.3 / E8.1
        EcrivainJournal(racine).consigner(CategorieJournal.TRANSITIONS)


def test_journal_parie_de_lien_symbolique_ecriture_refusee(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    exeriee = tmp_path / "exterieure.jsonl"
    exeriee.write_text("", encoding="utf-8")
    dossier = racine / ".orchestrator" / "journal"
    dossier.mkdir(parents=True)
    (dossier / "events.jsonl").symlink_to(exeriee)
    with pytest.raises(StorageError, match="lien symbolique"):
        EcrivainJournal(racine).consigner(CategorieJournal.TRANSITIONS)


def test_ligne_corrompue_replay_refuse(tmp_path: Path) -> None:
    racine = _racine(tmp_path)
    ecrivain = EcrivainJournal(racine)
    ecrivain.consigner(CategorieJournal.TRANSITIONS)
    with ecrivain.chemin_journal.open("a", encoding="utf-8") as fichier:
        fichier.write("ceci-n'est pas du json\n")  # altération externe — détectée, jamais réparée
    with pytest.raises(CorruptProjectDataError) as excinfo:
        ecrivain.lire_evenements()
    assert str(tmp_path) not in str(excinfo.value)  # messages sans fuite de chemin (V1)


def test_appends_concurrents_lignes_intactes(tmp_path: Path) -> None:
    # Deux écrivains sur le même projet : chaque ligne reste intacte (ajout
    # atomique en mode O_APPEND, écriture unique — sans verrou projet).
    racine = _racine(tmp_path)
    premier, second = EcrivainJournal(racine), EcrivainJournal(racine)
    for indice in range(20):
        premier.consigner(CategorieJournal.REPRISES, marqueur=f"premier-{indice}")
        second.consigner(CategorieJournal.REPRISES, marqueur=f"second-{indice}")
    evenements = EcrivainJournal(racine).lire_evenements()
    marqueurs = [e.donnees["marqueur"] for e in evenements]
    assert len(marqueurs) == 40 and len(set(marqueurs)) == 40


def test_taille_octets_base_du_curseur(tmp_path: Path) -> None:
    # D40 — le curseur de journal est un cache recalculable bâti sur la taille.
    racine = _racine(tmp_path)
    ecrivain = EcrivainJournal(racine)
    assert ecrivain.taille_octets() == 0
    ecrivain.consigner(CategorieJournal.TRANSITIONS)
    assert ecrivain.taille_octets() == ecrivain.chemin_journal.stat().st_size


# ---------------------------------------------------------------------------
# Démarrage / fin des exécutions (D25, §8.5) — catégories critiques
# ---------------------------------------------------------------------------


def test_demarrage_et_fin_sont_critiques() -> None:
    assert CategorieJournal.DEMARRAGE_FIN_EXECUTIONS in CATEGORIES_CRITIQUES


def test_evenements_execution_portent_run_id_et_phase(tmp_path: Path) -> None:
    ecrivain = EcrivainJournal(_racine(tmp_path))
    demarrage = ecrivain.consigner_demarrage_execution("run-1", fonctionnalite="fonctionnalite")
    fin = ecrivain.consigner_fin_execution("run-1", TypeFinExecution.NORMALE)
    assert demarrage.donnees["run_id"] == "run-1" and demarrage.donnees["phase"] == "demarrage"
    assert fin.donnees["run_id"] == "run-1" and fin.donnees["phase"] == "fin"
    assert fin.donnees["issue"] == TypeFinExecution.NORMALE.value


def test_types_de_terminaison_D25() -> None:
    assert {t.value for t in TypeFinExecution} == {"normale", "anormale", "forcée"}
    with pytest.raises(ValueError):
        TypeFinExecution("inconnue")


def test_cles_garanties_ne_sont_pas_ecrasables_par_les_donnees(tmp_path: Path) -> None:
    # D25 — aucune exécution ne démarre sans événement de démarrage identifiable :
    # run_id et phase sont garantis ; une « phase » fournie par l'appelant est
    # écartée (clé garantie non écrasable).
    ecrivain = EcrivainJournal(_racine(tmp_path))
    evenement = ecrivain.consigner_demarrage_execution("run-2", phase="fin")
    assert evenement.donnees["phase"] == "demarrage"
    assert evenement.donnees["run_id"] == "run-2"


def test_executions_sans_termine_detection(tmp_path: Path) -> None:
    # §8.5/D25 — alimentation de la détection des exécutions sans terme et de la
    # réconciliation au redémarrage.
    ecrivain = EcrivainJournal(_racine(tmp_path))
    ecrivain.consigner_demarrage_execution("run-a")
    ecrivain.consigner_demarrage_execution("run-b")
    assert ecrivain.executions_sans_termine() == ["run-a", "run-b"]

    ecrivain.consigner_fin_execution("run-b", TypeFinExecution.FORCEE)
    assert ecrivain.executions_sans_termine() == ["run-a"]

    ecrivain.consigner_fin_execution("run-a", TypeFinExecution.ANORMALE)
    assert ecrivain.executions_sans_termine() == []


def test_hors_categorie_execution_ignore(tmp_path: Path) -> None:
    ecrivain = EcrivainJournal(_racine(tmp_path))
    ecrivain.consigner(CategorieJournal.TRANSITIONS, run_id="fantome")
    assert ecrivain.executions_sans_termine() == []


# ---------------------------------------------------------------------------
# Constats persistants (D31/ADR-031) — consignés une fois jusqu'à résolution
# ---------------------------------------------------------------------------


def test_constat_consigne_une_seule_fois(tmp_path: Path) -> None:
    ecrivain = EcrivainJournal(_racine(tmp_path))
    assert (
        ecrivain.consigner_constat("non-admis:incomplet", fonctionnalite="incomplet") is True
    )
    assert ecrivain.consigner_constat("non-admis:incomplet", fonctionnalite="incomplet") is False
    constats = [e for e in ecrivain.lire_evenements() if "constat" in e.donnees]
    assert len(constats) == 1


def test_scenario_sonde_de_non_repetition_D31(tmp_path: Path) -> None:
    # ADR-031 — sonde prévue : dossier persistant non admis ⇒ une seule entrée
    # jusqu'à résolution, sans répétition aux ticks du scanner (§12/D31).
    racine = _racine(tmp_path)
    (racine / "states" / "ready" / "incomplet").mkdir(parents=True)  # dossier non admis persistant
    ecrivain = EcrivainJournal(racine)
    for _tick in range(5):  # cinq ticks du scanner (D26)
        ecrivain.consigner_constat("non-admis:incomplet", fonctionnalite="incomplet")
    assert len(ecrivain.lire_evenements()) == 1


def test_constats_distincts_consignes_tous(tmp_path: Path) -> None:
    ecrivain = EcrivainJournal(_racine(tmp_path))
    assert ecrivain.consigner_constat("nom-invalide:.cache") is True
    assert ecrivain.consigner_constat("non-admis:sans-criteres") is True
    assert sorted(ecrivain.constats_ouverts()) == [
        "nom-invalide:.cache",
        "non-admis:sans-criteres",
    ]


def test_resolution_met_fin_au_constat_puis_reconsignation(tmp_path: Path) -> None:
    # §12 — la résolution est toute transformation mettant fin au constat ; une
    # nouvelle occurrence peut ensuite être consignée.
    ecrivain = EcrivainJournal(_racine(tmp_path))
    ecrivain.consigner_constat("non-admis:incomplet", fonctionnalite="incomplet")

    assert ecrivain.resoudre_constat("non-admis:incomplet") is True
    assert ecrivain.constat_ouvert("non-admis:incomplet") is False
    assert ecrivain.constats_ouverts() == []

    marqueurs = [e.donnees["constat"] for e in ecrivain.lire_evenements() if "constat" in e.donnees]
    assert marqueurs == [{"cle": "non-admis:incomplet", "resolu": False},
                         {"cle": "non-admis:incomplet", "resolu": True}]

    assert ecrivain.consigner_constat("non-admis:incomplet") is True  # nouvelle occurrence


def test_resoudre_constat_inexistant_ne_ecrit_rien(tmp_path: Path) -> None:
    ecrivain = EcrivainJournal(_racine(tmp_path))
    assert ecrivain.resoudre_constat("inexistant") is False
    assert ecrivain.lire_evenements() == []


def test_constats_ouverts_reflete_l_etat_courant(tmp_path: Path) -> None:
    # D31 point 2 — l'interface reflète l'état courant recalculé, non des
    # événements répétés : constats_ouverts est cet état (replay du journal).
    ecrivain = EcrivainJournal(_racine(tmp_path))
    ecrivain.consigner_constat("constat-a", fonctionnalite="a")
    ecrivain.consigner_constat("constat-b", fonctionnalite="b")
    ecrivain.resoudre_constat("constat-a")
    assert ecrivain.constats_ouverts() == ["constat-b"]


# ---------------------------------------------------------------------------
# Séparation des journaux V1 et V2 (conception §3.1)
# ---------------------------------------------------------------------------


def test_journaux_v1_et_v2_separes(tmp_path: Path) -> None:
    # Le journal V1 (projects/<id>/.orchestrator/history/events.jsonl) reste le
    # sien : aucun partage de fichier entre V1 et V2.
    racine = _racine(tmp_path)
    historique_v1 = racine / ".orchestrator" / "history" / "events.jsonl"
    historique_v1.parent.mkdir(parents=True)
    contenu_v1 = '{"horodatage": "2026-12-20T10:00:00Z", "evenement": "projet_cree"}\n'
    historique_v1.write_text(contenu_v1, encoding="utf-8")

    ecrivain = EcrivainJournal(racine)
    ecrivain.consigner(CategorieJournal.DECISIONS_HUMAINES, motif="admission")

    assert historique_v1.read_text(encoding="utf-8") == contenu_v1  # V1 intact
    assert ecrivain.chemin_journal != historique_v1
    assert len(ecrivain.lire_evenements()) == 1  # V2 écrit chez elle
