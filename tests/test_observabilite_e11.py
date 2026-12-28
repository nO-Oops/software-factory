"""E11-F04 — Observabilité des exécutions (tests Tier 1).

Couvre : captures techniques **persistantes** de l'exécuteur Goose survivant à la
terminaison du processus (REC-009), repli éphémère honnête quand le destinataire
est impossible, transmission de la destination par ``run_recipe`` ; module
``pilote/executions.py`` (liste triée et jointure journal, purge paresseuse
chirurgicale REC-011, fiche de synthèse complète REC-010, masquage conservatif
REC-012, pagination bornée ARB-11) ; écrans web (liste, fiche, filtres, motifs
honnêtes).

Aucun processus réel, aucun signal émis, aucun serveur Temporal : faux
``Popen``/``run``/``killpg`` (motif dupliqué de ``test_executeur_goose.py``),
configuration temporaire via ``SOFTWARE_FACTORY_CONFIG``, arbre projet synthétique.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.config import (
    FactorySettings,
    ProjetInscrit,
    Settings,
    WorkflowGlobal,
)
from orchestrator.executors import goose as module_goose
from orchestrator.executors.contrat import ResultatExecution
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.positions import Position
from orchestrator.pilote import executions as obs
from orchestrator.workflows import activites

RUN_ID = "3f2b8c1a-1111-4222-8333-444455556666"
AUTRE_RUN = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"


# -- Faux environnement Goose (déterminisme Tier 1 — dupliqué de test_executeur_goose) -----


class _EtatProcessus:
    def __init__(self, code_final: int = 0) -> None:
        self.code_final = code_final
        self.mort = False
        self.rc: int | None = None

    def attendre(self, timeout: float | None = None) -> int:
        if self.mort:
            return self.rc if self.rc is not None else -9
        self.mort = True
        self.rc = self.code_final
        return self.code_final

    def tuer(self, sig: int) -> None:
        self.mort = True
        self.rc = -sig


class _FauxProcessus:
    pid = 4242

    def __init__(self, etat: _EtatProcessus) -> None:
        self._etat = etat

    def wait(self, timeout: float | None = None) -> int:
        return self._etat.attendre(timeout)

    def poll(self) -> int | None:
        return self._etat.rc if self._etat.mort else None


def _installer_environnement(
    monkeypatch: pytest.MonkeyPatch,
    etat: _EtatProcessus,
    *,
    stdout: bytes = b"",
    stderr: bytes = b"",
) -> None:
    """Faux ``Popen``/``run``/``killpg``/``getpgid`` — écrit les captures dans les
    descripteurs fournis avant leur fermeture par ``lancer`` (comme le réel)."""

    def faux_popen(commande: list[str], **kwargs: Any) -> _FauxProcessus:
        for cle, contenu in (("stdout", stdout), ("stderr", stderr)):
            descriptor = kwargs.get(cle)
            if contenu and isinstance(descriptor, int):
                os.write(descriptor, contenu)
        return _FauxProcessus(etat)

    monkeypatch.setattr(module_goose.subprocess, "Popen", faux_popen)
    monkeypatch.setattr(
        module_goose.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="goose 1.57.0"),
    )
    monkeypatch.setattr(module_goose.os, "killpg", lambda pgid, sig: etat.tuer(sig))
    monkeypatch.setattr(module_goose.os, "getpgid", lambda pid: 4242)


def _stock_recettes(tmp_path: Path) -> Path:
    stock = tmp_path / "stock"
    dossier = stock / "recette-demo" / "v1"
    dossier.mkdir(parents=True)
    (dossier / "recipe.yaml").write_text("title: R\n", encoding="utf-8")
    return stock


def _lancer_goose(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    parametres_supplementaires: dict[str, str],
    *,
    code_final: int = 0,
    stderr: bytes = b"",
) -> tuple[module_goose.ExeciteurGoose, str]:
    stock = _stock_recettes(tmp_path)
    etat = _EtatProcessus(code_final)
    _installer_environnement(monkeypatch, etat, stderr=stderr)
    executeur = module_goose.ExeciteurGoose()
    parametres = {"racine_recettes": str(stock), **parametres_supplementaires}
    dossier = stock.parent / "demo" / "states" / "analysis" / "f"
    handle = executeur.lancer("recette-demo@v1", dossier, parametres)
    return executeur, handle


# -- A. Exécuteur : captures persistantes vs éphémères -------------------------------------


def test_rec009_captures_persistantes_survivent_a_la_terminaison(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REC-009 : avec ``dossier_logs`` + ``run_id``, les captures vivent dans
    ``.orchestrator/logs/<run_id>-{sortie,erreurs}.log`` et SURVIVENT à la
    surveillance — plus de ``mkstemp`` supprimé après coup."""
    logs = tmp_path / "logs-persists"
    executeur, handle = _lancer_goose(
        tmp_path,
        monkeypatch,
        {"dossier_logs": str(logs), "run_id": RUN_ID},
        stderr=b"fournisseur injoignable\n",
    )

    resultat = executeur.surveiller(handle)

    assert resultat.succes is True
    sortie = logs / f"{RUN_ID}.sortie.log"
    erreurs = logs / f"{RUN_ID}.erreurs.log"
    assert sortie.exists() and erreurs.exists()  # survie après terminaison
    assert erreurs.read_text(encoding="utf-8") == "fournisseur injoignable\n"
    # Aucun fichier mkstemp ne traîne dans le répertoire temporaire du test.
    rescaptees = list(tmp_path.glob("goose-*"))
    assert rescaptees == []


