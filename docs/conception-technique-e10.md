# Conception technique — Software Factory V2 (E10, phase P0.a)

- **Date** : 2026-12-21
- **Nature** : livrable P0.a du plan de jalons E10 — conception technique détaillée. Document de
  pilotage et d'architecture, non normatif : la seule base fonctionnelle de référence demeure la
  spécification 03 (`specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md`,
  révision 0.21).
- **Gouvernance** : décision D36 / ADR-036 (méthodologie) ; décisions techniques consignées aux
  ADR **D39 à D44** (`docs/adr/ADR-039-*.md` … `ADR-044-*.md`) — **proposées, en attente de
  validation du propriétaire** ; toute ambiguïté du cadrage découverte ici suit le cycle D36 point 8
  (nouvelle décision + ADR + révision du cadrage), aucune modification silencieuse.
- **Entrées** : spécification 03 (rév. 0.21) ; `docs/plan-jalons-e10.md` (validé 2026-12-21) ;
  ADR-036 (méthodologie), ADR-037 (Recipes par projet, C2 arbitrée), ADR-038 (Goose et CI, C3
  arbitré) ; code V1 (`src/orchestrator/`, 236 tests).

---

## 1. Objet et périmètre

La spécification 03 diffré un ensemble de sujets à la conception technique (§3.5, §3.6, §4.1, §4.2,
§6.2, §8.5, §9.1, §9.4, §10, §11.2, §14 point 7 et point 5). Le présent document les solde tous
(§14 ci-dessous : table de traçabilité diffré → section + ADR) et fixe l'architecture cible d'E10.

Hors périmètre de P0.a (portes assumées du plan D36) :

- **spike G2** (P0.b) — contrat d'invocation Goose : rendu, codes de sortie, signaling, arbre de
  processus. La conception ci-dessous définit le **contrat attendu** que G2 validera ou corrigera ;
- **spike G6** (P0.c) — limites de ressources inter-projets : politique provisoire en §12, à
  confirmer par l'avis G6 ;
- **code** — les jalons E10.1 → E10.11 porteront l'implémentation (règle du jalon vert).

## 2. Architecture générale

### 2.1 Extension additive du monolithe (décision B1)

La V1 continue de tourner pendant tout le chantier. La V2 s'ajoute au monolithe existant
(`src/orchestrator/`) sans modifier les routes, modèles et services V1 :

```text
src/orchestrator/
├── api/ web/ services/ models/ filesystem/   ← V1, intacts (extensions additives seulement)
├── config.py errors.py                        ← étendus additivement (section `factory:`)
├── features/          ← NOUVEAU : modèle de domaine V2 (E10.1)
│   ├── feature.py         entité fonctionnalité, positions dérivées du graphe §3.6
│   ├── contract.py        contrat feature.yaml (pydantic, extra="forbid") — D41
│   ├── names.py           validité NFC, jumeaux, bornes §4.1 (D28) — D41
│   └── graph.py           graphe effectif, compression des sauts — D44
├── journal/           ← NOUVEAU : journaux JSONL par projet (§12) — critique synchrone,
│                        best-effort pour le reste (doctrine E8 conservée)
├── scanner/           ← NOUVEAU : boucle de ticks, passes par projet, intentions — D40
├── executors/         ← NOUVEAU : contrat d'exécuteur de Recipes + implémentations — D43
│   ├── base.py            contrat (lancer/surveiller/arrêter) — porte du faux-exécuteur D38
│   ├── goose.py           exécuteur réel (cycle de vie processus, escalade) — D43
│   └── fake.py            faux-exécuteur déterministe (CI Tier 1, fixtures dorées) — D38
├── workflows/         ← NOUVEAU : workflows Temporal FeatureWorkflow + signaux — D39
└── activities/        ← NOUVEAU : activités Temporal prédéfinies (§13) — D39
    ├── movements.py       MoveFolder (primitives E10.2), RestoreMisplaced, Reconstruct
    ├── execution.py       RunRecipe (cycle de vie Goose via executors/) — D43
    └── validation.py      ValidateStep (contrôles déterministes §7.1)
```

Les sous-modules `features/`, `scanner/`, `workflows/`, `activities/` sont ceux annoncés au plan
(B1) ; `journal/` et `executors/` les complètent dans le même esprit additif. Les Phases 1–2
(`features/`, `journal/`, `scanner/`) n'importent **ni Temporal ni Goose** : elles restent testables
sans eux (contrainte C1 du plan).

### 2.2 Composants d'exécution

| Composant | Rôle | Cycle de vie |
|---|---|---|
| Application fabrique (FastAPI + HTMX) | API, interface, décisions humaines, administration des Recipes et du registre de projets | processus unique V1+V2 |
| Boucle scanner | tick périodique, passes par projet, émission d'intentions (détecteur pur, D12) | tâche d'arrière-plan de l'application fabrique |
| Worker Temporal | exécute `FeatureWorkflow` et les activités prédéfinies ; **lanceur unique** (D12) | processus worker (`temporalio`), serveur de dev local en recette (C1) |
| Exécuteur Recipes | cycle de vie des processus Goose (ou faux-exécuteur en CI, D38) | sous-processus par lancement |

