"""Jalon Lot 1 — réconciliation des orphelins au démarrage (D54/ADR-054, audit P0-02).

Tests Tier 1 déterministes : l'inspection du système de processus est **injectée**
(``InspecteurProcessus``) — aucun signal OS réel n'est émis ici ; l'escalade réelle
sur un groupe de processus est couverte par ``test_arret_effectif.py``.

Séquence couverte (§8.5/D25, D43 pt 6) : lecture stricte du journal, lecture validée
de ``runs/<run-id>.json``, garde horodatage + cohérence ``pid``/``pgid``, et les
quatre décisions — clôture sans signal, neutralisation par escalade complète,
PID réutilisé (aucun signal), blocage sûr (constat D31 ``reconciliation:<run-id>``,
``ReconciliationBloqueeError``).
"""

from __future__ import annotations

import asyncio
import json
import signal
import subprocess
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError

from orchestrator.config import (
    FactorySettings,
    ModeValidation,
    ProjetInscrit,
    Settings,
    StorageSettings,
    WorkflowGlobal,
    WorkflowResolu,
)
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.positions import ETAPES_EXECUTION, Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import TypeFinExecution
from orchestrator.scanner.balayage import (
    PREFIXE_CONSTAT_RECONCILIATION,
    balayer_projet,
)
from orchestrator.workflows import activites
from orchestrator.workflows import reconciliation as module_reconciliation
from orchestrator.workflows import worker as module_worker
from orchestrator.workflows.reconciliation import (
    ErreurInspectionProcessus,
    InspecteurProcessus,
    ProcessusVivant,
    RapportReconciliation,
    ReconciliationBloqueeError,
    assurer_reconcilie,
    reconcilier_projets,
    reconcilier_racine,
    reinitialiser_reconciliation,
)
from orchestrator.workflows.taches import ExecutionTask, ecrire_suivi_run

RUN = "run-orphelin"


@pytest.fixture(autouse=True)
def _etat_reconciliation_neuf() -> Iterator[None]:
    """État mémoïsé par processus — remis à zéro autour de chaque test."""
    reinitialiser_reconciliation()
    yield
    reinitialiser_reconciliation()


def _projet(tmp_path: Path, nom: str = "demo") -> Path:
    racine = tmp_path / nom
    for position in Position:  # les douze répertoires de position (§9.1)
        (racine / "states" / str(position)).mkdir(parents=True)
    return racine


def _iso(decalage_s: float = 0.0) -> str:
    instant = datetime.now(UTC) + timedelta(seconds=decalage_s)
    return instant.isoformat(timespec="seconds").replace("+00:00", "Z")


def _tache(
    run_id: str = RUN,
    *,
    pid: int | None = 100,
    pgid: int | None = 100,
    executer: str = "goose",
    debut: str | None = None,
    fonctionnalite: str = "f",
) -> ExecutionTask:
    return ExecutionTask(
        run_id=run_id,
        projet="demo",
        fonctionnalite=fonctionnalite,
        etape=Position.ANALYSIS,
        recipe_reference="recette-demo@v1",
        criteres=["c"],
        mode=ModeValidation.HUMAIN,
        executer=executer,
        pid=pid,
        pgid=pgid,
        debut=debut if debut is not None else _iso(),
    )


def _demarrer(
    racine: Path,
    run_id: str = RUN,
    *,
    fonctionnalite: str = "f",
    tache: ExecutionTask | None = None,
) -> EcrivainJournal:
    ecrivain = EcrivainJournal(racine)
    ecrivain.consigner_demarrage_execution(run_id, fonctionnalite=fonctionnalite)
    if tache is not None:
        ecrire_suivi_run(racine, tache)
    return ecrivain