def test_capture_ephemere_preservee_sans_nouvelles_cles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-régression : sans les clés nouvelles, le comportement historique
    s'applique — capture ``mkstemp`` éphémère supprimée à la résolution."""
    noms_mkstemp: list[str] = []
    reel_mkstemp = module_goose.tempfile.mkstemp

    def espion_mkstemp(*a: Any, **k: Any) -> tuple[int, str]:
        descriptor, nom = reel_mkstemp(*a, **k)
        noms_mkstemp.append(nom)
        return descriptor, nom

    monkeypatch.setattr(module_goose.tempfile, "mkstemp", espion_mkstemp)
    executeur, handle = _lancer_goose(tmp_path, monkeypatch, {})

    assert executeur.surveiller(handle).succes is True
    assert len(noms_mkstemp) == 2  # stdout + stderr éphémères
    assert all(not Path(nom).exists() for nom in noms_mkstemp)  # nettoyées


@pytest.mark.parametrize(
    "parametres, attente_ephemere",
    [
        ({"dossier_logs": "", "run_id": RUN_ID}, True),  # destinataire vide
        ({"dossier_logs": "/quelque/part", "run_id": ""}, True),  # run_id vide
        ({"dossier_logs": "/quelque/part", "run_id": "../evil"}, True),  # traversée refusée
    ],
)
def test_repli_ephemere_quand_destination_absente_ou_non_conforme(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    parametres: dict[str, str],
    attente_ephemere: bool,
) -> None:
    """Garde §11.3 : un ``run_id`` suspect (traversée) ou une destination absente
    retombent sur la capture éphémère — jamais d'écriture hors périmètre."""
    executeur, handle = _lancer_goose(tmp_path, monkeypatch, parametres)
    assert executeur.surveiller(handle).succes is True
    if attente_ephemere:
        assert not (tmp_path / "quelque").exists()
        assert not (tmp_path / "evil").exists()


