"""Exécuteur réel — CLI Goose 1.57.0 (D38 ; porte G2 levée le 22 décembre 2026).

Contrat d'invocation validé par le spike G2 (``docs/rapport-spike-g2.md``, six
passages) : forme headless canonique ``goose run --recipe <chemin absolu>`` — le
prompt est porté par le champ ``prompt:`` de la Recipe (``--text`` mutuellement
exclusif avec ``--recipe``, code clap 2) ; le moteur tourne dans le dossier de la
fonctionnalité (``cwd``). La référence épinglée D42 ``<bundle>@<libellé>[#<sha256>]``
est résolue et revérifiée au lancement (D29).

Classification §8.1 des issues (codes de sortie G2) :
- **0** → succès ;
- **< 0** (signal) ou borne de durée dépassée (§8.3/C5) → erreur **technique** —
  escalade d'arrêt §8.4/§8.5, rejeu de l'étape entière (§8.3) ;
- **2** (erreur d'usage CLI) ou échec de configuration de Recipe (« invalid »,
  « missing field » — déterministe, le rejeu ne le résout pas) → échec
  **fonctionnel** — acheminement §8.4 (blocked + intervention humaine) ;
- autre **1** (fournisseur, réseau — transitoire) → erreur **technique**.

Cycle de vie (conception §8.2/§8.4) : lancement en **groupe de processus dédié**
(``start_new_session``), terminaison par ``killpg`` (arbre complet, Subrecipes
comprises — §6.2/D25) ; escalade SIGTERM au groupe → grace bornée
(``grace_period_s``, C5) → SIGKILL ; chaque cran est tracé dans le motif du
résultat (D16 — sans identité d'acteur).

Arrêt effectif (§8.5/D53, audit P0-01) : le handle reste accessible dans l'état
``_en_cours`` **pendant toute la surveillance** (accès protégé par un verrou) ;
``arreter`` déclenche l'escalade réelle sur le groupe même en pleine surveillance,
est idempotent et sans effet si le processus est déjà terminé. La réconciliation
au redémarrage (§8.5, D54/ADR-054) vit dans ``workflows/reconciliation.py``.

Journaux techniques persistants (E11-F04/ADR-066) : lorsque l'appelant renseigne
``dossier_logs`` et ``run_id`` dans ``parametres`` (contrat §8.1 inchangé — clés
supplémentaires que le factice ignore), les captures stdout/stderr deviennent
``<dossier_logs>/<run_id>.sortie.log`` et ``.erreurs.log`` : elles survivent à la
terminaison du processus (REC-009) et leur conservation relève de la purge
paresseuse de ``pilote.executions``. Sans ces paramètres, les captures restent
éphémères (comportement historique — supprimées par ``_nettoyer``).
"""

from __future__ import annotations

import logging
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orchestrator.executors.contrat import (
    NATURE_FONCTIONNELLE,
    NATURE_TECHNIQUE,
    ErreurExecution,
    ResultatExecution,
)
from orchestrator.features.publication import empreinte_manifeste
from orchestrator.features.recipes import (
    POINT_ENTREE,
    motif_libelle,
    motif_nom_bundle,
)

logger = logging.getLogger(__name__)

#: Plancher de version Goose (D38 pt 1) — consignée à chaque lancement ; une version
#: lisible inférieure est un échec fonctionnel (montée de version = événement gouverné).
PLANCHER_GOOSE = "1.57.0"

#: Motifs stderr signalant une configuration de Recipe déterministe (G2 — erreurs
#: explicites en une ligne) : le rejeu ne les résout pas → échec fonctionnel (§8.4).
MOTIFS_CONFIGURATION = ("invalid", "missing field")

#: Valeurs de repli des bornes C5 si les paramètres sont absents ou illisibles —
#: identiques aux défauts de configuration (D43, valeurs provisoires).
_BORNE_REPLI_S = 7_200
_GRACE_REPLIE_S = 60

#: Format d'une version sémantique lisible dans ``goose --version``.
_PATTERNE_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")

