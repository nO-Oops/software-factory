"""E11-F03 — Alertes graduées (Tier 1, déterministe).

Couvre : dérivation depuis les constats D31, les fins anormales/forcées (D25), la
borne C5 et la sonde Temporal ; déduplication ARB-05 avec fenêtre de regroupement ;
résolution uniquement après vérification effective (§6.3/D09) ; flux append-only
ADR-073 tolérants aux lignes corrompues ; agrégation/filtrage/tri ; écrans web et
badge de navigation. REC-010 inclus. Aucun serveur Temporal, aucun binaire Goose :
sonde injectée, horloge factice, journal semé via l'API publique E10.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.config import load_settings
from orchestrator.features.positions import Position
from orchestrator.journal import ecrivain as ecrivain_module
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import TypeFinExecution
from orchestrator.pilote import alertes as al
from orchestrator.pilote import sante as sa
from orchestrator.workflows.reconciliation import (
    reinitialiser_reconciliation,
)

# -- Outillage -----------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _etat_neutre() -> Iterator[None]:
    reinitialiser_reconciliation()
    sa.vider_cache_sondes()
    yield
    reinitialiser_reconciliation()
    sa.vider_cache_sondes()


class _Horloge:
    """Horloge ISO-8601 UTC factice — même format que le journal (§12)."""

    def __init__(self) -> None:
        self.maintenant = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

    def iso(self) -> str:
        return self.maintenant.strftime("%Y-%m-%dT%H:%M:%SZ")

    def avancer(self, secondes: int = 0) -> None:
        self.maintenant += timedelta(seconds=secondes)


@pytest.fixture
def horloge(monkeypatch: pytest.MonkeyPatch) -> _Horloge:
    h = _Horloge()
    # Horloge injectée dans les deux namespaces consommateurs (journal + alertes).
    monkeypatch.setattr(ecrivain_module, "horodatage_courant", h.iso)
    monkeypatch.setattr(al, "horodatage_courant", h.iso)
    return h


@pytest.fixture
def usine_al(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, horloge: _Horloge
) -> Iterator[SimpleNamespace]:
    racine = tmp_path / "projets" / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    (racine / ".orchestrator" / "journal").mkdir(parents=True)
    (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True)
    logs = tmp_path / "logs"
    storage = tmp_path / "storage"
    logs.mkdir()
    storage.mkdir()
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(
        yaml.safe_dump(
            {
                "storage": {"projects_root": str(storage)},
                "logging": {"root": str(logs)},
                "factory": {
                    "scan_interval_s": 60,
                    "projets": {"demo": {"root": str(racine)}},
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    app = create_app()
    with TestClient(app) as client:
        yield SimpleNamespace(
            client=client,
            racine=racine,
            logs=logs,
            chemin_config=chemin_config,
            horloge=horloge,
        )


def _sonde(etat: sa.EtatSante) -> Callable[[Any], sa.SondeResultat]:
    """Sonde Temporal injectée — hermeticité Tier 1 (aucun socket réel)."""

    def sonder(reglages: Any) -> sa.SondeResultat:
        del reglages
        if etat is sa.EtatSante.SAIN:
            return sa.SondeResultat("Temporal", sa.EtatSante.SAIN, preuve="handshake simulé")
        return sa.SondeResultat("Temporal", etat, motif="panne simulée")

    return sonder


def _deriver(usine: SimpleNamespace, *, etat: sa.EtatSante = sa.EtatSante.SAIN) -> dict[str, Any]:
    return al.derive_alertes(load_settings(), sonde_temporal=_sonde(etat))


def _flux_projet(usine: SimpleNamespace) -> Path:
    return al.chemin_alertes_projet(usine.racine)


def _semencer_constat(usine: SimpleNamespace, cle: str, message: str = "anomalie simulée") -> None:
    EcrivainJournal(usine.racine).consigner_constat(cle, message=message)


# -- Table de gravité figée (ADR-069 point 1) ------------------------------------------------------


def test_grille_couvre_tous_les_prefixes_connus() -> None:
    for prefixe in al.PREFIXES_CONSTATS_CONNUS:
        categorie = prefixe.rstrip(":")
        assert categorie in al.GRILLE_GRAVITES, f"catégorie « {categorie} » absente de la grille"


def test_gravite_inconnue_repli_avertissement_honnete() -> None:
    assert al.gravite_pour("categorie-inventee") is al.Gravite.AVERTISSEMENT
    assert al.GRAVITE_DEFAUT is al.Gravite.AVERTISSEMENT


def test_semantique_des_gravites_figees(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "collision-identite:f", message="identité ambiguë")
    _semencer_constat(usine_al, "reprise-etape-desactivee:f", message="étape désactivée")
    derive = _deriver(usine_al)
    assert derive["ouvertes"] == 2
    par_categorie = {
        a.categorie: a.gravite for a in al.lire_flux(_flux_projet(usine_al)).alertes
    }
    assert par_categorie["collision-identite"] is al.Gravite.CRITIQUE  # disposition humaine D60
    assert par_categorie["reprise-etape-desactivee"] is al.Gravite.INFORMATION  # notification D56


# -- Ouverture, déduplication ARB-05, regroupement -------------------------------------------


def test_aucune_condition_aucune_alerte(usine_al: SimpleNamespace) -> None:
    derive = _deriver(usine_al)
    assert derive["ouvertes"] == 0 and derive["motifs_ecriture"] == ()
    assert al.lire_flux(_flux_projet(usine_al)).alertes == ()


def test_constat_ouvre_une_alerte_active(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "dossier-manquant:f", message="dossier introuvable")
    derive = _deriver(usine_al)
    assert derive["ouvertes"] == 1
    flux = al.lire_flux(_flux_projet(usine_al))
    (alerte,) = flux.alertes
    assert alerte.etat is al.EtatAlerte.ACTIVE
    assert alerte.gravite is al.Gravite.AVERTISSEMENT
    assert alerte.sujet.projet == "demo"
    assert alerte.references == ("dossier-manquant:f",)
    assert "dossier introuvable" in alerte.description
    assert alerte.occurrences == 1


def test_deduplication_compteur_et_derniere_vue(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "deplacement-manuel:f", message="mouvement hors workflow")
    premier = _deriver(usine_al)
    usine_al.horloge.avancer(int(al.PERIODES["24h"] or 0))  # au-delà de la fenêtre 1 h
    usinus_deux = _deriver(usine_al)
    assert premier["ouvertes"] == 1 and usinus_deux["mises_a_jour"] == 1
    assert usinus_deux["ouvertes"] == 0  # jamais dupliquée (ARB-05)
    flux = al.lire_flux(_flux_projet(usine_al))
    (alerte,) = flux.alertes
    assert alerte.occurrences == 2
    texte = _flux_projet(usine_al).read_text(encoding="utf-8")
    genres = [json.loads(ligne)["genre"] for ligne in texte.splitlines() if ligne.strip()]
    assert genres == ["ouverture", "occurrence"]  # flux append-only, pas de réécriture


def test_reouverture_dans_la_fenetre_meme_identifiant(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "non-admis:f", message="critères incomplets")
    _deriver(usine_al)
    EcrivainJournal(usine_al.racine).resoudre_constat("non-admis:f")
    intermediaire = _deriver(usine_al)
    assert intermediaire["resolues"] == 1
    avant = al.lire_flux(_flux_projet(usine_al)).alertes[0]
    _semencer_constat(usine_al, "non-admis:f", message="critères incomplets (rebond)")
    reaparition = _deriver(usine_al)  # dans la fenêtre (1 h par défaut)
    assert reaparition["mises_a_jour"] == 1 and reaparition["ouvertes"] == 0
    apres = al.lire_flux(_flux_projet(usine_al)).alertes[0]
    assert apres.alerte_id == avant.alerte_id  # même cycle, pas une nouvelle alerte
    assert apres.etat is al.EtatAlerte.ACTIVE and apres.occurrences == 2


def test_reapparition_hors_fenetre_nouvelle_alerte(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "jumeaux:f", message="doublons détectés")
    _deriver(usine_al)
    EcrivainJournal(usine_al.racine).resoudre_constat("jumeaux:f")
    _deriver(usine_al)
    avant = al.lire_flux(_flux_projet(usine_al)).alertes[0]
    usine_al.horloge.avancer(int(al.PERIODES["24h"] or 0) + 60)  # au-delà de la fenêtre 1 h
    _semencer_constat(usine_al, "jumeaux:f", message="doublons (après fenêtre)")
    derive = _deriver(usine_al)
    assert derive["ouvertes"] == 1  # occurrence distincte — nouvelle alerte
    relus = al.lire_flux(_flux_projet(usine_al)).alertes
    apres = [a for a in relus if a.etat is al.EtatAlerte.ACTIVE]
    assert len(apres) == 1 and apres[0].alerte_id != avant.alerte_id


# -- Résolution vérifiée (D09 — jamais fictive) ------------------------------------------------


def test_resolution_quand_le_constat_est_ferme(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "reconciliation:run-x", message="blocage sûr D54")
    _deriver(usine_al)
    EcrivainJournal(usine_al.racine).resoudre_constat("reconciliation:run-x")
    derive = _deriver(usine_al)
    assert derive["resolues"] == 1
    (alerte,) = al.lire_flux(_flux_projet(usine_al)).alertes
    assert alerte.etat is al.EtatAlerte.RESOLUE
    assert alerte.motif_resolution and "refermé au journal" in alerte.motif_resolution
    assert alerte.gravite is al.Gravite.CRITIQUE


def test_condition_toujours_presente_jamais_resolue(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "collision-identite:f", message="toujours là")
    _deriver(usine_al)
    derive = _deriver(usine_al)
    assert derive["resolues"] == 0
    (alerte,) = al.lire_flux(_flux_projet(usine_al)).alertes
    assert alerte.etat is al.EtatAlerte.ACTIVE


def test_fin_anormale_ouverte_puis_resolue_par_execution_normale(
    usine_al: SimpleNamespace,
) -> None:
    ecrivain = EcrivainJournal(usine_al.racine)
    ecrivain.consigner_demarrage_execution("run-1", fonctionnalite="f")
    ecrivain.consigner_fin_execution(
        "run-1", TypeFinExecution.ANORMALE, fonctionnalite="f", motif="plantage simulé"
    )
    derive = _deriver(usine_al)
    assert derive["ouvertes"] == 1
    (alerte,) = al.lire_flux(_flux_projet(usine_al)).alertes
    assert alerte.categorie == "fin-anormale"
    assert alerte.gravite is al.Gravite.AVERTISSEMENT
    assert "plantage simulé" in alerte.description
    # Exécution normale ultérieure pour la même fonctionnalité — vérification effective.
    usine_al.horloge.avancer(60)
    ecrivain.consigner_demarrage_execution("run-2", fonctionnalite="f")
    ecrivain.consigner_fin_execution("run-2", TypeFinExecution.NORMALE, fonctionnalite="f")
    derive2 = _deriver(usine_al)
    assert derive2["resolues"] == 1
    resolue = al.lire_flux(_flux_projet(usine_al)).alertes[0]
    assert resolue.etat is al.EtatAlerte.RESOLUE
    assert "normale ultérieure" in (resolue.motif_resolution or "")


def test_fin_forcee_gravite_information(usine_al: SimpleNamespace) -> None:
    ecrivain = EcrivainJournal(usine_al.racine)
    ecrivain.consigner_demarrage_execution("run-f", fonctionnalite="f")
    ecrivain.consigner_fin_execution(
        "run-f", TypeFinExecution.FORCEE, fonctionnalite="f", motif="arrêt demandé D53"
    )
    _deriver(usine_al)
    (alerte,) = al.lire_flux(_flux_projet(usine_al)).alertes
    assert alerte.categorie == "fin-forcee"
    assert alerte.gravite is al.Gravite.INFORMATION  # arrêt volontaire — tracé, pas une alarme


def test_duree_depasse_borne_c5_puis_resolution(usine_al: SimpleNamespace) -> None:
    ecrivain = EcrivainJournal(usine_al.racine)
    ecrivain.consigner_demarrage_execution("run-long", fonctionnalite="f")
    usine_al.horloge.avancer(7_300)  # borne C5 par défaut : 7 200 s
    derive = _deriver(usine_al)
    assert derive["ouvertes"] == 1
    (alerte,) = al.lire_flux(_flux_projet(usine_al)).alertes
    assert alerte.categorie == "duree-depassee"
    assert "borne C5" in alerte.description
    ecrivain.consigner_fin_execution("run-long", TypeFinExecution.NORMALE, fonctionnalite="f")
    derive2 = _deriver(usine_al)
    assert derive2["resolues"] == 1
    resolue = al.lire_flux(_flux_projet(usine_al)).alertes[0]
    assert "refermé au journal" in (resolue.motif_resolution or "")


def test_sonde_temporal_indisponible_puis_revenue_a_sain(usine_al: SimpleNamespace) -> None:
    derive_down = _deriver(usine_al, etat=sa.EtatSante.INDISPONIBLE)
    assert derive_down["ouvertes"] == 1
    chemin = al.chemin_alertes_usine(usine_al.logs)
    (alerte,) = al.lire_flux(chemin).alertes
    assert alerte.categorie == "temporal-indisponible"
    assert alerte.gravite is al.Gravite.CRITIQUE
    assert alerte.sujet.composant == "Temporal"
    assert alerte.sujet.projet is None  # alerte de composants — pas rattachée à un projet
    derive_up = _deriver(usine_al, etat=sa.EtatSante.SAIN)
    assert derive_up["resolues"] == 1
    resolue = al.lire_flux(chemin).alertes[0]
    assert resolue.etat is al.EtatAlerte.RESOLUE
    assert "revenue à sain" in (resolue.motif_resolution or "")


def test_sonde_inconnue_ne_jamais_saine(usine_al: SimpleNamespace) -> None:
    _deriver(usine_al, etat=sa.EtatSante.INCONNU)
    (alerte,) = al.lire_flux(al.chemin_alertes_usine(usine_al.logs)).alertes
    assert alerte.etat is al.EtatAlerte.ACTIVE  # §11 — non vérifiable ⇒ alerte, jamais silence


# -- Honnêteté des flux (§11) ---


def test_flux_corrompu_signale_sans_muetisme(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "non-admis:f", message="x")
    _deriver(usine_al)
    flux = _flux_projet(usine_al)
    with open(flux, "a", encoding="utf-8") as cours:
        cours.write("{ligne pas du tout conforme\n")
        cours.write(json.dumps({"genre": "fantaisie"}) + "\n")
    lu = al.lire_flux(flux)
    motifs = " ".join(lu.motifs)
    assert len(lu.alertes) == 1  # la ligne valide survit au rejeu
    assert "illisible" in motifs and "genre inconnu" in motifs


def test_lien_symbolique_refuse(usine_al: SimpleNamespace, tmp_path: Path) -> None:
    vrai = tmp_path / "vrai.jsonl"
    vrai.write_text("", encoding="utf-8")
    lien = _flux_projet(usine_al)
    lien.parent.mkdir(parents=True, exist_ok=True)
    lien.symlink_to(vrai)
    lu = al.lire_flux(lien)
    assert lu.alertes == ()
    assert any("lien symbolique" in m for m in lu.motifs)


def test_journal_casse_motif_honnete_aucune_derivation(usine_al: SimpleNamespace) -> None:
    (usine_al.racine / ".orchestrator" / "journal" / "events.jsonl").write_text(
        "{corruption\n", encoding="utf-8"
    )
    derive = _deriver(usine_al)
    assert derive["ouvertes"] == 0
    assert any("demo" in m and "journal illisible" in m for m in derive["motifs_lecture"])


# -- Agrégation, filtrage, tri ---


def test_agreger_actives_par_gravite(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "collision-identite:a", message="critique")
    _semencer_constat(usine_al, "non-admis:b", message="information")
    _deriver(usine_al)
    comptes, motifs = al.agreger_actives(load_settings())
    assert comptes[al.Gravite.CRITIQUE] == 1
    assert comptes[al.Gravite.INFORMATION] == 1
    assert comptes[al.Gravite.AVERTISSEMENT] == 0
    assert motifs == ()


def test_filtrer_local_multi_axes(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "collision-identite:a", message="critique")
    _semencer_constat(usine_al, "non-admis:b", message="information")
    _deriver(usine_al)
    toutes = al.collecter_toutes(load_settings())[0]
    assert len(toutes) == 2
    critques = al.filtrer(toutes, gravite="critique")
    assert len(critques) == 1 and critques[0].categorie == "collision-identite"
    par_projet = al.filtrer(toutes, projet="demo")
    assert len(par_projet) == 2
    introuvable = al.filtrer(toutes, projet="autre")
    assert introuvable == []
    par_periode = al.filtrer(toutes, periode="24h")
    assert len(par_periode) == 2  # ouvrent maintenant — dans toute fenêtre récente
    usine_al.horloge.avancer(int(al.PERIODES["24h"] or 0) + 60)
    perime = al.filtrer(toutes, periode="24h")
    assert perime == []  # ouverture devenue trop ancienne pour la fenêtre


def test_tri_actives_dabord_gravite_puis_recente(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "non-admis:vieille", message="information")
    _deriver(usine_al)
    EcrivainJournal(usine_al.racine).resoudre_constat("non-admis:vieille")
    usine_al.horloge.avancer(60)
    _semencer_constat(usine_al, "collision-identite:nouvelle", message="critique")
    _deriver(usine_al)
    toutes = al.collecter_toutes(load_settings())[0]
    ordonnees = al.trier_affichage(toutes)
    assert ordonnees[0].etat is al.EtatAlerte.ACTIVE
    assert ordonnees[0].gravite is al.Gravite.CRITIQUE
    assert ordonnees[-1].etat is al.EtatAlerte.RESOLUE


# -- Écrans web et badge ---


def test_ecran_alertes_sections_et_fraicheur(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "collision-identite:f", message="identité ambiguë P1-07")
    _deriver(usine_al)
    reponse = usine_al.client.get("/usine/alertes")
    assert reponse.status_code == 200
    corps = reponse.text
    assert "Alertes actives" in corps and "Historique résolu" in corps
    assert "collision-identite" in corps and "identité ambiguë P1-07" in corps
    assert "Relevé du" in corps  # fraîcheur honnête
    assert "Aucune alerte résolue" in corps  # état vide explicite, jamais trompeur


def test_ecran_alertes_filtre_inconnu_franchise(usine_al: SimpleNamespace) -> None:
    reponse = usine_al.client.get("/usine/alertes?gravite=zebre&periode=hier")
    assert reponse.status_code == 200
    assert "gravité « zebre » inconnue" in reponse.text
    assert "période « hier » inconnue" in reponse.text


def test_rec010_resolution_conservee_dans_historique(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "dossier-manquant:f", message="dossier absent")
    _deriver(usine_al)
    EcrivainJournal(usine_al.racine).resoudre_constat("dossier-manquant:f")
    _deriver(usine_al)
    corps = usine_al.client.get("/usine/alertes").text
    assert "dossier absent" in corps  # toujours consultable (D09)
    assert "refermé au journal" in corps  # motif de résolution vérifiée affiché


def test_aucune_route_de_suppression_d_alerte(usine_al: SimpleNamespace) -> None:
    """D09 — aucune suppression ni résolution manuelle : seul GET /usine/alertes existe."""
    for methode in ("delete", "post", "put", "patch"):
        reponse = getattr(usine_al.client, methode)("/usine/alertes")
        attendu = f"{methode.upper()} sur /usine/alertes devrait être refusé"
        assert reponse.status_code == 405, attendu


def test_badge_navigation_compte_par_gravite(usine_al: SimpleNamespace) -> None:
    _semencer_constat(usine_al, "collision-identite:f", message="critique")
    _deriver(usine_al)
    corps = usine_al.client.get("/usine").text
    assert 'href="/usine/alertes"' in corps  # lien de navigation présent
    assert "critique actives" in corps  # pastille de comptage (title du badge)


def test_derivation_branchee_dans_la_boucle_scanner(
    usine_al: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le tick du scanner appelle la dérivation best-effort — sans changer la cadence."""
    import asyncio

    import orchestrator.scanner.boucle as boucle_module

    appelee: list[Any] = []

    def faux_derive(reglages: Any) -> dict[str, Any]:
        appelee.append(reglages)
        return {
            "ouvertes": 0,
            "mises_a_jour": 0,
            "resolues": 0,
            "motifs_ecriture": (),
            "motifs_lecture": (),
            "releve_le": "x",
        }

    monkeypatch.setattr(boucle_module, "derive_alertes", faux_derive)

    async def scenario() -> None:
        arrete = asyncio.Event()
        tache = asyncio.create_task(
            boucle_module.boucle_scanner(lambda: load_settings(), arrete)
        )
        for _ in range(300):  # un tick suffit — puis la boucle attend l'intervalle
            if appelee:
                break
            await asyncio.sleep(0.01)
        arrete.set()
        await asyncio.wait_for(tache, timeout=5)

    asyncio.run(scenario())
    assert appelee, "la dérivation des alertes n'a pas été appelée par le tick"