def test_repli_honnete_si_repertoire_de_logs_creation_impossible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un échec de création du répertoire de journaux ne coupe jamais l'exécution :
    repli éphémère tracé (journal d'application), résultat inchangé."""
    obstacle = tmp_path / "obstacle"
    obstacle.write_text("je suis un fichier, pas un répertoire\n", encoding="utf-8")
    executeur, handle = _lancer_goose(
        tmp_path, monkeypatch, {"dossier_logs": str(obstacle), "run_id": RUN_ID}
    )

    resultat = executeur.surveiller(handle)

    assert resultat.succes is True  # l'exécution a vécu normalement
    assert obstacle.is_file()  # l'obstacle n'a pas été détruit


def test_classification_stderr_inchangee_avec_capture_persistante(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le motif tiré du tail stderr (G2/D25) est indépendant du mode de capture :
    classification §8.1 identique, capture persistante préservée."""
    logs = tmp_path / "logs-classification"
    executeur, handle = _lancer_goose(
        tmp_path,
        monkeypatch,
        {"dossier_logs": str(logs), "run_id": RUN_ID},
        code_final=1,
        stderr=b"erreur fournisseur transitoire\n",
    )

    resultat = executeur.surveiller(handle)

    assert resultat.succes is False
    assert resultat.nature == "technique"  # code 1 — transitoire (§8.1)
    assert "erreur fournisseur transitoire" in (resultat.motif or "")
    assert (logs / f"{RUN_ID}.erreurs.log").exists()  # preuve conservée pour la fiche


# -- B. run_recipe transmet la destination des journaux ------------------------------------


class EspionExecuteur:
    """Exécuteur espion — enregistre les paramètres et simule des captures."""

    nom = "espion"

    def __init__(self) -> None:
        self.parametres: dict[str, str] = {}

    def lancer(
        self,
        reference: str,
        dossier_fonctionnalite: Path,
        parametres: dict[str, str],
        sur_metadonnees: Any = None,
    ) -> str:
        self.parametres = dict(parametres)
        dossier = Path(parametres["dossier_logs"])
        dossier.mkdir(parents=True, exist_ok=True)
        (dossier / f"{parametres['run_id']}.sortie.log").write_text("bonjour\n", encoding="utf-8")
        return "handle-espion"

    def surveiller(self, handle: str) -> ResultatExecution:
        return ResultatExecution(succes=True)

    def arreter(self, handle: str) -> None:
        return None


@pytest.fixture()
def projet_runnable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Path, Settings]]:
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    dossier = racine / "states" / "ready" / "f"
    dossier.mkdir()
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    reglages = Settings(
        factory=FactorySettings(
            projets={"demo": ProjetInscrit(root=racine)},
            # Référence épinglée nécessaire au lancement (§6.2) — le défaut nu
            # n'en porte aucune (la vraie configuration du dépôt oui).
            workflow=WorkflowGlobal(recipes={Position.ANALYSIS: "recette-demo@v1"}),
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    storage = tmp_path / "storage"
    storage.mkdir()
    logs_globaux = tmp_path / "logs-globaux"
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(
        yaml.safe_dump(
            {
                "storage": {"projects_root": str(storage), "recipes_root": str(tmp_path / "vide")},
                "logging": {"root": str(logs_globaux)},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    yield racine, reglages


def test_run_recipe_transmet_la_destination_des_journaux(
    projet_runnable: tuple[Path, Settings],
) -> None:
    """Câblage E11-F04 : ``run_recipe`` fournit ``dossier_logs`` (sous le projet)
    et ``run_id`` (celui du suivi technique) — l'exécuteur réel y déposera les
    captures persistantes."""
    racine, _ = projet_runnable
    espion = EspionExecuteur()
    monkeypatch_executor = lambda reglages: espion  # noqa: E731
    import orchestrator.workflows.activites as module_activites

    original = module_activites._executeur_en_service
    module_activites._executeur_en_service = monkeypatch_executor  # type: ignore[assignment]
    try:
        resultat = asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))
    finally:
        module_activites._executeur_en_service = original  # type: ignore[assignment]

    attendu = str(racine / ".orchestrator" / "logs" / "executions")
    assert espion.parametres["dossier_logs"] == attendu
    assert espion.parametres["run_id"] == resultat["run_id"]
    capture = racine / ".orchestrator" / "logs" / "executions" / f"{resultat['run_id']}.sortie.log"
    assert capture.exists()  # la simulation de capture a atteri où attendu


# -- Arbre projet synthétique (runs + journal + logs) --------------------------------------


def _ecrire_run(
    racine: Path,
    run_id: str,
    *,
    fonctionnalite: str = "f-un",
    etape: Position = Position.ANALYSIS,
    debut: str = "2026-12-28T10:00:00Z",
    fin: str | None = "2026-12-28T10:02:05Z",
    terminaison: str | None = "normale",
) -> None:
    dossier = racine / ".orchestrator" / "runs"
    dossier.mkdir(parents=True, exist_ok=True)
    tache = {
        "run_id": run_id,
        "projet": "demo",
        "fonctionnalite": fonctionnalite,
        "etape": etape.value,
        "recipe_reference": "recette-demo@v1",
        "criteres": ["c"],
        "mode": "humain",
        "executer": "factice",
        "contexte_validation": None,
        "goose_version": None,
        "pid": None,
        "pgid": None,
        "debut": debut,
        "fin": fin,
        "type_terminaison": terminaison,
    }
    (dossier / f"{run_id}.json").write_text(json.dumps(tache), encoding="utf-8")


def _ecrire_journal(racine: Path, evenements: list[dict[str, Any]]) -> None:
    dossier = racine / ".orchestrator" / "journal"
    dossier.mkdir(parents=True, exist_ok=True)
    lignes = [json.dumps(e, ensure_ascii=False) for e in evenements]
    (dossier / "events.jsonl").write_text("\n".join(lignes) + "\n", encoding="utf-8")


def _arbre_complet(tmp_path: Path) -> Path:
    """Projet synthétique riche : deux runs (un corrompu), journal concordant,
    captures avec secret évident, livrable réel."""
    racine = tmp_path / "projet"
    _ecrire_run(racine, RUN_ID)
    _ecrire_run(racine, AUTRE_RUN, fonctionnalite="f-deux", etape=Position.TEST,
                terminaison="anormale", fin=None)
    corrompu = racine / ".orchestrator" / "runs" / "corrompu.json"
    corrompu.write_text("{pas du json", encoding="utf-8")
    _ecrire_journal(
        racine,
        [
            {
                "horodatage": "2026-12-28T10:00:01Z",
                "categorie": "Démarrage et fin des exécutions",
                "fonctionnalite": "f-un",
                "donnees": {"run_id": RUN_ID, "phase": "demarrage", "etape": "analysis",
                            "recipe_reference": "recette-demo@v1"},
            },
            {
                "horodatage": "2026-12-28T10:02:05Z",
                "categorie": "Démarrage et fin des exécutions",
                "fonctionnalite": "f-un",
                "donnees": {"run_id": RUN_ID, "phase": "fin", "issue": "normale"},
            },
            {
                "horodatage": "2026-12-28T10:02:06Z",
                "categorie": "Résultats des Recipes",
                "fonctionnalite": "f-un",
                "donnees": {"run_id": RUN_ID, "succes": True, "motif": None},
            },
            {
                "horodatage": "2026-12-28T10:02:07Z",
                "categorie": "Résultats des validations",
                "fonctionnalite": "f-un",
                "donnees": {
                    "run_id": RUN_ID,
                    "deterministe_valide": True,
                    "criteres": [
                        {"id": "livrable_present", "nature": "controle",
                         "libelle": "Livrable présent", "verdict": "passed"}
                    ],
                },
            },
        ],
    )
    logs = racine / ".orchestrator" / "logs" / "executions"
    logs.mkdir(parents=True)
    (logs / f"{RUN_ID}.sortie.log").write_text(
        "début de session\nGOOSE_TOKEN=super-secret-123\nfin de session\n", encoding="utf-8"
    )
    (logs / f"{RUN_ID}.erreurs.log").write_text("attention mineure\n", encoding="utf-8")
    livrable = racine / "states" / "analysis" / "f-un"
    livrable.mkdir(parents=True)
    (livrable / "livrable.md").write_text("# Livrable\n", encoding="utf-8")
    return racine


# -- C. Module pilote/executions ------------------------------------------------------------


def test_lister_tri_jointure_et_corruption(tmp_path: Path) -> None:
    racine = _arbre_complet(tmp_path)

    resultat = obs.lister_executions(racine)

    assert resultat.nb_total == 3  # deux runs sains + un suivi corrompu
    ids = [r.run_id for r in resultat.resumes]
    assert RUN_ID in ids and AUTRE_RUN in ids
    sain = next(r for r in resultat.resumes if r.run_id == RUN_ID)
    assert sain.succes is True  # jointure journal (Résultats des Recipes)
    assert sain.duree_s == 125.0
    assert sain.type_terminaison == "normale"
    corrompu = next(r for r in resultat.resumes if r.illisible)
    assert "illisible" in (corrompu.illisible or "")
    assert resultat.journal_motif is None  # journal conforme ici


def test_lister_survit_a_un_journal_corrompu(tmp_path: Path) -> None:
    racine = _arbre_complet(tmp_path)
    journal = racine / ".orchestrator" / "journal" / "events.jsonl"
    journal.write_text(journal.read_text(encoding="utf-8") + "\nligne-cassee\n", encoding="utf-8")

    resultat = obs.lister_executions(racine)

    assert resultat.nb_total == 3  # les runs restent visibles
    assert resultat.journal_motif is not None and "non rejouable" in resultat.journal_motif
    assert all(r.succes is None for r in resultat.resumes if not r.illisible)


def test_rec011_purge_paresseuse_chirurgicale(tmp_path: Path) -> None:
    """REC-011 : les captures expireées sont supprimées à la lecture (purge
    paresseuse, ADR-066) — les noms tiers, liens symboliques et fichiers récents
    sont laissés intacts."""
    racine = tmp_path / "projet"
    logs = racine / ".orchestrator" / "logs" / "executions"
    logs.mkdir(parents=True)
    expire = logs / f"{RUN_ID}.sortie.log"
    recent = logs / f"{AUTRE_RUN}.erreurs.log"
    tiers = logs / "notes-du-proprietaire.log"
    expire.write_text("vieux\n", encoding="utf-8")
    recent.write_text("récent\n", encoding="utf-8")
    tiers.write_text("intouchable\n", encoding="utf-8")
    vieux_timestamp = time.time() - 40 * 86_400
    os.utime(expire, (vieux_timestamp, vieux_timestamp))
    lien = logs / "lien-tiers.log"
    lien.symlink_to(tiers)

    purges, motif = obs.purger_logs(racine, jours=30)

    assert purges == 1 and motif is None
    assert not expire.exists()  # expiré — purgé
    assert recent.exists() and tiers.exists() and lien.is_symlink()

    # Déclenchement paresseux via la liste : un second fichier expiré disparaît.
    autre_expire = logs / f"{AUTRE_RUN}.sortie.log"
    autre_expire.write_text("vieux aussi\n", encoding="utf-8")
    os.utime(autre_expire, (vieux_timestamp, vieux_timestamp))
    _ecrire_run(racine, RUN_ID)
    resultat = obs.lister_executions(racine, jours_conservation=30)
    assert resultat.purges == 1
    assert not autre_expire.exists()


def test_rec010_fiche_synthese_complete(tmp_path: Path) -> None:
    """REC-010 : la fiche assemble début, fin, durée, terminaison, verdicts D51,
    chronologie du journal et référence du livrable §3.1 — rien d'inventé."""
    racine = _arbre_complet(tmp_path)

    fiche = obs.lire_fiche(racine, RUN_ID)

    assert fiche is not None
    assert fiche.succes is True and fiche.issue == "normale"
    assert fiche.duree_s == 125.0
    assert [(v.id, v.verdict) for v in fiche.verdicts] == [("livrable_present", "passed")]
    assert fiche.deterministe_valide is True
    assert len(fiche.chronologie) == 4  # démarrage, fin, résultat Recipe, validation
    assert fiche.livrable_relpath == "states/analysis/f-un/livrable.md"
    assert fiche.logs.taille_sortie_octets and fiche.logs.taille_erreurs_octets
    assert fiche.journal_motif is None


def test_fiche_livrableLieParLienSymboleRefuse(tmp_path: Path) -> None:
    racine = _arbre_complet(tmp_path)
    livrable = racine / "states" / "analysis" / "f-un" / "livrable.md"
    ailleurs = tmp_path / "ailleurs.md"
    ailleurs.write_text("# Paroles d'emprunt\n", encoding="utf-8")
    livrable.unlink()
    livrable.symlink_to(ailleurs)

    fiche = obs.lire_fiche(racine, RUN_ID)

    assert fiche is not None
    assert fiche.livrable_relpath is None  # §11.3 — un lien n'est pas un livrable réel


def test_fiche_inconnue_retourne_none(tmp_path: Path) -> None:
    racine = _arbre_complet(tmp_path)
    assert obs.lire_fiche(racine, "ffffffff-ffff-4fff-8fff-ffffffffffff") is None


def test_fiche_suivi_corrompu_degrade_honnetement(tmp_path: Path) -> None:
    racine = tmp_path / "projet"
    dossier = racine / ".orchestrator" / "runs"
    dossier.mkdir(parents=True)
    (dossier / f"{RUN_ID}.json").write_text("{corrompu", encoding="utf-8")

    fiche = obs.lire_fiche(racine, RUN_ID)

    assert fiche is not None  # plutôt qu'une absence mensongère
    assert fiche.journal_motif is not None and "illisible" in fiche.journal_motif
    assert fiche.tache.run_id == RUN_ID  # seul l'identifiant est connu


@pytest.mark.parametrize(
    ("ligne", "doit_masquer"),
    [
        ("GOOSE_TOKEN=abc123xyz", True),
        ('api_key: "sekret"', True),
        ("Authorization: Bearer eyJhbGci.payload.sig", True),
        ("openai-api-key=sk-proj-xxxx", True),
        ("client.secret = xyz.123", True),
        ("MOT_DE_PASSE=hunter2", True),
        ("ligne parfaitement banale", False),
        ("duration_ms=1250", False),
    ],
)
def test_rec012_masquage_conservatif(ligne: str, doit_masquer: bool) -> None:
    texte, masque = obs.masquer(ligne)
    assert masque is doit_masquer
    if doit_masquer:
        assert obs._MASQUE in texte
        assert "abc123xyz" not in texte and "hunter2" not in texte and "eyJhbGci" not in texte


def test_logs_pagination_bornee_et_clamp(tmp_path: Path) -> None:
    racine = _arbre_complet(tmp_path)
    gros = racine / ".orchestrator" / "logs" / "executions" / f"{RUN_ID}.sortie.log"
    gros.write_text("\n".join(f"ligne {i}" for i in range(450)) + "\n", encoding="utf-8")

    page1 = obs.lire_logs(racine, RUN_ID, niveau="sortie", page=1, lignes_par_page=200)
    assert page1.total_lignes == 450 and page1.nb_pages == 3
    assert len(page1.lignes) == 200 and page1.lignes[0].numero == 1

    page3 = obs.lire_logs(racine, RUN_ID, niveau="sortie", page=3, lignes_par_page=200)
    assert len(page3.lignes) == 50 and page3.lignes[-1].numero == 450

    clamp = obs.lire_logs(racine, RUN_ID, niveau="sortie", page=99, lignes_par_page=200)
    assert clamp.page == 3  # page bornée à [1..nb_pages] — jamais d'écran vide


def test_logs_filtre_flux_et_absence_honnete(tmp_path: Path) -> None:
    racine = _arbre_complet(tmp_path)

    seulement_stdout = obs.lire_logs(racine, RUN_ID, niveau="sortie")
    assert seulement_stdout.flux_retenus == ["stdout"]
    assert all(ligne.flux == "stdout" for ligne in seulement_stdout.lignes)

    tout = obs.lire_logs(racine, RUN_ID, niveau="tout")
    assert set(tout.flux_retenus) == {"stdout", "stderr"}

    absent = obs.lire_logs(racine, AUTRE_RUN)  # ce run n'a aucune capture
    assert absent.total_lignes == 0
    assert absent.motif_absence is not None
    assert "rétention" in absent.motif_absence or "factice" in absent.motif_absence


def test_logs_lien_symbolique_refuse(tmp_path: Path) -> None:
    racine = _arbre_complet(tmp_path)
    capture = racine / ".orchestrator" / "logs" / "executions" / f"{RUN_ID}.sortie.log"
    vole = tmp_path / "vole.log"
    vole.write_text("contenu emprunté\n", encoding="utf-8")
    capture.unlink()
    capture.symlink_to(vole)

    page = obs.lire_logs(racine, RUN_ID, niveau="sortie")

    assert page.total_lignes == 0
    assert page.motif_absence is not None
    assert "lien symbolique" in " ".join(obs.lire_fiche(racine, RUN_ID).logs.motifs)  # type: ignore[union-attr]


def test_helpers_duree() -> None:
    assert obs.calculer_duree_s(None, "2026-12-28T10:00:00Z") is None
    assert obs.calculer_duree_s("pas une date", "2026-12-28T10:00:00Z") is None
    assert obs.calculer_duree_s("2026-12-28T10:00:00Z", "2026-12-28T10:02:05Z") == 125.0
    assert obs.formater_duree(None) == "—"
    assert obs.formater_duree(5.0) == "5 s"
    assert obs.formater_duree(125.0) == "2 min 05 s"
    assert obs.formater_duree(3725.4) == "1 h 02 min 05 s"


# -- D. Écrans web -------------------------------------------------------------------------


class FauxLanceurMinimal:
    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        return False

    async def porte_humaine(self, slug: str, nom: str) -> dict[str, str] | None:
        return None

    async def workflows_ouverts(self, slug: str) -> list[str]:
        return []


@pytest.fixture
def usine_web(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SimpleNamespace]:
    racine = _arbre_complet(tmp_path)
    storage = tmp_path / "storage"
    storage.mkdir()
    logs = tmp_path / "logs"
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(
        yaml.safe_dump(
            {
                "storage": {"projects_root": str(storage)},
                "logging": {"root": str(logs)},
                "factory": {
                    "scan_interval_s": 60,
                    "affichage": {"elements_par_page": 10, "lignes_logs_affichees": 20},
                    "projets": {"demo": {"root": str(racine)}},
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    app = create_app()
    app.state.usine_lanceur = FauxLanceurMinimal()
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, racine=racine, chemin_config=chemin_config)


def test_liste_web_runs_badges_et_corruption(usine_web: SimpleNamespace) -> None:
    corps = usine_web.client.get("/usine/demo/executions").text

    assert RUN_ID[:8] in corps and AUTRE_RUN[:8] in corps
    assert "réussite" in corps  # badge du run joint au journal
    assert "suivi technique illisible" in corps  # corruption rendue honnêtement
    assert ">Fiche<" in corps


def test_liste_web_pagination(usine_web: SimpleNamespace) -> None:
    """Pagination serveur simple (ARB-11/ADR-074) : douze entrées pour dix par
    page — deux pages, navigation native sans JavaScript."""
    for indice in range(9):
        _ecrire_run(
            usine_web.racine,
            f"{indice:08d}-0000-4000-8000-000000000000",
            fonctionnalite=f"f-extra-{indice}",
        )

    premiere = usine_web.client.get("/usine/demo/executions").text
    assert "Page 1 / 2" in premiere
    assert "?page=2" in premiere
    seconde = usine_web.client.get("/usine/demo/executions?page=2").text
    assert "Page 2 / 2" in seconde
    depassee = usine_web.client.get("/usine/demo/executions?page=99").text
    assert "Page 2 / 2" in depassee  # page bornée — jamais d'écran vide


def test_liste_web_projet_sans_execution(usine_web: SimpleNamespace) -> None:
    for chemin in (usine_web.racine / ".orchestrator" / "runs").glob("*.json"):
        chemin.unlink()

    corps = usine_web.client.get("/usine/demo/executions").text

    assert "Aucune exécution consignée" in corps


def test_fiche_web_synthese_verdicts_chronologie_logs_masques(usine_web: SimpleNamespace) -> None:
    corps = usine_web.client.get(f"/usine/demo/executions/{RUN_ID}").text

    for attente in (
        "Synthèse",
        "recette-demo@v1",
        "Verdicts de validation",
        "livrable_present",
        "Chronologie (journal)",
        "Journaux techniques",
        "GOOSE_TOKEN=***masqué***",  # REC-012 visible dans l'interface
        "states/analysis/f-un/livrable.md",
    ):
        assert attente in corps, f"attendu manquant : {attente}"
    assert "super-secret-123" not in corps  # le secret ne traverse jamais l'écran


def test_fiche_web_pagination_logs_et_filtres(usine_web: SimpleNamespace) -> None:
    gros = usine_web.racine / ".orchestrator" / "logs" / "executions" / f"{RUN_ID}.sortie.log"
    gros.write_text("\n".join(f"ligne {i}" for i in range(45)) + "\n", encoding="utf-8")

    premiere = usine_web.client.get(f"/usine/demo/executions/{RUN_ID}?niveau=sortie").text
    assert "Page 1 / 3" in premiere  # lignes_logs_affichees: 20 — 45 lignes
    derniere = usine_web.client.get(
        f"/usine/demo/executions/{RUN_ID}?niveau=sortie&page=3"
    ).text
    assert "ligne 44" in derniere
    stderr_seul = usine_web.client.get(f"/usine/demo/executions/{RUN_ID}?niveau=erreurs").text
    assert "attention mineure" in stderr_seul


def test_fiche_web_run_inconnu_redirige_avec_motif(usine_web: SimpleNamespace) -> None:
    reponse = usine_web.client.get(
        "/usine/demo/executions/ffffffff-ffff-4fff-8fff-ffffffffffff", follow_redirects=False
    )

    assert reponse.status_code == 303
    assert reponse.headers["location"].startswith("/usine/demo/executions?erreur=")


def test_liste_web_slug_inconnu_redirige_vers_usine(usine_web: SimpleNamespace) -> None:
    reponse = usine_web.client.get("/usine/inexistant/executions", follow_redirects=False)

    assert reponse.status_code == 303
    assert reponse.headers["location"].startswith("/usine?erreur=")


def test_fiche_projet_contient_le_lien_executions(usine_web: SimpleNamespace) -> None:
    corps = usine_web.client.get("/usine/demo/journal").text

    assert '/usine/demo/executions"' in corps
    assert "Exécutions" in corps