#: Longueur du tail stderr consigné au motif — une ligne suffit (G2).
_LONGUEUR_MOTIF = 160

#: Attente défensive après SIGKILL — l'arrêt forcé est immédiat (bornée §8.5).
_ATTENTE_SIGKILL_S = 15


@dataclass(frozen=True)
class _Execution:
    """État d'un lancement en cours — métadonnées §8.2 (pid, pgid, version Goose)."""

    processus: subprocess.Popen[bytes]
    pid: int
    pgid: int
    reference: str
    goose_version: str | None
    borne_execution_s: int
    grace_period_s: int
    sortie: Path  # capture stdout stream-json (bannière filtrée, O3)
    erreurs: Path  # capture stderr (tail consigné au motif, D25)
    #: E11-F04/ADR-066 — True quand les captures sont persistantes (répertoire de
    #: journaux fourni par l'appelant) : ``_nettoyer`` les préserve alors.
    persistants: bool = False


@dataclass
class _ArretEnCours:
    """Suivi d'un arrêt demandé (§8.5/D53) — ``demande`` est posé sous verrou avant
    tout signal ; ``crans`` est renseigné à la fin de l'escalade, juste avant de
    lever ``termine`` : la surveillance qui constate la demande attend toujours les
    crans avant de classer la terminaison."""

    demande: bool = False
    crans: str | None = None
    termine: threading.Event = field(default_factory=threading.Event)


def resoudre_reference(reference: str, racine_recettes: Path) -> tuple[Path, str]:
    """D46/D29 — résout ``<bundle>@<libellé>[#<sha256>]`` en chemin absolu du point
    d'entrée et calcule (ou revérifie) l'empreinte SHA-256 du **manifeste canonique du
    bundle** — la même que l'empreinte publiée (§9.2) : tous les fichiers du dossier de
    version, Subrecipes comprises, liens symboliques jamais suivis (§11.3).

    Aucun lien symbolique n'est suivi dans le stock atelier (D46 : stock partagé par
    tous les projets) : maillons du chemin et tout élément du bundle sont refusés.

    Toute défaillance de résolution est **déterministe** : ``ErreurExecution``
    fonctionnelle (le rejeu ne la résout pas — §8.4 blocked + intervention humaine).
    Le motif n'expose jamais de chemin filesystem (convention E8.1)."""
    corps, dièse, empreinte = reference.partition("#")
    bundle, arobase, libelle = corps.partition("@")
    if not arobase:
        raise ErreurExecution(
            f"référence « {reference} » sans « @ » — format D42 <bundle>@<libellé>",
            NATURE_FONCTIONNELLE,
        )
    for nom, motif in ((bundle, motif_nom_bundle(bundle)), (libelle, motif_libelle(libelle))):
        if not nom or motif is not None:
            raise ErreurExecution(
                f"référence « {reference} » invalide (D42) : "
                f"{motif if motif is not None else 'nom absent'}",
                NATURE_FONCTIONNELLE,
            )
    dossier = racine_recettes / bundle / libelle
    chemin = dossier / POINT_ENTREE
    # §11.3 — aucun lien symbolique suivi : maillons du chemin puis tout le bundle.
    for maillon in (racine_recettes / bundle, dossier, chemin):
        if maillon.is_symlink():
            raise ErreurExecution(
                f"lien symbolique refusé pour « {bundle}@{libelle} » — stock atelier "
                "(§11.3)",
                NATURE_FONCTIONNELLE,
            )
    if not chemin.is_file():
        raise ErreurExecution(
            f"Recipe introuvable : « {bundle}@{libelle} » absent du stock atelier "
            "(D46/ADR-046)",
            NATURE_FONCTIONNELLE,
        )
    if any(element.is_symlink() for element in dossier.rglob("*")):
        raise ErreurExecution(
            f"lien symbolique refusé pour « {bundle}@{libelle} » — stock atelier (§11.3)",
            NATURE_FONCTIONNELLE,
        )
    empreinte_calculee, _relatifs = empreinte_manifeste(dossier)  # §9.2 — manifeste canonique
    if dièse and empreinte != empreinte_calculee:
        raise ErreurExecution(
            f"empreinte divergente pour « {bundle}@{libelle} » — référence épinglée "
            "violée (D29)",
            NATURE_FONCTIONNELLE,
        )
    return chemin, empreinte_calculee