**Livrable E10.10 — cœur (23 décembre 2026)** : interface usine (`web/usine.py`, routeur
`/usine`) — fonctionnalités par position, motifs de non-admission recalculés (§4.2/D27),
constats persistants (D31) ; décisions humaines par **formulaires explicites uniquement**
(§4.2 — le glisser-déposer manuel n'autorise jamais rien ; D16 — aucune identité d'acteur) :
approbation/refus (§7.3), autorisation de reprise par événement journal « deblocage » détecté
au tick suivant (§8.4 — aucune intention émise directement par l'interface), arrêt (§8.5),
annulation (signal ou mouvement direct tracé, §4.5/D22), retour backlog des non-admis
(§4.2/D14 — intention consommée sous TOCTOU), réglage de l'intervalle (§10/D26). Les vues ne
touchent jamais Temporal (lanceur construit paresseusement par les actions humaines — injection
pour les tests) ; écrans projets V1 préservés. **Enrichissement D37 livré le même jour** :
assistant de création de projet avec dépôt de Recipes (§9.2 — write-once, empreinte SHA-256,
`goose recipe validate`/`--render-recipe`, traçage initial au journal ; `/usine/administration`).
**La surface web V1 (écrans projets) est supprimée le 23 décembre 2026** — décision propriétaire :
l'API `/api/v1` et le domaine V1 sont conservés (`integrity_check` §11.3, contrat manifeste D34 —
le modèle `Project` reste le contrat de `project.yaml`) ; l'accueil `/` redirige vers `/usine`.

Nouvelle dépendance : `temporalio` (client/worker). Le serveur Temporal de recette est un
docker-compose dédié (§7.5) ; aucune jalon filesystem ne l'exige (C1).

## 3. Arborescences filesystem

### 3.1 Racine d'un projet géré (§9.1, D33/D34/D37)

Arbre fixé par la spécification : dossiers d'étapes, `project.yaml`, `recipes/`, `.orchestrator/`.
Le dossier parent hébergeant les racines n'est **jamais parcouru** (D33) : l'usine ne connaît les
projets que par son registre de configuration (§5.1).

Espace machine `.orchestrator/` (jetable, hors contrat §9.4 — doctrine D37 « état machine ») :

```text
<racine-projet>/.orchestrator/
├── intents/
│   ├── pending/<intent-id>.json     intention émise par le scanner, non consommée
│   ├── consumed/<intent-id>.json    intention validée puis traitée (forensique, pas de purge auto)
│   └── rejected/<intent-id>.json    intention rejetée à la validation au lancement (D40)
├── journal/events.jsonl             journal append-only du projet (§12, 11 catégories)
├── runs/<run-id>.json               suivi technique des exécutions en cours (§8.5, D43)
└── locks/                           verrous flock (scanner.par projet ; mouvements par dossier)
```

Le journal V1 (`projects/<id>/.orchestrator/history/events.jsonl`) reste le sien : la V2 écrit son
propre journal dans sa racine ; aucun partage de fichier entre V1 et V2.

### 3.2 Côté fabrique (dépôt `software-factory/`)

- `configuration/application.yaml` — section V2 `factory:` (registre de projets, graphe, Recipes,
  bornes — §5) ; clés inconnues refusées à tous les étages (doctrine D7, `extra="forbid"`).
- `logs/config-changes.jsonl` — journal des modifications de configuration **globales** (§3.5,
  D15/D16 : date, nature, différence avant/après, sans identité) ; les surcharges par projet sont
  journalisées dans le journal du projet concerné.

## 4. Modèle de domaine et contrats de données

### 4.1 Entité fonctionnalité (E10.1)

La position métier **est dérivée du chemin physique** (§9.2) : aucune colonne d'état nulle part
(contrat clos D17/D23). L'entité `Feature` combine : nom de dossier (identifiant, §4.1), position
dérivée (étape ou `blocked`/`cancelled`/…), contenu de `feature.yaml`, et les verdicts recalculés
(admission §4.2, validité de nom D28) — jamais stockés (doctrine du calculé-non-stocké, D27).

### 4.2 `feature.yaml` — sérialisation et gel (→ D41)

Format exact retenu : YAML UTF-8, LF, style bloc, `allow_unicode`, **les quatre clés du contrat
toujours écrites** (valeurs nulles explicitement `null` — pas d'omission de clé, symétrie stricte
et diff lisible) ; ordre canonique : `description`, `criteres_acceptation`,
`position_pre_blocage`, `raison_blocage`. Lecture : modèle pydantic `extra="forbid"` (D7/D23) avec
contrôle des invariants (§9.4 : `position_pre_blocage` et `raison_blocage` nulles hors `blocked`).
Écriture : exclusivement par la Software Factory, atomique (fichier temporaire + `rename` sous
verrou), jamais de réécriture des octets physiques d'un nom (D28).

**Gel (§4.3)** : la fenêtre de mutation est positionnelle — mutabilité tant que le dossier siège en
`backlog` ou `ready`, figé dès l'entrée dans `analysis`. Le contrôle d'exécution s'appuie sur une
**photographie gelée consignée au journal** : l'événement critique de transition d'entrée dans
`analysis` porte en charge utile la description et les critères figés (catégorie « Transitions »,
ensemble des catégories inchangé — §12). Cette photographie sert à la fois de trace et de source
de restauration « tels qu'au gel » du §11.2 ; le scanner la compare au fichier à chaque tick pour
les dossiers en étapes d'exécution (violation de gel → anomalie tracée et restauration, D41).

### 4.3 `project.yaml` racine (D34)

Aucune évolution de schéma pour la V2 : le contrat du manifeste V1 (D2, D6–D9) est repris tel
quel. Toute évolution ultérieure relèverait d'un cycle de révision du cadrage (D36 pt 8).

### 4.4 Noms de dossiers (§4.1, D28)

Validité en **liste blanche de caractères** (lettres latines accentuées, chiffres, espaces,
tirets, soulignés) ; interdits : contrôles, barre oblique, point en toute position, bordures,
vide après suppression des espaces, noms réservés OS. La borne de 100 s'applique en
**points de code de la forme NFC** (`len(nfc(name)) ≤ 100`) — aucune traduction en octets n'est
imposée (limite filesystem = limite OS, documentée). Comparaisons d'unicité : NFC + repli
deterministe de casse ; ordre d'élection (§5.2) : points de code de la forme physique (D28).

