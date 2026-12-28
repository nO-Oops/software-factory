"""E11-F08 — Console de configuration centralisée (lots/tests Tier 1).

Couvre : sections strictes additives et défauts (absence = défauts complets),
bornes ADR-065…ADR-076, application immédiate des paramètres ordinaires (D27),
rejet atomique sans effet partiel (REC-025), confirmation renforcée des
paramètres sensibles (REC-026/D29), historique consultatif non restaurable
(REC-027/D28), préservation des commentaires, et non-régression E10 (l'intervalle
de scan conserve sa route et son schéma propres — D26).

Aucun serveur Temporal ni Goose : configuration temporaire via
``SOFTWARE_FACTORY_CONFIG``, journal global hermétisé dans ``tmp_path``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from orchestrator.api.main import create_app
from orchestrator.config import REPO_ROOT, Settings, load_settings
from orchestrator.pilote import configuration as cfg


def _ecrir_config(chemin: Path, *, avec_factory: bool = True) -> None:
    """Configuration minimale valide : stockage et journal dans tmp_path."""
    donnees: dict[str, object] = {
        "storage": {"projects_root": str(chemin.parent / "storage")},
        "logging": {"root": str(chemin.parent / "logs")},
    }
    if avec_factory:
        donnees["factory"] = {"scan_interval_s": 60}
    chemin.write_text(yaml.safe_dump(donnees, allow_unicode=True), encoding="utf-8")


# -- Sections strictes additives : défauts et bornes (ADR-065…ADR-076) -------------------------


def test_defauts_e11_sans_section() -> None:
    """Absence totale de la section E11 : défauts complets (doctrine V1/E10)."""
    reglages = Settings.model_validate({}).factory
    assert reglages.interface.intervalle_actualisation_s == 10
    assert reglages.conservation.jours_conservation_logs == 30
    assert reglages.conservation.purge_a_la_lecture is True
    assert reglages.qualite.fichier_socle == (
        REPO_ROOT / "configuration" / "qualite-commune.yaml"
    ).resolve()
    assert reglages.diagnostic.delai_sonde_temporal_s == 3
    assert reglages.diagnostic.tolerance_ecarts_orchestration == 0
    assert reglages.alertes.fenetre_regroupement_s == 3600
    assert reglages.affichage.elements_par_page == 50
    assert reglages.affichage.lignes_logs_affichees == 200


def test_bornes_strictes_par_section() -> None:
    """Chaque borne ADR est appliquée au chargement (doctrine D7 — jamais de repli)."""
    cas_valides = [
        ({"interface": {"intervalle_actualisation_s": 2}}, None),
        ({"interface": {"intervalle_actualisation_s": 300}}, None),
        ({"conservation": {"jours_conservation_logs": 1}}, None),
        ({"alertes": {"fenetre_regroupement_s": 60}}, None),
        ({"affichage": {"elements_par_page": 10}}, None),
        ({"diagnostic": {"delai_sonde_temporal_s": 1}}, None),
    ]
    for bloc, _ in cas_valides:
        Settings.model_validate({"factory": bloc})  # ne doit pas lever
    cas_invalides = [
        {"interface": {"intervalle_actualisation_s": 1}},
        {"interface": {"intervalle_actualisation_s": 301}},
        {"conservation": {"jours_conservation_logs": 0}},
        {"conservation": {"jours_conservation_logs": 3651}},
        {"alertes": {"fenetre_regroupement_s": 59}},
        {"affichage": {"elements_par_page": 9}},
        {"affichage": {"lignes_logs_affichees": 19}},
        {"diagnostic": {"delai_sonde_temporal_s": 0}},
        {"diagnostic": {"tolerance_ecarts_orchestration": -1}},
    ]
    for bloc in cas_invalides:
        with pytest.raises(ValidationError):
            Settings.model_validate({"factory": bloc})


def test_cle_inconnue_refusee_dans_les_sections_e11() -> None:
    """Doctrine D7 : une frappe bloque le chargement, jamais un repli silencieux."""
    with pytest.raises(ValidationError):
        Settings.model_validate(
            {"factory": {"interface": {"intervalle_actualisation_x": 5}}}
        )
    with pytest.raises(ValidationError):
        Settings.model_validate({"factory": {"conservation": {"duree_jours": 30}}})


# -- Service : application, atomicité, confirmation, historique ----------------------------


def test_service_parametre_ordinaire_applique_et_consigne(tmp_path: Path) -> None:
    chemin = tmp_path / "config.yaml"
    _ecrir_config(chemin)
    avant_bytes = chemin.read_bytes()

    resultat = cfg.appliquer(chemin, "interface", "intervalle_actualisation_s", "15")

    assert resultat.statut == cfg.STATUT_APPLIQUE
    assert load_settings(chemin).factory.interface.intervalle_actualisation_s == 15
    assert chemin.read_bytes() != avant_bytes
    journal = tmp_path / "logs" / "config-changes.jsonl"
    entrees, motif, corrompues = cfg.historique(journal)
    assert motif is None and corrompues == 0
    assert len(entrees) == 1
    entree = entrees[0]
    assert entree["cle"] == "interface.intervalle_actualisation_s"
    assert entree["avant"] == 10 and entree["apres"] == 15
    assert entree["perimetre"] == "e11" and entree["resultat"] == "applique"


def test_service_valeur_invalide_rejet_atomique(tmp_path: Path) -> None:
    """REC-025 : rejet sans aucun effet partiel — fichier intact, rien consigné."""
    chemin = tmp_path / "config.yaml"
    _ecrir_config(chemin)
    avant_bytes = chemin.read_bytes()

    hors_bornes = cfg.appliquer(chemin, "interface", "intervalle_actualisation_s", "1")
    non_numerique = cfg.appliquer(chemin, "interface", "intervalle_actualisation_s", "abc")

    assert hors_bornes.statut == cfg.STATUT_REFUSE
    assert non_numerique.statut == cfg.STATUT_REFUSE
    assert chemin.read_bytes() == avant_bytes
    assert not (tmp_path / "logs" / "config-changes.jsonl").exists()


def test_service_cle_ou_inconnue_refusee(tmp_path: Path) -> None:
    chemin = tmp_path / "config.yaml"
    _ecrir_config(chemin)
    avant_bytes = chemin.read_bytes()

    resultat = cfg.appliquer(chemin, "bootstrap", "mot_de_passe", "x")

    assert resultat.statut == cfg.STATUT_REFUSE
    assert "inconnu" in resultat.message
    assert chemin.read_bytes() == avant_bytes


def test_service_parametre_sensible_exige_confirmation(tmp_path: Path) -> None:
    """REC-026/D29 : premier passage = confirmation requise, aucune écriture."""
    chemin = tmp_path / "config.yaml"
    _ecrir_config(chemin)
    avant_bytes = chemin.read_bytes()

    sans_confirmation = cfg.appliquer(chemin, "conservation", "jours_conservation_logs", "45")
    assert sans_confirmation.statut == cfg.STATUT_CONFIRMATION_REQUISE
    assert chemin.read_bytes() == avant_bytes

    avec_confirmation = cfg.appliquer(
        chemin, "conservation", "jours_conservation_logs", "45", confirmer=True
    )
    assert avec_confirmation.statut == cfg.STATUT_APPLIQUE
    assert load_settings(chemin).factory.conservation.jours_conservation_logs == 45


def test_service_booleen_et_valeur_identique(tmp_path: Path) -> None:
    chemin = tmp_path / "config.yaml"
    _ecrir_config(chemin)

    invalide = cfg.appliquer(
        chemin, "conservation", "purge_a_la_lecture", "peut-etre", confirmer=True
    )
    assert invalide.statut == cfg.STATUT_REFUSE

    desactive = cfg.appliquer(
        chemin, "conservation", "purge_a_la_lecture", "false", confirmer=True
    )
    assert desactive.statut == cfg.STATUT_APPLIQUE
    assert load_settings(chemin).factory.conservation.purge_a_la_lecture is False

    identique = cfg.appliquer(
        chemin, "interface", "intervalle_actualisation_s", "10"  # défaut effectif
    )
    assert identique.statut == cfg.STATUT_APPLIQUE
    assert "identique" in identique.message
    journal = tmp_path / "logs" / "config-changes.jsonl"
    entrees, _, _ = cfg.historique(journal)
    assert len(entrees) == 1  # la valeur identique n'a rien consigné


def test_service_insertion_quand_section_ou_cle_absentes(tmp_path: Path) -> None:
    """Cas limite : section absente du fichier (défauts du modèle) puis clé absente
    d'une section présente — l'édition chirurgicale insère où il faut."""
    chemin = tmp_path / "config.yaml"
    _ecrir_config(chemin, avec_factory=False)  # pas de section factory: du tout

    resultat = cfg.appliquer(chemin, "interface", "intervalle_actualisation_s", "12")
    assert resultat.statut == cfg.STATUT_APPLIQUE
    assert load_settings(chemin).factory.interface.intervalle_actualisation_s == 12

    # Section présente mais clé absente (conservation sans purge_a_la_lecture).
    texte = chemin.read_text(encoding="utf-8")
    donnees = yaml.safe_load(texte)
    donnees.pop("factory", None)
    donnees["factory"] = {"conservation": {"jours_conservation_logs": 30}}
    chemin.write_text(yaml.safe_dump(donnees, allow_unicode=True), encoding="utf-8")

    insertion = cfg.appliquer(
        chemin, "conservation", "purge_a_la_lecture", "false", confirmer=True
    )
    assert insertion.statut == cfg.STATUT_APPLIQUE
    reglages = load_settings(chemin).factory
    assert reglages.conservation.purge_a_la_lecture is False
    assert reglages.conservation.jours_conservation_logs == 30


def test_service_commentaires_et_reste_octet_pars_octet(tmp_path: Path) -> None:
    """L'édition chirurgicale préserve commentaires et contenu non ciblé."""
    chemin = tmp_path / "config.yaml"
    contenu = (
        "storage:\n"
        f"  projects_root: {tmp_path / 'storage'}  # ancre depot\n"
        "logging:\n"
        f"  root: {tmp_path / 'logs'}\n"
        "factory:\n"
        "  scan_interval_s: 60  # D26 — plancher 5 s\n"
        "  # commentaire libre a preserve-moi\n"
    )
    chemin.write_text(contenu, encoding="utf-8")

    resultat = cfg.appliquer(chemin, "interface", "intervalle_actualisation_s", "20")

    assert resultat.statut == cfg.STATUT_APPLIQUE
    apres = chemin.read_text(encoding="utf-8")
    assert "a preserve-moi" in apres
    assert "D26 — plancher 5 s" in apres
    assert "scan_interval_s: 60" in apres
    assert load_settings(chemin).factory.interface.intervalle_actualisation_s == 20


