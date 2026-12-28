"""E11-F04 — Observabilité des exécutions (lot 3 du déploiement E11).

Trois responsabilités additives, sans seconde source de vérité :

1. **Journaux techniques persistants** — les captures stdout/stderr de l'exécuteur
   Goose vivent désormais dans ``<projet>/.orchestrator/logs/<run_id>-{sortie,
   erreurs}.log`` (câblé par ``executors/goose.py::_ouvrir_captures``, clés
   ``dossier_logs``/``run_id`` du contrat §8.1) : elles survivent à la terminaison
   du processus (REC-009). Conservation : purge **paresseuse** à la lecture
   (ARB-02/ADR-066) — aucun cron, aucun démon ; seuls les fichiers au nom conforme
   (identifiant UUID + suffixes connus) sont purgés, jamais un fichier tiers.
2. **Synthèse d'exécution** — assemblage honnête d'une fiche par ``run_id`` :
   suivi technique ``runs/<run-id>.json`` (§8.2/D43) + événements du journal portant
   ce ``run_id`` (démarrage/fin D25, résultat Recipe, verdicts D51, transitions…) +
   présence du livrable (§3.1). Un fichier illisible rend son motif — jamais une
   synthèse vide trompeuse (contrainte d'intégration E11).
3. **Consultation bornée** — logs paginés (ARB-11/ADR-074) avec **masquage
   conservatif** des secrets évidents (ARB-11 : heuristique assumée, pas un scan
   exhaustif — dit dans l'interface) et filtres par flux.

Aucune dépendance Temporal/FastAPI ici : vues purs filesystem+journal, testables
en Tier 1. La mémoire indépendante demeure le journal (D25) ; ``runs/`` n'est qu'un
suivi technique et les journaux techniques ne remplacent jamais le journal métier.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from orchestrator.config import ModeValidation
from orchestrator.errors import DomainError
from orchestrator.features.positions import Position
from orchestrator.journal.ecrivain import EcrivainJournal
from orchestrator.journal.evenements import horodatage_courant
from orchestrator.workflows.taches import ExecutionTask

#: Sous-dossiers machines du projet (§9.1) — suivi technique et journaux.
_SOUS_RUNS = "runs"
_SOUS_LOGS = "logs/executions"

#: Suffixes des captures persistantes (alignés sur ``executors/goose.py``).
_SUFFIXE_SORTIE = ".sortie.log"
_SUFFIXE_ERREURS = ".erreurs.log"

#: Marqueur du plancher §3.1 — présence réelle exigée, lien symbolique refusé.
_MARQUEUR_LIVRABLE = "livrable.md"

#: Identifiant de run attendu au nom d'un fichier de log purgable (UUID canonique) —
#: tout autre nom est laissé intact (purge chirurgicale, jamais destructive).
_PATTERN_RUN_ID = re.compile(
    r"^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$"
)

#: Masquage conservatif des secrets évidents (ARB-11/ADR-074) — paires clé=valeur
#: ou clé: valeur autour de mots-clés sensibles, y compris « Bearer <jeton> ».
#: Heuristique assumée et documentée dans l'interface : ce n'est PAS un scan
#: exhaustif de secrets (hors périmètre E11 — aucune promesse implicite).
_MOTS_CLES_SENSIBLES = (
    "token",
    "password",
    "passwd",
    "mot_de_passe",
    "api_key",
    "apikey",
    "secret",
    "credential",
    "authorization",
    "cookie",
    "session_id",
)
# La clé reconnue peut porter préfixe/suffixe insécables (``GOOSE_TOKEN``,
# ``openai-api-key``…) : c'est la notion de « paire contenant un mot-clé sensible »
# qui prime — masquage large plutôt que fuite étroite (direction sûre, ARB-11).
def _alternative_souple(mot: str) -> str:
    """Variante d'un mot-clé tolérant tous les séparateurs usuels des journals
    techniques : ``api_key``, ``api-key``, ``api.key``, ``apiKey``… (les majuscules
    sont couvertes par l'insensibilité aux casse du motif global)."""
    parties = [re.escape(part) for part in mot.split("_")]
    return r"[-_.]?".join(parties)


_ALTERNATIVES_SECRETS = "|".join(
    _alternative_souple(mot) for mot in _MOTS_CLES_SENSIBLES
)
_PATTERN_SECRET = re.compile(
    r"(?i)([\w\-]*(?:" + _ALTERNATIVES_SECRETS + r")[\w\-]*)"
    r"(\s*[:=]\s*)(?:bearer\s+)?(\"[^\"]*\"|'[^']*'|[^\s;,]+)"
)
_MASQUE = "***masqué***"

#: Troncature des motifs affichés en liste (lisibilité — la fiche garde le détail).
_LONGUEUR_MOTIF_LISTE = 160

NiveauFlux = Literal["tout", "sortie", "erreurs"]


# -- Modèles de vue (assemblés, jamais persistés tels quels) -------------------------------


class ResumeRun(BaseModel):
    """Ligne de liste — synthèse minimale et honnête d'un run."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    fonctionnalite: str | None = None
    etape: str | None = None
    debut: str | None = None
    fin: str | None = None
    duree_s: float | None = None
    type_terminaison: str | None = None
    succes: bool | None = None  # None tant que le journal n'a rien confirmé
    motif: str | None = None
    illisible: str | None = None  # suivi technique corrompu — motif rendu tel quel


class EtapeChronologie(BaseModel):
    """Un événement du journal portant le ``run_id`` — résumé lisible."""

    model_config = ConfigDict(extra="forbid")

    horodatage: str
    categorie: str
    resume: str


class VerdictVue(BaseModel):
    """Verdict structuré consigné au journal (D51) — reformatté pour l'affichage."""

    model_config = ConfigDict(extra="forbid")

    id: str
    nature: str
    libelle: str
    verdict: str
    preuve: dict[str, Any] | None = None
    motif: str | None = None


class DisponibiliteLogs(BaseModel):
    """État borné des captures d'un run — tailles et motifs, jamais de surprise."""

    model_config = ConfigDict(extra="forbid")

    sortie: str | None = None  # chemin RELATIF si présent
    erreurs: str | None = None
    taille_sortie_octets: int | None = None
    taille_erreurs_octets: int | None = None
    motifs: list[str] = []  # absences/lectures refusées expliquées honnêtement


class FicheExecution(BaseModel):
    """Synthèse complète d'une exécution (E11-F04) — assemblée, pas persistée."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    tache: ExecutionTask
    succes: bool | None = None
    motif_resultat: str | None = None
    issue: str | None = None  # normale/anormale/forcée (événement de fin, D25)
    duree_s: float | None = None
    verdicts: list[VerdictVue] = []
    deterministe_valide: bool | None = None
    referentiel_empreinte: str | None = None
    livrable_relpath: str | None = None  # présent ET non-lié-symbole sinon None
    logs: DisponibiliteLogs
    chronologie: list[EtapeChronologie] = []
    journal_motif: str | None = None  # journal corrompu/inaccessible — chronologie partielle
    releve_le: str = ""  # horodatage UTC de la lecture (fraîcheur affichée)


class LigneLog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    numero: int
    flux: str
    texte: str
    masque: bool = False


class PageLogs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lignes: list[LigneLog] = []
    page: int = 1
    nb_pages: int = 1
    total_lignes: int = 0
    flux_retenus: list[str] = []
    motif_absence: str | None = None  # aucune source lisible — raison explicite


class ResultatListe(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resumes: list[ResumeRun] = []
    nb_total: int = 0
    purges: int = 0  # fichiers de logs expirés supprimés lors de cette lecture
    journal_motif: str | None = None
    releve_le: str = ""


# -- Helpers ------------------------------------------------------------------------------


def dossier_logs(racine: Path) -> Path:
    return racine / ".orchestrator" / _SOUS_LOGS


def chemin_log(racine: Path, run_id: str, flux: NiveauFlux) -> Path:
    suffixe = _SUFFIXE_SORTIE if flux in ("tout", "sortie") else _SUFFIXE_ERREURS
    return dossier_logs(racine) / f"{run_id}{suffixe}"


def _parser_iso(valeur: str | None) -> datetime | None:
    if not valeur:
        return None
    try:
        return datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    except ValueError:
        return None


def calculer_duree_s(debut: str | None, fin: str | None) -> float | None:
    """Durée en secondes (1 décimale) entre deux horodatages ISO-8601 UTC —
    ``None`` si l'un des bornes manque ou est illisible (jamais devinée)."""
    depart, arrivee = _parser_iso(debut), _parser_iso(fin)
    if depart is None or arrivee is None:
        return None
    return round((arrivee - depart).total_seconds(), 1)


def formater_duree(duree_s: float | None) -> str:
    """Durée lisible en français (« 2 h 05 min 12 s », « 12,4 s», « — »)."""
    if duree_s is None:
        return "—"
    absolue = abs(duree_s)
    secondes = int(absolue)
    heures, reste = divmod(secondes, 3600)
    minutes, sec = divmod(reste, 60)
    fraction = absolue - secondes
    if heures:
        return f"{heures} h {minutes:02d} min {sec:02d} s"
    if minutes:
        return f"{minutes} min {sec:02d} s"
    if fraction >= 0.05:
        return f"{sec},{int(round(fraction * 10))} s"
    return f"{sec} s"


def masquer(texte: str) -> tuple[str, bool]:
    """Masquage conservatif des secrets évidents (ARB-11) — retourne ``(texte,
    masqué)``. Seules les paires clé=valeur/valeur autour de mots-clés sensibles
    sont touchées ; le reste est montré tel quel (lisibilité du diagnostic)."""
    remplace = _PATTERN_SECRET.sub(
        lambda m: f"{m.group(1)}{m.group(2)}{_MASQUE}", texte
    )
    return remplace, remplace != texte


# -- Purge paresseuse (ARB-02/ADR-066) ----------------------------------------------------


def purger_logs(racine: Path, jours: int) -> tuple[int, str | None]:
    """Supprime les captures expireées — déclenchée **à la lecture** (aucun cron,
    ADR-066). Chirurgicale : seuls les fichiers ``<uuid>.sortie.log`` /
    ``<uuid>.erreurs.log`` dans ``.orchestrator/logs/executions`` sont candidats ;
    les liens symboliques et noms non conformes sont laissés intacts (§11.3).

    Retourne ``(nombre_purgé, motif_du_premier_échec_ou_None)`` — un fichier
    indélébile n'interrompt jamais la consultation."""
    dossier = dossier_logs(racine)
    if not dossier.is_dir() or dossier.is_symlink():
        return 0, None
    seuil = datetime.now(UTC).timestamp() - max(jours, 1) * 86_400
    purges = 0
    motif: str | None = None
    for candidat in sorted(dossier.iterdir()):
        try:
            infos = candidat.lstat()  # jamais de suivi de lien (protocole §11.3)
            if candidat.is_symlink():
                continue  # lien symbolique — laissé intact, jamais purgé ni suivi
            if not candidat.name.endswith((_SUFFIXE_SORTIE, _SUFFIXE_ERREURS)):
                continue
            tampon = candidat.name.removesuffix(_SUFFIXE_SORTIE).removesuffix(_SUFFIXE_ERREURS)
            if not _PATTERN_RUN_ID.match(tampon):
                continue  # nom tiers — jamais touché
            if infos.st_mtime >= seuil:
                continue
            candidat.unlink()
            purges += 1
        except OSError as exc:
            motif = motif or f"purge impossible pour « {candidat.name} » ({type(exc).__name__})"
    return purges, motif


# -- Lecture du suivi technique et du journal ---------------------------------------------


def _charger_tache(chemin: Path) -> tuple[ExecutionTask | None, str | None]:
    """``runs/<run-id>.json`` — ``(tâche, motif_si_illisible)`` : JSON invalide ou
    tâche non conforme au contrat clos → motif honnête, jamais un repli silencieux."""
    try:
        brut = json.loads(chemin.read_text(encoding="utf-8"))
        return ExecutionTask.model_validate(brut), None
    except (OSError, ValueError) as exc:
        return None, f"suivi technique illisible ({type(exc).__name__})"


def _evenements_du_run(ecrivain: EcrivainJournal, run_id: str) -> list[Any]:
    return [
        evenement
        for evenement in ecrivain.lire_evenements()
        if isinstance(evenement.donnees, dict) and evenement.donnees.get("run_id") == run_id
    ]


def _resume_evenement(categorie: str, donnees: dict[str, Any]) -> str:
    """Résumé lisible d'un événement — vocabulaire métier, sans identité d'acteur (D16)."""
    phase = donnees.get("phase")
    if categorie == "Démarrage et fin des exécutions":
        if phase == "demarrage":
            etape_declaree = donnees.get("etape", "?")
            recipe_declaree = donnees.get("recipe_reference", "?")
            return f"démarrage — étape {etape_declaree}, Recipe {recipe_declaree}"
        if phase == "fin":
            issue = donnees.get("issue", "?")
            motif = donnees.get("motif")
            detalle = f" — {motif}" if motif else ""
            return f"terminaison « {issue} »{detalle}"
    if categorie == "Résultats des Recipes":
        succes = "réussite" if donnees.get("succes") else "échec"
        motif = donnees.get("motif")
        return f"Recipe en {succes}" + (f" — {motif}" if motif else "")
    if categorie == "Résultats des validations":
        valide = "valide" if donnees.get("deterministe_valide") else "NON valide"
        motif = donnees.get("motif_echec")
        return f"validation déterministe {valide}" + (f" — {motif}" if motif else "")
    if categorie == "Erreurs techniques et fonctionnelles":
        return str(donnees.get("motif") or donnees.get("nature") or "erreur classée")
    if categorie == "Transitions":
        return f"transition {donnees.get('source', '?')} → {donnees.get('cible', '?')}"
    if categorie == "Décisions humaines":
        return f"décision « {donnees.get('decision', '?')} »"
    if categorie == "Reprises":
        return "reprise demandée"
    return "; ".join(f"{cle}={valeur}" for cle, valeur in list(donnees.items())[:4])


def _verdicts_des_events(evenements: list[Any]) -> tuple[list[VerdictVue], bool | None, str | None]:
    """Verdicts D51 du run (dernier événement de validation trouvé) + empreinte
    du référentiel qualité évalué (E11-F05) — absents si aucune validation consignée."""
    for evenement in reversed(evenements):
        if evenement.categorie.value != "Résultats des validations":
            continue
        donnees = evenement.donnees
        verdicts: list[VerdictVue] = []
        for brut in donnees.get("criteres") or []:
            if isinstance(brut, dict):
                verdicts.append(VerdictVue.model_validate(brut))
        return verdicts, donnees.get("deterministe_valide"), donnees.get("referentiel_empreinte")
    return [], None, None


def _disponibilite_logs(racine: Path, run_id: str) -> DisponibiliteLogs:
    disponibilite = DisponibiliteLogs()
    paires_flux = (("sortie", "taille_sortie_octets"), ("erreurs", "taille_erreurs_octets"))
    for flux, attribut_taille in paires_flux:
        chemin = chemin_log(racine, run_id, flux)  # type: ignore[arg-type]
        suffixe = _SUFFIXE_SORTIE if flux == "sortie" else _SUFFIXE_ERREURS
        relatif = f".orchestrator/{_SOUS_LOGS}/{run_id}{suffixe}"
        try:
            if chemin.is_symlink():
                disponibilite.motifs.append(
                    f"log {flux} lié par lien symbolique — lecture refusée (§11.3)"
                )
                continue
            if not chemin.exists():
                disponibilite.motifs.append(
                    f"pas de log {flux} pour ce run — exécuteur factice, échec avant "
                    "création du processus, ou rétention expirée (purge paresseuse, ADR-066)"
                )
                continue
            setattr(disponibilite, attribut_taille, chemin.stat().st_size)
            setattr(disponibilite, flux, relatif)
        except OSError as exc:
            disponibilite.motifs.append(f"log {flux} illisible ({type(exc).__name__})")
    return disponibilite


# -- Vues composées ------------------------------------------------------------------------


def lister_executions(
    racine: Path,
    *,
    jours_conservation: int = 30,
    limite: int | None = None,
) -> ResultatListe:
    """Runs du projet, plus récents d'abord — purge paresseuse déclenchée ici
    (ARB-02), suivi technique lu fichier à fichier (un illisible rend son motif,
    les autres restent visibles), jointuré du journal quand il se replay correctement.

    ``limite`` borne le nombre de lignes retournées (pagination serveur simple —
    ARB-11) ; ``nb_total`` compte l'ensemble avant troncature."""
    purges, _motif_purge = purger_logs(racine, jours_conservation)
    dossier_runs = racine / ".orchestrator" / _SOUS_RUNS
    resumes: list[ResumeRun] = []
    bruts: list[tuple[float, Path]] = []
    if dossier_runs.is_dir() and not dossier_runs.is_symlink():
        for chemin in dossier_runs.glob("*.json"):
            try:
                mtime = chemin.lstat().st_mtime
            except OSError:
                mtime = 0.0
            bruts.append((mtime, chemin))
    bruts.sort(key=lambda paire: paire[0], reverse=True)

    journal_motif: str | None = None
    index_journal: dict[str, dict[str, Any]] = {}
    try:
        for evenement in EcrivainJournal(racine).lire_evenements():
            run_id = evenement.donnees.get("run_id")
            if not isinstance(run_id, str):
                continue
            entree = index_journal.setdefault(run_id, {})
            if evenement.categorie.value == "Démarrage et fin des exécutions":
                if evenement.donnees.get("phase") == "fin":
                    entree["issue"] = evenement.donnees.get("issue")
            elif evenement.categorie.value == "Résultats des Recipes":
                entree["succes"] = evenement.donnees.get("succes")
                entree["motif"] = evenement.donnees.get("motif")
    except (DomainError, OSError, ValueError) as exc:
        # Replay dégradé assumé : la liste des runs survit au journal corrompu, avec motif.
        journal_motif = (
            f"journal non rejouable ({type(exc).__name__}) — succès/motifs indisponibles"
        )

    for _mtime, chemin in bruts:
        tache, illisible = _charger_tache(chemin)
        if tache is None:
            resumes.append(
                ResumeRun(run_id=chemin.stem, illisible=illisible or "suivi illisible")
            )
            continue
        joint = index_journal.get(tache.run_id, {})
        motif = joint.get("motif")
        resumes.append(
            ResumeRun(
                run_id=tache.run_id,
                fonctionnalite=tache.fonctionnalite,
                etape=tache.etape.value,
                debut=tache.debut,
                fin=tache.fin,
                duree_s=calculer_duree_s(tache.debut, tache.fin),
                type_terminaison=tache.type_terminaison,
                succes=joint.get("succes"),
                motif=(str(motif)[:_LONGUEUR_MOTIF_LISTE] if motif else None),
            )
        )
    resumes.sort(key=lambda ligne: ligne.debut or "", reverse=True)
    nb_total = len(resumes)
    if limite is not None:
        resumes = resumes[: max(limite, 0)]
    return ResultatListe(
        resumes=resumes,
        nb_total=nb_total,
        purges=purges,
        journal_motif=journal_motif,
        releve_le=horodatage_courant(),
    )


def lire_fiche(racine: Path, run_id: str) -> FicheExecution | None:
    """Synthèse complète d'un run — ``None`` si le suivi technique est absent
    (hypothèse honnête : run inconnu de ce projet). Journal inaccessible ⇒
    ``journal_motif`` posé, synthèse partielle mais loyale."""
    chemin = racine / ".orchestrator" / _SOUS_RUNS / f"{run_id}.json"
    tache, illisible = _charger_tache(chemin)
    if tache is None:
        if illisible and chemin.exists():
            # Suivi présent mais corrompu : fiche dégradée plutôt qu'absence mensongère.
            return FicheExecution(
                run_id=run_id,
                tache=_tache_minimale(run_id),
                logs=DisponibiliteLogs(motifs=[illisible]),
                journal_motif=illisible,
                releve_le=horodatage_courant(),
            )
        return None

    journal_motif: str | None = None
    try:
        evenements = _evenements_du_run(EcrivainJournal(racine), run_id)
    except (DomainError, OSError, ValueError) as exc:
        # Chronologie indisponible — la synthèse reste loyale sur ce qui est lisible.
        evenements = []
        journal_motif = f"journal non rejouable ({type(exc).__name__}) — chronologie indisponible"

    succes: bool | None = None
    motif_resultat: str | None = None
    issue: str | None = None
    for evenement in evenements:
        if evenement.categorie.value == "Résultats des Recipes":
            succes = evenement.donnees.get("succes")
            motif_resultat = evenement.donnees.get("motif")
        elif (
            evenement.categorie.value == "Démarrage et fin des exécutions"
            and evenement.donnees.get("phase") == "fin"
        ):
            issue = evenement.donnees.get("issue")
    verdicts, deterministe, referentiel_empreinte = _verdicts_des_events(evenements)

    # Livrable §3.1 — chemin relatif construit depuis la racine effective.
    relatif = f"states/{tache.etape.value}/{tache.fonctionnalite}/{_MARQUEUR_LIVRABLE}"
    absolue = racine / relatif
    livrable = relatif if (absolue.exists() and not absolue.is_symlink()) else None

    return FicheExecution(
        run_id=run_id,
        tache=tache,
        succes=succes,
        motif_resultat=motif_resultat,
        issue=issue or tache.type_terminaison,
        duree_s=calculer_duree_s(tache.debut, tache.fin),
        verdicts=verdicts,
        deterministe_valide=deterministe,
        referentiel_empreinte=referentiel_empreinte,
        livrable_relpath=livrable,
        logs=_disponibilite_logs(racine, run_id),
        chronologie=[
            EtapeChronologie(
                horodatage=evenement.horodatage,
                categorie=evenement.categorie.value,
                resume=_resume_evenement(evenement.categorie.value, evenement.donnees),
            )
            for evenement in evenements
        ],
        journal_motif=journal_motif or illisible,
        releve_le=horodatage_courant(),
    )


def _tache_minimale(run_id: str) -> ExecutionTask:
    """Tâche squelettique pour une fiche dégradée (suivi corrompu) — seul le
    ``run_id`` est connu, le reste en valeurs neutres : l'interface affiche le
    motif, pas des données inventées."""
    return ExecutionTask(
        run_id=run_id,
        projet="",
        fonctionnalite="",
        etape=Position.BACKLOG,
        recipe_reference="",
        criteres=[],
        mode=ModeValidation.HUMAIN,
        executer="?",
    )


def lire_logs(
    racine: Path,
    run_id: str,
    *,
    niveau: NiveauFlux = "tout",
    page: int = 1,
    lignes_par_page: int = 200,
    masquer_secrets: bool = True,
    jours_conservation: int = 30,
) -> PageLogs:
    """Consultation bornée des captures d'un run (REC-012 inclus) — purge
    paresseuse déclenchée, pagination stricte (page bornée à [1..nb_pages]),
    masquage conservatif des secrets évidents (heuristique documentée, ARB-11).

    Une source absente ou illisible est expliquée dans ``motif_absence`` — jamais
    un silence trompeur (« aucun log » serait faux si l'autre flux existe)."""
    purger_logs(racine, jours_conservation)
    flux_retenus: list[NiveauFlux | Literal["sortie", "erreurs"]] = (
        ["sortie", "erreurs"] if niveau == "tout" else [niveau]  # type: ignore[list-item]
    )
    etiquettes = {"sortie": "stdout", "erreurs": "stderr"}
    toutes: list[LigneLog] = []
    manquants: list[str] = []
    for flux in flux_retenus:
        chemin = chemin_log(racine, run_id, flux)  # type: ignore[arg-type]
        etiquette = etiquettes.get(str(flux), str(flux))
        try:
            if chemin.is_symlink():
                manquants.append(
                    f"log {etiquette} lié par lien symbolique — lecture refusée (§11.3)"
                )
                continue
            if not chemin.exists():
                manquants.append(f"pas de log {etiquette} pour ce run")
                continue
            texte = chemin.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            manquants.append(f"log {etiquette} illisible ({type(exc).__name__})")
            continue
        for ligne in texte.splitlines():
            contenu, masque = masquer(ligne) if masquer_secrets else (ligne, False)
            toutes.append(
                LigneLog(numero=len(toutes) + 1, flux=etiquette, texte=contenu, masque=masque)
            )

    borne = max(lignes_par_page, 1)
    total = len(toutes)
    nb_pages = max((total + borne - 1) // borne, 1)
    page_bornee = min(max(page, 1), nb_pages)
    debut = (page_bornee - 1) * borne
    motif_absence: str | None = None
    if total == 0:
        motif_absence = (
            "aucune capture lisible pour ce run"
            + (f" ({' ; '.join(manquants)})" if manquants else "")
            + " — exécuteur factice, échec avant création du processus, ou rétention "
            "expirée (purge paresseuse à la lecture, ADR-066)."
        )
    return PageLogs(
        lignes=toutes[debut : debut + borne],
        page=page_bornee,
        nb_pages=nb_pages,
        total_lignes=total,
        flux_retenus=[etiquettes.get(str(flux), str(flux)) for flux in flux_retenus],
        motif_absence=motif_absence,
    )