## 5. Configuration

### 5.1 Registre de projets et surcharges (→ D44)

La V2 connaît ses projets **par registre**, pas par parcours du dossier parent (D33) : section
`factory.projects` de `configuration/application.yaml`, clé = identifiant slug du projet, valeur =
racine (chemin absolu ou relatif au dépôt, ancrée comme en V1) et surcharges éventuelles.
L'interface d'administration (E10.10) édite ce registre avec journalisation ; aucune création de
fichier à la racine d'un projet géré (l'arbre §9.1 reste clos — un fichier supplémentaire y serait
signalé par le contrôle d'intégrité §11).

Les surcharges par projet couvrent les paramètres configurables du §3.4 : étapes activées,
transitions autorisées, Recipes par étape, critères de validation, modes de validation. Une
propriété non surchargée hérite de la configuration globale (dynamique, §3.4).

**Point ouvert O2** : le §3.4 liste « Règles de reprise » parmi les paramètres configurables,
tandis que le §8.4 (D19) fixe une table normative. Lecture retenue : la table du §8.4 est implémentée
en invariant code ; aucune surcharge projet n'est exposée pour la reprise. Si le propriétaire veut
un surface de configuration réelle ici, elle passera par un cycle Dxx (D36 pt 8).

### 5.2 Graphe des transitions dans la configuration (→ D44, solde §3.6)

Représentation : liste close d'arcs `[from, to]` sur les nœuds du catalogue (§3.1), plus la liste
des étapes activées. `completed`, `blocked` et `cancelled` sont des nœuds **structurels** gérés par
le code (jamais dans la configuration). Le **graphe effectif** d'un projet se dérive : sous-graphe
induit par les étapes activées, voisines reliées directement quand une étape intermédiaire est
désactivée (compression des désactivations consécutives, §3.6) ; `blocked` hors chaîne. Les sept
interdictions du §3.6 sont des **invariants code** : la validation de configuration rejette tout arc
interdit (défense en profondeur — une config invalide bloque le démarrage, doctrine D7).

### 5.3 Schéma de la section `factory:` (esquisse)

```yaml
factory:                              # V2 — clés inconnues refusées (D7)
  scan_interval_s: 60                 # D26 : plancher 5, globale, statique
  temporal:                           # C1/D39 — serveur de recette local
    address: "localhost:7233"
    namespace: default
    task_queue: software-factory
  execution:                          # C5/D43 — bornes provisoires, calées sur G2
    max_duration_s: 7200              # borne de durée par lancement (erreur technique au-delà)
    grace_period_s: 60                # délai SIGTERM → SIGKILL (escalade §8.5)
    max_concurrent_workflows: 4       # provisoire en attente de G6 (§12)
  workflow:                           # §3.4 — défauts globaux, surchargeables par projet
    enabled_steps: [analysis, specifications, architecture, development, test, correction, delivery]
                                      # défaut : les sept étapes d'exécution activées ; `backlog` et
                                      # `ready` sont des positions d'entrée structurelles (hors activation)
    transitions: [[ready, analysis], …]   # arcs autorisés (défaut = parcours nominal + branches §3.2/§3.3)
    recipes: {analysis: "analyse-besoin@v1", …}   # sélection §6.1 — bundle@libellé (D42)
    validation:                       # §7/D30 — squelette des critères, modes par défaut
      analysis: {mode: humain}
      development: {mode: automatique, criteres: […]}
  projects:                           # registre (§5.1) + surcharges
    portail-co:
      root: projects/portail-co       # exemple : racine fournie par le propriétaire (D34)
      overrides: {…}                  # sous-ensemble de workflow/execution, optionnel
```

### 5.4 Journalisation des modifications (§3.5, D15/D16)

Chaque modification (globale ou surcharge) est consignée avant application : date UTC, nature,
différence avant/après, sans identité d'acteur. Globales → `logs/config-changes.jsonl` (fabrique) ;
surcharges de projet → journal du projet concerné (« Modifications de configuration »). Application
automatique et immédiate (D20) ; seule la dernière configuration effective s'applique à la fin de
la Recipe en cours (§3.5) — mécanisme : relecture du graphe effectif aux bornes d'étape (§7.2).

## 6. Scanner — ticks, intentions, validation au lancement (→ D40)

### 6.1 Cadencement et sérialisation des ticks (solde §14 pt 7)

- **Boucle unique** dans l'application fabrique : `asyncio`, sommeille de la valeur courante de
  `scan_interval_s` **relu à chaque cycle** (changement pris au tick suivant, D26) ; pas de jitter
  (usine unique et déterministe — la sérialisation se joue par projet, pas par horaire).
- **Single-flight par projet** : chaque passe prend un verrou non bloquant
  (`.orchestrator/locks/scanner.lock`) ; passe déjà en cours → tick sauté (sémantique « missed
  tick »). Sans risque : le scanner est idempotent et l'admission est recalculée à chaque tick.
- **Charge** : une passe ne parcourt que la racine et les dossiers d'étapes (profondeur bornée) ;
  durée ≈ O(nombre de fonctionnalités), sans watcher filesystem (§10). Sous charge extrême, les
  ticks sautés absorbent la cadence — latences bornées documentées (§10).
- **Périmètre confirmé** (solde §10) : le cadencement borde les latences d'entrée et de détection
  (élection, reprise, suppression, déplacements manuels) ; l'avancement inter-étapes d'une
  fonctionnalité en traitement relève de son workflow Temporal, au rythme des Recipes.

### 6.2 Passe par projet (ordre déterministe)

1. inventaire de la racine — éléments attendus §9.1/§11 (`recipes/`, `project.yaml`,
   `.orchestrator/` reconnus ; élément inattendu signalé, jamais supprimé) ;
