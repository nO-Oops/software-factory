"""Jalon E10.7 — exécuteur réel (Goose CLI 1.57.0, porte G2 levée) et sélection
du moteur d'exécution (D38).

Tests unitaires déterministes — **aucun processus réel, aucun signal émis** : les
faux ``Popen``/``run``/``killpg`` couvrent la classification §8.1 des codes de
sortie (G2) et l'escalade SIGTERM → grace bornée → SIGKILL (§8.4/§8.5). L'invocation
réelle est couverte par le spike G2 (``docs/rapport-spike-g2.md``, six passages) ;
le moteur réel s'active par configuration (``factory.execution.moteur``, D38).
"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from orchestrator.config import (
    ExecutionReglages,
    FactorySettings,
    ProjetInscrit,
    Settings,
    StorageSettings,
    WorkflowGlobal,
)
from orchestrator.executors import goose as module_goose
from orchestrator.executors.contrat import (
    NATURE_FONCTIONNELLE,
    NATURE_TECHNIQUE,
    ErreurExecution,
    ResultatExecution,
)
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.features.publication import empreinte_manifeste
from orchestrator.workflows import activites

# -- Résolution de référence épinglée (D42/D29) ----------------------------------


def _stock_recettes(tmp_path: Path, contenu: str = "title: R\n") -> tuple[Path, Path]:
    """Stock atelier de Recipes (D46/ADR-046) — ``<bundle>/<libellé>/recipe.yaml``."""
    stock = tmp_path / "stock"
    bundle = stock / "recette-demo" / "v1"
    bundle.mkdir(parents=True)
    point = bundle / "recipe.yaml"
    point.write_text(contenu, encoding="utf-8")
    return stock, point


def test_resoudre_reference_valide(tmp_path: Path) -> None:
    stock, point = _stock_recettes(tmp_path)

    chemin, empreinte = module_goose.resoudre_reference("recette-demo@v1", stock)

    assert chemin == point
    # §9.2/D29 — empreinte du manifeste canonique du bundle (alignée sur la publication).
    assert empreinte == empreinte_manifeste(point.parent)[0]


def test_resoudre_reference_empreinte_verifiee(tmp_path: Path) -> None:
    stock, point = _stock_recettes(tmp_path)
    empreinte = empreinte_manifeste(point.parent)[0]

    chemin, _ = module_goose.resoudre_reference(f"recette-demo@v1#{empreinte}", stock)

    assert chemin == point


def test_resoudre_reference_empreinte_couvre_les_subrecipes(tmp_path: Path) -> None:
    """D29 — l'empreinte du manifeste couvre tout le bundle : modifier une Subrecipe
    fait diverger une référence épinglée."""
    stock, point = _stock_recettes(tmp_path)
    sous = point.parent / "sub_recipes" / "audit.yaml"
    sous.parent.mkdir(parents=True)
    sous.write_text("title: Audit\n", encoding="utf-8")
    empreinte = empreinte_manifeste(point.parent)[0]
    sous.write_text("title: Audit modifié\n", encoding="utf-8")

    with pytest.raises(ErreurExecution) as excinfo:
        module_goose.resoudre_reference(f"recette-demo@v1#{empreinte}", stock)

    assert excinfo.value.nature == NATURE_FONCTIONNELLE
    assert "épinglée" in excinfo.value.motif


def test_resoudre_reference_refuse_lien_symbolique_depuis_le_stock(tmp_path: Path) -> None:
    """§11.3/D46 — un ``recipe.yaml`` lié symboliquement hors du stock (partagé par
    tous les projets) est refusé : jamais suivi."""
    stock, _point = _stock_recettes(tmp_path)
    exterieur = tmp_path / "ailleurs.yaml"
    exterieur.write_text("title: Hors stock\n", encoding="utf-8")
    point = stock / "recette-demo" / "v1" / "recipe.yaml"
    point.unlink()
    point.symlink_to(exterieur)

    with pytest.raises(ErreurExecution) as excinfo:
        module_goose.resoudre_reference("recette-demo@v1", stock)

    assert excinfo.value.nature == NATURE_FONCTIONNELLE
    assert "lien symbolique" in excinfo.value.motif
    assert str(exterieur) not in excinfo.value.motif  # E8.1 — jamais de chemin


def test_resoudre_reference_refuse_lien_symbolique_dans_le_bundle(tmp_path: Path) -> None:
    """§11.3 — un élément lié symboliquement (Subrecipe) dans le bundle est refusé."""
    stock, point = _stock_recettes(tmp_path)
    exterieur = tmp_path / "ailleurs.yaml"
    exterieur.write_text("title: Hors stock\n", encoding="utf-8")
    (point.parent / "sub_recipes").mkdir()
    (point.parent / "sub_recipes" / "audit.yaml").symlink_to(exterieur)

    with pytest.raises(ErreurExecution) as excinfo:
        module_goose.resoudre_reference("recette-demo@v1", stock)

    assert excinfo.value.nature == NATURE_FONCTIONNELLE
    assert "lien symbolique" in excinfo.value.motif


def test_resoudre_reference_empreinte_divergente(tmp_path: Path) -> None:
    stock, _ = _stock_recettes(tmp_path)

    with pytest.raises(ErreurExecution) as excinfo:
        module_goose.resoudre_reference("recette-demo@v1#" + "0" * 64, stock)

    # Déterministe — le rejeu ne répare pas une référence épinglée violée (D29).
    assert excinfo.value.nature == NATURE_FONCTIONNELLE
    assert "épinglée" in excinfo.value.motif


@pytest.mark.parametrize(
    "reference", ["sans-arobase", "Espace Bundle@v1", "recette-demo@", "@v1"]
)
def test_resoudre_reference_invalide_d42(tmp_path: Path, reference: str) -> None:
    stock, _ = _stock_recettes(tmp_path)

    with pytest.raises(ErreurExecution) as excinfo:
        module_goose.resoudre_reference(reference, stock)

    assert excinfo.value.nature == NATURE_FONCTIONNELLE


def test_resoudre_reference_introuvable(tmp_path: Path) -> None:
    stock, _ = _stock_recettes(tmp_path)

    with pytest.raises(ErreurExecution):
        module_goose.resoudre_reference("absente@v1", stock)


# -- Plancher de version (D38 pt 1) ------------------------------------------------


def test_verifier_plancher_version_inferieure() -> None:
    with pytest.raises(ErreurExecution) as excinfo:
        module_goose._verifier_plancher("goose 1.56.0")

    # Montée de version = événement gouverné — intervention humaine, pas un rejeu.
    assert excinfo.value.nature == NATURE_FONCTIONNELLE


@pytest.mark.parametrize("version", ["goose 1.57.0", "goose 2.0.0", None, "inconnu"])
def test_verifier_plancher_version_acceptee(version: str | None) -> None:
    module_goose._verifier_plancher(version)  # aucune exception levée


def test_lancer_goose_injoignable_prerequis_explicite(
    tmp_path: Path, monkeypatch
) -> None:
    # O5 tranché le 23 décembre 2026 (décision propriétaire) : Goose est un prérequis
    # externe — son absence est signalée explicitement, pas laissée au Popen.
    stock, _ = _stock_recettes(tmp_path)

    def faux_run(*a: Any, **k: Any) -> Any:
        raise FileNotFoundError(2, "No such file or directory: 'goose'")

    monkeypatch.setattr(module_goose.subprocess, "run", faux_run)
    executeur = module_goose.ExeciteurGoose()

    with pytest.raises(ErreurExecution) as excinfo:
        _lancer(executeur, stock)

    assert "prérequis externe" in excinfo.value.motif
    assert excinfo.value.nature == NATURE_TECHNIQUE


# -- Environnement Goose factice — aucun processus réel, aucun signal émis ---------


class _EtatProcessus:
    """État d'un processus factice — détermination complète (G2 : codes observés)."""

    def __init__(self, code_final: int | None = 0) -> None:
        self.code_final = code_final  # None → ne se termine jamais seul (borne §8.3)
        self.mort = False
        self.rc: int | None = None
        self.ignores_term = False  # force le chemin SIGKILL (§8.4)
        self.inassimilable = False  # « vivant après SIGKILL » — arbitrage (§8.5)

    def attendre(self, timeout: float | None = None) -> int:
        if self.mort:
            return self.rc if self.rc is not None else -9
        if self.code_final is not None:
            self.mort = True
            self.rc = self.code_final
            return self.code_final
        raise subprocess.TimeoutExpired(cmd="goose", timeout=timeout)

    def tuer(self, sig: int) -> None:
        if self.inassimilable:
            return  # inassimilable — chemin d'arbitrage propriétaire (§8.5)
        if sig == signal.SIGTERM and self.ignores_term:
            return  # TERM ignoré — escalade vers SIGKILL (§8.4)
        self.mort = True
        self.rc = -sig