def test_service_retour_arriere_est_nouvelle_modification(tmp_path: Path) -> None:
    """REC-027/D28 : revenir à 30 crée une deuxième entrée — aucune restauration."""
    chemin = tmp_path / "config.yaml"
    _ecrir_config(chemin)
    cfg.appliquer(chemin, "conservation", "jours_conservation_logs", "45", confirmer=True)
    cfg.appliquer(chemin, "conservation", "jours_conservation_logs", "30", confirmer=True)

    entrees, motif, _ = cfg.historique(tmp_path / "logs" / "config-changes.jsonl")
    assert motif is None
    assert len(entrees) == 2
    assert {(e["avant"], e["apres"]) for e in entrees} == {(30, 45), (45, 30)}


def test_service_historique_tolere_aux_lignes_corrompues(tmp_path: Path) -> None:
    journal = tmp_path / "config-changes.jsonl"
    valide = {"horodatage": "2026-12-28T11:00:00Z", "cle": "x.y", "avant": 1, "apres": 2}
    journal.write_text(
        json.dumps(valide) + "\n{{{pas-du-json***\n[]\n", encoding="utf-8"
    )

    entrees, motif, corrompues = cfg.historique(journal)

    assert motif is None
    assert len(entrees) == 1 and corrompues == 2

    absents, motif_absent, _ = cfg.historique(tmp_path / "introuvable.jsonl")
    assert absents == [] and motif_absent is None


