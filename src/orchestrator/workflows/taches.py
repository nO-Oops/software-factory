"""Structure de la tâche d'exécution (D39 pt 5 / conception §7.4 — solde §6.2/D35)
et contrat d'entrée du ``FeatureWorkflow`` (D7 — listes closes à tous les étages).

La tâche ne touche pas au contrat ``feature.yaml`` (liste close, D23) ni aux catégories
du §12 : elle est sérialisée dans les événements critiques « Démarrage et fin des
exécutions » (§12/D25) et dans ``runs/<run-id>.json`` (suivi technique jetable, §8.2/D43).
"""

from __future__ import annotations

import os
import tempfile
import uuid
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from orchestrator.config import ModeValidation
from orchestrator.features.positions import Position
from orchestrator.pilote.qualite import InstantaneQualite


class ContexteValidation(BaseModel):
    """Contexte de validation épinglé au début de l'étape (D50/ADR-050, §7.1/D30).

    Construit une seule fois par ``run_recipe`` avant le lancement, il est transporté
    par le workflow (résultat d'activité — durable dans l'historique Temporal),
    persisté dans ``runs/<run-id>.json`` et consommé tel quel par ``validate_step`` :
    une modification de configuration intervenue pendant la Recipe ne change ni le
    mode, ni la checklist, ni le squelette appliqués au verdict de l'étape ; elle
    s'applique à l'étape suivante (D20). Seul le graphe de routage est relu à la borne.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    etape: Position
    recipe_reference: str  # référence épinglée <bundle>@<libellé>[#<sha256>] (D29/D46)
    empreinte_recipe: str | None = None  # SHA-256 du manifeste canonique (best effort)
    mode: ModeValidation  # mode effectif épinglé (§7.2/D30)
    controles: list[str]  # contrôles déterministes épinglés (§7.1/D51) — catalogue fermé
    appreciations: list[str]  # dimensions d'appréciation épinglées (requires_human, D51)
    criteres_source: Literal["configuration", "squelette"]  # origine de la checklist
    livrable_attendu: str  # squelette de l'étape (§3.1)
    exigences_gelees_requises: bool  # squelette : types test/delivery (§4.3)
    referentiel: InstantaneQualite | None = None  # E11-F05 — instantané qualité figé
    # Champ OPTIONNEL (ADR-067) : un contexte ancien (runs E10 déjà lancés) se
    # désérialise toujours et conserve exactement le comportement E10 — migration
    # douce au run suivant, sans réécriture de l'historique Temporal.


class PorteHumaine(BaseModel):
    """Porte humaine ouverte à une étape (D52/ADR-052 — audit P1-05).

    Identifiée par ``<étape>#<run_id>`` : le ``run_id`` est celui de la Recipe dont le
    résultat a été validé (durable dans l'historique Temporal, identique au rejeu).
    Une décision approbation/refus n'est consommée qu'à la porte ouverte dont l'``id``
    correspond ; toute décision orpheline est sans effet et consignée rejetée.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str  # f"{etape}#{run_id}" — identifiant unique de la fenêtre de décision
    etape: str  # Position.value
    run_id: str
    mode: Literal["humain", "mixte"]


class ExecutionTask(BaseModel):
    """Un lancement porté par l'orchestrateur — §7.4/D39 pt 5.

    Critères et mode sont **épinglés au lancement** (D30) : les critères d'acceptation
    gelés de la fonctionnalité (§4.3 — le squelette §7.1 par type arrive en E10.8) ; la
    référence de Recipe vient de la configuration validée (D37/D42). ``executer`` porte
    l'identité de l'exécuteur (D38) ; les métadonnées de processus (``goose_version``,
    ``pid``, ``pgid`` — §8.2) ne sont renseignées que par l'exécuteur réel (E10.7,
    porte G2 levée).
    """

    model_config = ConfigDict(extra="forbid")

    run_id: str  # uuid4 — unique par lancement
    projet: str  # slug du registre (D33/D44) — jamais de parcours du dossier parent
    fonctionnalite: str  # nom de dossier NFC (§4.1 — identifiant unique)
    etape: Position
    recipe_reference: str  # épinglée <bundle>@<libellé> (D37/D42) — config validée
    criteres: list[str]  # critères d'acceptation gelés (§4.3) — épinglés au lancement (D30)
    mode: ModeValidation  # épinglé au lancement (D30) — matrice §7.2
    executer: str  # identité de l'exécuteur (D38) — « factice » en E10.5
    contexte_validation: ContexteValidation | None = None  # instantané D50/ADR-050 (§7.1)
    goose_version: str | None = None  # D38 — consignée à chaque lancement (exécuteur réel)
    pid: int | None = None  # §8.2 — exécuteur réel uniquement (garde anti-réutilisation)
    pgid: int | None = None  # §8.2 — groupe de processus (termination arbre, D25)
    debut: str | None = None  # UTC ISO-8601 Z — posé au démarrage (D25)
    fin: str | None = None  # UTC ISO-8601 Z — posé à la terminaison (D25)
    type_terminaison: str | None = None  # normale/anormale/forcée (§8.5/D25)

    def vers_runs_json(self) -> str:
        """JSON canonique pour ``runs/<run-id>.json`` — écriture atomique (§11.3)."""
        return self.model_dump_json(indent=2)


def ecrire_suivi_run(racine: Path, tache: ExecutionTask) -> None:
    """``runs/<run-id>.json`` — suivi technique jetable (§8.2/D43) ; écriture atomique
    (temporaire + fsync + ``os.replace``, protections §11.3). La mémoire indépendante
    demeure le journal (événements critiques D25) ; ``runs/`` n'est qu'un suivi.

    Partagé par l'activité ``run_recipe`` et la réconciliation au redémarrage (D54)."""
    dossier = racine / ".orchestrator" / "runs"
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{tache.run_id}.json"
    descriptor, temporaire = tempfile.mkstemp(dir=str(dossier), prefix=".run-", suffix=".json")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as flux:
            flux.write(tache.vers_runs_json())
            flux.flush()
            os.fsync(flux.fileno())
        os.replace(temporaire, chemin)
    except BaseException:
        Path(temporaire).unlink(missing_ok=True)
        raise


def nouvelle_tache(
    *,
    projet: str,
    fonctionnalite: str,
    etape: Position,
    recipe_reference: str,
    criteres: list[str],
    mode: ModeValidation,
    executer: str,
    contexte_validation: ContexteValidation | None = None,
) -> ExecutionTask:
    """Fabrique une tâche — ``run_id`` uuid4, horodatages posés au démarrage/fin (D25)."""
    return ExecutionTask(
        run_id=str(uuid.uuid4()),
        projet=projet,
        fonctionnalite=fonctionnalite,
        etape=etape,
        recipe_reference=recipe_reference,
        criteres=criteres,
        mode=mode,
        executer=executer,
        contexte_validation=contexte_validation,
    )


class DonneesLancement(BaseModel):
    """Entrée du ``FeatureWorkflow`` — contrat clos (D7).

    Deux ouvertures légitimes : l'**élection** (``position_initiale == ready``,
    ``prochaine_etape`` = successeur de ``ready`` dans le graphe effectif au moment de la
    consommation — décision prise à la consommation, §6.3) et le **redémarrage après
    autorisation humaine** (``position_initiale == blocked``, ``pre_blocage`` = position
    consignée au journal, D21/§8.4). ``borne_execution_s`` est épinglée au lancement
    depuis la configuration (C5 — valeurs provisoires, jamais enterrées dans le code).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    slug: str
    fonctionnalite: str  # nom de dossier NFC (§4.1)
    position_initiale: Position
    pre_blocage: Position | None = None  # requise si ouverture depuis blocked (D21)
    prochaine_etape: Position | None = None  # requise si ouverture par élection (§6.3)
    tick_id: str | None = None  # traçabilité — intention d'origine (§6.3)
    borne_execution_s: int = Field(default=7_200, ge=1)  # C5 provisoire épinglée (D43)

    @model_validator(mode="after")
    def _coherence_ouverture(self) -> DonneesLancement:
        if self.position_initiale is Position.BLOCKED and self.pre_blocage is None:
            raise ValueError(
                "redémarrage depuis blocked : position pré-blocage requise (D21/§8.4)"
            )
        if self.position_initiale is Position.READY and self.prochaine_etape is None:
            raise ValueError(
                "élection : prochaine étape requise — graphe effectif à la consommation (§6.3)"
            )
        return self