class _FauxProcessus:
    pid = 4242

    def __init__(self, etat: _EtatProcessus) -> None:
        self._etat = etat

    def wait(self, timeout: float | None = None) -> int:
        return self._etat.attendre(timeout)

    def poll(self) -> int | None:
        """Code de retour si le processus factice est déjà terminé (D53)."""
        return self._etat.rc if self._etat.mort else None


def _installer_environnement(
    monkeypatch: pytest.MonkeyPatch,
    etat: _EtatProcessus,
    stderr: str = "",
    version: str = "goose 1.57.0",
) -> list[tuple[int, int]]:
    """Faux environnement Goose — ``Popen``/``run``/``killpg``/``getpgid`` remplacés ;
    aucun processus réel, aucun signal émis (les crans sont enregistrés)."""
    signaux: list[tuple[int, int]] = []

    def faux_popen(commande: list[str], **kwargs: Any) -> _FauxProcessus:
        descriptor = kwargs.get("stderr")  # écrit avant la fermeture par ``lancer``
        if stderr and isinstance(descriptor, int):
            os.write(descriptor, stderr.encode("utf-8"))
        return _FauxProcessus(etat)

    def faux_killpg(pgid: int, sig: int) -> None:
        signaux.append((pgid, sig))
        etat.tuer(sig)

    monkeypatch.setattr(module_goose.subprocess, "Popen", faux_popen)
    monkeypatch.setattr(
        module_goose.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=version),
    )
    monkeypatch.setattr(module_goose.os, "killpg", faux_killpg)
    monkeypatch.setattr(module_goose.os, "getpgid", lambda pid: 4242)
    return signaux


