"""Écrivain du journal append-only par projet (§12, jalon E10.3).

Chemin : ``<racine-projet>/.orchestrator/journal/events.jsonl`` (conception
technique §3.1). Le journal V1 reste le sien — aucun partage de fichier entre
V1 et V2.

Règles d'écriture :
- **append-only, sans suppression automatique** (§12) : ce module n'expose
  aucune API de purge, troncature ou rotation — la conservation est indépendante
  du remplacement des livrables (§8.3) ;
- **catégories critiques synchrones** (D24/D25) : ``flush`` + ``fsync`` avant
  retour — l'événement de journal précède tout mouvement, aucune exécution sans
  démarrage/fin ;
- **ajout atomique** : ``write`` unique sur fichier ouvert en mode ajout —
  intégrité de ligne garantie pour les lignes courtes ; aucun verrou projet n'est
  pris (évite toute interblocade avec le moteur de mouvements qui détient
  ``projet.lock``) ;
- **confinement** (§11.3, durcissement E8.1) : lien symbolique sur l'espace
  machine, son sous-dossier journal ou le fichier lui-même → écriture et lecture
  refusées ;
- **constats persistants consignés une fois** (D31/ADR-031) :
  :meth:`EcrivainJournal.consigner_constat` saute tout constat déjà ouvert sous
  la même clé ; la résolution — toute transformation mettant fin au constat (§12 :
  complétion des informations, retour en ``backlog``, annulation, suppression ou
  disparition de la condition) — est marquée par :meth:`resoudre_constat`, ce qui
  autorise la consignation d'une nouvelle occurrence.

Le replay (:meth:`EcrivainJournal.lire_evenements`) alimente la déduplication
des constats et la détection des exécutions sans terme (§8.5/D25). Le curseur de
journal (offset incrémental, D40) est un cache recalculable bâti sur
:meth:`taille_octets` — son câblage appartient au scanner (E10.4).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from orchestrator.errors import CorruptProjectDataError, StorageError
from orchestrator.journal.evenements import (
    CATEGORIES_CRITIQUES,
    CategorieJournal,
    EvenementJournal,
    TypeFinExecution,
    horodatage_courant,
)

_DOSSIER_MACHINE = ".orchestrator"  # espace machine (§9.1) — le journal, lui, persiste
_FICHIER_JOURNAL = "events.jsonl"


def fonctionnalites_en_execution(evenements: list[EvenementJournal]) -> set[str]:
    """Noms des fonctionnalités dont au moins une exécution est ouverte — événement de
    démarrage sans événement de fin (§8.5/D25, P1-08). État durable dérivé du journal
    (D24), aucune lecture d'état Temporal (D12) : sert à différer une réparation
    d'intégrité tant qu'une Recipe peut encore écrire dans le dossier."""
    ouvertes: dict[str, str | None] = {}
    for evenement in evenements:
        if evenement.categorie is not CategorieJournal.DEMARRAGE_FIN_EXECUTIONS:
            continue
        run_id = evenement.donnees.get("run_id")
        if not isinstance(run_id, str):
            continue
        phase = evenement.donnees.get("phase")
        if phase == "demarrage":
            ouvertes[run_id] = evenement.fonctionnalite
        elif phase == "fin":
            ouvertes.pop(run_id, None)
    return {nom for nom in ouvertes.values() if isinstance(nom, str) and nom}


class EcrivainJournal:
    """Écrivain append-only du journal d'un projet (§12)."""

    def __init__(self, racine_projet: Path) -> None:
        if not racine_projet.is_dir():
            raise StorageError("racine de projet absente — journal non conscriptible")
        self._racine = racine_projet

    @property
    def chemin_journal(self) -> Path:
        """Chemin du journal JSONL du projet (conception §3.1)."""
        return self._racine / _DOSSIER_MACHINE / "journal" / _FICHIER_JOURNAL

    # -- Écriture -----------------------------------------------------------

    def consigner(
        self,
        categorie: CategorieJournal,
        fonctionnalite: str | None = None,
        **donnees: Any,
    ) -> EvenementJournal:
        """Consigne un événement — catégories critiques synchrones (D24/D25)."""
        evenement = EvenementJournal(
            horodatage=horodatage_courant(),
            categorie=categorie,
            fonctionnalite=fonctionnalite,
            donnees=dict(donnees),
        )
        self._ecrire(evenement)
        return evenement

    def _verifier_confinement(self) -> Path:
        """Vérifie l'espace machine puis crée le dossier du journal (§11.3)."""
        machine = self._racine / _DOSSIER_MACHINE
        dossier = machine / "journal"
        for element in (machine, dossier):
            if element.is_symlink():
                raise StorageError(
                    "espace machine traversé par lien symbolique — écriture refusée (§11.3)"
                )
        try:
            dossier.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError("dossier du journal non créable") from exc
        chemin = dossier / _FICHIER_JOURNAL
        if chemin.is_symlink():
            raise StorageError(
                "journal lié par lien symbolique — écriture refusée (§11.3)"
            )
        return chemin

    def _ecrire(self, evenement: EvenementJournal) -> None:
        chemin = self._verifier_confinement()
        try:
            with chemin.open("a", encoding="utf-8") as fichier:
                # Écriture unique en mode ajout : intégrité de ligne garantie.
                fichier.write(evenement.vers_ligne() + "\n")
                fichier.flush()
                if evenement.categorie in CATEGORIES_CRITIQUES:
                    os.fsync(fichier.fileno())  # D24/D25 — critique synchrone
        except OSError as exc:
            raise StorageError("écriture du journal impossible") from exc

    # -- Replay --------------------------------------------------------------

    def lire_evenements(self) -> list[EvenementJournal]:
        """Replay intégral — ligne non conforme : données corrompues (§12)."""
        chemin = self.chemin_journal
        if not chemin.exists():
            return []
        if chemin.is_symlink():
            raise StorageError("journal lié par lien symbolique — lecture refusée (§11.3)")
        try:
            texte = chemin.read_text(encoding="utf-8")
        except OSError as exc:
            raise StorageError("journal illisible") from exc
        evenements: list[EvenementJournal] = []
        for numero, ligne in enumerate(texte.splitlines(), start=1):
            if not ligne.strip():
                continue  # ligne blanche de fin tolérée — sans réparation silencieuse
            try:
                evenements.append(EvenementJournal.depuis_ligne(ligne))
            except ValueError as exc:
                raise CorruptProjectDataError(
                    f"journal non conforme à la ligne {numero} — replay impossible (§12)"
                ) from exc
        return evenements

    def taille_octets(self) -> int:
        """Taille courante en octets — base du curseur incrémental (D40, cache)."""
        chemin = self.chemin_journal
        return chemin.stat().st_size if chemin.exists() else 0

    # -- Constats persistants (D31/ADR-031) -----------------------------------

    def consigner_constat(
        self,
        cle: str,
        *,
        fonctionnalite: str | None = None,
        categorie: CategorieJournal = CategorieJournal.REFUS_ET_MOTIFS,
        **donnees: Any,
    ) -> bool:
        """Consigne un constat persistant une fois jusqu'à sa résolution (D31).

        Retourne ``False`` si le constat est déjà ouvert sous la même clé — pas
        de répétition aux ticks du scanner. La résolution (toute transformation
        mettant fin au constat : complétion des informations, retour en
        ``backlog``, annulation, suppression ou disparition de la condition) est
        marquée par :meth:`resoudre_constat`, ce qui autorise la consignation
        d'une nouvelle occurrence.
        """
        if self.constat_ouvert(cle):
            return False
        charge = {k: v for k, v in donnees.items() if k != "fonctionnalite"}
        charge["constat"] = {"cle": cle, "resolu": False}  # clé forcée — marqueur D31
        self._ecrire(
            EvenementJournal(
                horodatage=horodatage_courant(),
                categorie=categorie,
                fonctionnalite=fonctionnalite,
                donnees=charge,
            )
        )
        return True

    def resoudre_constat(
        self, cle: str, *, categorie: CategorieJournal = CategorieJournal.REFUS_ET_MOTIFS
    ) -> bool:
        """Marque un constat résolu — ``False`` si aucun n'était ouvert."""
        if not self.constat_ouvert(cle):
            return False
        self._ecrire(
            EvenementJournal(
                horodatage=horodatage_courant(),
                categorie=categorie,
                donnees={"constat": {"cle": cle, "resolu": True}},
            )
        )
        return True

    def constat_ouvert(self, cle: str) -> bool:
        """``True`` si le dernier marqueur de cette clé est une ouverture (replay)."""
        ouvert: bool | None = None
        for evenement in self.lire_evenements():
            constat = evenement.donnees.get("constat")
            if isinstance(constat, dict) and constat.get("cle") == cle:
                ouvert = not bool(constat.get("resolu"))
        return ouvert is True

    def constats_ouverts(self) -> list[str]:
        """Clés des constats ouverts — état courant recalculé (D31 point 2)."""
        etats: dict[str, bool] = {}
        for evenement in self.lire_evenements():
            constat = evenement.donnees.get("constat")
            if isinstance(constat, dict) and isinstance(constat.get("cle"), str):
                etats[str(constat["cle"])] = not bool(constat.get("resolu"))
        return [cle for cle, ouvert in etats.items() if ouvert]

    # -- Démarrage / fin des exécutions (D25, §8.5) -----------------------------

    def consigner_demarrage_execution(
        self, run_id: str, *, fonctionnalite: str | None = None, **donnees: Any
    ) -> EvenementJournal:
        """Événement critique de démarrage — aucune exécution sans lui (D25)."""
        reserve = ("run_id", "phase", "fonctionnalite")  # clés garanties — pas de doublon
        charge = {k: v for k, v in donnees.items() if k not in reserve}
        charge.update({"run_id": run_id, "phase": "demarrage"})
        return self.consigner(
            CategorieJournal.DEMARRAGE_FIN_EXECUTIONS,
            fonctionnalite=fonctionnalite,
            **charge,
        )

    def consigner_fin_execution(
        self,
        run_id: str,
        issue: TypeFinExecution,
        *,
        fonctionnalite: str | None = None,
        **donnees: Any,
    ) -> EvenementJournal:
        """Événement critique de fin — toute terminaison le porte (D25)."""
        reserve = ("run_id", "phase", "fonctionnalite")  # clés garanties — pas de doublon
        charge = {k: v for k, v in donnees.items() if k not in reserve}
        charge.update({"run_id": run_id, "phase": "fin", "issue": issue.value})
        return self.consigner(
            CategorieJournal.DEMARRAGE_FIN_EXECUTIONS,
            fonctionnalite=fonctionnalite,
            **charge,
        )

    def executions_sans_termine(self) -> list[str]:
        """``run_id`` démarrés sans événement de fin — alimentation §8.5/D25."""
        demarrees: dict[str, int] = {}  # run_id → indice du dernier démarrage vu
        for indice, evenement in enumerate(self.lire_evenements()):
            if evenement.categorie is not CategorieJournal.DEMARRAGE_FIN_EXECUTIONS:
                continue
            run_id = evenement.donnees.get("run_id")
            if not isinstance(run_id, str):
                continue  # événement de cette catégorie sans run_id : hors détection
            phase = evenement.donnees.get("phase")
            if phase == "demarrage":
                demarrees[run_id] = indice
            elif phase == "fin":
                demarrees.pop(run_id, None)
        return list(demarrees)

    def fonctionnalites_en_execution(self) -> set[str]:
        """Fonctionnalités avec au moins une exécution ouverte (§8.5/D25, P1-08)."""
        return fonctionnalites_en_execution(self.lire_evenements())