class _InspecteurFaux:
    """Primitives OS simulées — enregistre les signaux, jamais réels."""

    def __init__(
        self,
        processus: list[ProcessusVivant] | None = None,
        *,
        ignore_term: bool = False,
        inassimilable: bool = False,
        pannes: list[Exception | None] | None = None,
    ) -> None:
        self.processus = list(processus or [])
        self.signaux: list[tuple[int, int]] = []
        self.appels_lister = 0
        self._instant = 0.0
        self._ignore_term = ignore_term
        self._inassimilable = inassimilable
        # P0-R1 : file d'exceptions levées par ``lister`` (``None`` = appel réussi) —
        # simule une inspection du système de processus impossible.
        self._pannes = list(pannes or [])

    def lister(self) -> list[ProcessusVivant]:
        self.appels_lister += 1
        if self._pannes:
            panne = self._pannes.pop(0)
            if panne is not None:
                raise panne
        return list(self.processus)

    def signaler(self, pgid: int, sig: int) -> None:
        self.signaux.append((pgid, sig))
        if self._inassimilable:
            return
        if sig == signal.SIGTERM and self._ignore_term:
            return
        self.processus = [p for p in self.processus if p.pgid != pgid]

    def dormir(self, _delai: float) -> None:
        self._instant += 1.0  # temps simulé — la boucle de sondage reste instantanée

    def horloge(self) -> float:
        return self._instant

    def inspecteur(self) -> InspecteurProcessus:
        return InspecteurProcessus(
            lister=self.lister,
            signaler=self.signaler,
            dormir=self.dormir,
            horloge=self.horloge,
        )


def _leader(pid: int = 100, pgid: int = 100, decalage_s: float = 0.0) -> ProcessusVivant:
    instant = datetime.now(UTC) + timedelta(seconds=decalage_s)
    return ProcessusVivant(
        pid=pid, pgid=pgid, debut_epoch=instant.timestamp(), commande="goose run"
    )


def _fins(racine: Path) -> list[dict[str, Any]]:
    return [
        e.donnees
        for e in EcrivainJournal(racine).lire_evenements()
        if "phase" in e.donnees and e.donnees["phase"] == "fin"
    ]


def _dernier_constat(racine: Path, cle: str) -> dict[str, Any] | None:
    dernier: dict[str, Any] | None = None
    for e in EcrivainJournal(racine).lire_evenements():
        constat = e.donnees.get("constat")
        if isinstance(constat, dict) and constat.get("cle") == cle:
            dernier = constat
    return dernier


# -- Décisions — clôture sans signal, neutralisation, PID réutilisé, blocage sûr -----


def test_groupe_absent_cloture_technique_sans_signal(tmp_path: Path) -> None:
    """Processus déjà terminé (crash après création) : clôture ANORMALE, aucun signal
    OS, journal d'abord (D25) et suivi technique mis à jour."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache())
    faux = _InspecteurFaux([])  # groupe vide — processus mort

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport == RapportReconciliation(cloturees=(RUN,))
    assert not rapport.bloque
    assert faux.signaux == []
    (fin,) = _fins(racine)
    assert fin["run_id"] == RUN and fin["issue"] == TypeFinExecution.ANORMALE.value
    assert "processus déjà terminé" in fin["resolution"]
    assert EcrivainJournal(racine).executions_sans_termine() == []
    suivi = json.loads(
        (racine / ".orchestrator" / "runs" / f"{RUN}.json").read_text(encoding="utf-8")
    )
    assert suivi["type_terminaison"] == TypeFinExecution.ANORMALE.value
    assert suivi["fin"] is not None


def test_leader_verifie_escalade_et_cloture_forcee(tmp_path: Path) -> None:
    """Leader vivant dans la fenêtre d'identité : escalade complète (SIGTERM), groupe
    confirmé vide, clôture FORCÉE avec crans consignés (§8.5)."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache(pid=100, pgid=100))
    faux = _InspecteurFaux([_leader(100, 100)])

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport == RapportReconciliation(neutralisees=(RUN,))
    assert faux.signaux == [(100, signal.SIGTERM)]
    (fin,) = _fins(racine)
    assert fin["issue"] == TypeFinExecution.FORCEE.value
    assert "neutralisation par escalade complète" in fin["resolution"]
    assert "SIGTERM au groupe" in fin["escalade"]
    assert fin["pid"] == 100 and fin["pgid"] == 100
    assert EcrivainJournal(racine).executions_sans_termine() == []