2. listing des dossiers d'étapes → fonctionnalités (validité de nom, jumeaux §4.1/D28) ;
3. recalcul d'admission des dossiers en `ready` (§4.2 — contrat §9.4, clés inconnues = refus D7) ;
4. cohérence position/graphe : déplacements manuels hors arcs (§11.1), étape désactivée occupée →
   intention `blocked` (D21, après terminaison normale d'une Recipe en cours) ;
5. détection des suppressions (§11.2 — après investigation §11.1) ;
6. détection des reprises autorisées (§8.4 — événements « Reprises »/« Décisions humaines » du
   journal non soldés, via curseur incrémental) ;
7. élection : dossier admis de `ready`, ordre alphabétique des points de code (§5.2), **si et
   seulement si** aucune autre fonctionnalité du projet n'occupe une étape d'exécution (§5.1 —
   dérivé du filesystem, aucune lecture d'état Temporal).

Les constats persistants suivent D31 : consignés une fois, suivis jusqu'à résolution (événement de
résolution), sans répétition aux ticks. **Pas de fenêtre de stabilisation** (§4.2) : l'incomplétude
transitoire d'une copie en cours est absorbée par la revalidation au tick suivant ; une validation
confirmée sur deux ticks a été écartée (latence ajoutée sans bénéfice — le journal portera alors
refus puis résolution, honnête et traçable).

### 6.3 Intentions — contrat et consommation (solde §14 pt 7)

Fichiers JSON dans `.orchestrator/intents/pending/` (C4 — pas de base applicative) :

```json
{
  "intent_id": "<uuid4>",
  "project": "<slug-registre>",
  "feature": "<nom-de-dossier-NFC>",
  "kind": "election | reprise_bloquee | desactivation_etape | remise_en_place | reconstruction | retour_backlog",
  "from": "<position-constatée>",
  "to": "<position-cible|null>",
  "issued_at": "<UTC ISO-8601 Z>",
  "tick_id": "<identifiant-du-tick>"
}
```

- **Émission** : le scanner écrit un fichier par intention (création exclusive) ; idempotence —
  pas deux intentions pending pour le même couple (projet, fonctionnalité).
- **Consommation** : le lanceur côté worker Temporal (seul lanceur, D12) consomme sous verrou
  projet : validation puis **rename atomique** `pending/ → consumed/` (ou `rejected/`).
- **Validation au lancement** (solde §14 pt 7 — mitigation TOCTOU) : l'intention est un indice,
  pas un ordre ; l'autorité est le filesystem au moment de la consommation. Le lanceur revérifie :
  (a) le dossier existe toujours à la position constatée ; (b) `feature.yaml` se parse et respecte
  les invariants (§9.4) ; (c) aucune configuration ne rend la cible interdite (graphe effectif,
  étapes activées — décision prise à la consommation, §3.5) ; (d) pas de workflow ouvert concurrent
  pour l'identifiant de la fonctionnalité (exactement-fois, D12) ; (e) pour l'élection : projet non
  à l'arrêt global (§5.3 — dérivé filesystem) et séquentialité §5.1 toujours vraie. Échec →
  intention en `rejected/`, rejet tracé aux journaux (catégorie « Erreurs techniques et
  fonctionnelles », nature « intention périmée » — simple trace technique, pas une erreur de
  traitement) ; le scanner redétectera la condition au tick suivant si elle persiste.
- **Curseur de journal** : offset incrémental par projet dans `.orchestrator/` — cache recalculable
  (rejeu depuis le début), jamais une vérité concurrente (§11.2).

## 7. Topologie Temporal (→ D39)

### 7.1 Unité de workflow et identification

**Un `FeatureWorkflow` par fonctionnalité**, ouvert à la première élection, clôturé quand la
fonctionnalité atteint `completed` ou `cancelled` (D12 : « un workflow par fonctionnalité »).
Entre-temps le workflow se **passe sur des signaux** aux portes humaines (approbation, refus,
autorisation de reprise, arrêt) et en `blocked` — attente durable native de Temporal, sans minuterie
métier (les portes humaines ne sont pas bornées ; seule l'attente d'une Recipe est bornée, §8.5).

- **Identifiant de workflow** (solde D28/§4.1) : `<slug-projet>::<nom-NFC>` — le slug du registre
  est `[a-z0-9-]`, le nom de fonctionnalité est déjà contraint par la liste blanche §4.1 (lettres,
  chiffres, espaces, tirets, soulignés). Sémantique exactement-fois native : un second lancement sur
  le même identifiant est refusé par Temporal tant que le workflow est ouvert.
- **Point ouvert O1** : l'acceptation exacte des caractères (espaces, accents) dans les identifiants
  Temporal sera vérifiée sur le serveur de dev en E10.5 ; repli déterministe défini d'ores et déjà :
  `<slug-projet>::<sha256-du-nom-NFC-en-premiers-32-hex>` avec correspondance consignée aux
  journaux (lisibilité forensique préservée via le journal).
- **File de tâches** : unique `software-factory` ; la séquentialité par projet (§5.1) est structurelle
  (règle d'élection filesystem §6.2.7 + garde au lancement), pas portée par les files.

### 7.2 Déroulé nominal d'un workflow

```text
élection (ready→analysis) → [gel des exigences] → boucle d'étapes :
  MoveFolder(étape) → RunRecipe(recipe épinglée) → ValidateStep(modes §7.2)
    ├─ validation OK  → arc suivant (graphe effectif relu à chaque borne d'étape, §3.5)
    ├─ test non concluant → correction → retour obligatoire en test (§3.3, boucle sans borne)
    ├─ échec fonctionnel / refus humain → MoveFolder(blocked) + signal d'attente
    └─ erreur technique → retry Temporal dans l'étape (interdiction 5, sans mouvement)
delivery approvisionné → signal d'approbation humaine → MoveFolder(completed) → clôture du workflow
```

- Les **modifications de configuration** (§3.5/D20) sont absorbées par la relecture du graphe
  effectif et des critères/Recipes épinglés **à chaque borne d'étape** : la Recipe en cours termine
  normalement ; seule la dernière configuration effective s'applique ensuite. Les critères et modes,
  comme les références de Recipes (D29/D30), sont **épinglés par lancement** dans la structure de
  tâche (§7.4).
- **Annulation** (§4.5/D22) : signal depuis l'interface ; le workflow attend la terminaison normale
  d'une Recipe en cours (fin assurée par l'escalade §8.5), puis `MoveFolder(cancelled)` et clôture ;
  levée de l'arrêt global si la fonctionnalité était en `blocked`.

### 7.3 Activités prédéfinies (§13 — propriétaire du cycle de vie)

| Activité | Rôle | Garde-fous |
|---|---|---|
| `JournalWrite` | écriture JSONL (catégories critiques synchrones + fsync) | événement avant mouvement, jamais l'inverse (§12/D24) |
| `MoveFolder` | primitive de mouvement détenue exclusivement par la SF (§9.3) : verrou dossier, `rename` atomique | écriture préalable de `position_pre_blocage` avant tout mouvement vers `blocked` (D21) ; journal d'abord |
| `RunRecipe` | cycle de vie complet d'un lancement Goose via `executors/` (D43) | référence épinglée revérifiée avant lancement (D42) ; escalade d'arrêt (§8.5) |
| `ValidateStep` | contrôles déterministes du squelette §7.1 (D30) | jamais délégués à Goose (« celui qui exécute ne juge pas son résultat ») |
| `RestoreMisplacedFolder` | remise en place tracée (§11.1) | identité établie sinon abstention |
| `ReconstructFeature` | reconstruction du squelette depuis le journal (§11.2/D24) | aucune invention de contenu ; régime non-électible avant gel complété |

Aucune opération Git n'est assignée par le cadrage courant (§13, conditionnel prospectif D32) :
l'activité correspondante n'existe pas.

**Livrable E10.8 (23 décembre 2026)** — squelette des critères de validation §7.1 : module
`features/criteres.py` (structure uniforme des sept types — livrable attendu §3.1, contrôles
déterministes applicables, dimensions d'appréciation selon les modes §7.2, rattachement aux
exigences gelées pour `test`/`delivery` §4.3) ; contenu de checklist configurable
(`ReglesValidation.criteres`, résolu clé par clé dans `resoudre_workflow` §3.4/D44 pt 9 — absent
→ le squelette s'applique, jamais complété silencieusement). `ValidateStep` consomme le
squelette : plancher marqueur livrable + contrôle des exigences gelées pour les types concernés
(absentes → échec fonctionnel §8.1, routage §8.4 existant — aucun chemin neuf) ; checklist
effective consignée au journal (`criteres_appliques`, `motif_echec` — visibilité interface
E10.10). Deux étages distincts (§7.1) : les critères d'acceptation gelés (`feature.yaml`, §4.3/D41)
ne sont jamais remplacés par la checklist de validation, et inversement.

### 7.4 Structure de la tâche d'exécution (solde §6.2/D35)

Côté orchestrateur, un lancement est porté par une `ExecutionTask` :
`run_id` (uuid), projet, fonctionnalité, étape, **référence de Recipe épinglée**
(`<chemin>@<libellé>#<sha256>`, D37/D42), **critères et mode épinglés** (D30), version de Goose
(D38 : `goose --version` consigné à chaque lancement), horodatages début/fin. Elle est sérialisée
dans les événements critiques « Démarrage et fin des exécutions » (§12/D25) et dans
`runs/<run-id>.json` (suivi technique, D43). C'est la structure que le §6.2 renvoyait à la
conception technique ; elle ne touche pas au contrat `feature.yaml` (liste close, D23).

### 7.5 Serveur Temporal de recette (C1)

`docker-compose.temporal.yaml` à la racine du dépôt fabrique : serveur de développement Temporal
(port 7233, namespace `default`), worker lancé par commande dédiée. Les jalons filesystem (E10.1 →
E10.4) n'importent pas `temporalio` : testables sans serveur (contrainte C1 du plan).

## 8. Moteur d'exécution Goose — cycle de vie et bornes (→ D43)

### 8.1 Contrat d'exécuteur (porte G2 et Tier 1 CI)

Contrat minimal : `lancer(reférence, dossier_fonctionnalité, paramètres)` → handle ;
`surveiller(handle)` → événements début/fin ; `arreter(handle, escalade)`. Deux implémentations :
`goose.py` (réel — `goose run --recipe <chemin-absolu>`, mode vérifié CLI 1.57.0, D37/D38) et
`fake.py` (déterministe, fixtures dorées in-tree — CI Tier 1, D38). Le spike G2 validera sur le CLI
réel : fidélité du rendu, codes de sortie, signaling, **arbre de processus** ; toute surprise →
arrêt et arbitrage propriétaire (porte D1) avant E10.7.

### 8.2 Suivi technique des processus (§8.5 — solde « fichier d'identification »)

Lancement en **groupe de processus** (`start_new_session` sur POSIX) : la terminaison porte sur
l'arbre complet, Subrecipes comprises (§6.2/D25). Métadonnées dans `runs/<run-id>.json` : pid,
pgid, horodatage de démarrage (garde anti-réutilisation de PID), référence épinglée. La mémoire
indépendante reste le **journal** (événements critiques début/fin, D25) ; `runs/` n'est qu'un suivi
technique jetable.

### 8.3 Bornes de durée et délais gracieux (C5 — valeurs provisoires)

Conformément à D36 pt 7, les valeurs sont proposées ici, **calées sur les observations de G2**
(elles seront révisées par ADR technique le cas échéant — jamais enterrées dans le code) :

| Paramètre | Valeur proposée | Configurable |
|---|---|---|
| `execution.max_duration_s` (borne de durée par lancement) | **7200 s** (2 h) | oui — globale + surcharge projet (§5.3) ; aucune borne haute imposée (esprit D26) |
| `execution.grace_period_s` (délai signal gracieux → terminaison forcée) | **60 s** | oui — idem |

Une exécution sans terme — processus vivant au-delà de la borne, sans achèvement — est classée
**erreur technique** (§8.1/D25) : escalade d'arrêt, rejeu de l'étape entière (§8.4), aucune reprise
à mi-parcours, aucun état partiel sauvé (protections §11.3 applicables). La borne n'est pas un
compteur de tentatives (§8.2 inchangé).

**Point ouvert O3** : la détection de « progression » se limite à la borne de durée en l'état ; si
G2 révèle un flux d'événements exploitable de Goose, une détection de silence (progression =
événement) pourra être ajoutée par ADR technique — sans changer la classification §8.1.

### 8.4 Arrêt depuis l'interface et escalade (§8.5)

L'arrêt est un **signal Temporal** vers le workflow concerné (lifecycle propriété des activités,
D12/§8.5 — la Software Factory ne met fin à aucun processus hors de ces activités). L'activité
`RunRecipe` applique l'échelle : signal gracieux (SIGTERM au groupe) → délai borné
(`grace_period_s`) → terminaison forcée (SIGKILL au groupe). **Chaque cran est consigné aux
journaux**, sans identité d'acteur (D16). Ces mécanismes donnent fin assurée aux attentes « après
terminaison normale d'une Recipe en cours » (§3.5, §3.6, §4.5).