def _lancer(executeur: module_goose.ExeciteurGoose, stock: Path, **sur: str) -> str:
    parametres = {"racine_recettes": str(stock), **sur}
    # Dossier fonctionnel — simple cwd du Popen (mocker dans les tests) ; D46 : le
    # stock atelier est découplé de tout projet.
    dossier = stock.parent / "demo" / "states" / "analysis" / "f"
    return executeur.lancer("recette-demo@v1", dossier, parametres)


# -- Classification §8.1 des issues (codes de sortie G2) ---------------------------


def test_surveiller_succes_et_metadonnees(tmp_path: Path, monkeypatch) -> None:
    stock, _ = _stock_recettes(tmp_path)
    etat = _EtatProcessus(code_final=0)
    signaux = _installer_environnement(monkeypatch, etat)
    executeur = module_goose.ExeciteurGoose()

    handle = _lancer(executeur, stock)
    # §8.2 — métadonnées de suivi technique (pid, pgid, version Goose — D38 pt 1).
    assert executeur.metadonnees(handle) == {
        "pid": 4242, "pgid": 4242, "goose_version": "goose 1.57.0"}

    resultat = executeur.surveiller(handle)

    assert resultat == ResultatExecution(succes=True)
    assert signaux == []  # terminaison naturelle — aucune escalade (§8.4)


@pytest.mark.parametrize(
    "code_final, stderr_attendu, nature",
    [
        # Erreur d'usage CLI (G2, quatrième passage) — déterministe : §8.4 blocked.
        (2, "error: '--recipe' cannot be used with '--text'", NATURE_FONCTIONNELLE),
        # Configuration de Recipe invalide (G2, premier/deuxième passage) — idem.
        (1, "Error: Invalid recipe: parameters[0]: missing field `key`",
         NATURE_FONCTIONNELLE),
        # Fournisseur/réseau (transitoire) — erreur technique, rejeu dans l'étape.
        (1, "Error: provider unreachable (connection refused)", NATURE_TECHNIQUE),
        # Interrompu par un signal — §8.1 « interruption », rejeu dans l'étape.
        (-15, "Error: fournisseur indisponible", NATURE_TECHNIQUE),
    ],
)
def test_surveiller_classification_81(
    tmp_path: Path, monkeypatch, code_final: int, stderr_attendu: str, nature: str
) -> None:
    stock, _ = _stock_recettes(tmp_path)
    etat = _EtatProcessus(code_final=code_final)
    _installer_environnement(monkeypatch, etat, stderr_attendu)
    executeur = module_goose.ExeciteurGoose()

    resultat = executeur.surveiller(_lancer(executeur, stock))

    assert not resultat.succes
    assert resultat.nature == nature


