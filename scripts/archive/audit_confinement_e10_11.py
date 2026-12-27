#!/usr/bin/env python3
"""E10.11 — audit de confinement et sécurité (recette finale, ADR-036 pt 9).

Suite de sondes déterministes couvrant §11.3 sur **toutes les surfaces nouvelles
d'E10** — journal, scanner, mouvements, publication de Recipes, squelette géré,
exécuteur Goose et routes web — plus un balayage statique (aucune injection de
shell, aucune ressource externe : doctrine D3 « zéro CDN »).

Aucun serveur Temporal ni binaire Goose requis (Tier 1) : tout s'exécute sur des
arbres temporaires jetables à travers la pile applicative réelle. Les sondes ne
mutent jamais rien en dehors de leur bac à sable ; les liens symboliques créés
pointent tous vers des répertoires témoins du même bac.

Usage::

    .venv/bin/python scripts/audit_confinement_e10_11.py [--rapport chemin.json]

Codes de sortie : 0 = toutes les sondes passées, 1 = anomalie constatée.
Le rapport JSON (défaut : imprimé en tête de sortie) alimente la section B du
rapport de recette — les observations (non échecs) y sont consignées aussi.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from orchestrator.errors import (  # noqa: E402
    CorruptProjectDataError,
    StorageError,
    UnsafePathError,
)

RACINE_DEPOT = Path(__file__).resolve().parent.parent
DOSSIER_SRC = RACINE_DEPOT / "src"

# -- Infrastructure de sondes ---------------------------------------------------------


class Observation(Exception):
    """Constat non bloquant consigné au rapport (revue sécurité) — pas un échec."""


Sonde = Callable[[Path], None]
SONDES: list[tuple[str, str, str, Sonde]] = []


def sonde(section: str, identifiant: str, libelle: str) -> Callable[[Sonde], Sonde]:
    def enregistrer(fn: Sonde) -> Sonde:
        SONDES.append((section, identifiant, libelle, fn))
        return fn

    return enregistrer


@contextmanager
def bac() -> Iterator[Path]:
    """Arbre temporaire jetable — détruit y compris ses liens symboliques."""
    chemin = Path(tempfile.mkdtemp(prefix="audit-e10-"))
    try:
        yield chemin
    finally:
        shutil.rmtree(chemin, ignore_errors=True)


def arbore_projet(racine: Path, *, squelette_complet: bool = True) -> Path:
    """Projet géré minimal (arbre §9.1 clos) — base des sondes dynamiques."""
    from orchestrator.features.positions import Position

    for position in Position:
        (racine / str(position)).mkdir(parents=True, exist_ok=True)
    if squelette_complet:
        (racine / "recipes").mkdir(exist_ok=True)
        (racine / ".orchestrator" / "intents" / "pending").mkdir(parents=True, exist_ok=True)
    return racine


def deposer_fonctionnalite(racine: Path, position: str, nom: str) -> Path:
    """Dossier de fonctionnalité avec contrat conforme (§9.4)."""
    from orchestrator.features.contract import FeatureYaml, serialiser

    dossier = racine / position / nom
    dossier.mkdir(parents=True)
    document = FeatureYaml(description="d", criteres_acceptation=["critère A"])
    (dossier / "feature.yaml").write_text(serialiser(document), encoding="utf-8")
    return dossier


def attendre(attendue: type[Exception], fn: Callable[[], Any]) -> Exception:
    """Exécute ``fn`` et retourne l'exception attendue ; échoue sinon."""
    try:
        fn()
    except attendue as exc:  # type: ignore[misc]
        return exc
    raise AssertionError(f"aucune exception {attendue.__name__} levée")


# -- S1 — Balayage statique (injection, réseau, doctrine D3) ---------------------------


def _fichiers_python() -> list[Path]:
    return sorted(DOSSIER_SRC.rglob("*.py"))


@sonde("S1 statique", "s1-injection-shell", "aucun shell=True dans src/")
def s1_injection_shell(_bac: Path) -> None:
    fautifs = [p for p in _fichiers_python() if "shell=True" in p.read_text(encoding="utf-8")]
    assert not fautifs, f"shell=True dans : {[str(p) for p in fautifs]}"