### 8.5 Réconciliation au redémarrage (§8.5 — mécanisme diffré)

Au démarrage de l'application fabrique ou d'un worker : pour chaque `runs/*.json` sans événement de
fin au journal — processus encore vivant (pid + garde horodatage) → neutralisation par l'escalade
complète, tracée ; processus mort → clôture technique de la run. Puis Temporal reprend ses workflows
d'après son historique durable (reprise native). Le journal fait foi comme mémoire indépendante
(D24/D25) ; aucune exécution n'est relancée avant neutralisation des orphelins.

## 9. Recipes — agencement interne et empreintes (→ D42, solde D37 pt 7)

### 9.1 Agencement du dossier `recipes/`

```text
recipes/<nom-du-bundle>/<libellé-de-version>/
├── recipe.yaml          ← point d'entrée du bundle (convention)
└── <subrecipes>.yaml    ← Subrecipes dans le même dossier (D37 pt 4)
```

- **Pas de registre distinct** : l'agencement en dossiers **est** le registre (lister = résoudre ;
  doctrine du calculé-non-stocké). Le « registre éventuel » évoqué au plan D37 est écarté.
- **Noms** : bundle = slug machine `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` (pas d'espace ni d'accent —
  chemin manipulé en CLI) ; libellé de version = `^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$` (points
  autorisés pour un libellé de type semver — espace de noms distinct des noms de fonctionnalités).
