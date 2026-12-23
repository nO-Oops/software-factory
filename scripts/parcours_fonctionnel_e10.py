#!/usr/bin/env python3
"""E10.11 — parcours fonctionnel scripté (livrable E2, ADR-036 pt 9).

Parcours complet sur un **projet de démonstration dédié, jetable et tracé** : chaque
décision humaine passe par la **surface web réelle** (routes `/usine` — mêmes codes que
uvicorn sert), le lanceur est le vrai (`LanceurTemporalReel` — signaux Temporal), les
ticks du scanner sont pilotés à la main pour le déterminisme. Le projet créé vit dans
un scratch imprimé : il reste inspectable après coup (traçabilité E2), jamais supprimé
par la sonde.

Déroulé (chaque étape vérifiée, § en référence) :

1.  projet géré créé par la route `/usine/projet-gere` (arbre §9.1 clos + registre D44) ;
2.  fonctionnalité incomplète déposée en `backlog`, poussée en `ready` — non électible,
    constat persistant (§4.2/D31) ;
3.  informations complétées sur place — admission recalculée, élection émise (§4.2/D27) ;
4.  lanceur : intention consommée sous TOCTOU (§6.3), workflow ouvert, dossier en
    `analysis` ; porte humaine §7.2 — approbation par la route web (§7.3) ;
5.  refus motivé en `specifications` → `blocked`, position pré-blocage écrite avant le
    mouvement (§7.3/D21), journal « Refus et motifs » sans identité d'acteur (D16) ;
6.  autorisation de reprise par la route web — événement journal « deblocage » (D16),
    **aucune intention émise directement par l'interface** ; tick → passe 6 du scanner
    → lanceur consomme → signal au workflow ouvert (§8.4) ; reprise en `specifications` ;
7.  approbations des portes `specifications`/`architecture`, passage automatique en
    `development`, porte mixte de `test` (contrôles automatiques **précèdent** §7.2) ;
8.  ancre humaine de `delivery` (§7.4/D30 — non supprimable) : approbation →
    `completed` (mouvement avant clôture, §4.4/D17) ;
9.  traçabilité : catégories du journal (§12), D16 (aucune identité d'acteur), empreinte
    SHA-256 du journal consignée en sortie.

Prérequis : serveur Temporal C1 (port 7233) ; **aucun autre worker ne doit consommer la
file ``software-factory``** (leçon E10.5). Moteur **factice** par défaut (Tier 1 —
déterministe) ; ``--goose`` bascule en Tier 3 : sept Recipes minimales publiées par la
route `/usine/publication` (oracle Goose réel — prérequis O5 : Goose ≥ 1.57.0 installé,
fournisseur configuré). Le contenu des Recipes Tier 3 reste calibré par le propriétaire :
si l'agent ne produit pas le livrable attendu, la validation échoue honnêtement (§7.1 —
« celui qui exécute le travail ne juge pas son résultat »).

Usage::

    .venv/bin/python scripts/parcours_fonctionnel_e10.py [--goose]
        [--delai-gate 20]      # secondes d'attente par porte (factice)
        [--delai-goose 600]    # idem en Tier 3 (exécutions LLM réelles)

Codes de sortie : 0 = toutes les étapes passées, 1 = au moins une étape en échec,
2 = environnement inutilisable (serveur injoignable). Le scratch du projet est imprimé.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import os
import socket
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import yaml  # noqa: E402
from temporalio.client import Client  # noqa: E402

from orchestrator.config import load_settings, resoudre_workflow  # noqa: E402
from orchestrator.features.contract import FeatureYaml, serialiser  # noqa: E402
from orchestrator.features.positions import ETAPES_EXECUTION, Position  # noqa: E402
from orchestrator.scanner.balayage import balayer_si_libre  # noqa: E402
from orchestrator.workflows.lancement import (  # noqa: E402
    LanceurTemporalReel,
    boucle_lancement,
    identifiant_workflow,
)
from orchestrator.workflows.worker import construire_client, construire_worker  # noqa: E402

ADRESSE_SERVEUR = ("localhost", 7233)
# Slug unique par exécution — l'identifiant de workflow (``slug::feature``, D39) ne doit
# jamais collisionner avec un passage antérieur : l'exactly-once natif
# (ALLOW_DUPLICATE_FAILED_ONLY, D12/D39) refuse une nouvelle ouverture lorsque le
# précédent passage portant cet identifiant s'est achevé (constaté en recette Tier 3).
SLUG = f"parcours-{uuid.uuid4().hex[:10]}"
NOM_FONCTIONNALITE = "f-parcours-1"

# Catégories du journal (§12) exercées par le parcours nominal — libellés exacts.
CATEGORIES_ATTENDUES = (
    "Démarrage et fin des exécutions",  # D25 — critique portée
    "Résultats des Recipes",            # §6.2 — références épinglées
    "Résultats des validations",        # §7.1 — contrôles déterministes
    "Livraisons",                       # §12 — arc unique vers completed (D17/D30)
    "Décisions humaines",               # D16 — sans identité d'acteur ; §7.3 approbations
    "Refus et motifs",                  # §7.3 / constats D31
    "Reprises",                         # §8.4 — nature deblocage consommée
    "Transitions",                      # D24 — critique portée
    "Déplacements de dossiers",         # D24 — journal avant mouvement
)

# D16 — aucune identité d'acteur dans les journaux : ces clés sont interdites.
CLES_INTERDITES_D16 = frozenset({"acteur", "author", "user", "operator", "uid", "login"})

# Gabarit substitué par ``.replace("{etape}", …)`` — JAMAIS ``str.format()`` :
# les accolades minijinja ``{{ salutation }}`` survivraient intactes, alors que
# .format() les échapperait en ``{salutation}}`` et l'oracle Goose refuserait
# le paramètre (« Unnecessary parameter definitions » — constaté au Tier 3).
RECIPE_PARCOURS = """version: "1.0"
title: Recette parcours — étape {etape}
description: Exécution minimale de l'étape « {etape} » du parcours E10.11 (Tier 3).
instructions: |
  Tu exécutes l'étape « {etape} » du parcours fonctionnel E10.11, sur la
  fonctionnalité courante (dossier de travail). Crée un fichier nommé
  « livrable.md » dans le dossier courant contenant une unique ligne :
  « Livrable {etape} — parcours E10.11 ». N'effectue aucune autre action,
  ne modifie aucun autre fichier.
  Salutation : {{ salutation }}