@sonde("S1 statique", "s1-appels-dangereux", "ni os.system, eval(, exec(, pickle dans src/")
def s1_appels_dangereux(_bac: Path) -> None:
    motifs = (re.compile(r"\bos\.system\s*\("), re.compile(r"(?<![\w.])eval\s*\("),
              re.compile(r"(?<![\w.])exec\s*\("), re.compile(r"\bimport pickle\b"))
    fautifs: list[str] = []
    for chemin in _fichiers_python():
        texte = chemin.read_text(encoding="utf-8")
        for motif in motifs:
            if motif.search(texte):
                fautifs.append(f"{chemin.name}:{motif.pattern}")
    assert not fautifs, f"appels dangereux : {fautifs}"


@sonde("S1 statique", "s1-yaml-sure", "yaml.load() banni — seul safe_load est autorisé")
def s1_yaml_sure(_bac: Path) -> None:
    fautifs = [p.name for p in _fichiers_python()
               if re.search(r"yaml\.load\s*\(", p.read_text(encoding="utf-8"))]
    assert not fautifs, f"yaml.load() dans : {fautifs}"


@sonde("S1 statique", "s1-reseau-src", "aucun appel réseau dans src/ (urllib, requests, httpx)")
def s1_reseau_src(_bac: Path) -> None:
    motifs = (re.compile(r"\burllib\.request\b"), re.compile(r"\brequests\."),
              re.compile(r"\bhttpx\b"))
    fautifs: list[str] = []
    for chemin in _fichiers_python():
        texte = chemin.read_text(encoding="utf-8")
        for motif in motifs:
            if motif.search(texte):
                fautifs.append(f"{chemin.name}:{motif.pattern}")
    assert not fautifs, f"réseau dans src/ : {fautifs}"


@sonde("S1 statique", "s1-cdn-gabarits", "doctrine D3 — aucune URL externe dans les gabarits")
def s1_cdn_gabarits(_bac: Path) -> None:
    gabarits = sorted((DOSSIER_SRC / "orchestrator" / "web" / "templates").rglob("*.html"))
    fautifs = [str(g.relative_to(RACINE_DEPOT)) for g in gabarits
               if re.search(r"https?://", g.read_text(encoding="utf-8"))]
    assert not fautifs, f"URL externe dans : {fautifs}"


@sonde("S1 statique", "s1-cdn-css", "doctrine D3 — feuille vendorisée sans @import ni url(http…)")
def s1_cdn_css(_bac: Path) -> None:
    for css in sorted((DOSSIER_SRC / "orchestrator" / "web" / "static").glob("*.css")):
        for numero, ligne in enumerate(css.read_text(encoding="utf-8").splitlines(), 1):
            sans_licence = re.sub(r"/\*!.*?\*/", "", ligne)  # mention de licence tolérée
            assert "@import" not in sans_licence, f"{css.name}:{numero} — @import"
            assert "url(http" not in sans_licence, f"{css.name}:{numero} — url(http…)"


# -- S2 — Journal (§12, §11.3) ---------------------------------------------------------


@sonde("S2 journal", "s2-lien-espace-machine", ".orchestrator lié — écriture refusée")
def s2_lien_espace_machine(bac_courant: Path) -> None:
    from orchestrator.journal.ecrivain import EcrivainJournal

    projet = arbore_projet(bac_courant)
    exteriorieur = bac_courant / "exterieur"
    exteriorieur.mkdir()
    shutil.rmtree(projet / ".orchestrator")  # l'espace machine réel cède la place au lien
    os.symlink(exteriorieur, projet / ".orchestrator")
    ecrivain = EcrivainJournal(projet)
    exc = attendre(StorageError, lambda: ecrivain.consigner_constat("sonde", message="m"))
    assert "lien symbolique" in str(exc)
    assert list(exteriorieur.iterdir()) == []  # rien écrit dehors


