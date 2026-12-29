# Software Factory V2 — usine

Orchestrateur de fonctionnalités piloté par le **filesystem** : chaque dossier est une
fonctionnalité, sa position physique dans l'arbre du projet **est** son état métier
(§9.2). Temporal orchestre durablement, **Goose** exécute les Recipes. La base
fonctionnelle de référence est la spécification
[`03-Software_Factory_V2_cahier_cadrage_fonctionnel.md`](specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md)
(révision **0.39**) ; l'historique des versions est dans [`CHANGELOG.md`](CHANGELOG.md)
(version courante **0.2.0**) ; les décisions dans [`DECISIONS.md`](DECISIONS.md) et
[`docs/adr/`](docs/adr/).

Le **filesystem est la source de vérité métier** — aucune base de données applicative.
Les mouvements de dossiers sont détenus exclusivement par la fabrique (§9.3) ; le
glisser-déposer manuel n'autorise jamais rien, il est constaté et tracé (§11.1).

## Architecture

```text
src/orchestrator/
├── api/          Routes FastAPI — usine (/usine) + API JSON V1 conservée (/api/v1)
├── web/          Interface usine (Jinja2 + htmx + Tailwind vendorisés — zéro CDN, D3)
│   ├── usine.py        Routeur /usine : registre de projets, fiche projet, administration,
│   │                   décisions humaines (§4.2/§7.3/§8.4)
│   ├── pilotage.py     Routeur E11 /usine/configuration : console de configuration
│   │                   centralisée (E11-F08 — application immédiate D27, confirmation
│   │                   des paramètres sensibles D29, historique consultatif D28)
│   ├── executions.py   Routeur E11 /usine/<slug>/executions : observabilité des
│   │                   exécutions (E11-F04 — liste paginée, fiche de synthèse,
│   │                   journaux techniques persistants masqués et purgés à la lecture)
│   ├── catalogue.py    Routeur E11 /usine/recipes : catalogue des Recipes (E11-F06 —
│   │                   inventaire D42, candidates ADR-070, publication write-once,
│   │                   disponibilité D19 ; limite connue D47 levée)
│   ├── diagnostics.py  Routeur E11 /usine/diagnostics : santé des composants (ADR-071),
│   │                   scans historisés, matrice de réconciliation ADR-072 avec décisions
│   │                   humaines (E11-F07 — revalidation REC-023, historique intégral D25)
│   ├── alertes.py      Routeur E11 /usine/alertes : alertes graduées actives et historique
│   │                   résolu (E11-F03 — gravités D09, filtres locaux, pagination ARB-11)
│   ├── projet.py       Routeur E11 /usine/<slug>[/<onglet>] : détail projet par onglets
│   │                   (E11-F02 — coque + Workflow/Fonctionnalités/Activité/Alertes,
│   │                   en-tête pollé ARB-01, erreurs de sources visibles par onglet)
│   ├── tailwind/       Outillage de compilation Tailwind (build local — jamais à l'exécution)
│   └── static/         Assets vendorisés : tailwind.css, app.css (crochets), htmx.min.js
├── features/     Domaine E10 : positions sous states/ (D45), contrat feature.yaml (§9.4),
│                 admission recalculée (§4.2/D27), graphe des transitions (§3.6), mouvements
│                 verrouillés (§9.3), squelette géré (D37), publication de Recipes
│                 write-once vers le stock atelier (§9.2/D46)
├── journal/      Journaux JSONL append-only par projet (§12/D24) — mémoire indépendante
├── scanner/      Détecteur pur (D12) : sept passes déterministes, intentions C4 persistées
├── workflows/    Topologie Temporal (D39) : lanceur unique, FeatureWorkflow par
│                 fonctionnalité, activités du catalogue clos, exécuteurs derrière contrat
├── executors/    Contrat §8.1 + exécuteur factice (Tier 1) + exécuteur Goose réel (D43/G2)
├── services/     Règles métier V1 (transitions, validations — conservées)
├── models/       Modèles Pydantic V1 (contrat manifeste D34 réutilisé par l'usine)
├── filesystem/   Repository YAML V1 : atomique, verrouillé, confiné (§11.3)
├── pilote/       E11 pilotage opérationnel (additif — conception validée 2026-12-28,
                  ADR-065…ADR-076) : console de configuration (F08), référentiel
                  qualité strict (F05 — socle commun + snapshots + porte §9.5),
                  observabilité des exécutions (F04 — logs persistants, fiches de
                  synthèse, purge paresseuse), catalogue des Recipes (F06 — cycle de
                  vie des candidates ADR-070, flux _publications.jsonl, exclusion au
                  lancement D19), diagnostics et réconciliation contrôlée (F07 — six
                  sondes ADR-071, matrice ADR-072, scan manuel REC-021), actions opérationnelles et
                  alertes graduées (F03 — dérivation §6.3/ADR-069, jetons d'idempotence
                  §6.7/D07), détail projet et navigation (F02 — modèles de lecture
                  ``lecture.py``, chronologie quatre familles closes, distribution
                  D03), tableau de bord global (F01 — carte projet complète, mémoire éphémère
                  marquant « périmé » REC-003, agrégats factuels, état global à trois niveaux
                  clos (option B — arbitrage 2026-12-29)) ; epic E11 achevé
                  en 8 lots (pas de base de données, filesystem autoritaire)
└── memoire/      Memory Models par projet (E11-F09 — lot 9.1 socle registre,
                  conception adoptée 2026-12-29) : corpus versionnés
                  (configuration/corpus-memoires.yaml), collecte déterministe,
                  scanner de secrets bloquant, instantanés immuables adressés par
                  contenu, candidates liées à leur instantané, journal append-only,
                  intégrité rejouée sans réparation, pointeur actif atomique,
                  résolution confinée inter-projets (E11-D34/D36) ; stockage HORS
                  dépôt via storage.memories_root (Q3) — technologie modèle gelée
                  jusqu'au spike comparatif E11-D45
```