- **Sélection (§6.1)** : la configuration mappe explicitement chaque étape à `bundle@libellé`
  (§5.3) ; la résolution produit `<chemin-relatif-au-projet>@<libellé>#<sha256>`. Aucune
  découverte automatique, aucune sélection laissée à Goose (§6.1).

### 9.2 Publication write-once et empreinte SHA-256 (D37 pt 2/3)

Publication (interface d'administration E10.10 ; script outillage avant cela) : création exclusive
des dossiers (`O_EXCL`/refus si `<bundle>/<libellé>` existe — aucune réécriture possible) ;
écriture atomique fichier par fichier ; puis calcul de l'empreinte :

1. pour chaque fichier du bundle, `sha256` des octets ;
2. manifeste canonique : lignes `chemin-relatif-POSIX:sha256hex` triées par octets, UTF-8 ;
3. **empreinte du bundle** = `sha256` du manifeste (64 caractères hexadécimaux, non tronqués —
   lisibilité forensique).

La publication est tracée aux journaux du projet (« Modifications de configuration », nature
« publication de recipe » — ensemble des catégories inchangé). L'empreinte est **revérifiée à
chaque lancement** : toute divergence → **lancement refusé** (D37 pt 3), tracé en erreur technique,
aucun mouvement de dossier, l'étape n'est pas entamée.

**Livrable E10.10 (23 décembre 2026)** : le service de publication `features/publication.py`
implémente cette section telle quelle — création exclusive (refus write-once), écritures atomiques
fichier par fichier (§11.3), empreinte SHA-256 du manifeste canonique (tri par octets, 64 hexadécimaux
non tronqués), traçage initial au journal du projet (nature « publication de recipe », D16 — aucune
identité d'acteur). Les oracles Goose (`recipe validate` puis `--render-recipe`, bornés) sont
best-effort (D38 pt 4) : binaire absent → la publication continue avec mention explicite (doctrine
Tier 1) ; recipe invalide → refusée **avant toute écriture** (aucun déchet dans l'arbre). Confinement
des chemins (§11.3 — ni traversée, ni absolu) et point d'entrée conventionnel `recipe.yaml` imposés.
L'assistant (`/usine/administration`) l'expose : création de projet géré (arbre §9.1 clos + manifeste
V1 tel quel D34 — `features/squelette.py`) et dépôt dans un projet enregistré (§5.1 — insertion
chirurgicale avec relecture de vérification intégrale, retour arrière en cas d'échec).

### 9.3 Référence consignée (D29/D37)

Format unique : `<chemin-relatif-au-projet>@<libellé-de-version>#<sha256>` — exemple
`recipes/analyse-besoin/v1#3f2a9c…` (64 hex). Consignée **telle quelle** aux journaux d'exécution
à chaque lancement (§6.2/D35), sans catégorie neuve ; les Subrecipes sont couvertes transitivement
par l'empreinte du bundle (« embarquements compris », D29 satisfait structurellement).

## 10. Intégrité, reconstruction et sauvegardes (→ D44 pour les sauvegardes)

### 10.1 Déplacements accidentels (§11.1)

Détection au tick (inventaire vs positions connues du journal) ; un dossier connu déplacé hors des
arcs est **recherché puis remis en place** par l'activité `RestoreMisplacedFolder`, tracée
(« Déplacements de dossiers »). Identité non établie → abstention, constat persistant exposé à
l'interface (D31). Un glisser-déposer manuel n'autorise jamais rien (§4.2, §9.3).

### 10.2 Suppressions accidentelles (§11.2, D24)

Chemin : constat du manque → investigation §11.1 (recherche d'abord) → sinon reconstruction par
`ReconstructFeature` : nom d'origine, position d'avant suppression (journal critique),
`feature.yaml` conforme — description et critères **tels qu'au gel** (photographie de l'événement
de transition d'entrée dans `analysis`, §4.2) ; cas pré-gel → YAML vide conforme + régime non
électible (§4.2) jusqu'à complétion humaine ; livrables **régénérés** par le jeu normal des Recipes
(§8.3), jamais recopiés ; tout tracé, visibilité journal/interface seules (D5/D16).

**Coordination avec les exécutions en cours** (solde §11.2) : la disparition d'un dossier sous
exécution se manifeste comme erreur technique (§8.1) — retry Temporal dans l'étape ; la validation
au lancement (§6.3) refuse tout mouvement ou relance sur un dossier absent ; la reconstruction est
elle-même émise comme intention par le scanner et exécutée avant toute relance. `integrity_check`
est durci sans jamais supprimer automatiquement (§11).

**Livrable E10.9 (23 décembre 2026)** — investigation §10.2 implémentée : `rechercher_dossier`
(mouvements.py — parcours borné à la racine du projet, D33 ; lecture seule D12 ; liens
symboliques jamais suivis §11.3 ; ordre déterministe) précède toute reconstruction à trois
niveaux : passe 5 du scanner (constat `investigation-hors-positions`, **aucune intention**),
TOCTOU à la consommation, et `reconstruire` (défense en profondeur) — un dossier présent hors
positions n'est jamais présumé supprimé, **duplication d'identité impossible** ; disposition
humaine prime (§9.1 — signalé, jamais supprimé §11). Coordination vérifiée et testée :
disparition sous exécution = erreur technique rejouable (§8.1 — `move_folder`/`run_recipe`) ;
TOCTOU refuse tout mouvement ou relance sur dossier absent (§6.3 a). `integrity_check` (V1,
stockage) inchangé — ne supprime jamais ; contrôle d'intégrité des racines E10 = passes
scanner 1/4/5 + constats persistants (D31). Livrables régénérés par le jeu normal des Recipes,
jamais recopiés (§8.3 — testé).

### 10.3 Sauvegardes périodiques (solde §11.2 — position D44)

Les sauvegardes périodiques **ne sont pas mandatées** par la spécification (« question
d'exploitation »). Position retenue : aucun mécanisme automatique dans le produit ; consignes
d'exploitation documentées au README — la sauvegarde des racines de projets (journaux et
`recipes/` = actifs irremplaçables ; le reste est régénérable ou recalculable) relève de
l'opérateur (instantanés OS / rsync). Évolution possible par décision ultérieure.

## 11. Sécurité et confinement (§11.3 — héritage E8)

Primitives V1 étendues aux surfaces nouvelles : confinement des chemins à la racine du projet
(aucune traversée, aucune remontée au dossier parent — D33) ; contrôle des liens symboliques
(dossiers et fichiers, y compris sous `recipes/` et `.orchestrator/intents/`) ; écritures sécurisées
(temporaire + `rename` atomique sous verrou) ; verrous `flock` (scanner par projet, mouvements par
dossier de fonctionnalité) ; protection contre les états partiellement écrits (journal JSONL ligne
par ligne, runs atomiques) ; entrées strictes `extra="forbid"` à tous les étages (D7). L'audit de
confinement complet reste un livrable d'E10.11 (miroir E8).

## 12. Limites de ressources inter-projets (→ D44, porte G6)

Politique **provisoire** en attente de l'avis du spike G6 : parallélisme borné par
`execution.max_concurrent_workflows` (défaut proposé : 4) côté worker ; séquentialité par projet
structurelle (§5.1, jamais contournée par le parallélisme) ; aucune limite OS (cgroups/ulimit)
introduite à ce stade. Si G6 montre un risque de famine ou d'épuisement entre projets, les limites
OS seront ajoutées par ADR technique — arbitrage propriétaire si surprise (porte D1).

**Avis G6 (22 décembre 2026 — `docs/rapport-spike-g6.md`)** : aucune surprise (D1 levée).
Point d'application retenu **côté lanceur** : comptage filesystem dérivé des workflows ouverts
(sept étapes d'exécution + `blocked/`), élections reportées silencieusement à saturation
(doctrine §5.1 — aucune lecture d'état Temporal) ; valeur 4 conservée (calibrage sous charge
Goose réelle à la recette Tier 3/E10.11). **Câblé en jalon correctif (23 décembre 2026)** :
plafond appliqué par `boucle_lancement` (comptage incrémenté à chaque élection consommée),
surcharges projet C5 résolues par `resoudre_bornes` (§3.4/ADR-043 — écart de même classe,
auparavant définies mais non consommées).

## 13. Stratégie de tests et qualité

- **Règle du jalon vert** (D36 pt 2) : suite complète passée à chaque jalon — dont les 236 tests
  V1, jamais en régression ; ruff et mypy propres ; au moins un test de scénario par critère du §15
  couvert (matrice complète = livrable E10.11, E1).
- Sans Temporal ni Goose pour les Phases 1–2 : `features/`, `journal/`, `scanner/` testés sur
  filesystem temporaire ; le faux-exécuteur (D38 Tier 1) rend les scénarios d'exécution
  déterministes en CI ; vrai Goose réservé à la recette (Tier 3, E10.11).
- Temporal : tests d'intégration sur le serveur de dev local (C1) à partir d'E10.5, avec injection
  de pannes (worker tué en cours de Recipe, dossier supprimé sous exécution, redémarrage avec
  orphelins).
- Sondes : variante de `concurrency_probe.py` adaptée aux mouvements (E10.2) et multi-projet
  scanner vs exécuteurs (E10.11).

## 14. Traçabilité — soldes diffrés par la spécification → conception

| Solde (source) | Répondu en | Décision |
|---|---|---|
| Sérialisation des ticks et validation de l'intention au lancement (§3.5, §14 pt 7 — D32) | §6.1, §6.3 | D40 |
| Représentation du graphe dans la configuration (§3.6) | §5.2 | D44 |
| Traduction en octets de la borne de 100 points de code (§4.1) | §4.4 | D41 |
| Composition de l'identifiant des workflows Temporal (§4.1, D28) | §7.1 (point ouvert O1) | D39 |
| Mécanisme de stabilisation des copies en cours (§4.2, D27) | §6.2 — pas de fenêtre, revalidation au tick suivant | D40 |
| Structure propre de la tâche d'exécution (§6.2 — D35) | §7.4 (`ExecutionTask`) | D39 |
| Résolution des références, vérification d'empreinte, politique de sélection fine (§6.1/§6.2 — D29) | §9 | D42 |
| Agencement interne du dossier `recipes/` (D37 pt 7) | §9.1 — pas de registre distinct | D42 |
| Valeur et configurabilité de la borne de durée (§8.5 — C5) | §8.3 (provisoire, calée sur G2) | D43 |
| Choix des signaux, suivi technique des processus dans `.orchestrator/` (§8.5) | §8.2, §8.4 — groupe de processus, `runs/`, escalade SIGTERM→SIGKILL | D43 |
| Mécanisme de réconciliation au redémarrage (§8.5) | §8.5 — journal-mémoire, garde anti-réutilisation de PID | D43 |
| Limites de ressources entre projets (§8.5 — G6) | §12 (provisoire, porte G6) | D44 |
| Évolution du schéma `project.yaml` pour la V2 (§9.1 — D34) | §4.3 — aucune évolution, contrat V1 repris tel quel | D44 (constat) |
| Contrôle d'exécution du gel des exigences (§9.4 — D23) | §4.2 — photographie gelée au journal, détection + restauration | D41 |
| Sérialisation exacte de `feature.yaml` (§9.4, §14 pt 5) | §4.2 — format canonique, clés toujours présentes | D41 |
| Bornage éventuel des métadonnées de suivi (§9.4 — D23) | §4.2 — aucun champ ajouté, liste close maintenue | D41 (constat) |
| Confirmation du périmètre du cadencement (§10 — D26) | §6.1 — confirmé, latences bornées documentées | D40 |
| Mécanisme du timer, jitter, comportement sous charge (§10 — D26) | §6.1 — boucle unique, pas de jitter, single-flight par projet | D40 |
| Coordination reconstruction ↔ exécutions en cours (§11.2 — D24) | §10.2 — erreur technique + validation au lancement + intention de reconstruction | D40 (câblage) / D39 (activités) |
| Sauvegardes périodiques (§11.2 — D24) | §10.3 — non mandatées, consignes d'exploitation | D44 |
| Contenu exhaustif des critères de validation (§7.1 — D30) | §5.3 — schéma de configuration ; contenu = travail de configuration du propriétaire, hors conception | D44 (périmètre) |

## 15. Points ouverts (arbitrages et spikes)

| Réf. | Sujet | Destination |
|---|---|---|
| O1 | Acceptation des caractères (espaces, accents) dans les identifiants Temporal ; repli par empreinte défini | vérification E10.5 sur serveur de dev (C1) ; repli déjà spécifié (§7.1) |
| O2 | « Règles de reprise » comme paramètre configurable (§3.4) vs table normative §8.4 (D19) | arbitrage propriétaire si surface de configuration voulue ; lecture retenue : invariant code (§5.1) |
| O3 | Détection de progression au-delà de la borne de durée (flux d'événements Goose ?) | spike G2 ; ADR technique éventuel (§8.3) |
| O4 | Valeurs C5 provisoires (7200 s / 60 s) | observations G2 → révision par ADR technique si besoin (§8.3, D36 pt 7) |
| O5 | Catalogue officiel des canaux d'installation Goose | confirmation à l'ouverture de P0.b (D38 pt 3) |

## 16. Prochaines étapes

1. **Validation propriétaire** des décisions D39 → D44 (statut « proposé » → « accepté », registre
   et index mis à jour en conséquence) ; arbitrages O2 si le propriétaire le souhaite.
2. **P0.b — spike G2** (porte D1) : contrat d'invocation Goose sur le CLI réel — rendu, codes de
   sortie, signaling, arbre de processus ; confirmation O5. Les valeurs C5 seront revérifiées (O4).
3. **P0.c — spike G6** (parallélisable) : limites de ressources inter-projets → affinement §12.
4. **E10.1** peut démarrer dès validation (Phase 1 non gatée — les fondations filesystem
   n'importent ni Temporal ni Goose).