def test_recalcitrant_sigkill_et_cloture_forcee(tmp_path: Path) -> None:
    """SIGTERM ignoré : grâce bornée puis SIGKILL — crans complets dans la clôture."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache(pid=100, pgid=100))
    faux = _InspecteurFaux([_leader(100, 100)], ignore_term=True)

    rapport = reconcilier_racine(
        racine, slug="demo", grace_period_s=3, inspecteur=faux.inspecteur()
    )

    assert rapport.neutralisees == (RUN,)
    assert faux.signaux == [(100, signal.SIGTERM), (100, signal.SIGKILL)]
    (fin,) = _fins(racine)
    assert fin["issue"] == TypeFinExecution.FORCEE.value
    assert "SIGKILL au groupe" in fin["escalade"]


def test_descendants_orphelins_sans_leader_neutralises(tmp_path: Path) -> None:
    """Leader disparu mais descendants du groupe vivants : le groupe est neutralisé
    intégralement (arbre complet, Subrecipes comprises — §6.2/D25)."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache(pid=100, pgid=100))
    descendant = ProcessusVivant(
        pid=101, pgid=100, debut_epoch=_leader().debut_epoch, commande="goose subrecipe"
    )
    faux = _InspecteurFaux([descendant])

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport.neutralisees == (RUN,)
    assert faux.signaux == [(100, signal.SIGTERM)]
    (fin,) = _fins(racine)
    assert fin["resolution"].startswith("descendants orphelins du groupe")
    assert fin["issue"] == TypeFinExecution.FORCEE.value


def test_pid_reutilise_aucun_signal_constat_et_cloture(tmp_path: Path) -> None:
    """PID présent hors de la fenêtre d'identité (±120 s) : processus sans rapport —
    aucun signal OS n'est émis, clôture technique + mention « PID réutilisé »."""
    racine = _projet(tmp_path)
    debut = _iso()
    _demarrer(racine, tache=_tache(pid=100, pgid=100, debut=debut))
    faux = _InspecteurFaux([_leader(100, 100, decalage_s=-600)])  # démarré bien avant

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport.cloturees == (RUN,)
    assert faux.signaux == []
    (fin,) = _fins(racine)
    assert "PID réutilisé" in fin["resolution"]
    assert fin["issue"] == TypeFinExecution.ANORMALE.value


def test_escalade_insuffisante_bloque_sur(tmp_path: Path) -> None:
    """Vivant après SIGKILL : arbitrage propriétaire requis → blocage sûr (constat
    D31 ``reconciliation:<run-id>``, run laissé ouvert, aucune exécution nouvelle)."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache(pid=100, pgid=100))
    faux = _InspecteurFaux([_leader(100, 100)], inassimilable=True)

    rapport = reconcilier_racine(
        racine, slug="demo", grace_period_s=1, inspecteur=faux.inspecteur()
    )

    assert rapport.bloque and rapport.en_attente == (RUN,)
    assert faux.signaux == [(100, signal.SIGTERM), (100, signal.SIGKILL)]
    cle = f"{PREFIXE_CONSTAT_RECONCILIATION}{RUN}"
    assert rapport.constats == (cle,)
    assert _dernier_constat(racine, cle) == {"cle": cle, "resolu": False}
    assert EcrivainJournal(racine).executions_sans_termine() == [RUN]
    assert _fins(racine) == []  # aucun événement de fin — run laissé ouvert


@pytest.mark.parametrize(
    ("pid", "pgid"),
    [(None, None), (100, None), (None, 100)],
)
def test_pid_pgid_absents_blocage_sur(
    tmp_path: Path, pid: int | None, pgid: int | None
) -> None:
    """Métadonnées de processus absentes : identité non établie → blocage sûr, aucun
    signal, constat persistant."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache(pid=pid, pgid=pgid))
    faux = _InspecteurFaux([_leader()])

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport.en_attente == (RUN,)
    assert faux.signaux == []
    cle = f"{PREFIXE_CONSTAT_RECONCILIATION}{RUN}"
    assert EcrivainJournal(racine).constats_ouverts() == [cle]
    assert _fins(racine) == []