## Arbre d'un projet géré et stock atelier de Recipes

Un projet géré (créé par l'administration) a une racine **close** (§9.1 amendé par
ADR-045/D45 et ADR-046/D46) :

```text
<racine-du-projet>/
├── states/                  # les douze positions du workflow (§3.1/D45)
│   ├── backlog/  ready/  analysis/  specifications/  architecture/  development/
│   ├── test/  correction/  delivery/  blocked/  completed/  cancelled/
├── project.yaml             # manifeste (contrat V1, D34)
└── .orchestrator/           # espace machine : journal, intentions, verrous, exécutions
```

Les Recipes vivent dans un **stock atelier unique** au niveau de l'application
(`storage.recipes_root`, défaut `recipes/` à la racine du dépôt — D46/ADR-046) : une
seule version par étape, partagée par tous les projets et versionnée dans git. Le
mapping par défaut est `factory.workflow.recipes` (`<bundle>@<libellé>`, épinglé
`#sha256` au lancement — D29/D42). Les publications sont tracées dans le journal global
`logs/config-changes.jsonl` (`logging.root`).

```text
recipes/                       # stock atelier (versionné — décision propriétaire)
└── 010-analysis/v1/recipe.yaml + sub_recipes/*.yaml   (7 bundles : 010 → 080)
logs/config-changes.jsonl      # journal global append-only (publications) — non versionné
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

pytest -q                          # suite complète (1302 tests + 1 skip documenté)
ruff check src/ tests/ scripts/    # lint (line-length 100)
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
(démonstrations isolées, tests). Les clés inconnues sont refusées à tous les étages
(D7) : une faute de frappe bloque le démarrage, jamais un repli silencieux. La section
`factory:` (E10) est **additive** — la V1 tourne sans :

```yaml
storage:
  projects_root: projects        # racine des projets gérés (défaut)
  recipes_root: recipes          # stock atelier de Recipes (D46) — ancré sur le dépôt
  memories_root: ../software-factory-memoires  # Memory Models F09 — HORS dépôt (Q3)

logging:
  level: INFO
  root: logs                     # journal global : config-changes.jsonl (D46)