# -- Web : console, confirmation, historique, navigation ----------------------------------------


@pytest.fixture
def console(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    """Application complète sur une configuration temporaire hermétique."""
    chemin = tmp_path / "config.yaml"
    _ecrir_config(chemin)
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin))
    app = create_app()
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, chemin=chemin, logs=tmp_path / "logs")


def test_console_affichee_avec_sections_valeurs_et_sensibilite(console: SimpleNamespace) -> None:
    corps = console.client.get("/usine/configuration").text

    assert "Configuration E11" in corps
    for titre in (
        "Actualisation de l&#39;interface",  # autoéchappement Jinja (apostrophe)
        "Conservation et purge des logs techniques",
        "Référentiel qualité commun",
        "Paramètres de diagnostic",
        "Alertes",
        "Préférences d&#39;affichage",  # autoéchappement Jinja (apostrophe)
    ):
        assert titre in corps
    assert 'value="10"' in corps  # valeur effective courante (défaut ADR-065)
    assert "sensibles — confirmation requise" in corps
    assert "/usine/configuration/historique" in corps
    # Les paramètres E10 ne sont pas dupliqués dans la console (D26).
    assert "scan_interval_s" not in corps


def test_console_modification_ordinaire_immediate(console: SimpleNamespace) -> None:
    reponse = console.client.post(
        "/usine/configuration",
        data={
            "section": "interface",
            "cle": "intervalle_actualisation_s",
            "valeur": "15",
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303
    assert reponse.headers["location"].startswith("/usine/configuration?info=")
    assert load_settings().factory.interface.intervalle_actualisation_s == 15
    bandeau = console.client.get(reponse.headers["location"]).text
    assert "appliqué immédiatement" in bandeau


def test_console_modification_invalide_rejetee_sans_effet(console: SimpleNamespace) -> None:
    avant = console.chemin.read_bytes()

    reponse = console.client.post(
        "/usine/configuration",
        data={
            "section": "interface",
            "cle": "intervalle_actualisation_s",
            "valeur": "9000",
        },
        follow_redirects=False,
    )

    assert reponse.status_code == 303
    assert "erreur=" in reponse.headers["location"]
    assert console.chemin.read_bytes() == avant  # REC-025 — aucun effet partiel
    assert load_settings().factory.interface.intervalle_actualisation_s == 10


def test_console_parametre_sensible_confirme_depuis_le_web(console: SimpleNamespace) -> None:
    avant = console.chemin.read_bytes()
    payload = {
        "section": "conservation",
        "cle": "jours_conservation_logs",
        "valeur": "45",
    }

    premiere = console.client.post("/usine/configuration", data=payload)
    assert premiere.status_code == 200  # page de confirmation, rien n'est écrit
    assert "Valeur actuelle" in premiere.text and "45" in premiere.text
    assert "Risques" in premiere.text
    assert console.chemin.read_bytes() == avant

    seconde = console.client.post(
        "/usine/configuration", data={**payload, "confirmation": "oui"},
        follow_redirects=False,
    )
    assert seconde.status_code == 303
    assert load_settings().factory.conservation.jours_conservation_logs == 45


def test_console_historique_consultatif_non_restaurable(console: SimpleNamespace) -> None:
    console.client.post(
        "/usine/configuration",
        data={"section": "interface", "cle": "intervalle_actualisation_s", "valeur": "15"},
    )

    corps = console.client.get("/usine/configuration/historique").text

    assert "interface.intervalle_actualisation_s" in corps
    assert "Historique des modifications" in corps
    assert "Restaurer" not in corps  # D28 — aucune restauration proposée


def test_console_historique_signale_journal_corrompu(console: SimpleNamespace) -> None:
    console.logs.mkdir(parents=True, exist_ok=True)
    (console.logs / "config-changes.jsonl").write_text(
        "{{{ligne-corrompue***\n", encoding="utf-8"
    )

    corps = console.client.get("/usine/configuration/historique").text

    assert "illisible" in corps  # signal honnête, jamais masqué


def test_registre_e10_inchange_par_la_console(console: SimpleNamespace) -> None:
    """La route E10 d'intervalle de scan continue de fonctionner (D26 — pas de
    seconde configuration contradictoire) et la console n'expose pas cette clé."""
    reponse = console.client.post(
        "/usine/reglage-intervalle", data={"intervalle_s": "45"}, follow_redirects=False
    )

    assert reponse.status_code == 303
    assert load_settings().factory.scan_interval_s == 45
    assert load_settings().factory.interface.intervalle_actualisation_s == 10


def test_navigation_commune_propose_la_console(console: SimpleNamespace) -> None:
    corps = console.client.get("/usine").text

    assert 'href="/usine/configuration"' in corps