def test_runs_json_absent_bloque_sur(tmp_path: Path) -> None:
    """Crash entre le démarrage journalisé et la persistance du suivi : identité non
    établie → blocage sûr, aucun signal arbitraire."""
    racine = _projet(tmp_path)
    _demarrer(racine)  # démarrage sans runs/<run-id>.json
    faux = _InspecteurFaux([_leader()])

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport.bloque
    assert faux.signaux == []
    assert faux.appels_lister == 0  # aucune inspection — aucune cible à signaler
    cle = f"{PREFIXE_CONSTAT_RECONCILIATION}{RUN}"
    assert _dernier_constat(racine, cle) is not None
    evenements = EcrivainJournal(racine).lire_evenements()
    (constat,) = [e for e in evenements if e.donnees.get("constat")]
    assert constat.donnees["motif"].startswith("fichier runs/<run-id>.json absent")


def test_runs_json_illisible_bloque_sur(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _demarrer(racine)
    runs = racine / ".orchestrator" / "runs"
    runs.mkdir(parents=True)
    (runs / f"{RUN}.json").write_text("{pas du json", encoding="utf-8")
    faux = _InspecteurFaux([_leader()])

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport.en_attente == (RUN,)
    assert faux.signaux == []


def test_runs_json_symlink_bloque_sur(tmp_path: Path) -> None:
    """§11.3 — un suivi lié symboliquement n'est jamais lu : blocage sûr."""
    racine = _projet(tmp_path)
    _demarrer(racine)
    runs = racine / ".orchestrator" / "runs"
    runs.mkdir(parents=True)
    ailleurs = tmp_path / "ailleurs.json"
    ailleurs.write_text(_tache().vers_runs_json(), encoding="utf-8")
    (runs / f"{RUN}.json").symlink_to(ailleurs)
    faux = _InspecteurFaux([_leader()])

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport.bloque
    assert faux.signaux == []
    evenements = EcrivainJournal(racine).lire_evenements()
    (constat,) = [e for e in evenements if e.donnees.get("constat")]
    assert "lien symbolique" in constat.donnees["motif"]


def test_executeur_sans_processus_cloture_sans_signal(tmp_path: Path) -> None:
    """Exécuteur factice (sans processus) : clôture technique au redémarrage, aucun
    signal OS possible."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache(pid=None, pgid=None, executer="factice"))
    faux = _InspecteurFaux([_leader()])

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport.cloturees == (RUN,)
    assert faux.signaux == []
    (fin,) = _fins(racine)
    assert "exécuteur sans processus" in fin["resolution"]


def test_constat_reconciliation_resolu_a_la_cloture(tmp_path: Path) -> None:
    """Premier passage bloqué (suivi absent) → constat ouvert ; une fois le suivi
    disponible, le run est clôturé et le constat résolu par la réconciliation."""
    racine = _projet(tmp_path)
    _demarrer(racine)
    faux = _InspecteurFaux([])

    premier = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())
    assert premier.bloque

    ecrire_suivi_run(racine, _tache())
    second = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert second.cloturees == (RUN,)
    cle = f"{PREFIXE_CONSTAT_RECONCILIATION}{RUN}"
    assert _dernier_constat(racine, cle) == {"cle": cle, "resolu": True}
    assert EcrivainJournal(racine).constats_ouverts() == []


def test_run_deja_clos_ignore(tmp_path: Path) -> None:
    """Un run porteur d'un événement de fin n'est jamais repris par la réconciliation."""
    racine = _projet(tmp_path)
    ecrivain = _demarrer(racine, tache=_tache())
    ecrivain.consigner_fin_execution(RUN, TypeFinExecution.NORMALE, fonctionnalite="f")
    faux = _InspecteurFaux([_leader()])

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport == RapportReconciliation()
    assert faux.appels_lister == 0
    assert faux.signaux == []


def test_journal_illisible_bloque(tmp_path: Path) -> None:
    """Journal corrompu : mémoire non lisible → blocage sûr du service."""
    racine = _projet(tmp_path)
    journal = racine / ".orchestrator" / "journal" / "events.jsonl"
    journal.parent.mkdir(parents=True)
    journal.write_text("{corrompu\n", encoding="utf-8")

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=_InspecteurFaux().inspecteur())

    assert rapport.bloque
    assert rapport.en_attente == ("journal:illisible",)


def test_racine_absente_rapport_vide(tmp_path: Path) -> None:
    rapport = reconcilier_racine(tmp_path / "absente", slug="demo")

    assert rapport == RapportReconciliation()


# -- Agrégation projets, mémoïsation et garde « aucune Recipe avant réconciliation » -


def test_reconcilier_projets_agrege_et_memoise(tmp_path: Path) -> None:
    """Un projet sain est mémoïsé (``assurer_reconcilie`` ne re-inspecte pas) ; un
    projet bloqué rend le rapport global bloquant."""
    sain = _projet(tmp_path, "sain")
    _demarrer(sain, "run-sain", tache=_tache("run-sain", pid=100, pgid=100))
    bloquant = _projet(tmp_path, "bloquant")
    _demarrer(bloquant, "run-bloquant")  # suivi absent — blocage sûr
    reglages = FactorySettings(
        projets={
            "sain": ProjetInscrit(root=sain),
            "bloquant": ProjetInscrit(root=bloquant),
        }
    )
    faux = _InspecteurFaux([])

    rapport = reconcilier_projets(reglages, inspecteur=faux.inspecteur())

    assert rapport.cloturees == ("run-sain",)
    assert rapport.en_attente == ("run-bloquant",)
    assert rapport.bloque
    # Projet sain mémoïsé : la garde ne relance pas l'inspection.
    appels = faux.appels_lister
    assurer_reconcilie(sain, "sain", reglages, inspecteur=faux.inspecteur())
    assert faux.appels_lister == appels


def test_assurer_reconcilie_leve_si_bloque_puis_reussit_apres_resolution(
    tmp_path: Path,
) -> None:
    racine = _projet(tmp_path)
    _demarrer(racine)
    reglages = FactorySettings(projets={"demo": ProjetInscrit(root=racine)})
    faux = _InspecteurFaux([])

    with pytest.raises(ReconciliationBloqueeError):
        assurer_reconcilie(racine, "demo", reglages, inspecteur=faux.inspecteur())
    assert faux.appels_lister == 0

    ecrire_suivi_run(racine, _tache())  # résolution possible entre-temps
    rapport = assurer_reconcilie(racine, "demo", reglages, inspecteur=faux.inspecteur())
    assert rapport.cloturees == (RUN,)

    # Mémoïsée : nouvel appel sans inspection.
    appels = faux.appels_lister
    assurer_reconcilie(racine, "demo", reglages, inspecteur=faux.inspecteur())
    assert faux.appels_lister == appels


def test_reinitialiser_reconciliation_rejoue(tmp_path: Path) -> None:
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache())
    reglages = FactorySettings(projets={"demo": ProjetInscrit(root=racine)})
    faux = _InspecteurFaux([])
    assurer_reconcilie(racine, "demo", reglages, inspecteur=faux.inspecteur())
    appels = faux.appels_lister

    reinitialiser_reconciliation()
    _demarrer(racine, "run-2", tache=_tache("run-2"))
    rapport = assurer_reconcilie(racine, "demo", reglages, inspecteur=faux.inspecteur())

    assert faux.appels_lister == appels + 1  # réconciliation rejouée
    assert rapport.cloturees == ("run-2",)


def test_run_recipe_refuse_execution_si_reconciliation_bloquee(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D54 — garde dans l'activité : run orphelin non résolu → aucune nouvelle
    exécution, erreur technique rejouable (une résolution humaine débloque)."""
    racine = _projet(tmp_path)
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
    _demarrer(racine)  # run orphelin sans suivi — blocage sûr
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    monkeypatch.setattr(activites, "load_settings", lambda: reglages)

    with pytest.raises(ApplicationError) as excinfo:
        asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))

    assert "réconciliation des orphelins incomplète" in str(excinfo.value)
    assert not excinfo.value.non_retryable  # rejouable — la résolution débloque
    assert EcrivainJournal(racine).executions_sans_termine() == [RUN]
    assert list((racine / ".orchestrator" / "runs").glob("*.json")) == []