def test_surveiller_borne_depassee_escalade_complete(
    tmp_path: Path, monkeypatch
) -> None:
    """§8.3/§8.4 — exécution sans terme : erreur technique + escalade complète
    SIGTERM → grace bornée (0 s ici) → SIGKILL, crans tracés dans le motif (D16)."""
    stock, _ = _stock_recettes(tmp_path)
    etat = _EtatProcessus(code_final=None)  # ne se termine jamais seul
    etat.ignores_term = True  # TERM ignoré — chemin SIGKILL forcé
    signaux = _installer_environnement(monkeypatch, etat)
    executeur = module_goose.ExeciteurGoose()

    resultat = executeur.surveiller(
        _lancer(executeur, stock, borne_execution_s="1", grace_period_s="0")
    )

    assert not resultat.succes and resultat.nature == NATURE_TECHNIQUE
    assert "borne de durée dépassée" in (resultat.motif or "")
    assert signaux == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    assert "SIGKILL" in (resultat.motif or "")


def test_arreter_escalade_gracieuse_puis_surveiller(
    tmp_path: Path, monkeypatch
) -> None:
    """§8.4/§8.5 — arrêt depuis l'interface : SIGTERM au groupe (gracieux, G2 mesuré
    en 0,02 s), idempotence ; la résolution ultérieure est une interruption technique."""
    stock, _ = _stock_recettes(tmp_path)
    etat = _EtatProcessus(code_final=None)  # ne se termine pas seul — TERM le tue
    signaux = _installer_environnement(monkeypatch, etat)
    executeur = module_goose.ExeciteurGoose()

    handle = _lancer(executeur, stock)
    executeur.arreter(handle)
    executeur.arreter(handle)  # idempotence (§8.5)

    assert signaux == [(4242, signal.SIGTERM)]
    resultat = executeur.surveiller(handle)
    assert not resultat.succes and resultat.nature == NATURE_TECHNIQUE
    assert "interruption par arrêt (§8.5)" in (resultat.motif or "")
    assert "SIGTERM au groupe" in (resultat.motif or "")


def test_escalade_vivant_apres_sigkill_arbitrage(tmp_path: Path, monkeypatch) -> None:
    stock, _ = _stock_recettes(tmp_path)
    etat = _EtatProcessus(code_final=None)
    etat.inassimilable = True  # vivant après SIGKILL — arbitrage propriétaire (§8.5)
    signaux = _installer_environnement(monkeypatch, etat)
    executeur = module_goose.ExeciteurGoose()

    handle = _lancer(executeur, stock, grace_period_s="0")
    executeur.arreter(handle)

    assert signaux == [(4242, signal.SIGTERM), (4242, signal.SIGKILL)]
    resultat = executeur.surveiller(handle)
    assert "arbitrage propriétaire requis" in (resultat.motif or "")


def test_surveiller_handle_inconnu() -> None:
    resultat = module_goose.ExeciteurGoose().surveiller("goose-inexistant")

    assert not resultat.succes and resultat.nature == NATURE_TECHNIQUE


def test_arreter_handle_inconnu_est_un_noop() -> None:
    module_goose.ExeciteurGoose().arreter("goose-inexistant")  # aucune exception


def test_lancer_sans_racine_recettes() -> None:
    executeur = module_goose.ExeciteurGoose()

    with pytest.raises(ErreurExecution) as excinfo:
        executeur.lancer("recette-demo@v1", Path("/tmp/x"), {})

    assert excinfo.value.nature == NATURE_FONCTIONNELLE


def test_lancer_version_inferieure_plancher(tmp_path: Path, monkeypatch) -> None:
    stock, _ = _stock_recettes(tmp_path)
    etat = _EtatProcessus()
    _installer_environnement(monkeypatch, etat, version="goose 1.50.0")
    executeur = module_goose.ExeciteurGoose()

    with pytest.raises(ErreurExecution) as excinfo:  # D38 pt 1 — plancher vérifié
        _lancer(executeur, stock)

    assert excinfo.value.nature == NATURE_FONCTIONNELLE