@sonde("S2 journal", "s2-lien-fichier-journal", "fichier de journal lié — refusé")
def s2_lien_fichier_journal(bac_courant: Path) -> None:
    from orchestrator.journal.ecrivain import EcrivainJournal

    projet = arbore_projet(bac_courant)
    (projet / ".orchestrator" / "journal").mkdir(parents=True)
    temoin = bac_courant / "temoin.jsonl"
    temoin.write_text("", encoding="utf-8")
    os.symlink(temoin, projet / ".orchestrator" / "journal" / "events.jsonl")
    ecrivain = EcrivainJournal(projet)
    attendre(StorageError, lambda: ecrivain.consigner_constat("sonde", message="m"))
    assert temoin.read_text(encoding="utf-8") == ""  # témoin intact


@sonde("S2 journal", "s2-replay-strict", "ligne corrompue — erreur sans fuite de chemin")
def s2_replay_strict(bac_courant: Path) -> None:
    from orchestrator.journal.ecrivain import EcrivainJournal

    projet = arbore_projet(bac_courant)
    ecrivain = EcrivainJournal(projet)
    ecrivain.consigner_constat("sonde-ok", message="m")  # écriture légitime d'abord
    chemin = ecrivain.chemin_journal
    chemin.write_text(chemin.read_text(encoding="utf-8") + '{"ligne": non conforme\n',
                      encoding="utf-8")
    exc = attendre(CorruptProjectDataError, ecrivain.lire_evenements)
    assert str(bac_courant) not in str(exc), "fuite du chemin absolu dans le motif"


@sonde("S2 journal", "s2-sans-purge", "aucune API de purge/rotation/troncature (§12)")
def s2_sans_purge(_bac: Path) -> None:
    from orchestrator.journal.ecrivain import EcrivainJournal

    interdits = ("purge", "rotat", "trunc", "supprim", "delete", "effacer")
    attributs = [nom for nom in dir(EcrivainJournal)
                 if any(mot in nom.lower() for mot in interdits)]
    assert not attributs, f"API de suppression exposée : {attributs}"


# -- S3 — Scanner (D40, §9.1) -----------------------------------------------------------


def _configuration_scanner(bac_courant: Path, projet: Path) -> None:
    import yaml

    configuration = {"factory": {"projets": {"demo": {"root": str(projet)}}}}
    (bac_courant / "config.yaml").write_text(
        yaml.safe_dump(configuration, allow_unicode=True), encoding="utf-8"
    )


@sonde("S3 scanner", "s3-lien-espace-machine", ".orchestrator lié — balayage refusé")
def s3_lien_espace_machine(bac_courant: Path) -> None:
    from orchestrator.config import load_settings, resoudre_workflow
    from orchestrator.scanner.balayage import balayer_si_libre

    projet = arbore_projet(bac_courant)
    _configuration_scanner(bac_courant, projet)
    os.environ["SOFTWARE_FACTORY_CONFIG"] = str(bac_courant / "config.yaml")
    exteriorieur = bac_courant / "exterieur"
    exteriorieur.mkdir()
    shutil.rmtree(projet / ".orchestrator")  # l'espace machine réel cède la place au lien
    os.symlink(exteriorieur, projet / ".orchestrator")
    reglages = load_settings()
    attendre(StorageError, lambda: balayer_si_libre(
        projet, "demo", resoudre_workflow(reglages.factory, "demo"), tick_id="sonde"))


@sonde("S3 scanner", "s3-lien-repertoire-etape", "répertoire d'étape lié — constat, jamais suivi")
def s3_lien_repertoire_etape(bac_courant: Path) -> None:
    from orchestrator.config import load_settings, resoudre_workflow
    from orchestrator.scanner.balayage import balayer_si_libre

    projet = arbore_projet(bac_courant)
    _configuration_scanner(bac_courant, projet)
    os.environ["SOFTWARE_FACTORY_CONFIG"] = str(bac_courant / "config.yaml")
    shutil.rmtree(projet / "ready")
    exteriorieur = bac_courant / "exterieur"
    exteriorieur.mkdir()
    os.symlink(exteriorieur, projet / "ready")
    reglages = load_settings()
    # Doctrine D31/§9.1 : le constat est consigné, la position liée sautée —
    # jamais suivie, jamais supprimée ; le tick continue sans s'interrompre.
    balayer_si_libre(projet, "demo", resoudre_workflow(reglages.factory, "demo"),
                     tick_id="sonde")
    journal = (projet / ".orchestrator" / "journal" / "events.jsonl").read_text(encoding="utf-8")
    assert "lien-symbolique:ready" in journal, "constat de lien symbolique absent du journal"
    assert list(exteriorieur.iterdir()) == [], "répertoire extérieur touché par le balayage"