def test_servir_refuse_demarrage_si_reconciliation_bloquee(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D54 — le service ne démarre pas (aucun scanner, aucun lanceur) tant qu'un
    orphelin n'a pas d'identité établie."""
    rapport = RapportReconciliation(en_attente=("run-x",))
    monkeypatch.setattr(
        module_worker, "reconcilier_projets", lambda factory: rapport
    )

    with pytest.raises(ReconciliationBloqueeError):
        asyncio.run(module_worker.servir(lambda: Settings(), client=object()))  # type: ignore[arg-type]


# -- Le scanner ne résout jamais les constats de réconciliation ----------------------


def test_scanner_ne_resout_pas_constat_reconciliation(tmp_path: Path) -> None:
    """D54 — le préfixe ``reconciliation:`` est réservé : la boucle de résolution des
    constats du scanner l'ignore (seule la réconciliation résout ses constats)."""
    racine = _projet(tmp_path)
    cle = f"{PREFIXE_CONSTAT_RECONCILIATION}{RUN}"
    EcrivainJournal(racine).consigner_constat(
        cle, fonctionnalite="f", nature="reconciliation", run_id=RUN, motif="blocage"
    )
    rapport = balayer_projet(
        racine,
        "demo",
        WorkflowResolu(etapes_activees=frozenset(ETAPES_EXECUTION)),
        tick_id="tick-reconciliation",
    )

    assert cle not in rapport.constats_resolus
    assert cle in EcrivainJournal(racine).constats_ouverts()


# -- P0-R1 (amendement ADR-054, recontrôle E10) : inspection impossible -------------


def _ps_fake(returncode: int = 0, stdout: str = "") -> Any:
    return subprocess.CompletedProcess(
        args=["ps"], returncode=returncode, stdout=stdout, stderr=""
    )


def test_lister_processus_ps_introuvable_leve(monkeypatch: pytest.MonkeyPatch) -> None:
    """P0-R1 : ``ps`` inexécutable → erreur typée, jamais une table vide."""

    def introuvable(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(module_reconciliation.subprocess, "run", introuvable)
    with pytest.raises(ErreurInspectionProcessus):
        module_reconciliation.lister_processus()


def test_lister_processus_delai_depasse_leve(monkeypatch: pytest.MonkeyPatch) -> None:
    def expire(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd="ps", timeout=10)

    monkeypatch.setattr(module_reconciliation.subprocess, "run", expire)
    with pytest.raises(ErreurInspectionProcessus):
        module_reconciliation.lister_processus()


def test_lister_processus_code_non_nul_leve(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        module_reconciliation.subprocess, "run", lambda *a, **k: _ps_fake(returncode=1)
    )
    with pytest.raises(ErreurInspectionProcessus):
        module_reconciliation.lister_processus()


def test_lister_processus_sortie_inexploitable_leve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stdout non vide sans aucune ligne analysable : inspection peu fiable → erreur."""
    monkeypatch.setattr(
        module_reconciliation.subprocess,
        "run",
        lambda *a, **k: _ps_fake(stdout="### !!!\n??? ---\n"),
    )
    with pytest.raises(ErreurInspectionProcessus):
        module_reconciliation.lister_processus()


def test_lister_processus_table_vide_legitime_apres_succes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Inspection réussie sans aucun processus : table vide légitime, pas d'erreur."""
    monkeypatch.setattr(
        module_reconciliation.subprocess, "run", lambda *a, **k: _ps_fake(stdout="")
    )
    assert module_reconciliation.lister_processus() == []


def test_lister_processus_parse_la_table_valide(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ligne = "100 100 Wed Dec 24 08:00:00 2025 goose run --recipe x"
    monkeypatch.setattr(
        module_reconciliation.subprocess, "run", lambda *a, **k: _ps_fake(stdout=ligne + "\n")
    )
    processus = module_reconciliation.lister_processus()
    assert len(processus) == 1
    assert processus[0].pid == 100 and processus[0].pgid == 100
    assert processus[0].debut_epoch is not None
    assert processus[0].commande == "goose run --recipe x"


def test_inspektion_impossible_initiale_bloque_au_lieu_de_cloturer(
    tmp_path: Path,
) -> None:
    """P0-R1 : ps en panne à l'inspection initiale — jamais « groupe absent » : run
    laissé ouvert, constat persistant, aucun signal, rapport bloquant."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache(pid=100, pgid=100))
    faux = _InspecteurFaux([_leader()], pannes=[ErreurInspectionProcessus("ps en panne")])

    rapport = reconcilier_racine(racine, slug="demo", inspecteur=faux.inspecteur())

    assert rapport.bloque and rapport.en_attente == (RUN,)
    assert rapport.cloturees == () and rapport.neutralisees == ()
    assert faux.signaux == []
    cle = f"{PREFIXE_CONSTAT_RECONCILIATION}{RUN}"
    assert EcrivainJournal(racine).constats_ouverts() == [cle]
    assert EcrivainJournal(racine).executions_sans_termine() == [RUN]
    assert _fins(racine) == []


def test_inspektion_impossible_en_cours_d_escalade_bloque(tmp_path: Path) -> None:
    """P0-R1 : panne après SIGTERM — la sondage ne peut conclure « groupe vide » :
    blocage sûr, run ouvert, un seul cran envoyé (SIGKILL jamais atteint)."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache(pid=100, pgid=100))
    # Première inspection réussie (leader vivant), puis panne pendant la grâce.
    faux = _InspecteurFaux(
        [_leader()], ignore_term=True, pannes=[None, ErreurInspectionProcessus("ps en panne")]
    )

    rapport = reconcilier_racine(
        racine, slug="demo", grace_period_s=1, inspecteur=faux.inspecteur()
    )

    assert rapport.bloque and rapport.en_attente == (RUN,)
    assert faux.signaux == [(100, signal.SIGTERM)]
    assert EcrivainJournal(racine).executions_sans_termine() == [RUN]
    assert _fins(racine) == []


def test_assurer_reconcilie_leve_si_inspektion_impossible_puis_rejoue(
    tmp_path: Path,
) -> None:
    """P0-R1 : la garde avant nouvelle Recipe bloque tant que l'inspection est
    impossible ; environnement réparé, elle se rejoue et solde le run."""
    racine = _projet(tmp_path)
    _demarrer(racine, tache=_tache(pid=100, pgid=100))
    reglages = FactorySettings(projets={"demo": ProjetInscrit(root=racine)})
    en_panne = _InspecteurFaux([], pannes=[ErreurInspectionProcessus("ps en panne")])

    with pytest.raises(ReconciliationBloqueeError):
        assurer_reconcilie(racine, "demo", reglages, inspecteur=en_panne.inspecteur())

    sain = _InspecteurFaux([])  # ps réparé — plus aucun processus vivant
    rapport = assurer_reconcilie(racine, "demo", reglages, inspecteur=sain.inspecteur())
    assert rapport.cloturees == (RUN,)
    assert EcrivainJournal(racine).constats_ouverts() == []