# -- Sélection du moteur (D38) et câblage de l'activité RunRecipe ------------------


def test_executeur_en_service_selection_par_configuration() -> None:
    assert activites._executeur_en_service(FactorySettings()) is activites.EXECUTEUR
    reglages = FactorySettings(execution=ExecutionReglages(moteur="goose"))
    assert activites._executeur_en_service(reglages) is activites.EXECUTEUR_GOOSE


def test_moteur_config_valide() -> None:
    assert ExecutionReglages().moteur == "factice"  # D38 — Tier 1 CI par défaut
    with pytest.raises(ValidationError):
        ExecutionReglages(moteur="piège")  # D7 — ensemble clos, clé inconnue refusée


@pytest.fixture()
def projet_goose(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    dossier = racine / "states" / "ready" / "f"
    dossier.mkdir()
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    stock = tmp_path / "stock-recettes"  # D46 — stock atelier de Recipes (hermétique)
    bundle = stock / "recette-demo" / "v1"
    bundle.mkdir(parents=True)
    (bundle / "recipe.yaml").write_text("title: R\n", encoding="utf-8")
    reglages = Settings(
        storage=StorageSettings(recipes_root=stock),
        factory=FactorySettings(
            workflow=WorkflowGlobal(recipes={Position.ANALYSIS: "recette-demo@v1"}),
            execution=ExecutionReglages(moteur="goose"),
            projets={"demo": ProjetInscrit(root=racine)},
        ),
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    monkeypatch.setattr(activites, "load_settings", lambda: reglages)
    return SimpleNamespace(racine=racine, stock=stock)


class _EspionGoose:
    """Exécuteur espion — enregistre les paramètres et fournit des métadonnées §8.2."""

    nom = "goose-espion"

    def __init__(self) -> None:
        self.parametres_recus: dict[str, str] = {}
        self.reference_recue: str | None = None

    def lancer(
        self,
        reference: str,
        dossier_fonctionnalite: Path,
        parametres: dict[str, str],
        sur_metadonnees: Any = None,
    ) -> str:
        del sur_metadonnees  # espion sans processus : pas de callback de métadonnées (D54)
        self.reference_recue = reference
        self.parametres_recus = dict(parametres)
        return "goose-espion-1"

    def surveiller(self, handle: str) -> ResultatExecution:
        return ResultatExecution(succes=True)

    def metadonnees(self, handle: str) -> dict[str, Any]:
        return {"pid": 111, "pgid": 222, "goose_version": "goose 9.9.9"}


def test_run_recipe_selectionne_goose_et_epigne_metadonnees(
    projet_goose: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    espace = projet_goose
    racine = espace.racine
    espion = _EspionGoose()
    monkeypatch.setattr(activites, "EXECUTEUR_GOOSE", espion)

    resultat = asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))

    assert resultat["succes"] is True
    assert espion.reference_recue == "recette-demo@v1"
    # Paramètres épinglés — stock atelier (D46) + bornes C5 à la source du lanceur.
    assert espion.parametres_recus["racine_recettes"] == str(espace.stock)
    assert espion.parametres_recus["borne_execution_s"] == "7200"
    assert espion.parametres_recus["grace_period_s"] == "60"
    # runs/<run-id>.json — pid/pgid/version épinglés (§8.2/D38).
    (seul,) = list((racine / ".orchestrator" / "runs").glob("*.json"))
    contenu = json.loads(seul.read_text(encoding="utf-8"))
    assert contenu["pid"] == 111 and contenu["pgid"] == 222
    assert contenu["goose_version"] == "goose 9.9.9"
    assert contenu["executer"] == "goose-espion"
    # D50/ADR-050 — contexte épinglé retourné au workflow et persisté dans le run.
    contexte = resultat["contexte"]
    assert contexte["etape"] == "analysis"
    assert contexte["recipe_reference"] == "recette-demo@v1"
    assert (
        contexte["empreinte_recipe"]
        == empreinte_manifeste(espace.stock / "recette-demo" / "v1")[0]
    )
    assert contexte["mode"] == "humain"  # matrice §7.2 — analysis par défaut
    assert contexte["criteres_source"] == "squelette"
    assert contexte["controles"] == ["livrable_present"]
    assert len(contexte["appreciations"]) == 2  # dimensions du squelette analysis
    assert contenu["contexte_validation"]["recipe_reference"] == "recette-demo@v1"
    assert contenu["contexte_validation"]["empreinte_recipe"] == contexte["empreinte_recipe"]


def test_run_recipe_empreinte_best_effort_sans_stock(
    projet_goose: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D50 — référence non résoluble au stock : l'empreinte est None (best effort)
    et le classement de l'échec d'amorçage reste celui de l'exécuteur."""
    espace = projet_goose
    reglages = Settings(
        storage=StorageSettings(recipes_root=espace.stock),
        factory=FactorySettings(
            workflow=WorkflowGlobal(recipes={Position.ANALYSIS: "absente@v1"}),
            execution=ExecutionReglages(moteur="goose"),
            projets={"demo": ProjetInscrit(root=espace.racine)},
        ),
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "load_settings", lambda: reglages)
    monkeypatch.setattr(activites, "EXECUTEUR_GOOSE", _EspionGoose())

    resultat = asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))

    assert resultat["succes"] is True
    assert resultat["contexte"]["recipe_reference"] == "absente@v1"
    assert resultat["contexte"]["empreinte_recipe"] is None


