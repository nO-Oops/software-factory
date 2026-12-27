# Software Factory V2 — usine

Orchestrateur de fonctionnalités piloté par le **filesystem** : chaque dossier est une
fonctionnalité, sa position physique dans l'arbre du projet **est** son état métier
(§9.2). Temporal orchestre durablement, **Goose** exécute les Recipes. La base
fonctionnelle de référence est la spécification
[`03-Software_Factory_V2_cahier_cadrage_fonctionnel.md`](specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md)
(révision 0.21) ; le pilotage du chantier : [`docs/plan-jalons-e10.md`](docs/plan-jalons-e10.md).

Le **filesystem est la source de vérité métier** — aucune base de données applicative.
Les mouvements de dossiers sont détenus exclusivement par la fabrique (§9.3) ; le
glisser-déposer manuel n'autorise jamais rien, il est constaté et tracé (§11.1).

## Architecture

```text
src/orchestrator/
├── api/          Routes FastAPI — usine (/usine) + API JSON V1 conservée (/api/v1)
├── web/          Interface usine (Jinja2 + htmx + Tailwind vendorisés — zéro CDN, D3)
│   ├── usine.py        Routeur /usine : vues par position, décisions humaines (§4.2/§7.3/§8.4)
│   ├── tailwind/       Outillage de compilation Tailwind (build local — jamais à l'exécution)
│   └── static/         Assets vendorisés : tailwind.css, app.css (crochets), htmx.min.js
├── features/     Domaine E10 : positions, contrat feature.yaml (§9.4), admission recalculée
│                 (§4.2/D27), graphe des transitions (§3.6), mouvements verrouillés (§9.3),
│                 squelette géré (D37), publication de Recipes write-once (§9.2)
├── journal/      Journaux JSONL append-only par projet (§12/D24) — mémoire indépendante
├── scanner/      Détecteur pur (D12) : sept passes déterministes, intentions C4 persistées
├── workflows/    Topologie Temporal (D39) : lanceur unique, FeatureWorkflow par
│                 fonctionnalité, activités du catalogue clos, exécuteurs derrière contrat
├── executors/    Contrat §8.1 + exécuteur factice (Tier 1) + exécuteur Goose réel (D43/G2)
├── services/     Règles métier V1 (transitions, validations — conservées)
├── models/       Modèles Pydantic V1 (contrat manifeste D34 réutilisé par l'usine)
└── filesystem/   Repository YAML V1 : atomique, verrouillé, confiné (§11.3)
```

## Prérequis

| Composant | Version | Rôle |
|---|---|---|
| Python | ≥ 3.11 (développé sur 3.14) | fabrique, tests, CLI |
| Temporal (serveur de dev C1) | image `temporalio/auto-setup:1` | orchestration durable — gRPC 7233, Web UI 8233 |
| **Goose** | **≥ 1.57.0 — prérequis externe (O5, ADR-038)** | exécution des Recipes (`moteur: goose`, Tier 3) |

**Goose est un prérequis externe à son utilisation — son installation n'est pas gérée
par la fabrique** (décision propriétaire du 23 décembre 2026, O5 tranché) :

- le plancher de version **1.57.0** est consigné et vérifié à chaque lancement (D38 pt 1) ;
- `goose update` est **interdit** (anti-dérive — D38) ;
- en son absence, l'échec est **explicite** et classé §8.1 (aucun processus lancé) ;
- le **Tier 1** (exécuteur factice déterministe, défaut de la configuration) permet
  tests et recette **sans Goose** — c'est le mode de la CI.

Installation (hors périmètre fabrique) : suivre l'installation officielle de Goose
(`cargo`/`brew`/binaire — catalogue officiel non tracé par la fabrique, O5).

## Démarrage rapide

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

pytest -q                          # suite complète (684 tests + 1 skip documenté)
ruff check src/ tests/             # lint (line-length 100)
mypy src/                          # typage statique

# Tests d'intégration Temporal (marqueur `temporal`) — saut propre si le serveur
# est injoignable (sonde TCP localhost:7233) :
pytest -q -m temporal
```

## Serveur Temporal de recette (C1)

```bash
# Conteneur unique « temporal » — gRPC 7233, Web UI http://localhost:8233
podman run --name temporal -d --restart unless-stopped \
  -p 7233:7233 -p 8233:8233 docker.io/temporalio/auto-setup:1
# (ou : podman-compose -f docker-compose.temporal.yaml up -d)

# Hygiène serveur — file normative unique « software-factory » (D39 pt 3) :
podman exec temporal temporal workflow list --address localhost:7233 \
  --query "TaskQueue='software-factory'"
podman exec temporal temporal workflow terminate --address localhost:7233 \
  --workflow-id "<slug>::<fonctionnalité>"     # identifiant §7.1
