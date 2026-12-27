"""Jalon Lot 1 — arrêt effectif de l'exécution Goose (D53/ADR-053, audit P0-01).

Deux niveaux :

1. **exécuteur réel** (``ExeciteurGoose``) avec un **faux binaire Goose** en
   sous-processus réel (script Python lancé via un exécutable ``goose`` posé sur
   ``PATH`` — chemin Popen, ``start_new_session`` et ``killpg`` réels) : arrêt pendant
   la surveillance (thread), arbre de processus (descendant) terminé, processus
   récalcitrant (SIGTERM ignoré → SIGKILL), processus déjà terminé (no-op),
   aucun fichier écrit après le retour de l'arrêt ;
2. **activité** ``run_recipe`` annulée par Temporal : l'annulation déclenche
   ``arreter`` sur le handle publié, la terminaison est **confirmée** (thread
   d'exécution terminé, journal de fin forcée écrit) avant la propagation de
   l'annulation ; la course « annulation avant publication du handle » est couverte
   par le drapeau partagé.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from temporalio.exceptions import ApplicationError

from orchestrator.config import (
    FactorySettings,
    ProjetInscrit,
    Settings,
    StorageSettings,
    WorkflowGlobal,
)
from orchestrator.executors import goose as module_goose
from orchestrator.executors.contrat import NATURE_TECHNIQUE, ResultatExecution
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.positions import Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import CategorieJournal
from orchestrator.workflows import activites
from orchestrator.workflows.reconciliation import reinitialiser_reconciliation

SCRIPT_GOOSE = """\
import signal, subprocess, sys, time
from pathlib import Path