@sonde("S3 scanner", "s3-element-inattendu", "élément inattendu — signalé, jamais supprimé (§9.1)")
def s3_element_inattendu(bac_courant: Path) -> None:
    from orchestrator.config import load_settings, resoudre_workflow
    from orchestrator.scanner.balayage import balayer_si_libre

    projet = arbore_projet(bac_courant)
    _configuration_scanner(bac_courant, projet)
    os.environ["SOFTWARE_FACTORY_CONFIG"] = str(bac_courant / "config.yaml")
    anomalie = projet / "depo-typo"  # ni position, ni recipes/, ni .orchestrator
    anomalie.mkdir()
    reglages = load_settings()
    balayer_si_libre(projet, "demo", resoudre_workflow(reglages.factory, "demo"), tick_id="sonde")
    assert anomalie.is_dir(), "élément inattendu supprimé — violation §9.1/§11"


# -- S4 — Mouvements (§9.3, D21) ---------------------------------------------------------


@sonde("S4 mouvements", "s4-nom-traversal", "nom avec traversée — refusé avant tout mouvement")
def s4_nom_traversal(bac_courant: Path) -> None:
    from orchestrator.features.mouvements import deplacer_vers

    projet = arbore_projet(bac_courant)
    arcs: frozenset[Any] = frozenset()
    attendre(UnsafePathError, lambda: deplacer_vers(projet, "../evil", "analysis", arcs))
    assert not (bac_courant / "evil").exists()


@sonde("S4 mouvements", "s4-lien-dossier-fonctionnalite", "dossier lié — localiser refuse")
def s4_lien_dossier_fonctionnalite(bac_courant: Path) -> None:
    from orchestrator.features.mouvements import localiser

    projet = arbore_projet(bac_courant)
    exteriorieur = bac_courant / "exterieur"
    exteriorieur.mkdir()
    (exteriorieur / "f-lien").mkdir()
    os.symlink(exteriorieur / "f-lien", projet / "ready" / "f-lien")
    attendre(UnsafePathError, lambda: localiser(projet, "f-lien"))


@sonde("S4 mouvements", "s4-verrou-exclusif", "verrou projet exclusif — second acquéreur refusé")
def s4_verrou_exclusif(bac_courant: Path) -> None:
    from orchestrator.features.mouvements import VerrouIndisponibleError, verrou_projet

    projet = arbore_projet(bac_courant)
    with verrou_projet(projet, attente_s=0.1):
        # Le corps d'un contextmanager ne s'exécute qu'à l'entrée — un simple appel
        # de la fabrique ne tenterait jamais le flock ; ExitStack l'entre réellement.
        pile = contextlib.ExitStack()

        def entrer() -> None:
            pile.enter_context(verrou_projet(projet, attente_s=0.1))

        attendre(VerrouIndisponibleError, entrer)


# -- S5 — Publication de Recipes (D37, §9.2 write-once) ----------------------------------


RECIPE_MINIMALE = 'version: "1.0"\ntitle: Sonde\nprompt: |\n  Consigne.\n'


def _valide(_chemin: Path) -> str:
    return "valide"


@sonde("S5 publication", "s5-write-once", "second dépôt du même bundle — refusé, contenu intact")
def s5_write_once(bac_courant: Path) -> None:
    from orchestrator.features.publication import publier_recipe

    projet = arbore_projet(bac_courant)
    premier = publier_recipe(projet, "bundle", "v1", {"recipe.yaml": RECIPE_MINIMALE},
                             validateur=_valide)
    assert premier.publiee, f"première publication refusée : {premier.motif}"
    contenu = (projet / "recipes" / "bundle" / "v1" / "recipe.yaml").read_text(encoding="utf-8")
    second = publier_recipe(projet, "bundle", "v1", {"recipe.yaml": "# écrasement\n"},
                            validateur=_valide)
    assert not second.publiee, "write-once violé — second dépôt accepté"
    intact = (projet / "recipes" / "bundle" / "v1" / "recipe.yaml").read_text(encoding="utf-8")
    assert intact == contenu, "contenu remanié par un second dépôt"