```

## Configuration

Fichier par défaut : [`configuration/application.yaml`](configuration/application.yaml) ;
variable d'environnement `SOFTWARE_FACTORY_CONFIG` pour pointer une autre carte
(démonstrations isolées, tests). La section `factory:` (E10) est **additive** — la V1
tourne sans :

```yaml
factory:
  scan_interval_s: 60            # plancher 5 s (§10/D26) — pris en compte au tick suivant
  execution:
    moteur: factice              # « factice » (Tier 1, défaut CI) | « goose » (Tier 3)
    max_duration_s: 7200         # borne C5 — surchargeable par projet (ADR-043)
    grace_period_s: 60           # délai gracieux SIGTERM → SIGKILL (§8.5)
    max_concurrent_workflows: 4  # plafond §12/D44 pt 7 — côté lanceur
  workflow:
    etapes_activees: [...]       # sept étapes d'exécution (§3.1) — désactivable
    recipes: {analysis: "bundle@libellé", ...}   # références D42 <bundle>@<libellé>[#sha256]
    validation: {analysis: {mode: automatique}, ..., delivery: {mode: humain}}  # §7.2
    criteres: {...}              # checklists configurables (§7.1/D44 pt 9)
  projets:                       # registre D44 — racines ancrées sur le dépôt (D33)
    demo: {root: /chemin/vers/projet, ...}   # surcharges par projet (§3.4)
```

Le mode de `delivery` est **toujours humain** — ancre non supprimable (§7.4/D30).

## Interface web de l'usine (`/usine`)

- **Tableau des positions** (§9.1) : fonctionnalités par étape, motifs de non-admission
  recalculés (§4.2/D27), constats persistants (D31), actions humaines par formulaires
  explicites uniquement — approbation/refus (§7.3), autorisation de reprise (§8.4),
  arrêt (§8.5), annulation (§4.5), retour en backlog des non-admis, réglage de
  l'intervalle (§10). Chaque décision est tracée **sans identité d'acteur** (D16).
- **Journal du projet** (`/usine/<slug>/journal`) : cent dernières lignes, les plus
  récentes d'abord (§12/D24 — mémoire indépendante).
- **Assistant d'administration** (`/usine/administration`, D37) : création d'un projet
  géré (arbre §9.1 clos + registre §5.1) et dépôt de Recipes write-once (§9.2 —
  validation par oracles Goose **avant toute écriture**, empreinte SHA-256 du manifeste
  canonique).
- **Assets vendorisés** : Tailwind CSS compilé localement (`src/orchestrator/web/tailwind/`
  → `static/tailwind.css`) et htmx — **zéro CDN** (doctrine D3) ; l'usine fonctionne
  hors-ligne. Reconstruction de la feuille : `cd src/orchestrator/web/tailwind && npm ci
  && npm run build` (node requis uniquement au build).

L'API JSON V1 (`/api/v1/projects`, `/api/v1/integrity`) et sa documentation
interactive (`/docs`) sont **conservées** ; le contrat manifeste `project.yaml` (D34)
est réutilisé tel quel par l'assistant.

## Tiers d'exécution (ADR-038)

| Tier | Moteur | Usage |
|---|---|---|
| 1 — CI (défaut) | `factice` | suite déterministe, intégrations Temporal sans Goose |
| 2 — nocturne optionnel | `goose` sur projet dédié | exécutions réelles planifiées |
| 3 — recette E10.11 | `goose` + oracles réels | parcours scripté, publication validée par Goose |

## Scripts de recette et d'audit

| Script | Rôle |
|---|---|
| `scripts/archive/audit_confinement_e10_11.py` | audit §11.3 E10 — **archivé post-D45/D46** ; couverture reprise par `tests/test_security_paths.py` + tests de publication |
| `scripts/archive/probe_concurrence_multi_projet.py` | concurrence multi-projets — **archivé** ; reprise par `tests/test_concurrency.py` + intégrations à files isolées |
| `scripts/archive/parcours_fonctionnel_e10.py` | parcours fonctionnel scripté — **archivé** ; reprise par les intégrations Temporal réelles |
| `scripts/livrer_e10_11.py` | livraison : archive + empreinte SHA-256 consignée hors archive, preuve de reproductibilité en venv frais (réutilisable pour toute release) |
| `scripts/archive/spike_g2_contrat_invoquer.py` | spike G2 — contrat d'invocation Goose (clôturé, `docs/rapport-spike-g2.md` — archivé) |
| `scripts/archive/spike_g6_limites_projets.py` | spike G6 — limites inter-projets (clôturé, `docs/rapport-spike-g6.md` — archivé) |
| `scripts/e2e_demo.sh` | démo API V1 (jalon E5 — conservée) |

## Documentation

- [`specifications/03-…`](specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md) —
  cahier des charges fonctionnel V2 (référence unique) ;
- [`docs/conception-technique-e10.md`](docs/conception-technique-e10.md) — conception
  technique détaillée (soldes §14 de la spécification) ;
- [`docs/plan-jalons-e10.md`](docs/plan-jalons-e10.md) — plan de pilotage E10.1 → E10.11 ;
- [`docs/adr/`](docs/adr/) — registre des décisions D1 → D44 ;
- [`DECISIONS.md`](DECISIONS.md) — registre des décisions produit (V1 → V2).

## Comportement de journalisation (audit best effort — V1)

La traçabilité V1 suit un principe **best effort assumé** : le manifeste `project.yaml`
est écrit *avant* l'événement d'audit ; un incident d'écriture dans
`.orchestrator/history/events.jsonl` n'annule jamais l'opération métier. Les journaux
**E10** (`<racine>/.orchestrator/journal/events.jsonl`) suivent la doctrine inverse
pour les catégories portées : l'événement précède tout mouvement de dossier (D24) et
toute exécution (D25) — écritures synchrones avec `fsync`. Conservation sans
suppression automatique (§12).