factory:
  scan_interval_s: 60            # plancher 5 s (§10/D26) — pris en compte au tick suivant
  temporal:
    address: "localhost:7233"
    namespace: default
    task_queue: software-factory # file du lanceur et du worker (D39 pt 3)
  execution:
    moteur: factice              # « factice » (Tier 1, défaut CI) | « goose » (Tier 3)
    max_duration_s: 7200         # borne C5 — surchargeable par projet (ADR-043)
    grace_period_s: 60           # délai gracieux SIGTERM → SIGKILL (§8.5)
    max_concurrent_workflows: 4  # plafond §12/D44 pt 7 — appliqué côté lanceur
  workflow:
    enabled_steps: [analysis, specifications, architecture, development, test, correction, delivery]
    transitions: [...]           # omis → arcs par défaut §3.2/§3.3 + backlog→ready (D14)
    recipes:                     # références D42/D46 <bundle>@<libellé> (stock atelier)
      analysis: "010-analysis@v1"
      # … une entrée par étape activée
    validation:                  # §7.2/D30 — humain | mixte | automatique + critères
      delivery: {mode: humain}   # ancre §7.4 : « automatique » interdit en delivery
  projets:                       # registre D44 — clés = identifiants slug du projet
    demo:
      root: /chemin/vers/projet # relatif → ancré sur la racine du dépôt (D33)
      surcharges: {...}          # §3.4 : enabled_steps, transitions, recipes, validation, bornes