def _version_goose() -> str | None:
    """``goose --version`` (D38 pt 1) — version brute consignée ; ``None`` si le
    binaire est injoignable ou la sortie illisible (le plancher n'est alors pas
    vérifié — on ne bloque jamais sur une lecture impossible)."""
    try:
        resultat = subprocess.run(  # noqa: S603 — plancher de version (D38 pt 1)
            ["goose", "--version"], capture_output=True, text=True, timeout=10
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if resultat.returncode != 0:
        return None
    return (resultat.stdout or "").strip() or None


def _verifier_plancher(version: str | None) -> None:
    """D38 pt 1 — une version lisible inférieure au plancher est un échec
    fonctionnel : la montée de version est un événement gouverné, pas un rejeu."""
    if version is None:
        return
    trouvee = _PATTERNE_VERSION.search(version)
    plancher = _PATTERNE_VERSION.search(PLANCHER_GOOSE)
    if trouvee is None or plancher is None:
        return  # illisible — consignée telle quelle, sans blocage sur lecture
    if tuple(int(x) for x in trouvee.groups()) < tuple(int(x) for x in plancher.groups()):
        raise ErreurExecution(
            f"version Goose « {trouvee.group()} » inférieure au plancher D38 "
            f"« {PLANCHER_GOOSE} » — montée de version gouvernée",
            NATURE_FONCTIONNELLE,
        )


def _entier(brut: str | None, repli: int) -> int:
    """Paramètre entier (``parametres`` est un ``dict[str, str]``) — repli C5 sur
    valeur absente ou illisible (jamais enterrée dans le code : D43)."""
    try:
        return int(brut) if brut else repli  # type: ignore[arg-type]
    except ValueError:
        return repli


def _ouvrir_captures(
    parametres: dict[str, str],
) -> tuple[int, Path, int, Path, bool]:
    """Descripteurs + chemins des captures stdout/stderr (E11-F04/ADR-066).

    Retourne ``(descriptor_sortie, chemin_sortie, descriptor_erreurs,
    chemin_erreurs, persistants)``. Si ``dossier_logs`` et ``run_id`` sont fournis
    (clés supplémentaires du contrat §8.1), les captures sont **persistantes** :
    ``<dossier_logs>/<run_id>.sortie.log`` et ``.erreurs.log``, survivant à la
    terminaison du processus (REC-009) ; la rétention relève alors de la purge
    paresseuse de ``pilote.executions`` (ARB-02/ADR-066). Sinon, captures
    éphémères classiques (``mkstemp``, supprimées par ``_nettoyer``).

    Un échec de création ne coupe jamais l'exécution : repli honnête sur la
    capture éphémère, tracé au journal d'application — le journal métier demeure
    la mémoire indépendante de référence (D25)."""
    dossier_brut = parametres.get("dossier_logs")
    run_id = parametres.get("run_id")
    if dossier_brut and run_id and "/" not in run_id and ".." not in run_id:
        dossier = Path(dossier_brut)
        chemin_sortie = dossier / f"{run_id}.sortie.log"
        chemin_erreurs = dossier / f"{run_id}.erreurs.log"
        try:
            dossier.mkdir(parents=True, exist_ok=True)
            descriptor_sortie = os.open(
                chemin_sortie, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644
            )
            try:
                descriptor_erreurs = os.open(
                    chemin_erreurs, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644
                )
            except OSError:
                os.close(descriptor_sortie)
                chemin_sortie.unlink(missing_ok=True)
                raise
            return descriptor_sortie, chemin_sortie, descriptor_erreurs, chemin_erreurs, True
        except OSError as exc:
            logger.warning(
                "journaux techniques persistants indisponibles (%s) — capture éphémère",
                type(exc).__name__,
            )
    descriptor_sortie, nom_sortie = tempfile.mkstemp(prefix="goose-", suffix=".sortie.log")
    descriptor_erreurs, nom_erreurs = tempfile.mkstemp(prefix="goose-", suffix=".erreurs.log")
    return descriptor_sortie, Path(nom_sortie), descriptor_erreurs, Path(nom_erreurs), False


def _tail_stderr(chemin: Path) -> str:
    """Dernière ligne non vide de stderr, tronquée — motif consigné (G2 : erreurs
    explicites en une ligne). Les classes d'erreur restantes de Goose ne portent
    pas de chemin filesystem (convention E8.1 respectée)."""
    try:
        texte = chemin.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lignes = [ligne for ligne in texte.splitlines() if ligne.strip()]
    return (lignes[-1] if lignes else "")[:_LONGUEUR_MOTIF]


class ExeciteurGoose:
    """Implémentation réelle du contrat §8.1 (D43) — cycle de vie processus complet :
    groupe dédié, escalade bornée §8.5, métadonnées de suivi §8.2."""

    nom = "goose"

    def __init__(self) -> None:
        # Accès protégé : la surveillance s'exécute dans un thread d'activité et
        # l'arrêt peut être demandé depuis un autre thread (D53/ADR-053).
        self._verrou = threading.Lock()
        self._en_cours: dict[str, _Execution] = {}
        self._arrets: dict[str, _ArretEnCours] = {}

    def lancer(
        self,
        reference: str,
        dossier_fonctionnalite: Path,
        parametres: dict[str, str],
        sur_metadonnees: Callable[[dict[str, Any]], None] | None = None,
    ) -> str:
        brut_stock = parametres.get("racine_recettes")
        if not brut_stock:
            raise ErreurExecution(
                "paramètre « racine_recettes » absent — résolution D46 impossible",
                NATURE_FONCTIONNELLE,
            )
        chemin, _empreinte = resoudre_reference(reference, Path(brut_stock))

        version = _version_goose()
        if version is None:
            # O5 tranché le 23 décembre 2026 (décision propriétaire) : Goose est un
            # prérequis externe — son installation n'est pas gérée par la fabrique.
            # L'absence est signalée explicitement plutôt que laissée au Popen.
            raise ErreurExecution(
                "Goose injoignable — prérequis externe ≥ 1.57.0 (D38 pt 1) ; "
                "installation hors périmètre fabrique",
                NATURE_TECHNIQUE,
            )
        _verifier_plancher(version)  # D38 pt 1 — plancher consigné et vérifié

        borne = _entier(parametres.get("borne_execution_s"), _BORNE_REPLI_S)
        grace = _entier(parametres.get("grace_period_s"), _GRACE_REPLIE_S)

        descriptor_sortie, chemin_sortie, descriptor_erreurs, chemin_erreurs, persistants = (
            _ouvrir_captures(parametres)
        )
        try:
            processus = subprocess.Popen(  # noqa: S603 — invocation canonique G2
                ["goose", "run", "--recipe", str(chemin)],
                stdout=descriptor_sortie,
                stderr=descriptor_erreurs,
                cwd=str(dossier_fonctionnalite),  # contrat : dossier de la fonctionnalité
                start_new_session=True,  # §8.2 — groupe dédié (pgid == pid de l'enfant)
            )
        except OSError as exc:  # binaire disparu entre la version et le lancement
            raise ErreurExecution(
                f"lancement du processus Goose impossible ({type(exc).__name__})",
                NATURE_TECHNIQUE,
            ) from exc
        finally:
            os.close(descriptor_sortie)  # l'enfant a dupliqué ses descripteurs (§8.2)
            os.close(descriptor_erreurs)

        handle = f"goose-{uuid.uuid4()}"
        execution = _Execution(
            processus=processus,
            pid=processus.pid,
            pgid=os.getpgid(processus.pid),  # garde §8.2 — anti-réutilisation de PID
            reference=reference,
            goose_version=version,
            borne_execution_s=borne,
            grace_period_s=grace,
            sortie=chemin_sortie,
            erreurs=chemin_erreurs,
            persistants=persistants,
        )
        # D53 — le handle reste dans ``_en_cours`` pendant toute la surveillance : il
        # est donc joignable par ``arreter`` même en pleine exécution.
        with self._verrou:
            self._en_cours[handle] = execution
        if sur_metadonnees is not None:
            # D54 — fenêtre Popen → persistance réduite : le suivi est écrit aussitôt.
            sur_metadonnees(self._metadonnees_execution(execution))
        return handle

    def surveiller(self, handle: str) -> ResultatExecution:
        with self._verrou:
            execution = self._en_cours.get(handle)
        if execution is None:
            return ResultatExecution(
                succes=False, nature=NATURE_TECHNIQUE, motif="handle inconnu ou déjà résolu"
            )
        try:
            code = execution.processus.wait(timeout=execution.borne_execution_s)
        except subprocess.TimeoutExpired:
            arret = self._arret_actif(handle)
            if arret is not None:  # arrêt demandé pendant l'attente (§8.5/D53)
                return self._resolution_arret(handle, execution, arret)
            # §8.3 — exécution sans terme : erreur technique + escalade d'arrêt (§8.4).
            crans = self._escalader(execution)
            self._nettoyer(execution)
            self._retirer(handle)
            return ResultatExecution(
                succes=False,
                nature=NATURE_TECHNIQUE,
                motif=(
                    f"borne de durée dépassée ({execution.borne_execution_s} s) — {crans}"
                ),
                forcee=True,
            )
        arret = self._arret_actif(handle)
        if arret is not None:  # arrêt demandé — terminaison forcée tracée (§8.5/D53)
            return self._resolution_arret(handle, execution, arret)
        motif_stderr = _tail_stderr(execution.erreurs)  # avant nettoyage des captures
        self._nettoyer(execution)
        self._retirer(handle)

        if code == 0:
            return ResultatExecution(succes=True)
        if code < 0:  # interrompu par un signal — §8.1 « interruption »
            return ResultatExecution(
                succes=False,
                nature=NATURE_TECHNIQUE,
                motif=f"processus interrompu par le signal {-code} (§8.1)",
            )
        if code == 2:  # erreur d'usage CLI — déterministe (G2, quatrième passage)
            return ResultatExecution(
                succes=False,
                nature=NATURE_FONCTIONNELLE,
                motif=f"erreur d'usage CLI (code 2) : {motif_stderr}",
            )
        basse = motif_stderr.lower()
        if any(motif in basse for motif in MOTIFS_CONFIGURATION):
            # Configuration de Recipe invalide — déterministe : le rejeu ne la résout
            # pas, l'intervention humaine corrige la référence épinglée (§8.4).
            return ResultatExecution(
                succes=False,
                nature=NATURE_FONCTIONNELLE,
                motif=f"configuration de Recipe invalide : {motif_stderr}",
            )
        return ResultatExecution(  # fournisseur, réseau — transitoire (§8.1)
            succes=False,
            nature=NATURE_TECHNIQUE,
            motif=f"échec d'exécution (code {code}) : {motif_stderr}",
        )

    def arreter(self, handle: str) -> None:
        """§8.4/§8.5 — terminaison assurée : escalade gracieuse → forcée sur le
        groupe. Chaque cran est tracé dans le motif du résultat (D16 — sans identité
        d'acteur). Idempotent ; sans effet si le handle est inconnu ou si le
        processus est déjà terminé ; utilisable pendant toute la surveillance."""
        with self._verrou:
            execution = self._en_cours.get(handle)
            if execution is None:
                return  # rien à arrêter (déjà résolu ou jamais lancé) — no-op
            arret = self._arrets.get(handle)
            if arret is not None and arret.demande:
                return  # déjà demandé — idempotence (§8.5)
            if execution.processus.poll() is not None:
                return  # processus déjà terminé — l'arrêt est sans objet (D53)
            arret = self._arrets[handle] = _ArretEnCours(demande=True)
        crans = "escalade interrompue avant consignation"
        try:
            crans = self._escalader(execution)
        finally:
            with self._verrou:
                arret.crans = crans
                arret.termine.set()  # crans posés — la surveillance peut classer

    def metadonnees(self, handle: str) -> dict[str, Any]:
        """§8.2 — métadonnées de suivi technique (pid, pgid, version Goose) pour
        ``runs/<run-id>.json`` ; dictionnaire vide si le handle est inconnu."""
        with self._verrou:
            execution = self._en_cours.get(handle)
        if execution is None:
            return {}
        return self._metadonnees_execution(execution)

    @staticmethod
    def _metadonnees_execution(execution: _Execution) -> dict[str, Any]:
        return {
            "pid": execution.pid,
            "pgid": execution.pgid,
            "goose_version": execution.goose_version,
        }

    def _arret_actif(self, handle: str) -> _ArretEnCours | None:
        with self._verrou:
            arret = self._arrets.get(handle)
        return arret if arret is not None and arret.demande else None

    def _resolution_arret(
        self, handle: str, execution: _Execution, arret: _ArretEnCours
    ) -> ResultatExecution:
        """Terminaison par arrêt demandé (§8.5/D53) — attend la fin de l'escalade
        (bornée) pour porter les crans dans le motif, nettoie et résout le handle."""
        arret.termine.wait()
        crans = arret.crans or "escalade non consignée"
        self._nettoyer(execution)
        self._retirer(handle)
        return ResultatExecution(
            succes=False,
            nature=NATURE_TECHNIQUE,
            motif=f"interruption par arrêt (§8.5) — {crans}",
            forcee=True,
        )

    def _retirer(self, handle: str) -> None:
        """Libère le handle une fois la surveillance résolue (suivi et arrêt)."""
        with self._verrou:
            self._en_cours.pop(handle, None)
            self._arrets.pop(handle, None)

    def _escalader(self, execution: _Execution) -> str:
        """§8.4 — SIGTERM au groupe → grace bornée (C5) → SIGKILL ; crans tracés
        dans le motif retourné (D16). G2 : terminaison gracieuse mesurée en 0,02 s —
        la grace provisoire de 60 s est une borne confortable (C5 validée)."""
        try:
            os.killpg(execution.pgid, signal.SIGTERM)
        except ProcessLookupError:  # déjà terminé — cran tracé quand même (D16)
            return "SIGTERM au groupe : processus déjà terminé"
        debut = time.monotonic()
        try:
            execution.processus.wait(timeout=execution.grace_period_s)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(execution.pgid, signal.SIGKILL)
            except ProcessLookupError:
                return "SIGTERM sans effet — processus terminé entre les deux crans"
            try:
                execution.processus.wait(timeout=_ATTENTE_SIGKILL_S)  # borné (§8.5)
            except subprocess.TimeoutExpired:
                return (
                    f"SIGTERM sans effet dans la grace ({execution.grace_period_s} s) — "
                    "vivant après SIGKILL : arbitrage propriétaire requis"
                )
            return (
                f"SIGTERM sans effet dans la grace ({execution.grace_period_s} s) — "
                f"SIGKILL au groupe, terminaison en {time.monotonic() - debut:.2f} s"
            )
        return f"SIGTERM au groupe — terminaison en {time.monotonic() - debut:.2f} s"

    def _nettoyer(self, execution: _Execution) -> None:
        """Captures éphémères supprimées — jetables (§8.2 : la mémoire indépendante
        demeure le journal, D25). Les captures **persistantes** (E11-F04/ADR-066 —
        répertoire de journaux fourni par l'appelant) sont préservées : leur
        conservation relève de la purge paresseuse de ``pilote.executions``."""
        if execution.persistants:
            return
        execution.sortie.unlink(missing_ok=True)
        execution.erreurs.unlink(missing_ok=True)