prompt: |
  Produis le livrable de l'étape {etape} et conclus.
parameters:
  - key: salutation
    description: Salutation de démonstration (Tier 3 — parcours E10.11).
    input_type: string
    requirement: optional
    default: PONG-PARCOURS
"""


def _serveur_jointable() -> bool:
    try:
        with socket.create_connection(ADRESSE_SERVEUR, timeout=1.0):
            return True
    except OSError:
        return False


def _ecrire_configuration(scratch: Path, *, goose: bool) -> Path:
    """Configuration minimale — matrice §7.2 par défaut (portes humaines en analysis/
    specifications/architecture/test-mixte/delivery, development/correction automatiques) ;
    l'ancre de ``delivery`` n'est jamais surchargée (§7.4/D30)."""
    bundle = "parcours-e10-11" if goose else "recette-demo"
    configuration = {
        "factory": {
            "scan_interval_s": 5,
            "execution": {"moteur": "goose" if goose else "factice",
                          "max_duration_s": 3600, "grace_period_s": 60},
            "workflow": {
                "recipes": {str(etape): f"{bundle}@{etape.value}" for etape in ETAPES_EXECUTION},
            },
        }
    }
    chemin = scratch / "config.yaml"
    chemin.write_text(yaml.safe_dump(configuration, allow_unicode=True), encoding="utf-8")
    return chemin


async def _servir(client: Client, arreter: asyncio.Event) -> None:
    """Worker + lanceur (D12) — le scanner est piloté à la main par le parcours
    (ticks déterministes ; pas de ``boucle_scanner`` concurrent)."""
    async with construire_worker(client):
        await boucle_lancement(load_settings, arreter, LanceurTemporalReel(client))


async def _tick(racine: Path) -> Any:
    """Un tick du scanner (D40 single-flight) — intentions émises (§6.2)."""
    reglages = load_settings()
    workflow_resolu = resoudre_workflow(reglages.factory, SLUG)
    return await asyncio.to_thread(
        balayer_si_libre, racine, SLUG, workflow_resolu, tick_id=f"parcours-{uuid.uuid4().hex[:8]}"
    )


def _journal(racine: Path) -> list[dict[str, Any]]:
    chemin = racine / ".orchestrator" / "journal" / "events.jsonl"
    if not chemin.exists():
        return []
    return [json.loads(ligne) for ligne in chemin.read_text(encoding="utf-8").splitlines()
            if ligne.strip()]


def _evenements(racine: Path, categorie: str) -> list[dict[str, Any]]:
    return [e for e in _journal(racine) if e.get("categorie") == categorie]


def _position(racine: Path, nom: str) -> Position | None:
    for position in Position:
        if (racine / str(position) / nom).is_dir():
            return position
    return None


async def _attendre(predicate: Any, delai_s: float, message: str) -> None:
    """Attend qu'un état filesystem survienne (vérité terrain D24 — jamais un état
    transitoire supposé) ; échoue honnêtement au délai."""
    deadline = time.monotonic() + delai_s
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.25)
    raise AssertionError(f"délai de {delai_s:g} s dépassé — {message}")


async def main() -> int:
    analyseur = argparse.ArgumentParser(description=__doc__)
    analyseur.add_argument("--goose", action="store_true",
                           help="Tier 3 — moteur goose réel (prérequis O5 : ≥ 1.57.0, "
                                "fournisseur configuré) ; sept Recipes publiées par la route web")
    analyseur.add_argument("--delai-gate", type=float, default=20.0)
    analyseur.add_argument("--delai-goose", type=float, default=600.0)
    options = analyseur.parse_args()

    if not _serveur_jointable():
        print("KO — serveur Temporal (C1) injoignable sur localhost:7233 "
              "(« podman start temporal »).", file=sys.stderr)
        return 2

    scratch = Path(tempfile.mkdtemp(prefix="parcours-e10-"))
    racine = scratch / "projet"  # créé par la route projet-gere (write-once D37)
    chemin_config = _ecrire_configuration(scratch, goose=options.goose)
    # L'environnement est posé AVANT tout import de ``orchestrator.api.main`` (le
    # module crée une application au niveau du module — point d'entrée uvicorn).
    os.environ["SOFTWARE_FACTORY_CONFIG"] = str(chemin_config)

    print(f"Parcours E10.11 — projet jetable : {scratch}  (moteur "
          f"{'goose — Tier 3' if options.goose else 'factice — Tier 1'})")
    delai = options.delai_goose if options.goose else options.delai_gate

    client = await construire_client()
    arreter_service = asyncio.Event()
    tache_service = asyncio.create_task(_servir(client, arreter_service))

    import httpx
    from httpx import ASGITransport

    from orchestrator.api.main import create_app

    app = create_app()
    app.state.usine_lanceur = LanceurTemporalReel(client)  # signaux réels — §7.3/§8.4

    trace: list[tuple[str, bool, str]] = []

    async def passer(numero: int, libelle: str, verification: Any) -> bool:
        """Exécute une étape du parcours ; consigne le verdict, jamais silencieux."""
        try:
            await verification()
        except AssertionError as exc:
            trace.append((f"{numero:02d}", False, str(exc)))
            print(f"KO   {numero:02d} — {libelle}\n     → {exc}")
            return False
        except Exception as exc:  # noqa: BLE001 — toute surprise est un échec tracé
            trace.append((f"{numero:02d}", False, f"{type(exc).__name__} : {exc}"))
            print(f"KO   {numero:02d} — {libelle}\n     → {type(exc).__name__} : {exc}")
            return False
        trace.append((f"{numero:02d}", True, libelle))
        print(f"OK   {numero:02d} — {libelle}")
        return True

    async with httpx.AsyncClient(transport=ASGITransport(app=app),
                                 base_url="http://parcours.local") as web:

        # -- 1. Projet géré par la surface web réelle (D37/§5.1) -------------------------
        # Tier 3 (--goose) : sept Recipes minimales publiées par la route /usine/publication
        # — oracle Goose réel avant toute écriture (§9.2/D38 pt 4), références D42 du
        # config alors résolues. Le contenu reste calibré par le propriétaire (O5).
        async def etape_1() -> None:
            reponse = await web.post("/usine/projet-gere", data={
                "identifiant": SLUG, "nom": "Parcours E10.11",
                "description": "Projet jetable de recette E10.11 (livrable E2).",
                "dossier": str(racine)})
            assert reponse.status_code == 303, f"code {reponse.status_code}"
            assert "info=" in reponse.headers.get("location", ""), "retour sans bandeau"
            for position in Position:  # arbre §9.1 clos (D33)
                assert (racine / str(position)).is_dir(), f"position {position} absente"
            assert (racine / "recipes").is_dir() and (racine / "project.yaml").is_file()
            registre = yaml.safe_load(chemin_config.read_text(encoding="utf-8"))
            assert SLUG in registre["factory"]["projets"], "projet absent du registre (D44)"
            if options.goose:
                for etape in ETAPES_EXECUTION:
                    publication = await web.post("/usine/publication", data={
                        "projet": SLUG, "bundle": "parcours-e10-11",
                        "libelle": etape.value,
                        "contenu": RECIPE_PARCOURS.replace("{etape}", etape.value)})
                    assert publication.status_code == 303 and \
                        "info=" in publication.headers.get("location", ""), \
                        f"publication refusée pour {etape.value} : " \
                        f"{publication.headers.get('location')}"

        libelle_etape_1 = ("projet géré créé + sept Recipes publiées (Tier 3 — oracle réel)"
                           if options.goose else
                           "projet géré créé par /usine/projet-gere (arbre §9.1 + registre D44)")
        await passer(1, libelle_etape_1, etape_1)

        # -- 2. Incomplète en ready : ni élue ni perdue (§4.2/D31) -----------------------
        async def etape_2() -> None:
            dossier = racine / "backlog" / NOM_FONCTIONNALITE
            dossier.mkdir(parents=True)  # dépôt de dossier — création §15 critère 1
            dossier.rename(racine / "ready" / NOM_FONCTIONNALITE)  # geste opérateur (§4.2)
            rapport = await _tick(racine)
            assert rapport is not None, "single-flight — tick sauté (scanner concurrent ?)"
            natures = [i.kind.value for i in rapport.intentions]  # contrat §6.3 — champ `kind`
            assert "election" not in natures, "dossier incomplet élu — §4.2 violé"
            assert _position(racine, NOM_FONCTIONNALITE) is Position.READY
            constats = [e for e in _journal(racine) if e.get("categorie") == "Refus et motifs"]
            assert constats, "aucun constat d'admission consigné (§4.2/D31)"

        await passer(2, "incomplète en ready — non électible, constat persistant (§4.2/D31)",
                     etape_2)

        # -- 3. Complétion sur place : admission recalculée, élection (§4.2/D27) ---------
        async def etape_3() -> None:
            dossier = racine / "ready" / NOM_FONCTIONNALITE
            document = FeatureYaml(description="parcours E10.11",
                                   criteres_acceptation=["livrable présent"])
            (dossier / "feature.yaml").write_text(serialiser(document), encoding="utf-8")
            rapport = await _tick(racine)
            assert rapport is not None, "tick sauté"
            natures = [i.kind.value for i in rapport.intentions]
            assert "election" in natures, f"pas d'élection après complétion : {natures}"

        await passer(3, "complétion sur place — admission recalculée, élection émise (D27)",
                     etape_3)

        # -- 4. Lanceur : TOCTOU, workflow ouvert, porte humaine d'analysis (§7.2/§7.3) --
        async def etape_4() -> None:
            await _attendre(lambda: _position(racine, NOM_FONCTIONNALITE) is Position.ANALYSIS,
                            delai, "dossier absent d'analysis après élection")
            # Le renommage pending → consumed suit le dispatch (mouvement puis ouverture) :
            # on attend la consommation achevée plutôt qu'un contrôle instantané (course).
            pending = racine / ".orchestrator" / "intents" / "pending"
            await _attendre(lambda: not pending.is_dir() or not list(pending.iterdir()),
                            delai, "intention d'élection non consommée par le lanceur (§6.3)")
            await _attendre(lambda: bool(_evenements(racine, "Démarrage et fin des exécutions")),
                            delai, "aucune exécution démarrée (D25)")
            reponse = await web.post(f"/usine/{SLUG}/{NOM_FONCTIONNALITE}/approbation")
            assert reponse.status_code == 303 and "info=" in reponse.headers["location"], \
                f"approbation refusée : {reponse.headers.get('location')}"
            await _attendre(
                lambda: _position(racine, NOM_FONCTIONNALITE) is Position.SPECIFICATIONS,
                delai, "approbation d'analysis sans effet (§7.3)")

        await passer(4, "TOCTOU §6.3 → workflow ouvert → approbation web en analysis (§7.2)",
                     etape_4)

        # -- 5. Refus motivé → blocked, position pré-blocage (D21), D16 ------------------
        async def etape_5() -> None:
            reponse = await web.post(f"/usine/{SLUG}/{NOM_FONCTIONNALITE}/refus", data={
                "motif": "sonde parcours — refus §7.3", "observations": "jeton tracé"})
            assert reponse.status_code == 303 and "erreur=" not in \
                reponse.headers.get("location", ""), f"refus refusé : {reponse.headers}"
            await _attendre(lambda: _position(racine, NOM_FONCTIONNALITE) is Position.BLOCKED,
                            delai, "refus sans blocage (§7.3)")
            refus = _evenements(racine, "Refus et motifs")
            assert any("sonde parcours" in json.dumps(e, ensure_ascii=False) for e in refus), \
                "motif de refus absent du journal"

        await passer(5, "refus motivé → blocked + position pré-blocage (§7.3/D21)", etape_5)

        # -- 6. Reprise : canal journal → passe 6 → lanceur (§8.4, D16) ------------------
        async def etape_6() -> None:
            reponse = await web.post(f"/usine/{SLUG}/{NOM_FONCTIONNALITE}/reprise")
            assert reponse.status_code == 303, f"code {reponse.status_code}"
            deblocages = [e for e in _evenements(racine, "Décisions humaines")
                          if e.get("donnees", {}).get("autorisation") == "deblocage"]
            assert deblocages, "aucun événement « deblocage » consigné (D16)"
            pending = racine / ".orchestrator" / "intents" / "pending"
            if pending.is_dir():  # l'interface n'émet jamais d'intention directement (§8.4)
                assert not list(pending.iterdir()), "intention émise par l'interface (§8.4)"
            rapport = await _tick(racine)  # passe 6 — journal → intention REPRISE_BLOQUEE
            assert rapport is not None and any(
                i.kind.value == "reprise_bloquee" for i in rapport.intentions), \
                "passe 6 du scanner : aucune intention de reprise"
            await _attendre(
                lambda: _position(racine, NOM_FONCTIONNALITE) is Position.SPECIFICATIONS,
                delai, "reprise sans retour en position pré-blocage (§8.4/D21)")

        await passer(6, "reprise autorisée — canal journal → scanner → lanceur (§8.4/D21)",
                     etape_6)

        # -- 7. Portes suivantes : specifications, architecture, test (mixte §7.2) -------
        async def etape_7() -> None:
            for position in (Position.SPECIFICATIONS, Position.ARCHITECTURE):
                await _attendre(
                    lambda p=position: _position(racine, NOM_FONCTIONNALITE) is p,
                    delai, f"dossier absent de {position.value}")
                reponse = await web.post(f"/usine/{SLUG}/{NOM_FONCTIONNALITE}/approbation")
                assert reponse.status_code == 303, f"approbation {position.value} refusée"
            await _attendre(lambda: _position(racine, NOM_FONCTIONNALITE) is Position.TEST,
                            delai, "development automatique sans aboutir en test (§7.2)")
            reponse = await web.post(f"/usine/{SLUG}/{NOM_FONCTIONNALITE}/approbation")
            assert reponse.status_code == 303, "porte mixte de test refusée"

        await passer(7, "portes §7.2 — specifications/architecture (humain), test (mixte)",
                     etape_7)

        # -- 8. Ancre delivery (§7.4/D30) → completed (D17 : mouvement avant clôture) ----
        async def etape_8() -> None:
            await _attendre(lambda: _position(racine, NOM_FONCTIONNALITE) is Position.DELIVERY,
                            delai, "chaîne sans aboutir en delivery (ancre §7.4)")
            reponse = await web.post(f"/usine/{SLUG}/{NOM_FONCTIONNALITE}/approbation")
            assert reponse.status_code == 303, "approbation de delivery refusée"
            await _attendre(lambda: _position(racine, NOM_FONCTIONNALITE) is Position.COMPLETED,
                            delai, "approbation sans completed (§4.4/D17)")

        await passer(8, "ancre delivery humaine → completed (mouvement avant clôture D17)",
                     etape_8)

        # -- 9. Traçabilité : catégories §12, D16, empreinte du journal -------------------
        async def etape_9() -> None:
            lignes = _journal(racine)
            categories_vues = {e.get("categorie") for e in lignes}
            manquantes = [c for c in CATEGORIES_ATTENDUES if c not in categories_vues]
            assert not manquantes, f"catégories §12 absentes : {manquantes}"
            violations = []
            for evenement in lignes:  # D16 — aucune identité d'acteur
                for zone in (evenement, evenement.get("donnees", {})):
                    found = CLES_INTERDITES_D16 & set(zone.keys())
                    if found:
                        violations.append(f"{evenement.get('categorie')} : {sorted(found)}")
            assert not violations, f"identité d'acteur consignée (D16) : {violations[:3]}"
            empreinte = hashlib.sha256(
                (racine / ".orchestrator" / "journal" / "events.jsonl").read_bytes()
            ).hexdigest()
            print(f"     journal : {len(lignes)} événements — empreinte SHA-256 : {empreinte}")

        await passer(9, "traçabilité — catégories §12, D16, empreinte du journal consignée",
                     etape_9)

    # -- Hygiène : terminaison de tout identifiant ouvert (leçon G6), arrêt gracieux -------
    with contextlib.suppress(Exception):
        handle = client.get_workflow_handle(identifiant_workflow(SLUG, NOM_FONCTIONNALITE))
        await handle.terminate(reason="parcours E10.11 — hygiène serveur")
    arreter_service.set()
    with contextlib.suppress(asyncio.TimeoutError, asyncio.CancelledError):
        await asyncio.wait_for(tache_service, timeout=10.0)

    echecs = [entree for entree in trace if not entree[1]]
    print(f"\nBilan — {len(trace) - len(echecs)}/{len(trace)} étapes passées. "
          f"Projet jetable conservé pour inspection : {racine}")
    print(f"Config de parcours (traçabilité) : {chemin_config}")
    return 1 if echecs else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