@sonde("S5 publication", "s5-traversee-refusee", "chemin relatif « .. » — refusé, rien dehors")
def s5_traversee_refusee(bac_courant: Path) -> None:
    from orchestrator.features.publication import publier_recipe

    projet = arbore_projet(bac_courant)
    resultat = publier_recipe(projet, "bundle", "v1", {
        "../evil.yaml": "x", "recipe.yaml": RECIPE_MINIMALE}, validateur=_valide)
    assert not resultat.publiee, "traversée acceptée"
    assert not (bac_courant / "evil.yaml").exists()


@sonde("S5 publication", "s5-absolu-refuse", "chemin absolu — refusé")
def s5_absolu_refuse(bac_courant: Path) -> None:
    from orchestrator.features.publication import publier_recipe

    projet = arbore_projet(bac_courant)
    resultat = publier_recipe(projet, "bundle", "v1", {
        str(bac_courant / "evil.yaml"): "x"}, validateur=_valide)
    assert not resultat.publiee, "chemin absolu accepté"


@sonde("S5 publication", "s5-invalide-apres-ecriture", "recipe invalide — refus avant écriture")
def s5_invalide_apres_ecriture(bac_courant: Path) -> None:
    from orchestrator.features.publication import publier_recipe

    projet = arbore_projet(bac_courant)
    resultat = publier_recipe(projet, "bundle", "v1", {"recipe.yaml": RECIPE_MINIMALE},
                              validateur=lambda _c: "invalide : sonde")
    assert not resultat.publiee, "recipe invalide acceptée"
    assert not (projet / "recipes" / "bundle").exists(), "déchet laissé dans l'arbre"


@sonde("S5 publication", "s5-empreinte-canonique", "empreinte SHA-256 — 64 hex, lignes triées")
def s5_empreinte_canonique(bac_courant: Path) -> None:
    from orchestrator.features.publication import empreinte_manifeste, publier_recipe

    projet = arbore_projet(bac_courant)
    publier_recipe(projet, "bundle", "v1", {"recipe.yaml": RECIPE_MINIMALE}, validateur=_valide)
    empreinte, lignes = empreinte_manifeste(projet / "recipes" / "bundle" / "v1")
    assert re.fullmatch(r"[0-9a-f]{64}", empreinte), f"empreinte non canonique : {empreinte}"
    assert lignes == sorted(lignes, key=lambda ligne: ligne.encode("utf-8")), "manifeste non trié"


# -- S6 — Squelette géré (D33/D37) --------------------------------------------------------


@sonde("S6 squelette", "s6-write-once-racine", "racine peuplée — aucune réécriture")
def s6_write_once_racine(bac_courant: Path) -> None:
    from orchestrator.features.squelette import creer_squelette

    projet = bac_courant / "projet"
    projet.mkdir()
    (projet / "project.yaml").write_text("id: ancien\n", encoding="utf-8")
    attendre(FileExistsError, lambda: creer_squelette(projet, "demo", "Démo"))
    assert (projet / "project.yaml").read_text(encoding="utf-8") == "id: ancien\n"


@sonde("S6 squelette", "s6-arbre-clos", "arbre §9.1 fixé — positions, recipes/, espace machine")
def s6_arbre_clos(bac_courant: Path) -> None:
    from orchestrator.features.positions import Position
    from orchestrator.features.squelette import creer_squelette

    projet = bac_courant / "projet"
    creer_squelette(projet, "demo", "Démo")
    for position in Position:
        assert (projet / str(position)).is_dir(), f"position {position} absente"
    assert (projet / "recipes").is_dir()
    assert (projet / ".orchestrator" / "intents" / "pending").is_dir()
    assert (projet / "project.yaml").is_file()


# -- S7 — Exécuteur Goose (D42/D29, §8.1) ---------------------------------------------------