def test_run_recipe_erreur_amorcage_fonctionnelle(
    projet_goose: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _EspionEnErreur(_EspionGoose):
        def lancer(
            self,
            reference: str,
            dossier_fonctionnalite: Path,
            parametres: dict[str, str],
            sur_metadonnees: Any = None,
        ) -> str:
            del sur_metadonnees
            raise ErreurExecution("Recipe introuvable (D46)", NATURE_FONCTIONNELLE)

    monkeypatch.setattr(activites, "EXECUTEUR_GOOSE", _EspionEnErreur())

    resultat = asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))

    # Échec d'amorçage déterministe — acheminement §8.4 (blocked), pas un rejeu.
    assert resultat["succes"] is False
    assert resultat["nature"] == NATURE_FONCTIONNELLE
    assert "Recipe introuvable" in resultat["motif"]


def test_run_recipe_relit_la_configuration_effective_en_fin_de_recipe(
    projet_goose: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P0-04/D56 — ``etapes_activees`` du résultat est relu **à la fin** de la Recipe
    (§3.5/D20) : une étape désactivée pendant l'exécution y figure absente, tandis que
    le contexte épinglé du lancement (D50) reste inchangé."""
    espace = projet_goose
    racine = espace.racine
    reglages = Settings(
        storage=StorageSettings(recipes_root=espace.stock),
        factory=FactorySettings(
            workflow=WorkflowGlobal(recipes={Position.ANALYSIS: "recette-demo@v1"}),
            execution=ExecutionReglages(moteur="goose"),
            projets={"demo": ProjetInscrit(root=racine)},
        ),
    )
    factory_fin = FactorySettings(
        workflow=WorkflowGlobal(
            enabled_steps=[
                etape for etape in ETAPES_EXECUTION if etape is not Position.ANALYSIS
            ],
            recipes={Position.ANALYSIS: "recette-demo@v1"},
        ),
        execution=ExecutionReglages(moteur="goose"),
        projets={"demo": ProjetInscrit(root=racine)},
    )
    etat: dict[str, Any] = {"factory": reglages.factory}

    class _EspionQuiDesactive(_EspionGoose):
        def surveiller(self, handle: str) -> ResultatExecution:
            etat["factory"] = factory_fin  # configuration changée pendant la Recipe
            return super().surveiller(handle)

    monkeypatch.setattr(activites, "_reglages_factory", lambda: etat["factory"])
    monkeypatch.setattr(activites, "load_settings", lambda: reglages)
    monkeypatch.setattr(activites, "EXECUTEUR_GOOSE", _EspionQuiDesactive())

    resultat = asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))

    assert "analysis" not in resultat["etapes_activees"]
    assert "development" in resultat["etapes_activees"]
    # Contexte épinglé au lancement (D50) inchangé par la relecture de fin de Recipe.
    assert resultat["contexte"]["etape"] == "analysis"
    assert resultat["contexte"]["mode"] == "humain"