```

Le mode de `delivery` est **toujours humain** — ancre non supprimable (§7.4/D30).
Le graphe résolu (défauts + surcharges de chaque projet) est validé au chargement
(invariants d'un graphe exécutable — D48/ADR-048, spécification rév. 0.25) : `delivery`
reste activée, successeur effectif unique pour `ready` et toute étape activée hors
`test`, branche `test` cohérente (`test ↔ correction`), aucune étape activée
inatteignable, aucun arc sortant de `delivery` ni arc arrière hors
`correction → test` — une configuration non exécutable bloque le démarrage.
Le routage de `test` suit une règle métier unique (D49/ADR-049, spécification rév. 0.26) :
le test concluant suit l'unique successeur effectif hors `correction` (`test → delivery`
par défaut, jamais codé en dur) ; un test non concluant suit `correction` si l'arc effectif
existe, sinon `blocked` + reprise (§8.4).
Au début de chaque étape, un **contexte de validation épinglé** (D50/ADR-050, spécification
rév. 0.27) est résolu une seule fois par `run_recipe` — référence de Recipe, empreinte
(meilleur effort), mode, checklist effective et source, livrable attendu, exigences
gelées — puis transporté par le workflow et consommé tel quel par `validate_step` ;
une modification de configuration pendant la Recipe s'applique à l'étape suivante, seul
le graphe de routage étant relu à la borne.
Les critères de validation sont **structurés et évalués critère par critère** (D51/ADR-051,
spécification rév. 0.28) : deux natures formalisées — contrôles déterministes du catalogue
fermé (`livrable_present`, `exigences_gelees_lisibles`) évalués sur des faits observables
avec preuve ou motif, et dimensions d'appréciation au verdict toujours `requires_human` —
configurés par `controles` / `appreciations` (la clé `criteres` est refusée) ; le plancher
§3.1 (Recipe conclue + `livrable.md`) conditionne le verdict global sans rendre aucun
critère satisfait ; chaque verdict est journalisé et affiché à la porte humaine.
Les **portes humaines sont identifiées par étape et par run** (D52/ADR-052, spécification
rév. 0.29) : la porte ouverte porte un identifiant `id = "<étape>#<run_id>"` (le `run_id` de la
Recipe dont le résultat a été validé), exposé par la query Temporal `porte_humaine` ; les signaux
`approbation` / `refus` portent ce `gate_id` et toute décision orpheline (arrivée hors porte,
porte close/ancienne, doublon) est sans effet et consignée rejetée au journal — les ordres
globaux (annulation, arrêt, désactivation) restent non liés à une porte ; l'interface n'affiche
approbation/refus que si la porte est ouverte, avec la mention « porte ouverte — étape · run ».
L'**arrêt d'une exécution est effectif** (D53/ADR-053, spécification rév. 0.30) : le signal `arret`
annule l'activité `run_recipe` en cours (heartbeat 0,5 s, `heartbeat_timeout` 10 s) ; l'activité
déclenche l'escalade réelle sur le groupe de processus (SIGTERM → grâce C5 → SIGKILL), confirme
la terminaison de l'arbre (fin forcée et crans consignés) avant de propager l'annulation, et le
workflow rejoue l'étape exactement une fois. Le handle reste joignable pendant toute la
surveillance ; `arreter` est idempotent et sans effet si le processus est déjà terminé.
Au **démarrage du service**, les **processus Goose orphelins sont réconciliés** (D54/ADR-054,
spécification rév. 0.31) avant le scanner et le lanceur — et l'activité `run_recipe` vérifie une
garde mémoïsée par projet avant toute nouvelle exécution : lecture stricte du journal,
`runs/<run-id>.json` validé, inspection `ps` et garde anti-réutilisation de PID (démarrage dans
`debut ± 120 s`) ; groupe absent → clôture sans signal ; orphelin identifié (ou descendants du
groupe) → escalade complète et clôture forcée tracée ; PID réutilisé → aucun signal ; identité non
établie → **blocage sûr** (constat persistant `reconciliation:<run-id>`, service non démarré,
aucune nouvelle exécution) ; la persistance des métadonnées survient immédiatement après le `Popen`.
L'**intention de désactivation est relue à la fin de la Recipe** (D56/ADR-056, spécification
rév. 0.33) : le signal `desactivation` est une notification de changement, pas une décision
irréversible ; `run_recipe` retourne les `etapes_activees` relues à la fin de la Recipe (seule la
dernière configuration effective compte — désactivation, réactivation et réorganisation
multiples sont réduites à cet état) ; si l'étape a été réactivée pendant la Recipe, l'intention
périmée est ignorée (trace technique « intention périmée ») et la fonctionnalité poursuit selon
le graphe courant ; si elle reste désactivée, le traitement D21 s'applique (blocage après
terminaison normale de la Recipe, attente durable).
Le **démarrage d'une fonctionnalité est protégé par un protocole durable** (D57/ADR-057,
spécification rév. 0.34) : l'intention d'élection `pending` est le journal de bord du lancement ;
une défaillance technique de démarrage Temporal (serveur indisponible, timeout, erreur réseau)
n'est pas une intention périmée — l'intention reste `pending` (statut `differe`, aucun rejet) et
est retentée au cycle suivant ; un dossier déjà déplacé dans une étape d'exécution par une
tentative antérieure (échec technique ou crash avant clôture de l'intention) est repris de façon
**idempotente** : mouvement non rejoué, seul le démarrage du workflow est retenté, un workflow
déjà ouvert solde l'intention sans duplication (exactement-fois natif), une étape désactivée
entre-temps rend le lancement périmé, un autre occupant apparu laisse l'intention en attente ; la
reprise de lancement ne consomme ni la séquentialité (§5.1) ni le plafond global.
Les **commandes humaines sont durables** (D58/ADR-058, spécification rév. 0.35) : approbation et
refus sont consignés **d'abord** au journal sous un `decision_id` avec l'état `en_attente` (D24),
puis le signal portant `gate_id` et `decision_id` est livré et accusé (`livree`, `non_livree`
définitive si aucun workflow n'est ouvert, `en_attente` sinon — Temporal injoignable ou accusé
non consigné) ; les commandes sans accusé définitif sont réconciliées à chaque cycle du lanceur
(y compris après redémarrage), le workflow ignorant silencieusement un `decision_id` déjà reçu ;
l'interface n'annonce un succès que lorsque la trace durable et la livraison sont acquises.
L'**annulation est traitée dès la fin normale de la Recipe** (D59/ADR-059, spécification rév.
0.36) : après le retour de `run_recipe` (avant la prise en compte de la désactivation, la
validation, le routage, l'ouverture d'une porte et tout mouvement intermédiaire) et après
`validate_step` (avant tout routage ou porte), le mouvement vers `cancelled` est direct, sans
étape intermédiaire ; une annulation demandée interrompt une reprise depuis `blocked`.
Une **collision d'identité entre positions est constatée, jamais masquée** (D60/ADR-060,
spécification rév. 0.37) : un même nom présent dans plusieurs `states/<position>/` produit un
constat persistant global `collision-identite:<nom>` (« Refus et motifs ») — aucune intention ni
mouvement automatique pour ce nom, élection comprise — et tant que la collision dure, toute
action automatique ou humaine visant ce nom est refusée avec un motif explicite (primitive
`localiser_unique`, `FonctionnaliteAmbigueError`, lanceur, routes web) ; la résolution est une
disposition humaine (retrait ou renommage manuel d'une copie), le constat se résout au tick
suivant l'unicité rétablie.
La **réparation d'un déplacement manuel est différée pendant une exécution Goose** (D61/ADR-061,
spécification rév. 0.38) : l'état « exécution ouverte » est dérivé du journal (démarrage sans
événement de fin) ; le constat `deplacement-manuel:<nom>` mentionne le report et aucune intention
`remise_en_place` n'est émise tant que l'exécution n'est pas terminée (intention déjà `pending`
différée, réessayée au cycle suivant) ; `remise_en_place` refuse avant toute trace
(`ExecutionEnCoursError`) et l'activité `restore_misplaced_folder` est rejouable.
La **création d'une fonctionnalité depuis l'interface est disponible** (D62/ADR-062,
spécification rév. 0.39) : formulaire explicite de l'écran projet
(`POST /usine/{slug}/fonctionnalites`, nom + description facultative) → dossier
`states/backlog/<nom>` créé par la Software Factory sous verrou projet (`mkdir` exclusif,
liens symboliques refusés) ; garde-fous en amont (nom valide D28, unicité NFC + casse sur
l'index global nom → positions D60, description conforme §9.4) — rien n'est écrit ni tracé
en cas de refus ; description renseignée → `feature.yaml` (critères nuls), vide → dossier
nu ; dépôt tracé en « Déplacements de dossiers » (`source: null`, `cible: backlog`,
`creation: true`), donc reconstruisible après suppression (§11.2) ; ni signal, ni intention.
La **reprise d'une étape désactivée est refusée** (D55/ADR-055, spécification rév. 0.32) : la
position pré-blocage doit figurer dans la configuration effective — vérifiée à la consommation de
l'autorisation (intention `REPRISE_BLOQUEE` rejetée avec motif clair, aucun signal, aucun
événement « Reprises », l'autorisation restant non soldée pour une réactivation ultérieure) puis
revérifiée juste avant le mouvement `blocked → position pré-blocage` (primitive sous verrou,
activité, workflow) ; sur refus, le dossier demeure en `blocked`, le motif est consigné
(« Refus et motifs »), signalé par un constat persistant `reprise-etape-desactivee:<nom>` et
affiché sur la carte bloquée (étape pré-blocage + raison) ; la route de reprise refuse sans
consigner d'autorisation.

## Interface web de l'usine (`/usine`)

- **Usine à projets** (`/usine`) : tableau des projets du registre (D44) — compteurs par
  état (seuls les états peuplés sont affichés), projet en erreur signalé (racine
  manquante), actions **Modifier** (crayon) et **Supprimer** (corbeille : confirmation
  explicite par saisie exacte de l'identifiant du projet, puis retrait du registre et
  suppression définitive de la racine — §5.1, zéro JavaScript, D3), réglage de
  l'intervalle de scan (§10/D26).
- **Fiche projet** (`/usine/<slug>/journal`, URL historique conservée) : liste des états
  par position (fonctionnalités de `states/`), motifs de non-admission recalculés
  (§4.2/D27), constats persistants (D31), historique des modifications ; actions
  humaines par formulaires explicites uniquement — approbation/refus (§7.3, proposés
  seulement si une porte humaine identifiée est ouverte — D52),
  autorisation de reprise (§8.4), arrêt (§8.5), annulation (§4.5), retour en backlog
  des non-admis, décision explicite `backlog → ready` (§4.2/D14). Chaque décision est
  tracée **sans identité d'acteur** (D16).
- **Modification d'un projet** (`/usine/<slug>/modifier`) : formulaire miroir de la
  création (ADR-047/D47) — nom et description du manifeste (`project.yaml`), et choix des
  Recipes par étape par boutons radio natifs (§3.4/D44/D46) — seuls les écarts au défaut
  global sont persistés en `surcharges.recipes`.
- **Administration** (`/usine/administration`, D37) : création d'un projet géré (arbre
  §9.1 clos : `states/`, `project.yaml`, `.orchestrator/` + entrée au registre §5.1) et
  sélection des Recipes par étape par boutons radio natifs (zéro JavaScript — D3 ; une
  seule version disponible par étape au stock atelier, anomalies d'agencement affichées
  telles quelles) — formulaire miroir de la modification (ADR-047/D47).
- **Publication de Recipes** : route `POST /usine/publication` (write-once §9.2,
  validation par oracles Goose **avant toute écriture**, empreinte SHA-256 du manifeste
  canonique, entrée au journal global `logs/config-changes.jsonl`) — **sans formulaire
  dans l'interface pour l'instant** (limite connue de la version 0.2.0, actée par
  ADR-047/D47 et la spécification rév. 0.24).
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
| 3 — recette E10.11 | `goose` + oracles réels | parcours réel, publication validée par Goose |

## Scripts de recette et d'audit

| Script | Rôle |
|---|---|
| `scripts/livrer_e10_11.py` | livraison : archive (code, tests, docs, configuration, **stock `recipes/`**, `CHANGELOG.md`) + empreinte SHA-256 consignée hors archive + preuve de reproductibilité en venv frais (réutilisable pour toute release) |
| `scripts/archive/audit_confinement_e10_11.py` | audit §11.3 E10 — **archivé post-D45/D46** ; couverture reprise par `tests/test_security_paths.py` + tests de publication |
| `scripts/archive/probe_concurrence_multi_projet.py` | concurrence multi-projets — **archivé** ; reprise par `tests/test_concurrency.py` + intégrations à files isolées |
| `scripts/archive/parcours_fonctionnel_e10.py` | parcours fonctionnel scripté — **archivé** ; reprise par les intégrations Temporal réelles |
| `scripts/archive/spike_g2_contrat_invoquer.py` | spike G2 — contrat d'invocation Goose (clôturé ; rapport : `docs/rapport-spike-g2.md`) |
| `scripts/archive/spike_g6_limites_projets.py` | spike G6 — limites inter-projets (clôturé ; rapport : `docs/rapport-spike-g6.md`) |
| `scripts/e2e_demo.sh` | démo API V1 (jalon E5 — conservée) |

## Documentation

- [`specifications/03-…`](specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md) —
  cahier des charges fonctionnel V2 (référence unique, révision 0.39) ;
- [`CHANGELOG.md`](CHANGELOG.md) — journal des versions (0.2.0 : cœur fonctionnel V2,
  D45/D46/D47/D48/D49/D50/D51/D52/D53/D54/D55/D56/D57/D58/D59/D60/D61/D62, limites connues) ;
- [`DECISIONS.md`](DECISIONS.md) — registre des décisions produit (V1 → V2) ;
- [`docs/rapport-correction-audit-e10.md`](docs/rapport-correction-audit-e10.md) — rapport
  avant / après de l'audit correctif E10 (P0-01 → P0-04, P1-01 → P1-10, DOC-01 → DOC-08 ;
  mission : [`specifications/03-02-…`](specifications/03-02-mission_audit_correctif_E10_pour_modele_developpement.md)) ;
- [`docs/adr/`](docs/adr/) — registre des décisions d'architecture D1 → D62 ;
- **documents E10** (état au 23 décembre 2026, **avant D45/D46** — voir `CHANGELOG.md`
  pour les écarts : arbre plat, `recipes/` par projet, scripts sous `scripts/archive/`) :
  [`docs/conception-technique-e10.md`](docs/conception-technique-e10.md),
  [`docs/plan-jalons-e10.md`](docs/plan-jalons-e10.md),
  [`docs/matrice-couverture-e10.md`](docs/matrice-couverture-e10.md),
  [`docs/rapport-recette-e10.md`](docs/rapport-recette-e10.md) (sections E/F exécutées le
  28 décembre 2026) ;
- [`docs/acceptation-v1.md`](docs/acceptation-v1.md) et
  [`docs/rapport-validation-e8.md`](docs/rapport-validation-e8.md) — acceptation V1 ;
- [`docs/themes/`](docs/themes/) — maquettes statiques de thèmes pour l'écran « usine »
  (contraste pur, nuit électrique, pop rétro), **non intégrées** à l'application (référence
  de design, voir le `README.md` du dossier).

## Comportement de journalisation

- **Journaux de projet E10** (`<racine>/.orchestrator/journal/events.jsonl`) — JSONL
  append-only par projet (§12/D24), mémoire indépendante, onze catégories closes :
  l'événement précède tout mouvement de dossier (D24) et toute exécution (D25),
  écritures synchrones avec `fsync` ; conservation sans suppression automatique (§12).
- **Journal global de configuration** (`logs/config-changes.jsonl`, réglage
  `logging.root`) — append-only avec `fsync` : publications de Recipes (D46 :
  horodatage, nature, bundle, libellé, empreinte, fichiers, validation).
- **Traçabilité V1** (best effort assumé) : le manifeste `project.yaml` est écrit
  *avant* l'événement d'audit ; un incident d'écriture dans
  `.orchestrator/history/events.jsonl` n'annule jamais l'opération métier.