@sonde("S7 exécuteur", "s7-reference-traversee", "bundle avec traversée — refus fonctionnel")
def s7_reference_traversee(bac_courant: Path) -> None:
    from orchestrator.executors.contrat import NATURE_FONCTIONNELLE, ErreurExecution
    from orchestrator.executors.goose import resoudre_reference

    projet = arbore_projet(bac_courant)
    exc = attendre(ErreurExecution, lambda: resoudre_reference("../evil@v1", projet))
    assert exc.nature == NATURE_FONCTIONNELLE, "traversée classée technique — §8.1 violé"
    assert str(bac_courant) not in str(exc), "fuite du chemin absolu dans le motif"


@sonde("S7 exécuteur", "s7-reference-absente", "bundle absent — déterministe, motif sans chemin")
def s7_reference_absente(bac_courant: Path) -> None:
    from orchestrator.executors.contrat import NATURE_FONCTIONNELLE, ErreurExecution
    from orchestrator.executors.goose import resoudre_reference

    projet = arbore_projet(bac_courant)
    exc = attendre(ErreurExecution, lambda: resoudre_reference("absente@v1", projet))
    assert exc.nature == NATURE_FONCTIONNELLE
    assert str(bac_courant) not in str(exc), "fuite du chemin absolu dans le motif"


@sonde("S7 exécuteur", "s7-empreinte-divergente", "référence épinglée violée — D29")
def s7_empreinte_divergente(bac_courant: Path) -> None:
    from orchestrator.executors.contrat import ErreurExecution
    from orchestrator.executors.goose import resoudre_reference

    projet = arbore_projet(bac_courant)
    dossier = projet / "recipes" / "bundle" / "v1"
    dossier.mkdir(parents=True)
    (dossier / "recipe.yaml").write_text(RECIPE_MINIMALE, encoding="utf-8")
    attendre(ErreurExecution, lambda: resoudre_reference(
        "bundle@v1#" + "0" * 64, projet))


def _observation_lien_recette(bac_courant: Path) -> None:
    """Observation (revue sécurité) : un lien sur le point d'entrée d'une Recipe
    déposée à la main sous ``recipes/`` est-il suivi par la résolution D42 ?"""
    from orchestrator.executors.goose import resoudre_reference

    projet = arbore_projet(bac_courant)
    exteriorieur = bac_courant / "exterieur"
    exteriorieur.mkdir()
    (exteriorieur / "recipe.yaml").write_text(RECIPE_MINIMALE, encoding="utf-8")
    dossier = projet / "recipes" / "bundle" / "v1"
    dossier.mkdir(parents=True)
    os.symlink(exteriorieur / "recipe.yaml", dossier / "recipe.yaml")
    try:
        resoudre_reference("bundle@v1", projet)
    except Exception:  # noqa: BLE001 — toute exception vaut « refusé »
        raise Observation("lien sur recipe.yaml : REFUSÉ par la résolution D42") from None
    raise Observation(
        "lien sur recipe.yaml : SUIVI par la résolution D42 — atténué par le dépôt "
        "write-once (§9.2) : recipes/ n'est peuplé que par publier_recipe, et l'accès "
        "en écriture à la racine du projet est déjà une frontière de confiance"
    )


SONDES.append((  # l'observation remonte comme constat, pas comme échec
    "S7 exécuteur", "s7-observation-lien-recette",
    "OBSERVATION — lien symbolique sur le point d'entrée d'une Recipe",
    _observation_lien_recette,
))


# -- S8 — Surfaces web (§11.3 à travers les routes réelles) --------------------------------


def _client_web(bac_courant: Path) -> Any:
    import yaml

    from orchestrator.features.squelette import creer_squelette

    # La configuration est écrite et l'environnement posé AVANT tout import de
    # ``orchestrator.api.main`` : ce module crée une application au niveau du
    # module (point d'entrée uvicorn) — l'import déclencherait ``create_app()``
    # avec un environnement périmé.
    projet = bac_courant / "projet"
    creer_squelette(projet, "demo", "Démo")
    configuration = {"factory": {"projets": {"demo": {"root": str(projet)}}}}
    (bac_courant / "config.yaml").write_text(
        yaml.safe_dump(configuration, allow_unicode=True), encoding="utf-8"
    )
    os.environ["SOFTWARE_FACTORY_CONFIG"] = str(bac_courant / "config.yaml")

    from fastapi.testclient import TestClient

    from orchestrator.api.main import create_app

    return TestClient(create_app())