dossier = Path.cwd()
if {ignore_term!r}:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
descendant = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
(dossier / "descendant.pid").write_text(str(descendant.pid), encoding="utf-8")
(dossier / "pret").write_text("ok", encoding="utf-8")
time.sleep(120)
(dossier / "tardif").write_text("écrit après terminaison", encoding="utf-8")
"""

SCRIPT_RAPIDE = "import sys\nsys.exit(0)\n"


@pytest.fixture(autouse=True)
def _etat_reconciliation_neuf() -> Iterator[None]:
    reinitialiser_reconciliation()
    yield
    reinitialiser_reconciliation()


class _EspaceGoose(SimpleNamespace):
    stock: Path
    dossier: Path
    bin_dir: Path


def _installer_faux_goose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str
) -> _EspaceGoose:
    """Faux binaire ``goose`` sur ``PATH`` — invocation réelle par ``Popen``."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    script_path = tmp_path / "faux_goose.py"
    script_path.write_text(script, encoding="utf-8")
    executable = bin_dir / "goose"
    executable.write_text(
        "#!/bin/sh\nexec "
        f"{shlex.quote(sys.executable)} {shlex.quote(str(script_path))} \"$@\"\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(module_goose, "_version_goose", lambda: "goose 1.57.0")

    stock = tmp_path / "stock"
    bundle = stock / "recette-demo" / "v1"
    bundle.mkdir(parents=True)
    (bundle / "recipe.yaml").write_text("title: R\n", encoding="utf-8")
    dossier = tmp_path / "demo" / "states" / "analysis" / "f"
    dossier.mkdir(parents=True)
    return _EspaceGoose(stock=stock, dossier=dossier, bin_dir=bin_dir)


def _attendre_fichier(chemin: Path, delai_s: float = 10.0) -> None:
    limite = time.monotonic() + delai_s
    while time.monotonic() < limite:
        if chemin.exists():
            return
        time.sleep(0.02)
    raise AssertionError(f"fichier non créé à temps : {chemin.name}")


def _actif(pid: int) -> bool:
    """``True`` si le processus existe et n'est pas un zombie (sonde ``ps``)."""
    resultat = subprocess.run(  # noqa: S603 — sonde de test
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
    )
    stat = resultat.stdout.strip()
    return bool(stat) and not stat.startswith("Z")


def _attendre_disparition(pid: int, delai_s: float = 5.0) -> bool:
    limite = time.monotonic() + delai_s
    while time.monotonic() < limite:
        if not _actif(pid):
            return True
        time.sleep(0.05)
    return not _actif(pid)


def _lancer(
    executeur: module_goose.ExeciteurGoose,
    espace: _EspaceGoose,
    *,
    borne_s: int = 60,
    grace_s: int = 10,
) -> tuple[str, dict[str, int], list[dict[str, object]]]:
    metadonnees: list[dict[str, object]] = []
    handle = executeur.lancer(
        "recette-demo@v1",
        espace.dossier,
        {
            "racine_recettes": str(espace.stock),
            "borne_execution_s": str(borne_s),
            "grace_period_s": str(grace_s),
        },
        sur_metadonnees=metadonnees.append,
    )
    assert len(metadonnees) == 1  # D54 — métadonnées publiées dès le Popen
    pid = int(metadonnees[0]["pid"])  # type: ignore[arg-type]
    pgid = int(metadonnees[0]["pgid"])  # type: ignore[arg-type]
    assert pgid == os.getpgid(pid)  # start_new_session réel — groupe dédié
    return handle, {"pid": pid, "pgid": pgid}, metadonnees


# -- Exécuteur réel : arrêt effectif sur sous-processus réel -------------------------


def test_arret_pendant_surveillance_tue_le_groupe_et_ses_descendants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cœur de P0-01 : la surveillance est en cours (attente de ``wait``) quand
    l'arrêt est demandé — le groupe (leader + descendant) est réellement terminé
    avant le retour de la surveillance."""
    espace = _installer_faux_goose(tmp_path, monkeypatch, SCRIPT_GOOSE.format(ignore_term=False))
    executeur = module_goose.ExeciteurGoose()
    handle, pids, _ = _lancer(executeur, espace)
    _attendre_fichier(espace.dossier / "pret")
    descendant = int((espace.dossier / "descendant.pid").read_text(encoding="utf-8"))
    assert _actif(pids["pid"]) and _actif(descendant)

    resultats: dict[str, ResultatExecution] = {}

    def lire_resultat() -> None:
        resultats["r"] = executeur.surveiller(handle)

    fil = threading.Thread(target=lire_resultat)
    fil.start()
    time.sleep(0.2)  # la surveillance est bien dans l'attente du processus
    assert fil.is_alive()

    debut = time.monotonic()
    executeur.arreter(handle)
    fil.join(timeout=15)
    ecoule = time.monotonic() - debut

    assert not fil.is_alive()
    resultat = resultats["r"]
    assert not resultat.succes
    assert resultat.forcee is True  # §8.5/D25 — terminaison forcée
    assert resultat.nature == NATURE_TECHNIQUE
    assert "interruption par arrêt (§8.5)" in (resultat.motif or "")
    assert "SIGTERM au groupe" in (resultat.motif or "")
    assert ecoule < 10  # terminaison confirmée, pas d'attente de la borne (60 s)
    assert _attendre_disparition(pids["pid"])
    assert _attendre_disparition(descendant)  # arbre complet — §6.2/D25
    time.sleep(0.3)
    assert not (espace.dossier / "tardif").exists()  # rien après l'arrêt


def test_arret_recalcitrant_escalade_jusqu_a_sigkill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SIGTERM ignoré : la grâce est bornée, SIGKILL termine le groupe ; l'arrêt est
    idempotent et la résolution est forcée avec les crans dans le motif (D16)."""
    espace = _installer_faux_goose(tmp_path, monkeypatch, SCRIPT_GOOSE.format(ignore_term=True))
    executeur = module_goose.ExeciteurGoose()
    handle, pids, _ = _lancer(executeur, espace, grace_s=0)
    _attendre_fichier(espace.dossier / "pret")
    descendant = int((espace.dossier / "descendant.pid").read_text(encoding="utf-8"))

    executeur.arreter(handle)
    executeur.arreter(handle)  # idempotence — aucune seconde escalade (§8.5)

    assert _attendre_disparition(pids["pid"])
    assert _attendre_disparition(descendant)
    resultat = executeur.surveiller(handle)
    assert not resultat.succes and resultat.forcee is True
    assert "SIGKILL au groupe" in (resultat.motif or "")


def test_arreter_processus_deja_termine_est_un_noop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Processus terminé avant la demande : aucun signal, aucun arrêt consigné — la
    surveillance classe la terminaison naturelle (succès, code 0)."""
    espace = _installer_faux_goose(tmp_path, monkeypatch, SCRIPT_RAPIDE)
    executeur = module_goose.ExeciteurGoose()
    handle, pids, _ = _lancer(executeur, espace)
    assert _attendre_disparition(pids["pid"])  # sortie immédiate du faux Goose

    executeur.arreter(handle)  # sans effet — processus déjà terminé (D53)

    resultat = executeur.surveiller(handle)
    assert resultat.succes is True
    assert resultat.forcee is False


# -- Activité run_recipe : annulation → arrêt réel → confirmation avant propagation --


class _ExecuteurArret:
    """Exécuteur sans processus — surveillance bloquée jusqu'à l'arrêt effectif."""

    nom = "goose-arret"

    def __init__(self, delai_arret: float = 0.0) -> None:
        self.delai_arret = delai_arret
        self.lance = threading.Event()
        self.handle = "goose-test-1"
        self.arrets: list[str] = []
        self._termine = threading.Event()

    def lancer(
        self,
        reference: str,
        dossier_fonctionnalite: Path,
        parametres: dict[str, str],
        sur_metadonnees: object = None,
    ) -> str:
        del reference, dossier_fonctionnalite, parametres
        if callable(sur_metadonnees):
            sur_metadonnees({"pid": 111, "pgid": 222, "goose_version": "goose 1.57.0"})
        self.lance.set()
        return self.handle

    def surveiller(self, handle: str) -> ResultatExecution:
        del handle
        self._termine.wait(timeout=10)  # bloqué tant que l'arrêt n'est pas appliqué
        return ResultatExecution(
            succes=False,
            nature=NATURE_TECHNIQUE,
            motif="interruption par arrêt (§8.5) — SIGTERM au groupe — terminaison en 0.01 s",
            forcee=True,
        )

    def arreter(self, handle: str) -> None:
        self.arrets.append(handle)
        time.sleep(self.delai_arret)  # simule la durée réelle de l'escalade
        self._termine.set()

    def metadonnees(self, handle: str) -> dict[str, object]:
        del handle
        return {"pid": 111, "pgid": 222, "goose_version": "goose 1.57.0"}


class _ExecuteurLent(_ExecuteurArret):
    """``lancer`` bloqué jusqu'à libération — fenêtre « annulation avant handle »."""

    def __init__(self) -> None:
        super().__init__()
        self.dans_lancer = threading.Event()
        self.liberer = threading.Event()

    def lancer(
        self,
        reference: str,
        dossier_fonctionnalite: Path,
        parametres: dict[str, str],
        sur_metadonnees: object = None,
    ) -> str:
        self.dans_lancer.set()
        self.liberer.wait(timeout=10)  # le thread est encore dans l'amorçage
        return super().lancer(reference, dossier_fonctionnalite, parametres, sur_metadonnees)


@pytest.fixture()
def projet_activite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> SimpleNamespace:
    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    dossier = racine / "states" / "ready" / "f"
    dossier.mkdir()
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    stock = tmp_path / "stock"
    bundle = stock / "recette-demo" / "v1"
    bundle.mkdir(parents=True)
    (bundle / "recipe.yaml").write_text("title: R\n", encoding="utf-8")
    reglages = Settings(
        storage=StorageSettings(recipes_root=stock),
        factory=FactorySettings(
            workflow=WorkflowGlobal(recipes={Position.ANALYSIS: "recette-demo@v1"}),
            projets={"demo": ProjetInscrit(root=racine)},
        ),
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    monkeypatch.setattr(activites, "load_settings", lambda: reglages)
    return SimpleNamespace(racine=racine, stock=stock, reglages=reglages)


def _fin_execution(racine: Path) -> dict[str, object]:
    evenements = EcrivainJournal(racine).lire_evenements()
    (fin,) = [
        e.donnees
        for e in evenements
        if e.categorie is CategorieJournal.DEMARRAGE_FIN_EXECUTIONS
        and e.donnees.get("phase") == "fin"
    ]
    return fin


def _suivi(racine: Path) -> dict[str, object]:
    (seul,) = list((racine / ".orchestrator" / "runs").glob("*.json"))
    return json.loads(seul.read_text(encoding="utf-8"))


def test_annulation_activite_arrete_et_confirme_terminaison_avant_propagation(
    projet_activite: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D53 — l'annulation de l'activité déclenche l'escalade réelle (``arreter``),
    attend la fin du thread d'exécution (journal écrit) puis propage l'annulation ;
    la fin consignée est FORCÉE avec le motif d'escalade."""
    executeur = _ExecuteurArret(delai_arret=0.2)
    monkeypatch.setattr(activites, "EXECUTEUR", executeur)

    async def scenario() -> float:
        tache = asyncio.create_task(
            activites.run_recipe("demo", "f", Position.ANALYSIS.value)
        )
        for _ in range(500):
            if executeur.lance.is_set():
                break
            await asyncio.sleep(0.01)
        assert executeur.lance.is_set()
        await asyncio.sleep(0.05)  # le thread est entré dans la surveillance
        debut = time.monotonic()
        tache.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tache
        return time.monotonic() - debut

    ecoule = asyncio.run(scenario())

    assert executeur.arrets == ["goose-test-1"]  # l'arrêt réel a été demandé
    assert ecoule >= 0.15  # l'annulation n'est propagée qu'après la confirmation
    fin = _fin_execution(projet_activite.racine)
    assert fin["issue"] == "forcée"
    assert "interruption par arrêt (§8.5)" in str(fin["motif"])
    assert EcrivainJournal(projet_activite.racine).executions_sans_termine() == []
    suivi = _suivi(projet_activite.racine)
    assert suivi["type_terminaison"] == "forcée"
    assert suivi["pid"] == 111 and suivi["pgid"] == 222


def test_annulation_avant_publication_du_handle_est_rattrapee_par_le_thread(
    projet_activite: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Course D53 : l'annulation arrive pendant ``lancer`` (handle non publié) — le
    drapeau partagé fait appliquer l'escalade par le thread dès la publication du
    handle ; aucun processus orphelin, fin forcée consignée."""
    executeur = _ExecuteurLent()
    monkeypatch.setattr(activites, "EXECUTEUR", executeur)

    async def scenario() -> None:
        tache = asyncio.create_task(
            activites.run_recipe("demo", "f", Position.ANALYSIS.value)
        )
        for _ in range(500):
            if executeur.dans_lancer.is_set():
                break
            await asyncio.sleep(0.01)
        assert executeur.dans_lancer.is_set()
        tache.cancel()
        await asyncio.sleep(0.05)  # _demander_arret a posé le drapeau (handle absent)
        assert executeur.arrets == []
        executeur.liberer.set()
        with pytest.raises(asyncio.CancelledError):
            await tache

    asyncio.run(scenario())

    assert executeur.arrets == ["goose-test-1"]  # appliqué par le thread
    fin = _fin_execution(projet_activite.racine)
    assert fin["issue"] == "forcée"
    assert EcrivainJournal(projet_activite.racine).executions_sans_termine() == []
    assert _suivi(projet_activite.racine)["type_terminaison"] == "forcée"


def test_issue_forcee_quand_borne_depassee(
    projet_activite: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La borne de durée (C5) est aussi une terminaison forcée (D25) — jamais une
    fin anormale ordinaire."""

    class _ExecuteurBorne(_ExecuteurArret):
        def surveiller(self, handle: str) -> ResultatExecution:
            del handle
            return ResultatExecution(
                succes=False,
                nature=NATURE_TECHNIQUE,
                motif="borne de durée dépassée (1 s) — SIGTERM au groupe",
                forcee=True,
            )

    monkeypatch.setattr(activites, "EXECUTEUR", _ExecuteurBorne())

    with pytest.raises(ApplicationError) as excinfo:
        asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))

    assert "borne de durée dépassée" in str(excinfo.value)  # erreur technique rejouable
    assert not excinfo.value.non_retryable
    fin = _fin_execution(projet_activite.racine)
    assert fin["issue"] == "forcée"


def test_factice_arret_retourne_une_terminaison_forcee(tmp_path: Path) -> None:
    """Contrat §8.5 — un échec sur arrêt du factice est une terminaison forcée."""
    factice = activites.ExecuteurFactice()
    handle = factice.lancer(
        "recette-demo@v1", tmp_path, {}, sur_metadonnees=None
    )
    factice.arreter(handle)

    resultat = factice.surveiller(handle)

    assert not resultat.succes and resultat.forcee is True
    assert not (tmp_path / "livrable.md").exists()  # arrêté avant livraison