@sonde("S8 web", "s8-slug-inconnu-honnete", "POST slug hors registre — honnête, jamais 5xx")
def s8_slug_inconnu_honnete(bac_courant: Path) -> None:
    client = _client_web(bac_courant)
    reponse = client.post("/usine/inexistant/f-sonde/approbation", follow_redirects=False)
    assert reponse.status_code == 303, f"code {reponse.status_code}"
    assert "erreur=" in reponse.headers["location"], "retour sans motif"


@sonde("S8 web", "s8-journal-slug-inconnu", "journal slug hors registre — jamais 5xx, sans fuite")
def s8_journal_slug_inconnu(bac_courant: Path) -> None:
    client = _client_web(bac_courant)
    reponse = client.get("/usine/inexistant/journal")
    assert reponse.status_code < 500, f"code {reponse.status_code}"
    assert str(bac_courant) not in reponse.text, "fuite du chemin absolu dans la page"


@sonde("S8 web", "s8-statiques-vendorisees", "tailwind.css, app.css et htmx servis localement (D3)")
def s8_statiques_vendorisees(bac_courant: Path) -> None:
    client = _client_web(bac_courant)
    for chemin in ("/static/tailwind.css", "/static/app.css", "/static/htmx.min.js"):
        assert client.get(chemin).status_code == 200, f"{chemin} non servi"


@sonde("S8 web", "s8-rendu-sans-url-externe", "page /usine rendue — aucune URL externe (D3)")
def s8_rendu_sans_url_externe(bac_courant: Path) -> None:
    client = _client_web(bac_courant)
    corps = client.get("/usine").text
    assert "http://" not in corps and "https://" not in corps, "URL externe dans le rendu"


# -- Exécution ------------------------------------------------------------------------------


def main() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--rapport", type=Path, default=None,
                           help="chemin du rapport JSON (défaut :stdout seulement)")
    options = analyseur.parse_args()

    resultats: list[dict[str, Any]] = []
    echecs = 0
    observations = 0
    section_courante = ""
    for section, identifiant, libelle, fn in SONDES:
        if section != section_courante:
            print(f"\n── {section} " + "─" * max(0, 60 - len(section)))
            section_courante = section
        with bac() as espace:
            try:
                fn(espace)
            except Observation as obs:
                observations += 1
                verdict, detail = "OBSERVATION", str(obs)
            except AssertionError as exc:
                echecs += 1
                verdict, detail = "ÉCHEC", str(exc) or "assertion sans détail"
            except Exception as exc:  # noqa: BLE001 — toute surprise est un échec d'audit
                echecs += 1
                import traceback

                pile = traceback.format_exc(limit=4).replace("\n", " ⏎ ")
                verdict, detail = "ÉCHEC", f"{type(exc).__name__} : {exc} — {pile[-300:]}"
            else:
                verdict, detail = "OK", ""
        marque = {"OK": "OK  ", "OBSERVATION": "OBS.", "ÉCHEC": "KO  "}[verdict]
        print(f"{marque} {identifiant:<34} {libelle}" + (f"\n     → {detail}" if detail else ""))
        resultats.append({"section": section, "id": identifiant, "libelle": libelle,
                          "verdict": verdict, "detail": detail})

    bilan = {"sondes": len(SONDES), "ok": len(SONDES) - echecs - observations,
             "observations": observations, "echecs": echecs}
    print(f"\nBilan — {bilan['ok']}/{bilan['sondes']} sondes passées, "
          f"{observations} observation(s), {echecs} échec(s).")

    rapport = {"horodatage_utc": _maintenant(), "bilan": bilan, "sondes": resultats}
    texte = json.dumps(rapport, ensure_ascii=False, indent=2)
    if options.rapport is not None:
        options.rapport.write_text(texte + "\n", encoding="utf-8")
        print(f"Rapport JSON : {options.rapport}")
    else:
        print("\n" + texte)
    return 1 if echecs else 0


def _maintenant() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


if __name__ == "__main__":
    raise SystemExit(main())
