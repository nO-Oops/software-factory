# Conception technique — Software Factory V2 (E10)

- **Date** : 2026-12-21 — **révision du 2026-12-28** (alignement sur la spécification 0.39,
  les décisions D45 à D62 et l'état livré 0.2.0).
- **Nature** : livrable P0.a du plan de jalons E10 — conception technique détaillée. Document de
  pilotage et d'architecture, non normatif : la seule base fonctionnelle de référence demeure la
  spécification 03 (`specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md`,
  révision 0.39) ; l'historique des versions : `CHANGELOG.md` (version courante 0.2.0).
- **Gouvernance** : décision D36 / ADR-036 (méthodologie) ; décisions techniques consignées aux
  ADR **D39 à D62** (`docs/adr/ADR-039-*.md` … `ADR-062-*.md`) — **toutes ACTÉES** (D39–D44
  validées le 2026-12-21 ; D45 le 2026-12-26 ; D46 à D56 le 2026-12-27 ; D57 à D62 le
  2026-12-28) ; toute ambiguïté du cadrage suit le cycle D36 point 8 (nouvelle décision + ADR +
  révision du cadrage), aucune modification silencieuse.
- **Entrées** : spécification 03 (rév. 0.39) ; `docs/plan-jalons-e10.md` (validé 2026-12-21) ;
  ADR-036 (méthodologie), ADR-037 (Recipes, C2 arbitrée), ADR-038 (Goose et CI, C3 arbitré),
  ADR-039 à ADR-062 ; code livré 0.2.0 (`src/orchestrator/`, 975 tests passés + 1 skip documenté).

---

## 1. Objet et périmètre

La spécification 03 diffré un ensemble de sujets à la conception technique (§3.5, §3.6, §4.1, §4.2,
§6.2, §8.5, §9.1, §9.4, §10, §11.2, §14 point 7 et point 5). Le présent document les solde tous
(§14 ci-dessous : table de traçabilité diffré → section + ADR) et fixe l'architecture cible d'E10.

**État au 27 décembre 2026** : P0.a est livré et tenu à jour ; les deux spikes sont clôturés sans
surprise — **G2** (contrat d'invocation Goose, `docs/rapport-spike-g2.md`, D1 levée) et **G6**
(limites inter-projets, `docs/rapport-spike-g6.md`) ; les jalons **E10.1 → E10.11** sont livrés
(règle du jalon vert) ; le lot du 27 décembre 2026 (version 0.2.0) apporte **D45** (positions
regroupées sous `states/`), **D46** (stock atelier unique de Recipes au niveau de l'application,
journal global `logs/config-changes.jsonl`) et la refonte de l'interface de l'usine (§2.2) ;
le durcissement issu de l'audit correctif E10 ajoute **D53** (arrêt effectif par annulation
d'activité), **D54** (réconciliation des orphelins au démarrage), **D55** (reprise d'une étape
désactivée refusée aux deux chemins), **D56** (intention de désactivation relue à la fin de la
Recipe — notification, seule la dernière configuration effective compte), **D57** (protocole
durable de démarrage — l'intention pending est le journal de bord du lancement, reprise
idempotente), **D58** (commandes humaines durables — journal d'abord, `decision_id`, accusé,
réconciliation), **D59** (annulation traitée dès la fin normale de la Recipe), **D60**
(collision d'identité entre positions — constat global, aucune intention, disposition humaine
explicite), **D61** (réparation d'un déplacement manuel différée pendant une exécution Goose)
et **D62** (création d'une fonctionnalité depuis l'interface — formulaire explicite,
garde-fous en amont, dépôt tracé).
La livraison formelle (archive, empreinte hors archive, preuve en venv frais — sections E/F de la
recette E10.11) a été exécutée le 28 décembre 2026 après la correction de l'audit correctif E10
(§16 ; rapport avant/après : `docs/rapport-correction-audit-e10.md`).

## 2. Architecture générale

### 2.1 Extension additive du monolithe (décision B1)

La V1 continue de tourner pendant tout le chantier. La V2 s'ajoute au monolithe existant
(`src/orchestrator/`) sans modifier les routes, modèles et services V1 :

```text
src/orchestrator/
├── api/            API JSON V1 conservée (/api/v1) : routes/projects.py, main.py, errors.py
├── web/            interface usine (/usine) : usine.py, templates/usine/*.html, static/, tailwind/
├── config.py       Settings (storage, server, logging, factory) — extra="forbid" (D7)
├── errors.py
├── features/       ← NOUVEAU : modèle de domaine V2 (E10.1)
│   ├── positions.py      Position (12 positions), DOSSIER_ETATS = "states" (D45),
│   │                     chemin_position/repertoire_etats, ETAPES_EXECUTION (7 étapes)
│   ├── feature.py        entité fonctionnalité, position physique = état métier (§9.2)
│   ├── contract.py       contrat feature.yaml (pydantic, extra="forbid") — D41
│   ├── names.py          validité NFC, jumeaux, bornes §4.1 (D28) — D41
│   ├── graph.py          graphe effectif, compression des sauts — D44
│   ├── admission.py      verdicts recalculés, jamais stockés (D27)
│   ├── criteres.py       squelette des critères de validation (§7.1, D30)
│   ├── mouvements.py     primitives contrôlées §9.3 (déplacer, revenir_en_backlog,
│   │                     remettre_en_place, reconstruire, rechercher_dossier) — verrou projet
│   ├── creation.py       création d'une fonctionnalité depuis l'interface (§4.1/D62) — verrou projet
│   ├── projet.py         lecture/écriture du manifeste project.yaml (D34)
│   ├── squelette.py      création d'un projet géré (arbre §9.1 ; D37/D45/D46)
│   ├── recipes.py        reconnaissance du stock atelier (lister = résoudre, D42/D46), noms
│   └── publication.py    publication write-once + empreinte SHA-256 (D37/D46), journal global
├── journal/        ← NOUVEAU : journaux JSONL par projet (§12) — critique synchrone
│   ├── evenements.py     CategorieJournal (11 catégories closes), EvenementJournal
│   └── ecrivain.py       EcrivainJournal (append + fsync, verrou de lecture)
├── scanner/        ← NOUVEAU : boucle de ticks, passes par projet, intentions — D40
│   ├── boucle.py         boucle asyncio unique de l'usine (§6.1)
│   ├── balayage.py       balayer_projet (passes déterministes, constats, élection)
│   └── intentions.py     NatureIntention (C4), émission → pending/ (création exclusive)
├── workflows/      ← NOUVEAU : workflows Temporal + catalogue d'activités + lanceur — D39
│   ├── feature.py        FeatureWorkflow (un par fonctionnalité), signaux
│   ├── activites.py      activités @activity.defn (journal_write, move_folder, run_recipe,
│   │                     validate_step, restore_misplaced_folder, reconstruct_feature)
│   ├── lancement.py      LanceurTemporal : consommation des intentions, boucle de lancement
│   │                     (plafond max_concurrent_workflows), validation TOCTOU (§6.3)
│   ├── taches.py         ExecutionTask, DonneesLancement (§7.4)
│   ├── identification.py identifiant_workflow (§7.1)
│   ├── integrite.py      remises en place et reconstructions (§10)
│   └── worker.py         worker Temporal + service fabrique (worker, scanner, lanceur)
├── executors/      ← NOUVEAU : contrat d'exécuteur de Recipes + implémentations — D43
│   ├── contrat.py        contrat (lancer/surveiller/arreter) — porte du faux-exécuteur D38
│   ├── goose.py          exécuteur réel (cycle de vie processus, escalade, résolution D46)
│   └── factice.py        faux-exécuteur déterministe (CI Tier 1, fixtures dorées) — D38
├── services/ models/ filesystem/   ← V1 intacts (project_service, Project, project_repository)
```

Le module d'activités annoncé au plan sous `activities/` est livré au sein de `workflows/`
(`workflows/activites.py`, catalogue clos — D39 pt 4). Les modules `features/`, `journal/` et
`scanner/` n'importent **ni Temporal ni Goose** : ils restent testables sans eux (contrainte C1
du plan).

### 2.2 Composants d'exécution

| Composant | Rôle | Cycle de vie |
|---|---|---|
| Application fabrique (FastAPI + HTMX) | API, interface usine, décisions humaines, administration du registre de projets et des Recipes (route dédiée) | processus unique V1+V2 |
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
(§4.2/D14), réglage de l'intervalle (§10/D26). Les vues ne touchent jamais Temporal (lanceur
construit paresseusement par les actions humaines — injection pour les tests) ; écrans projets V1
préservés. **Enrichissement D37 livré le même jour** : assistant de création de projet
(`/usine/administration`, arbre §9.1 clos + manifeste V1 tel quel — `features/squelette.py`).
**La surface web V1 (écrans projets) est supprimée le 23 décembre 2026** — décision propriétaire :
l'API `/api/v1` et le domaine V1 sont conservés (`integrity_check` §11.3, contrat manifeste D34 —
le modèle `Project` reste le contrat de `project.yaml`) ; l'accueil `/` redirige vers `/usine`.

**Refonte de l'interface du 27 décembre 2026 (D45/D46, version 0.2.0)** :

- **Usine à projets** (`GET /usine`) : tableau des projets du registre (cartes, répartition par
  état — seuls les états peuplés sont affichés, projet en erreur signalé) ; actions **Modifier**
  (crayon) et **Supprimer** (corbeille : confirmation explicite par saisie exacte de
  l'identifiant, puis retrait du registre et suppression physique gardée — §11) ; réglage de
  l'intervalle (`POST /usine/reglage-intervalle`).
- **Fiche projet** (`GET /usine/<slug>/journal`, URL historique conservée) : liste des états par
  position (`states/<position>/`), motifs de non-admission, constats persistants (D31),
  historique des modifications ; les actions humaines restent des formulaires POST et ne font
  jamais quitter la fiche. Nouvelle décision explicite **`vers-ready`**
  (`POST /usine/{slug}/{nom}/vers-ready`, §4.2/D14 : passage `backlog → ready`, hors graphe
  configurable). Le **retour en backlog** des non-admis est exécuté en **mouvement direct
  journalisé** (`revenir_en_backlog`) — la nature d'intention `retour_backlog` reste dans
  l'ensemble clos C4 et traitée défensivement au lancement (§6.3).
- **Création d'une fonctionnalité depuis l'interface** (`POST /usine/{slug}/fonctionnalites`,
  formulaire de la fiche projet, §4.1/D62) : champs `nom` obligatoire et `description`
  facultative ; la primitive `features/creation.py::creer_fonctionnalite` crée le dossier
  `states/backlog/<nom>` sous verrou projet (`mkdir` exclusif, symlinks refusés) après
  garde-fous en amont (nom valide D28, unicité NFC + casse sur l'index global nom → positions
  D60, description conforme §9.4) — rien n'est écrit ni tracé en cas de refus ; description
  renseignée → `feature.yaml` (critères nuls), vide → dossier nu ; dépôt tracé en
  « Déplacements de dossiers » (`source: null`, `cible: backlog`, `creation: true`), ni
  signal ni intention.
- **Modification d'un projet** (`GET/POST /usine/<slug>/modifier`) : formulaire miroir de la
  création (D47/ADR-047) — nom et description du manifeste (`modifier_projet` — écriture
  atomique, relecture pydantic), identifiant et racine immuables, et **choix des Recipes par
  étape** (radios natifs, zéro JavaScript — D3, pré-cochés sur les valeurs effectuelles ;
  §3.4/D44/D46) — seuls les écarts au défaut global deviennent des surcharges
  `surcharges.recipes` ; la modification est consignée au journal du projet (catégorie
  « Modifications de configuration »).
- **Administration** (`GET /usine/administration`, `POST /usine/projet-gere`) : formulaire de
  création d'un projet géré (identifiant, nom, description, dossier parent — arbre §9.1 clos +
  entrée au registre par insertion chirurgicale du YAML avec écriture atomique et relecture de
  vérification intégrale, retour arrière en cas d'échec) et **sélection des Recipes par étape**
  (boutons radio natifs, zéro JavaScript — D3 ; versions du bundle de défaut, pré-cochage sur le
  défaut global, option « aucun » sans défaut global ; anomalies d'agencement du stock affichées
  telles quelles) — validation (motifs D42 + présence réelle au stock) avant tout effet de bord.
- **Publication de Recipes** : route dédiée `POST /usine/publication` (§9.2/D46 ; champs
  `projet` comme contexte, `bundle`, `libelle`, fichiers `recipe.yaml`/`sub_recipes`/
  `specifications`, repli `contenu`) — **sans formulaire dans l'interface navigateur pour
  l'instant** (limite connue 0.2.0, actée par D47/ADR-047 et la spécification rév. 0.24,
  cf. §9.2).

Nouvelle dépendance : `temporalio` (client/worker). Le serveur Temporal de recette est un
docker-compose dédié (§7.5) ; aucun jalon filesystem ne l'exige (C1).

## 3. Arborescences filesystem

### 3.1 Racine d'un projet géré (§9.1, D33/D34, amendé D45/D46)

Arbre fixé par la spécification (révision 0.25) : racine **close** réduite à `states/`,
`project.yaml` et `.orchestrator/`. Depuis **D45/ADR-045**, les douze dossiers de positions sont
regroupés sous `states/` ; depuis **D46/ADR-046**, le dossier `recipes/` n'appartient plus à
l'arbre projet (stock atelier unique, §9.1). Le dossier parent hébergeant les racines n'est
**jamais parcouru** (D33) : l'usine ne connaît les projets que par son registre de configuration
(§5.1).

```text
<racine-projet>/
├── states/                      # les douze positions du workflow (§3.1, D45/ADR-045)
│   ├── backlog/  ready/  analysis/  specifications/  architecture/  development/
│   ├── test/  correction/  delivery/  blocked/  completed/  cancelled/
├── project.yaml                 # manifeste (contrat V1 repris tel quel, D34)
└── .orchestrator/               # espace machine (jetable, hors contrat §9.4)
```

Accès aux positions : uniquement par `chemin_position(racine, position)`
(`<racine>/states/<position>`, ADR-045) — aucun chemin de position codé en dur. Tout élément
supplémentaire à la racine est signalé par le scanner (constat `element-inattendu:<nom>`),
jamais supprimé (§11). Le squelette créé à l'administration (`features/squelette.py`) crée
`states/` et ses douze dossiers, `.orchestrator/intents/pending/` et `project.yaml` (création
exclusive, write-once).

Espace machine `.orchestrator/` (jetable, hors contrat §9.4 — doctrine D37 « état machine ») :

```text
<racine-projet>/.orchestrator/
├── intents/
│   ├── pending/<intent-id>.json     intention émise par le scanner, non consommée
│   ├── consumed/<intent-id>.json    intention validée puis traitée (forensique, pas de purge auto)
│   └── rejected/<intent-id>.json    intention rejetée à la validation au lancement (D40)
├── journal/events.jsonl             journal append-only du projet (§12, 11 catégories)
├── runs/<run-id>.json               suivi technique des exécutions en cours (§8.5, D43)
├── scanner/curseur.json             curseur de journal (D40) — cache recalculable
└── locks/                           verrous flock : scanner.lock (par projet, D40),
                                     projet.lock (mouvements et modifications concurrentes)
```

Le journal V1 (`projects/<id>/.orchestrator/history/events.jsonl`) reste le sien pour d'éventuels
projets V1 : la V2 écrit son propre journal dans sa racine ; aucun partage de fichier entre V1
et V2.

### 3.2 Côté fabrique (dépôt `software-factory/`)

- `configuration/application.yaml` — sections `storage` (`projects_root`, `recipes_root`),
  `server`, `logging` (`level`, `root`) et section V2 `factory:` (registre de projets, graphe,
  Recipes, bornes — §5) ; clés inconnues refusées à tous les étages (doctrine D7, `extra="forbid"`).
- `recipes/` — **stock atelier unique** de Recipes (D46/ADR-046) : `storage.recipes_root`, défaut
  `recipes/` à la racine du dépôt, **versionné dans git** (politique consignée au `.gitignore`) ;
  partagé par tous les projets (§9.1).
- `logs/config-changes.jsonl` — journal global des changements de configuration de la fabrique
  (`logging.root`, défaut `logs/`) : y sont consignées en 0.2.0 les **publications de Recipes**
  (D46) — append-only, `flush` + `fsync`.

## 4. Modèle de domaine et contrats de données

### 4.1 Entité fonctionnalité (E10.1)

La position métier **est dérivée du chemin physique** (§9.2) : aucune colonne d'état nulle part
(contrat clos D17/D23). L'entité `Feature` combine : nom de dossier (identifiant, §4.1), position
dérivée (étape ou `blocked`/`cancelled`/…), contenu de `feature.yaml`, et les verdicts recalculés
(admission §4.2, validité de nom D28) — jamais stockés (doctrine du calculé-non-stocké, D27).
Depuis D45, la position est lue dans `states/<position>/` (`localiser` / `chemin_position`).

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
L'édition du nom et de la description via l'interface (`modifier_projet`) passe par le même
contrôle pydantic et une écriture atomique (temporaire + `fsync` + `replace`) ; une description
vide efface le champ ; sans changement effectif, aucune écriture n'est émise.

### 4.4 Noms de dossiers (§4.1, D28)

Validité en **liste blanche de caractères** (lettres latines accentuées, chiffres, espaces,
tirets, soulignés) ; interdits : contrôles, barre oblique, point en toute position, bordures,
vide après suppression des espaces, noms réservés OS. La borne de 100 s'applique en
**points de code de la forme NFC** (`len(nfc(name)) ≤ 100`) — aucune traduction en octets n'est
imposée (limite filesystem = limite OS, documentée). Comparaisons d'unicité : NFC + repli
déterministe de casse ; ordre d'élection (§5.2) : points de code de la forme physique (D28).

## 5. Configuration

### 5.1 Registre de projets et surcharges (→ D44)

La V2 connaît ses projets **par registre**, pas par parcours du dossier parent (D33) : section
`factory.projets` de `configuration/application.yaml`, clé = identifiant slug du projet, valeur =
racine (`root`, absolue ou relative au dépôt — ancrée sur `REPO_ROOT` comme `storage:` en V1) et
`surcharges` éventuelles (`SurchargesProjet`). *Note de dénomination* : le code et le fichier
livré utilisent la clé française `projets` (`FactorySettings.projets`) ; ADR-044 et D44 la
désignent `factory.projects` — écart de rédaction à réconcilier (le renommage de la clé ou des
documents est un arbitrage propriétaire). L'interface d'administration (E10.10) édite ce
registre (création, modification, retrait/suppression — §2.2) par édition chirurgicale du YAML
avec écriture atomique et relecture de vérification intégrale ; aucune création de fichier à la
racine d'un projet géré (l'arbre §9.1 reste clos — un fichier supplémentaire y serait signalé
par le contrôle d'intégrité §11).

Les surcharges par projet (`surcharges`) couvrent les paramètres configurables du §3.4 : étapes
activées (`enabled_steps`), transitions autorisées (`transitions`), Recipes par étape (`recipes`),
validation (`validation`), bornes d'exécution (`max_duration_s`, `grace_period_s`). Une propriété
non surchargée hérite de la configuration globale (dynamique, §3.4) ; `enabled_steps` et
`transitions` se remplacent entièrement, `recipes` et `validation` fusionnent clé par clé.

**Point ouvert O2** : le §3.4 liste « Règles de reprise » parmi les paramètres configurables,
tandis que le §8.4 (D19) fixe une table normative. Lecture retenue : la table du §8.4 est implémentée
en invariant code ; aucune surcharge projet n'est exposée pour la reprise. Si le propriétaire veut
une surface de configuration réelle ici, elle passera par un cycle Dxx (D36 pt 8).

### 5.2 Graphe des transitions dans la configuration (→ D44, solde §3.6)

Représentation : liste close d'arcs `[from, to]` sur les nœuds du catalogue (§3.1), plus la liste
des étapes activées. `completed`, `blocked` et `cancelled` sont des nœuds **structurels** gérés par
le code (jamais dans la configuration). Le **graphe effectif** d'un projet se dérive : sous-graphe
induit par les étapes activées, voisines reliées directement quand une étape intermédiaire est
désactivée (compression des désactivations consécutives, §3.6) ; `blocked` hors chaîne. Les sept
interdictions du §3.6 sont des **invariants code** : la validation de configuration rejette tout arc
interdit (défense en profondeur — une config invalide bloque le démarrage, doctrine D7). L'arc
`backlog → ready` est structurel (décision humaine explicite, D14, hors graphe configurable).

**Invariants d'un graphe exécutable (D48/ADR-048 — spécification rév. 0.25)** : la validation
ne s'arrête pas aux arcs interdits — le **graphe effectif** (compression des étapes désactivées
comprise) doit être exécutable. Niveau arc (`motifs_validation_arcs`) : aucun arc sortant de
`delivery` (seul `delivery → completed` existe, structurel, D17) ; tout arc vers une étape
antérieure est refusé **sauf `correction → test`** (seul cycle exécutable : la boucle
`test ↔ correction`, §3.3) — le retour vers une étape antérieure passe par la porte humaine
(`blocked` → reprise autorisée, §8.4). Niveau graphe (`motifs_graphe_inexecutable`) : `delivery`
obligatoirement activée (**G1**, couvre « toutes les étapes désactivées ») ; `ready` a exactement
un successeur effectif (**G2**, contrôle auparavant tardif à l'élection) ; toute étape activée
hors `test` et `delivery` a exactement un successeur effectif — ni impasse ni ambiguïté (**G3**) ;
branche `test` cohérente — succès vers `delivery`, `correction` activée ⇔ `test` activée,
`test → correction` et `correction → test` effectifs, sans `correction` un échec de `test` est
routé vers `blocked` (§8.4) (**G4**) ; toute étape activée atteignable depuis `ready` (**G5**).
Validation **au chargement** (`FactorySettings`, doctrine D7) sur le workflow résolu — défauts
globaux puis chaque projet (global + surcharges), le motif nommant le niveau fautif. À
l'exécution, `validate_step` dérive le successeur de succès de `test` du graphe effectif
(`successeur_de_succes` — plus de `delivery` codé en dur, P1-02) ; en défense en profondeur, un
succès sans successeur effectif route vers `blocked` + attente durable (`FeatureWorkflow`) au lieu
d'une `ApplicationError` non rejouable qui immobilisait la fonctionnalité dans une étape active.

**Règle de routage de `test` (D49/ADR-049 — spécification rév. 0.26)** : le verdict déterministe
de `validate_step` distingue « test concluant » (Recipe conclue, livrable présent, exigences
gelées disponibles, puis critères déterministes satisfaits — §7.1/D30) et « correction
nécessaire » (tout autre résultat). La fonction pure `prochaine_etape(etape, valide, graphe)`
(`features/graph.py`) est la seule implémentation : succès → `delivery` sans cible (ancre humaine
D17) ou unique successeur effectif hors `correction` (`test → delivery` par défaut, jamais codé
en dur) ; échec en `test` → `correction` si l'arc effectif existe, sinon `blocked`
(§8.4) ; échec hors `test` → `blocked` (§8.4) ; succès sans successeur unique → `blocked`
(défense en profondeur). Les portes humaines (`humain`/`mixte`) s'appliquent après le contrôle
automatique et ne changent pas la cible. Le réordonnancement du catalogue n'est pas un graphe
valide : il est refusé au chargement (option A de D48).

### 5.3 Schéma de la configuration (esquisse)

```yaml
storage:                              # V1 + extension V2 (D46)
  projects_root: projects
  recipes_root: recipes               # stock atelier de Recipes (D46) — ancré sur le dépôt
logging:
  level: INFO
  root: logs                          # journal global : config-changes.jsonl (D46)
factory:                              # V2 — clés inconnues refusées (D7)
  scan_interval_s: 60                 # D26 : plancher 5, globale, statique
  temporal:                           # C1/D39 — serveur de recette local
    address: "localhost:7233"
    namespace: default
    task_queue: software-factory      # effective : lanceur ET worker (D39 pt 3)
  execution:                          # C5/D43 — bornes calées sur G2
    moteur: factice                   # « factice » (Tier 1, défaut) | « goose » (Tier 3)
    max_duration_s: 7200              # borne de durée par lancement (erreur technique au-delà)
    grace_period_s: 60                # délai SIGTERM → SIGKILL (escalade §8.5)
    max_concurrent_workflows: 4       # plafond appliqué côté lanceur (§12)
  workflow:                           # §3.4 — défauts globaux, surchargeables par projet
    enabled_steps: [analysis, specifications, architecture, development, test, correction, delivery]
                                      # défaut : les sept étapes d'exécution activées ; `backlog` et
                                      # `ready` sont des positions d'entrée structurelles (hors activation)
    transitions: [[ready, analysis], …]   # arcs autorisés (défaut = parcours nominal + branches §3.2/§3.3)
    recipes: {analysis: "010-analysis@v1", …}   # stock atelier D46 : <bundle>@<libellé> (D42)
    validation:                       # §7/D30/D51 — modes et checklists structurées
      analysis: {mode: humain}        # squelette par défaut (contrôles + appréciations)
      development: {mode: automatique}
      test:                           # exemple de surcharge (bloc pris en entier, D51)
        controles: [livrable_present, exigences_gelees_lisibles]
        appreciations: ["suite verte au regard des exigences gelées"]
  projets:                            # registre D44 (clé française, cf. §5.1) + surcharges
    portail-co:
      root: projects/portail-co       # absolu, ou relatif ancré sur la racine du dépôt (D33)
      surcharges: {recipes: {test: "050-test@v1"}}   # sous-ensemble de workflow/execution, optionnel
```

### 5.4 Journalisation des modifications (§3.5, D15/D16)

Chaque modification est consignée sans identité d'acteur (date UTC, nature, différence
avant/après). État livré en 0.2.0 :

- **Publications de Recipes** → journal global `logs/config-changes.jsonl` (D46,
  `consigner_changement_global` : horodatage, nature, bundle, libellé, empreinte, fichiers,
  validation).
- **Modifications d'un projet** via `/usine/<slug>/modifier` (nom, description, surcharges
  `recipes`) → journal du projet concerné, catégorie « Modifications de configuration » (D16).
- **Registre de projets, intervalle de scan et suppression** → journal global
  `logs/config-changes.jsonl` (D44 pt 8/D46, `consigner_changement_global` : horodatage UTC,
  nature, valeurs avant/après, sans identité d'acteur — D16) : création de projet
  (`creation de projet`, avec surcharges Recipes), modification des surcharges
  (`modification de projet`), intervalle de scan (`modification de configuration`) et
  suppression (`suppression de projet`, consignée **avant** toute suppression physique —
  sans trace au journal, pas de `rmtree` ; refus préalable si des workflows Temporal sont
  encore ouverts pour le projet).
- **Concurrence et atomicité** : chaque édition de `configuration/application.yaml`
  (registre, intervalle, paire retrait + insertion du modifier) s'exécute sous **verrou
  fichier** `flock` (verrou système dérivé du chemin résolu, hors dépôt, mode 0600,
  `O_NOFOLLOW`, attente bornée à 5 s) avec écriture atomique (`mkstemp` + `fsync` +
  `os.replace`), relecture de vérification intégrale et retour arrière atomique en cas
  d'échec ; un échec de journalisation est signalé par bandeau honnête, jamais silencieux.

Application automatique et immédiate (D20) ; seule la dernière configuration effective s'applique
à la fin de la Recipe en cours (§3.5) — mécanisme : relecture du graphe effectif aux bornes
d'étape (§7.2).

## 6. Scanner — ticks, intentions, validation au lancement (→ D40)

### 6.1 Cadencement et sérialisation des ticks (solde §14 pt 7)

- **Boucle unique** dans l'application fabrique : `asyncio`, sommeille de la valeur courante de
  `scan_interval_s` **relue à chaque cycle** (changement pris au tick suivant, D26) ; pas de jitter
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

1. inventaire de la racine — éléments attendus §9.1/§11 (`states/`, `project.yaml`,
   `.orchestrator/` seulement : depuis D45/D46, ni dossiers de position ni `recipes/` à la
   racine) ; élément inattendu signalé (`element-inattendu:<nom>`), jamais supprimé ;
2. listing des dossiers `states/<position>/` → fonctionnalités (validité de nom, jumeaux
   §4.1/D28) ; un répertoire de position lié par lien symbolique est refusé, jamais suivi
   (`lien-symbolique:<position>`) ; **index global nom → positions** en fin de passe 2
   (D60/ADR-060 — un nom présent dans plusieurs positions est une collision d'identité) ;
3. recalcul d'admission des dossiers en `ready` (§4.2 — contrat §9.4, clés inconnues = refus D7) ;
4. cohérence position/graphe : déplacements manuels hors arcs (§11.1), étape désactivée occupée →
   intention `blocked` (D21, après terminaison normale d'une Recipe en cours) ; un déplacement
   manuel constaté pour une fonctionnalité dont une exécution Goose est ouverte (D61/ADR-061 —
   état dérivé du journal) n'est pas réparé : le constat mentionne « réparation différée :
   exécution Goose en cours (§8.5) » et aucune intention `remise_en_place` n'est émise ;
5. détection des suppressions (§11.2 — après investigation §11.1) ;
6. détection des reprises autorisées (§8.4 — événements « Reprises »/« Décisions humaines » du
   journal non soldés, via curseur incrémental) ; aucune intention `reprise_bloquee` n'est émise
   si l'étape pré-blocage est désactivée dans le workflow résolu : un constat persistant
   `reprise-etape-desactivee:<nom>` (catégorie « Refus et motifs ») porte le motif et se résout
   à la réactivation de l'étape (D55/ADR-055) ;
7. élection : dossier admis de `ready`, ordre alphabétique des points de code (§5.2), **si et
   seulement si** aucune autre fonctionnalité du projet n'occupe une étape d'exécution (§5.1 —
   dérivé du filesystem, aucune lecture d'état Temporal) et si le nom n'est pas en collision
   d'identité (D60).

**Collision d'identité et réparation différée (D60/ADR-060, D61/ADR-061)** : l'index global
nom → positions alimente le constat persistant `collision-identite:<nom>` (catégorie « Refus et
motifs », préfixe ajouté à `_PREFIXES_REFUS`) ; tant qu'il est ouvert, aucune intention n'est
émise pour ce nom (wrapper `emettre_intention` du balayage, élection exclue) et aucun mouvement
ni suppression n'est décidé automatiquement. L'état « exécution ouverte » est fourni par
`fonctionnalites_en_execution` (`journal/ecrivain.py` — événement « Démarrage et fin des
exécutions » de démarrage sans fin, D24/D25 ; aucune lecture d'état Temporal, D12).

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
  pas deux intentions pending pour le même couple (projet, fonctionnalité). Kinds émis par le
  scanner : `election`, `reprise_bloquee`, `desactivation_etape`, `remise_en_place`,
  `reconstruction`. **`retour_backlog`** appartient à l'ensemble clos C4 (décision humaine,
  §4.2/D14) mais **n'est jamais émis par le scanner** : l'interface exécute le retour en backlog
  en mouvement direct journalisé (`revenir_en_backlog` — journal d'abord, D24) ; le lanceur
  conserve un traitement défensif de ce kind (revérification de position et de verdict D27).
- **Consommation** : le lanceur côté worker Temporal (seul lanceur, D12) consomme sous verrou
  projet : validation puis **rename atomique** `pending/ → consumed/` (ou `rejected/`).
- **Validation au lancement** (solde §14 pt 7 — mitigation TOCTOU) : l'intention est un indice,
  pas un ordre ; l'autorité est le filesystem au moment de la consommation. Le lanceur revérifie :
  (a) le dossier existe toujours à la position constatée, et son identité est non ambiguë —
  `localiser_unique` refuse un nom en collision (`FonctionnaliteAmbigueError`, motif du rejet,
  D60) ; (b) `feature.yaml` se parse et respecte les invariants (§9.4) ; (c) aucune configuration
  ne rend la cible interdite (graphe effectif,
  étapes activées — décision prise à la consommation, §3.5) ; (d) pas de workflow ouvert concurrent
  pour l'identifiant de la fonctionnalité (exactement-fois, D12) ; (e) pour l'élection : projet non
  à l'arrêt global (§5.3 — dérivé filesystem) et séquentialité §5.1 toujours vraie. Échec →
  intention en `rejected/`, rejet tracé aux journaux (catégorie « Erreurs techniques et
  fonctionnelles », nature « intention périmée » — simple trace technique, pas une erreur de
  traitement) ; le scanner redétectera la condition au tick suivant si elle persiste.
- **Curseur de journal** : offset incrémental par projet dans `.orchestrator/scanner/curseur.json`
  — cache recalculable (rejeu depuis le début), jamais une vérité concurrente (§11.2).
- **Protocole durable de démarrage (D57/ADR-057)** : l'intention d'élection `pending` est le
  journal de bord du lancement (`deplacer_fonctionnalite` puis `demarrer`, rename `consumed/` en
  dernier). `ResultatConsommation` porte un statut `differe` : une exception technique de
  `demarrer` (Temporal indisponible, timeout, erreur réseau) laisse l'intention `pending`, sans
  rename ni trace « intention périmée », réessayée au cycle suivant. À la consommation suivante,
  `_valider_toctou` reconnaît une **reprise de lancement** (`ELECTION` `from: ready` dont le
  dossier est déjà dans une étape d'exécution) : l'étape doit être active dans la configuration
  effective (sinon rejet « lancement périmé (§3.5/D21) »), aucun autre occupant ni arrêt global
  (`_occupation_racine(ignorer=nom)`, sinon `differe` silencieux), mouvement non rejoué, seul
  `demarrer` est retenté ; `WorkflowAlreadyStartedError` (`demarrer` → `None`) solde l'intention
  en `consomme` (exactement-fois natif, D12/D39). `_election_en_reprise` laisse passer la reprise
  dans `boucle_lancement` malgré séquence §5.1 et plafond (sans incrémenter `ouverts`). Pour
  `reprise_bloquee`/`desactivation_etape`, une exception de `signaler` → `differe` ; `signaler`
  ne renvoie `False` que sur `RPCStatusCode.NOT_FOUND`.
- **Identité non ambiguë (D60/ADR-060)** : `positions_du_nom` et `localiser_unique`
  (`features/mouvements.py`) — `localiser_unique` lève `FonctionnaliteAmbigueError` (sous-classe
  de `MouvementRefuseError`) dès que le nom occupe plusieurs positions, sans jamais choisir de
  copie ; `deplacer_vers` refuse l'ambiguïté (le contrôle « destination déjà occupée » garde son
  message prioritaire) ; `deplacer_fonctionnalite` refuse **avant toute trace** (D24) ;
  `remise_en_place` et `revenir_en_backlog` passent par `localiser_unique` ; toute intention
  `pending` visant un nom en collision est rejetée avec un motif explicite ; les routes web
  (approbation/refus, reprise, annulation avant tout signal, retour en `backlog` avant journal,
  vers-ready) refusent l'action avec un message explicite.
- **Réparation différée pendant une exécution (D61/ADR-061)** : `_valider_toctou` répond
  `differe` (D57) pour une intention `remise_en_place` dont la fonctionnalité a une exécution
  ouverte — l'intention reste `pending`, réessayée au cycle suivant ; `_dispatch` intercepte
  `ExecutionEnCoursError` et répond `differe` ; `remise_en_place` (`workflows/integrite.py`)
  refuse **avant toute trace** par `ExecutionEnCoursError` ; l'activité
  `restore_misplaced_folder` traduit ce refus en `ApplicationError` **rejouable** (borne sûre
  attendue, §8.5), contrairement aux refus légitimes non rejouables.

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
- **Point ouvert O1 — soldé en E10.5** (sonde du 22 décembre 2026 sur le serveur de dev C1) :
  Temporal accepte les espaces et les accents dans les identifiants (`demo::Mon Projet Café`
  accepté tel quel). Le schéma nominal s'applique sans transformation ; le repli déterministe
  défini par D39 (`<slug-projet>::<sha256-du-nom-NFC-en-premiers-32-hex>`, correspondance
  consignée aux journaux) reste défini mais inutilisé en l'état du comportement serveur.
- **File de tâches** : `factory.temporal.task_queue` (défaut `software-factory`) — **effective**
  depuis D46 : le lanceur et le worker la lisent dans la configuration (D39 pt 3 préservé en
  production) ; les tests d'intégration isolent leur simulation sur une file propre
  (`software-factory-it-*`). La séquentialité par projet (§5.1) est structurelle (règle d'élection
  filesystem §6.2.7 + garde au lancement), pas portée par les files.
- **Portes humaines identifiées par étape et par run** (D52/ADR-052, §7.3) : la porte ouverte
  porte un identifiant `id = "<étape>#<run_id>"` (run de la Recipe dont le résultat a été validé)
  et un modèle gelé `PorteHumaine` (`id`, `etape`, `run_id`, `mode`), exposé aux interfaces par la
  query Temporal `porte_humaine` (méthode `porte_humaine` du lanceur, best effort → `None`). Les
  signaux `approbation` et `refus` portent `gate_id` et ne sont consommés que s'il égale la porte
  ouverte ; toute décision orpheline (sans `gate_id`, porte close/ancienne, doublon, arrivée hors
  porte) est sans effet et consignée rejetée (`journal_write`, catégorie Décisions humaines,
  `motif` = porte absente ou obsolète). Les ordres globaux — `annulation`, `arret`,
  `desactivation` — restent non liés à une porte (`reprise` reste portée par son `intent_id`).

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
- **Routage de `test`** (D49/ADR-049, §3.3) : `prochaine_etape(etape, valide, graphe)` décide
  seule — test concluant (verdict déterministe) → unique successeur effectif hors `correction`
  (`test → delivery` par défaut) ; test non concluant → `correction` si l'arc effectif existe,
  sinon `blocked` (§8.4) ; les portes humaines n'influent pas sur la cible.
- **Contexte de validation épinglé** (D50/ADR-050, §7.1) : `run_recipe` résout une seule fois
  un `ContexteValidation` immuable (référence, empreinte best effort, mode, contrôles et
  appréciations épinglés et source, livrable attendu, exigences gelées) et le retourne au
  workflow qui le transmet verbatim à `validate_step` ; le verdict utilise ce contexte même si
  la configuration change pendant la Recipe, la nouvelle configuration s'appliquant à l'étape
  suivante (seul le graphe de routage est relu à la borne, D20).
- **Critères structurés et verdicts** (D51/ADR-051, §7.1) : deux natures formalisées — contrôles
  déterministes du catalogue fermé (`features/controles.py` : `livrable_present`,
  `exigences_gelees_lisibles`, évalués sur faits observables avec preuve ou motif) et
  dimensions d'appréciation au verdict toujours `requires_human` ; `VerdictCritere` par critère
  (`passed`/`failed`/`not_applicable`/`requires_human`) ; le plancher §3.1 (Recipe + marqueur
  livrable) conditionne le verdict global sans rendre aucun critère satisfait ; configuration
  `controles` + `appreciations` (clé `criteres` refusée ; bloc configuré pris en entier ;
  appréciations incompatibles avec le mode automatique refusées au chargement) ; dimensions du
  squelette retenues pour les seuls modes humain/mixte ; verdicts journalisés (`criteres`,
  `controles_en_echec`, `motif_echec`) et affichés à la porte humaine de l'écran projet.
- **Portes humaines identifiées par étape et par run** (D52/ADR-052, §7.3) : la porte est posée
  après un verdict déterministe valide en modes `humain`/`mixte` et porte
  `id = "<étape>#<run_id>"` ; elle est fermée dès la décision consommée, avant tout mouvement, et
  remise à `None` au blocage ou à l'annulation ; les signaux `approbation` / `refus` portent
  `gate_id` — une décision orpheline (sans `gate_id`, porte close/ancienne, doublon) est sans
  effet et consignée rejetée ; `annulation` interrompt l'attente de porte sans `gate_id` ;
  l'écran projet n'affiche approbation/refus que si la porte est ouverte.
- **Arrêt effectif** (D53/ADR-053, §8.5) : `run_recipe` est lancé par `workflow.start_activity`
  (`heartbeat_timeout` 10 s, `cancellation_type = WAIT_CANCELLATION_COMPLETED`) et attendu par
  `wait_condition` (fin de l'activité **ou** signal `arret`) ; le signal `arret` est consommé
  **une seule fois**, l'activité est annulée — elle escalade réellement le groupe de processus et
  confirme la terminaison avant de propager l'annulation — puis l'étape est rejouée exactement
  une fois (jamais de boucle) ; un signal arrivé avec la fin de la Recipe rejoue sans annulation.
- **Reprise d'une étape désactivée** (D55/ADR-055, §3.6/D21) : la garde « la position pré-blocage
  doit figurer dans le graphe effectif » est vérifiée **à la consommation de l'autorisation**
  (le lanceur rejette l'intention `reprise_bloquee` avec un motif clair — aucun signal, aucun
  démarrage, aucun événement « Reprises », autorisation non soldée : la reprise redevient
  possible dès la réactivation, sans sortie automatique) puis **revérifiée juste avant le
  mouvement** (primitive sous verrou, activité `move_folder` → `ApplicationError` typée
  `reprise_etape_desactivee`, workflow). `FeatureWorkflow` couvre les deux chemins —
  redémarrage depuis `blocked` (phase 1) et reprise signalée d'un workflow ouvert
  (`_tenter_reprise` / `_attendre_reprise`) : un refus laisse le dossier en `blocked`, consigne
  le motif dans « Refus et motifs » (`nature: reprise_refusee`, `etape_pre_blocage`) et reprend
  l'attente ou l'annulation ; la route de reprise refuse sans consigner d'autorisation et la
  carte bloquée affiche l'étape pré-blocage et la raison.
- **Désactivation d'une étape — notification relue à la fin de la Recipe** (D56/ADR-056,
  §3.5/D20/D21) : le signal `desactivation` n'est pas une décision irréversible ; la
  configuration effective est relue à la fin de la Recipe (instantané `etapes_activees` du
  résultat, seule la dernière configuration effective compte). Étape réactivée pendant la
  Recipe → intention périmée ignorée, trace « intention périmée » (« Erreurs techniques et
  fonctionnelles ») et poursuite selon le graphe courant ; étape toujours désactivée →
  traitement D21 inchangé (`blocked` après la Recipe, attente durable, reprise D55).
- **Commandes humaines durables** (D58/ADR-058, §7.3/D24) : approbation et refus sont consignés
  **d'abord** au journal sous un `decision_id` (uuid4) avec `livraison: en_attente`, dans la
  catégorie §12 inchangée (approbation `DECISIONS_HUMAINES`, refus `REFUS_ET_MOTIFS` avec motif
  et observations, D16) ; un échec d'écriture refuse l'action sans signal. Le signal porte
  `gate_id` + `decision_id` (+ `motif` pour un refus) ; l'issue est consignée en accusé (même
  catégorie, même `decision_id`) : `livree`, `non_livree` (aucun workflow ouvert — définitif),
  `en_attente` (Temporal injoignable ou accusé non consignable). `FeatureWorkflow` ignore
  silencieusement un `decision_id` déjà reçu (`_decisions_vues`) et reprend le `decision_id`
  dans les traces de rejet. `workflows/commandes.py` (consignation, accusé, payload,
  `commandes_en_attente` par replay du journal — jamais stocké —, `livrer_commande`,
  `reconcilier_commandes`) ; `boucle_lancement` réconcilie avant les intentions à chaque cycle.
  L'interface n'annonce un succès que si la trace durable et l'accusé sont acquis ; la reprise
  garde `autorisation: deblocage` avec un `decision_id`.
- **Annulation dès la fin normale de la Recipe** (D59/ADR-059, §4.5/D22) : helper
  `_annuler_si_demande` (mouvement direct vers `cancelled`, lève l'arrêt global §4.5) appelé au
  début du tour de boucle, **immédiatement après le retour de `run_recipe`** — avant la
  désactivation D56, la validation, le routage, l'ouverture d'une porte et tout mouvement
  intermédiaire — et après `validate_step` avant tout routage ou porte ; `_tenter_reprise`
  refuse une reprise si une annulation est demandée (départ direct en `cancelled` depuis
  `blocked`) ; la Recipe en cours va toujours à son terme.

### 7.3 Activités prédéfinies (§13 — propriétaire du cycle de vie)

Catalogue clos d'activités (`workflows/activites.py` — identifiants d'activités entre
parenthèses) :

| Activité | Rôle | Garde-fous |
|---|---|---|
| `journal_write` | écriture JSONL (catégories critiques synchrones + fsync) | événement avant mouvement, jamais l'inverse (§12/D24) |
| `move_folder` | primitive de mouvement détenue exclusivement par la SF (§9.3) : verrou projet, `rename` atomique, identité non ambiguë (`localiser_unique`, D60) | écriture préalable de `position_pre_blocage` avant tout mouvement vers `blocked` (D21) ; sortie de `blocked` refusée si l'étape pré-blocage est désactivée (D55 : `etapes_activees` relues à la borne, refus avant toute trace → `ApplicationError(type="reprise_etape_desactivee", non_retryable=True)`) ; journal d'abord |
| `run_recipe` | cycle de vie complet d'un lancement via `executors/` (D43) : résolution de la référence (D46), **résolution du `ContexteValidation` épinglé (D50)** et retour dans le résultat d'activité, événements critiques début/fin, `runs/<run-id>.json`, **annulation d'activité par heartbeat (D53)**, garde de réconciliation mémoïsée (D54), **relecture de la configuration effective en fin de Recipe (D56 : `etapes_activees` dans le résultat)** | référence résolue et empreinte revérifiée au lancement (D29) ; empreinte du contexte en meilleur effort (D50) ; garde `assurer_reconcilie` avant toute exécution (D54, blocage → `ApplicationError` rejouable) ; cœur synchrone en thread + heartbeat 0,5 s, escalade d'arrêt réelle et confirmation avant propagation (D53, issue `forcée`) ; configuration relue à la fin de la Recipe, contexte épinglé inchangé (D56) ; bornes C5 épinglées à la source du lanceur |
| `validate_step` | contrôles déterministes du **catalogue fermé** (D51 : `livrable_present`, `exigences_gelees_lisibles`) + appréciations `requires_human`, évalués critère par critère avec le **contexte épinglé D50** (5ᵉ paramètre obligatoire) | jamais délégués à Goose (« celui qui exécute ne juge pas son résultat ») ; plancher §3.1 distinct des critères ; contrôle inconnu/exception → `failed` motivé ; `not_applicable` non bloquant ; contexte absent/invalide/d'une autre étape → `ApplicationError` non rejouable ; routage par `prochaine_etape` (D49) |
| `restore_misplaced_folder` | remise en place tracée (§11.1) | identité établie sinon abstention ; refus `ExecutionEnCoursError` pendant une exécution ouverte → `ApplicationError` rejouable (D61) |
| `reconstruct_feature` | reconstruction du squelette depuis le journal (§11.2/D24) | aucune invention de contenu ; régime non-électible avant gel complété |

Aucune opération Git n'est assignée par le cadrage courant (§13, conditionnel prospectif D32) :
l'activité correspondante n'existe pas.

**Livrable E10.8 (23 décembre 2026)** — squelette des critères de validation §7.1 : module
`features/criteres.py` (structure uniforme des sept types — livrable attendu §3.1, contrôles
déterministes applicables, dimensions d'appréciation selon les modes §7.2, rattachement aux
exigences gelées pour `test`/`delivery` §4.3) ; contenu de checklist configurable
(`ReglesValidation.criteres`, résolu clé par clé dans `resoudre_workflow` §3.4/D44 pt 9 — absent
→ le squelette s'applique, jamais complété silencieusement). `validate_step` consomme le
squelette : plancher marqueur livrable + contrôle des exigences gelées pour les types concernés
(absentes → échec fonctionnel §8.1, routage §8.4 existant — aucun chemin neuf) ; checklist
effective consignée au journal (`criteres_appliques`, `motif_echec` — visibilité interface
E10.10). Deux étages distincts (§7.1) : les critères d'acceptation gelés (`feature.yaml`, §4.3/D41)
ne sont jamais remplacés par la checklist de validation, et inversement.

**Livre de critères assaini (27 décembre 2026 — D51/ADR-051, audit P1-04)** : le squelette et la
configuration sont structurés en deux natures — `controles` (identifiants du catalogue fermé
`features/controles.py`, évalués sur faits observables avec **preuve** ou **motif**) et
`appreciations` (libellés, verdict **toujours** `requires_human`). `validate_step` évalue chaque
critère (`VerdictCritere` : `passed`/`failed`/`not_applicable`/`requires_human`) ; le plancher
§3.1 conditionne le verdict global sans rendre aucun critère satisfait ; `deterministe_valide`
exige plancher tenu, aucun contrôle en échec et aucune appréciation en mode automatique.
Configuration : `controles` + `appreciations` remplacent `criteres` (clé refusée avec message) ;
bloc configuré pris en entier (champ omis = liste vide) ; validations au chargement (ids connus et
applicables, doublons, libellés vides, checklist vide, appréciations en mode automatique) ;
dimensions du squelette retenues pour les seuls modes humain/mixte. Journal : `criteres`
(verdicts structurés), `controles_en_echec`, `motif_echec` (`criteres_appliques` supprimé) ;
écran projet : verdicts de l'étape courante affichés avant la décision (statut francisé,
preuve/motif, `requires_human` mis en évidence, zéro JS). Aucun critère métier nouveau : le
catalogue initial formalise les deux contrôles existants (`livrable_present`,
`exigences_gelees_lisibles`) ; tout ajout est une décision propriétaire (moteur dédié).

**Portes humaines identifiées par étape et par run (27 décembre 2026 — D52/ADR-052, audit
P1-05)** : la porte humaine est un modèle gelé `PorteHumaine` (`id = "<étape>#<run_id>"`,
`etape`, `run_id`, `mode`) porté par `FeatureWorkflow` après un verdict déterministe valide,
uniquement en modes `humain` et `mixte` ; consommée, elle est fermée avant tout mouvement et
systématiquement remise à `None` au blocage et à l'annulation. Le lanceur expose
`porte_humaine(slug, nom)` (query Temporal `porte_humaine`, `None` best effort hors porte) ; les
routes `POST approbation` / `refus` vérifient la porte et le `gate_id` soumis avant d'émettre le
signal (aucune porte, porte d'une autre étape ou `gate_id` divergent → refus sans signal ni
consignation) et consignent la décision avec `gate_id`, `etape` et `run_id` (`DECISIONS_HUMAINES` ;
`REFUS_ET_MOTIFS` pour un refus). Toute décision orpheline reçue par le workflow est sans effet
et consignée rejetée (`approbation_rejetee` / `refus_rejete`, `motif`, `gate_id`,
`etape_courante`, `porte_courante`) par `journal_write` — journal d'abord (D24). L'écran projet
rend approbation/refus seulement si la porte est ouverte, avec la mention « porte ouverte —
étape · run », le champ caché `gate_id` et « Aucune porte humaine ouverte » sinon (l'arrêt
reste proposé sur les étapes d'exécution).

**Arrêt effectif d'une exécution Goose (27 décembre 2026 — D53/ADR-053, audit P0-01)** : le
signal `arret` annule l'activité `run_recipe` en cours (heartbeat 0,5 s, `heartbeat_timeout`
10 s, `WAIT_CANCELLATION_COMPLETED`). L'activité exécute son corps synchrone dans un thread et
bat le heartbeat depuis une boucle asyncio ; sur `asyncio.CancelledError` elle appelle
`executeur.arreter(handle)`, attend la confirmation de terminaison (thread terminé, journal de fin
forcée avec crans) puis propage l'annulation — la course « annulation avant publication du handle »
est rattrapée par le drapeau partagé `arret_demande` relu sous verrou après `lancer`. Le handle
reste dans `_en_cours` pendant toute la surveillance (`threading.Lock`) ; `arreter` est idempotent
et sans effet si le processus est déjà terminé ; `ResultatExecution.forcee` porte la terminaison
forcée ; `ExecuteurGoose` exécute l'escalade une seule fois (SIGTERM → grâce C5 → SIGKILL) et la
surveillance attend les crans avant de classer (motif « interruption par arrêt (§8.5) — … »).
Le message de la route d'arrêt est aligné sur cet effet réel.

**Réconciliation des orphelins au démarrage (27 décembre 2026 — D54/ADR-054, audit P0-02)** :
module `workflows/reconciliation.py` — `servir()` réconcilie tous les projets du registre avant
le scanner et le lanceur (rapport bloquant → `ReconciliationBloqueeError`, service non démarré) ;
l'activité `run_recipe` applique une garde mémoïsée par racine (`assurer_reconcilie`, verrou
threading, rejouée si bloquée) avant toute exécution (blocage → `ApplicationError` rejouable).
Pour chaque run sans événement de fin : lecture stricte du journal, `runs/<run-id>.json` validé
(symlink refusé), inspection `ps` (`lstart`, `LC_ALL=C`) et garde anti-réutilisation de PID
(cohérence pid/pgid + fenêtre `debut ± 120 s`) ; groupe absent → clôture sans signal ; leader
vérifié ou descendants du groupe → escalade complète et clôture `forcée` tracée ; PID réutilisé
→ aucun signal ; exécuteur sans processus → clôture ; identité non établie → blocage sûr (constat
D31 `reconciliation:<run-id>` dans la catégorie existante, run laissé ouvert, constat ignoré par
la boucle de résolution du scanner). Les métadonnées `pid`/`pgid` sont persistées immédiatement
après le `Popen` via `sur_metadonnees` (fenêtre de crash réduite).

**Reprise d'une étape désactivée (27 décembre 2026 — D55/ADR-055, audit P0-03)** : la garde du
§3.6/D21 est appliquée en quatre niveaux. (1) **Lanceur** (`workflows/lancement.py`,
`_valider_toctou`) : l'intention `reprise_bloquee` est rejetée si
`document.position_pre_blocage` n'appartient pas à `workflow_resolu.etapes_activees`
(« étape pré-blocage « X » désactivée dans la configuration effective — reprise non admise
(§3.6/D21) », fichier en `rejected/`, aucun signal ni lancement ni événement « Reprises ») ;
l'autorisation humaine (`autorisation: deblocage`) n'est pas soldée et redevient valable dès la
réactivation. (2) **Primitive** (`features/mouvements.py`) : `verifier_reprise_active(cible,
etapes_activees)` lève `RepriseEtapeDesactiveeError` (sous-classe de `MouvementRefuseError`)
sous verrou juste avant le rename ; `deplacer_fonctionnalite` applique la même garde avant toute
trace de mouvement (D24). (3) **Activité et workflow** : `move_folder` transmet
`workflow_resolu.etapes_activees` et traduit le refus en
`ApplicationError(type=TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE, non_retryable=True)` ;
`FeatureWorkflow._tenter_reprise` / `_attendre_reprise` couvrent le redémarrage depuis `blocked`
et la reprise signalée d'un workflow ouvert — refus consigné dans « Refus et motifs »
(`nature: reprise_refusee`), dossier maintenu en `blocked`, attente poursuivie ou annulation
appliquée. (4) **Scanner et interface** : passe 6 sans intention lorsqu'une autorisation vise
une étape désactivée, constat persistant `reprise-etape-desactivee:<nom>` (préfixe ajouté à
`_PREFIXES_REFUS`) résolu à la réactivation ; `POST /usine/{slug}/{nom}/reprise` refuse sans
consigner d'autorisation ; la carte d'une fonctionnalité bloquée affiche l'étape pré-blocage et
la raison du blocage (`feature.yaml`).

**Intention de désactivation relue à la fin de la Recipe (27 décembre 2026 — D56/ADR-056, audit
P0-04)** : le signal `desactivation` est une notification de changement, pas une décision
irréversible. `run_recipe` relit la configuration effective à la fin de la Recipe
(`resoudre_workflow`, §3.5/D20) et retourne `etapes_activees` dans son résultat — instantané de la
**dernière** configuration effective (désactivations, réactivations et réorganisations multiples
sont réduites à cet état ; le contexte épinglé D50 reste inchangé ; aucune activité nouvelle, le
catalogue §7.3 reste clos). Dans `FeatureWorkflow`, après la fin normale de la Recipe, si
l'étape de la position courante est active dans l'instantané : intention périmée ignorée, trace
technique « intention périmée » dans la catégorie existante « Erreurs techniques et
fonctionnelles » (`nature`, `etape`, `motif` — D24/D31) et poursuite selon le graphe courant
(validation puis arc suivant relu à la borne) ; si elle reste désactivée : traitement D21
inchangé (`MoveFolder(blocked)`, `position_pre_blocage`, attente durable, reprise D55,
annulation §4.5).

### 7.4 Structure de la tâche d'exécution (solde §6.2/D35)

Côté orchestrateur, un lancement est porté par une `ExecutionTask` (`workflows/taches.py`) :
`run_id` (uuid4), `projet`, `fonctionnalite`, `etape`, **référence de Recipe épinglée**
(`recipe_reference` — référence du mapping effectif, `<bundle>@<libellé>` D46, ou
`<bundle>@<libellé>#<sha256>` si la configuration épingle l'empreinte, D29/D42), **critères et
mode épinglés** (D30), **`contexte_validation`** (`ContexteValidation` immuable — référence,
empreinte best effort, mode, `controles` et `appreciations` épinglés et source, livrable attendu,
exigences gelées — D50/ADR-050, D51/ADR-051), `executer` (identité D38 : `factice` | `goose`), `goose_version`
(`goose --version` consigné à chaque lancement), `pid`/`pgid` (exécuteur réel), horodatages
début/fin, type de terminaison. Elle est sérialisée dans les événements critiques « Démarrage et
fin des exécutions » (§12/D25) et dans `runs/<run-id>.json` (suivi technique, D43). C'est la
structure que le §6.2 renvoyait à la conception technique ; elle ne touche pas au contrat
`feature.yaml` (liste close, D23). L'état de workflow associé aux portes humaines est un
`PorteHumaine` gelé (D52/ADR-052) : `id = "<étape>#<run_id>"`, `etape`, `run_id`, `mode`
(`humain` | `mixte`) — identité dérivée du `run_id` de la Recipe validée, donc stable au rejeu
Temporal et distincte à chaque réexécution de l'étape. Les signaux `approbation` et `refus`
portent en outre un `decision_id` (D58/ADR-058) : la décision consignée au journal puis livrée
est identifiée de bout en bout (accusé de livraison, idempotence du rejeu, traces de rejet).

L'exécuteur reçoit de `run_recipe` les paramètres : `reference`, `racine_recettes` (stock
atelier, D46 — épinglé au lancement), `borne_execution_s`, `grace_period_s`. Le faux-exécuteur
(Tier 1) ignore les clés supplémentaires — contrat §8.1 inchangé. Le callback `sur_metadonnees`
(D53/D54) est appelé par `ExecuteurGoose.lancer` immédiatement après `Popen`/`getpgid` : `pid`,
`pgid` et `goose_version` sont persistés aussitôt dans `runs/<run-id>.json` par `ecrire_suivi_run`
(écriture atomique `mkstemp` + `fsync` + `os.replace`, partagée avec la réconciliation).

### 7.5 Serveur Temporal de recette (C1)

`docker-compose.temporal.yaml` à la racine du dépôt fabrique : serveur de développement Temporal
(port 7233, namespace `default`), worker lancé par commande dédiée (`python -m
orchestrator.workflows.worker` — worker + boucle scanner + boucle lanceur dans le même processus).
Les jalons filesystem (E10.1 → E10.4) n'importent pas `temporalio` : testables sans serveur
(contrainte C1 du plan).

## 8. Moteur d'exécution Goose — cycle de vie et bornes (→ D43)

### 8.1 Contrat d'exécuteur (porte G2 et Tier 1 CI)

Contrat minimal (`executors/contrat.py`) : `lancer(reference, dossier_fonctionnalite, parametres,
sur_metadonnees=None)` → handle (callback de persistance immédiate des métadonnées §8.2 — D54) ;
`surveiller(handle)` → `ResultatExecution` (succès, ou échec classé §8.1 : erreur **technique**
vs échec **fonctionnel**, plus `forcee: bool` pour une terminaison forcée par escalade ou borne —
D53) ; `arreter(handle)` (idempotent, sans effet si processus déjà terminé — D53). Deux
implémentations :
`executors/goose.py` (réel — `goose run --recipe <chemin-absolu>`, mode vérifié CLI 1.57.0,
D37/D38) et `executors/factice.py` (déterministe, fixtures dorées in-tree — CI Tier 1, D38 ;
écrit un livrable marqueur ou retourne un échec classé selon `parametres["echec"]`). **Le spike
G2 a validé le contrat sur le CLI réel** (`docs/rapport-spike-g2.md`) : fidélité du rendu, codes
de sortie, signaling, arbre de processus — aucune surprise (D1 levée).

### 8.2 Suivi technique des processus (§8.5 — solde « fichier d'identification »)

Lancement en **groupe de processus** (`start_new_session` sur POSIX) : la terminaison porte sur
l'arbre complet, Subrecipes comprises (§6.2/D25). Métadonnées dans `runs/<run-id>.json` : pid,
pgid, horodatage de démarrage (garde anti-réutilisation de PID), référence épinglée, version de
Goose. La mémoire indépendante reste le **journal** (événements critiques début/fin, D25) ;
`runs/` n'est qu'un suivi technique jetable.

**Persistance immédiate et garde horodatage (D54/ADR-054)** : `ExecuteurGoose.lancer` appelle le
callback `sur_metadonnees` juste après `Popen` et `getpgid` — la fenêtre de crash sans identifiant
durable est réduite au minimum. À la réconciliation, l'identité d'un processus n'est présumée
établie que si `pid` et `pgid` correspondent **et** si le démarrage réel (`lstart` de `ps`,
`LC_ALL=C`) tombe dans la fenêtre `debut ± 120 s` (`TOLERANCE_HORODATAGE_S`) — jamais de signal
sur la seule foi d'un PID potentiellement réutilisé.

### 8.3 Bornes de durée et délais gracieux (C5 — validées par G2)

Valeurs du produit (aucune n'est enterrée dans le code — configuration `factory.execution`, §5.3) :

| Paramètre | Valeur | Configurable |
|---|---|---|
| `execution.max_duration_s` (borne de durée par lancement) | **7200 s** (2 h) | oui — globale + surcharge projet (§5.3) ; aucune borne haute imposée (esprit D26) |
| `execution.grace_period_s` (délai signal gracieux → terminaison forcée) | **60 s** | oui — idem |

Une exécution sans terme — processus vivant au-delà de la borne, sans achèvement — est classée
**erreur technique** (§8.1/D25) : escalade d'arrêt, rejeu de l'étape entière (§8.4), aucune reprise
à mi-parcours, aucun état partiel sauvé (protections §11.3 applicables). La borne n'est pas un
compteur de tentatives (§8.2 inchangé). La terminaison consécutive à la borne est une **fin
forcée** (`forcee=True` → `TypeFinExecution.FORCEE`, D53).

**Spike G2 (22 décembre 2026)** : SIGTERM au groupe → mort en 0,02 s (escalade gracieuse, SIGKILL
jamais nécessaire) — les valeurs 7200 s / 60 s (O4) sont validées et conservées. Le flux
`--output-format stream-json` existe (O3 résolu : bannière ASCII de 4 lignes non-JSON à filtrer,
puis événements `message` — progression — et `complete` — terme + statistiques) ; la détection de
silence qu'il permettrait reste une option d'ADR technique **non implémentée** — la détection de
progression se limite à la borne de durée en l'état, sans changer la classification §8.1.

### 8.4 Arrêt depuis l'interface et escalade (§8.5)

L'arrêt est un **signal Temporal** vers le workflow concerné (lifecycle propriété des activités,
D12/§8.5 — la Software Factory ne met fin à aucun processus hors de ces activités). L'activité
`run_recipe` applique l'échelle : signal gracieux (SIGTERM au groupe) → délai borné
(`grace_period_s`) → terminaison forcée (SIGKILL au groupe). **Chaque cran est consigné aux
journaux**, sans identité d'acteur (D16). Ces mécanismes donnent fin assurée aux attentes « après
terminaison normale d'une Recipe en cours » (§3.5, §3.6, §4.5).

**Canal d'arrêt effectif (D53/ADR-053)** : le signal `arret` du workflow est traduit en
**annulation de l'activité** `run_recipe` (lancée par `workflow.start_activity` avec
`heartbeat_timeout` 10 s et `cancellation_type = WAIT_CANCELLATION_COMPLETED`) ; Temporal ne
délivre l'annulation qu'en réponse aux heartbeats que l'activité bat toutes les 0,5 s. Sur
annulation : `executeur.arreter(handle)` applique l'escalade réelle sur le groupe, la terminaison
est **confirmée** (thread d'exécution terminé, journal de fin `forcée` avec crans) avant que
l'annulation ne soit propagée ; le workflow, qui a consommé le signal une seule fois, rejoue
ensuite l'étape exactement une fois. Le handle reste joignable pendant toute la surveillance
(`threading.Lock`, objet `_ArretEnCours` : demande, crans, événement de fin d'escalade) ;
`arreter` est idempotent et sans effet si le processus est déjà terminé (`poll()`). L'escalade
SIGTERM → grâce → SIGKILL n'est exécutée qu'une fois ; la surveillance qui constate la demande
attend les crans et classe la fin en échec technique forcé (motif « interruption par arrêt (§8.5)
— crans », D16).

### 8.5 Réconciliation au redémarrage (§8.5 — mécanisme diffré)

Au démarrage de l'application fabrique ou d'un worker : pour chaque `runs/*.json` sans événement de
fin au journal — processus encore vivant (pid + garde horodatage) → neutralisation par l'escalade
complète, tracée ; processus mort → clôture technique de la run. Puis Temporal reprend ses workflows
d'après son historique durable (reprise native). Le journal fait foi comme mémoire indépendante
(D24/D25) ; aucune exécution n'est relancée avant neutralisation des orphelins.

**Mécanisme implémenté (D54/ADR-054, `workflows/reconciliation.py`)** :

- **Déclenchement** : `servir()` exécute `reconcilier_projets(reglages.factory)` **avant** le
  scanner et le lanceur ; un rapport bloquant (``en_attente`` non vide) lève
  `ReconciliationBloqueeError` et le service ne démarre pas. L'activité `run_recipe` appelle
  `assurer_reconcilie(racine, slug, reglages)` au début de son corps (garde mémoïsée par racine
  résolue sous verrou threading, rejouée tant qu'elle est bloquée ; blocage →
  `ApplicationError` rejouable). `reinitialiser_reconciliation()` remet l'état mémoïsé (tests) ;
  Temporal conserve l'historique : le rejeu du worker est couvert par la garde avant toute
  nouvelle exécution.
- **Séquence** : lecture stricte du journal (`executions_sans_termine` — journal corrompu →
  `journal:illisible`, blocage) ; lecture validée de `runs/<run-id>.json` (lien symbolique refusé
  §11.3, absent/illisible → identité non établie) ; inspection du groupe via
  `ps -axo pid=,pgid=,lstart=,command=` (`LC_ALL=C` — macOS sans `/proc` ; primitives injectables
  `InspecteurProcessus` pour les tests Tier 1) ; garde anti-réutilisation (pid/pgid cohérents +
  `lstart` dans `debut ± 120 s`).
- **Décisions** : groupe absent → clôture technique `anormale` sans signal ; leader vérifié ou
  descendants orphelins du groupe → escalade complète (SIGTERM → grâce C5 → SIGKILL), sondage
  jusqu'à groupe vide, clôture `forcée` avec crans ; leader hors fenêtre (PID réutilisé) → aucun
  signal, clôture `anormale` + résolution « PID réutilisé » ; exécuteur sans processus (factice)
  → clôture sans signal ; identité non établie (runs absent/illisible/symlink, `pid`/`pgid`
  absents, vivant après SIGKILL) → **blocage sûr** : constat D31 `reconciliation:<run-id>`
  (catégorie existante `ERREURS_TECHNIQUES_FONCTIONNELLES`, aucune catégorie neuve), run laissé
  ouvert, aucun signal arbitraire.
- **Clôture** : événement critique de fin (`issue`, `resolution`, `pid`/`pgid`, `escalade`),
  suivi `runs/` mis à jour, constat éventuel résolu par la réconciliation elle-même — la boucle
  de résolution du scanner ignore le préfixe réservé `PREFIXE_CONSTAT_RECONCILIATION`.
- **Exécutions en cours (D61/ADR-061)** : `fonctionnalites_en_execution` (fonction module et
  méthode `EcrivainJournal.fonctionnalites_en_execution`) dérive du journal les fonctionnalités
  dont une exécution est ouverte — événement de démarrage sans événement de fin. Le scanner s'en
  sert pour différer la réparation d'un déplacement manuel (§11.1) et `remise_en_place` refuse
  avant toute trace tant qu'une exécution est ouverte.

## 9. Recipes — stock atelier, agencement interne et empreintes (→ D42, amendé D46)

### 9.1 Stock atelier et agencement interne

Depuis **D46/ADR-046**, les Recipes vivent dans un **stock atelier unique** au niveau de
l'application — `storage.recipes_root` (défaut `recipes/` à la racine du dépôt, chemin ancré sur le
dépôt comme `projects_root`), versionné dans git et **partagé par tous les projets** : une seule
version disponible par étape. Le dossier `recipes/` n'existe plus dans l'arbre projet (§3.1) ;
la publication (write-once) vise le stock, jamais un projet.

```text
<stock-atelier>/                      ← storage.recipes_root (défaut recipes/)
└── <nom-du-bundle>/<libellé-de-version>/
    ├── recipe.yaml                   ← point d'entrée du bundle (POINT_ENTREE)
    └── sub_recipes/*.yaml            ← Subrecipes du bundle (couvertes par l'empreinte publiée)
```

- **Pas de registre distinct** : l'agencement en dossiers **est** le registre (lister = résoudre ;
  doctrine du calculé-non-stocké). `reconnaitre(racine_recettes)` (D42/D46) liste les versions
  reconnues (`bundle`, `libellé`, point d'entrée présent) et retourne les anomalies d'agencement
  (noms invalides, fichiers hors agencement) sans lever d'exception — rien n'est jamais supprimé
  automatiquement (§11) ; stock absent → liste vide, sans anomalie. Le « registre éventuel » évoqué
  au plan D37 est écarté.
- **Noms** : bundle = slug machine `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` (pas d'espace ni d'accent —
  chemin manipulé en CLI) ; libellé de version = `^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$` (points
  autorisés pour un libellé de type semver — espace de noms distinct des noms de fonctionnalités).
- **Sélection (§6.1)** : la configuration mappe explicitement chaque étape à `bundle@libellé`
  (§5.3, surcharge possible par projet `surcharges.recipes`) ; la résolution D42/D46 produit le
  chemin du point d'entrée dans le stock et l'empreinte SHA-256. Aucune découverte automatique,
  aucune sélection laissée à Goose (§6.1). L'interface (création et modification de projet) propose
  le catalogue issu de `reconnaitre` : références du bundle mappé à l'étape en premier, autres
  bundles ensuite, anomalies affichées telles quelles.
- **État du stock en 0.2.0** : sept bundles `010-analysis`, `020-specifications`,
  `030-architecture`, `040-development`, `050-test`, `060-correction`, `080-delivery` (tous `@v1`,
  49 fichiers YAML dont 42 Subrecipes), mappés par défaut dans `configuration/application.yaml` ;
  l'ensemble du stock passe `goose recipe validate`.

### 9.2 Publication write-once et empreinte SHA-256 (D37 pt 2/3, amendé D46)

Publication (`features/publication.py`, `publier_recipe(stock, bundle, libelle, fichiers, *,
validateur=valider_recipe, repertoire_logs)`) : noms valides (§4.1) → confinement des chemins
(§11.3 — ni traversée, ni absolu ; point d'entrée conventionnel `recipe.yaml` requis) → validation
du contenu **avant toute écriture** → création **exclusive** du dossier `<stock>/<bundle>/<libellé>`
(write-once : refusé s'il existe — aucune réécriture possible) → écritures atomiques fichier par
fichier (§11.3) → calcul de l'empreinte → traçage global. Le dépôt est ouvert par la route
`POST /usine/publication` (§2.2).

1. pour chaque fichier du bundle, `sha256` des octets (liens symboliques jamais suivis, exclus du
   manifeste) ;
2. manifeste canonique : lignes `chemin-relatif-POSIX:sha256hex` triées par octets, UTF-8 ;
3. **empreinte du bundle** = `sha256` du manifeste (64 caractères hexadécimaux, non tronqués —
   lisibilité forensique).

Oracles de validation (`valider_recipe`, D38 pt 4, best-effort) : `goose recipe validate` puis
`goose run --recipe <chemin> --render-recipe`. Binaire absent → `indisponible` : la publication
continue avec mention explicite (doctrine Tier 1 CI) ; recette invalide → **refusée avant toute
écriture** (aucun déchet dans l'arbre).

**Traçage global (D46)** : chaque publication est consignée au journal JSONL append-only
`logs/config-changes.jsonl` (`consigner_changement_global` — `flush` + `fsync`) avec horodatage,
nature « publication de recipe », bundle, libellé, empreinte, liste des fichiers et statut de
validation ; `repertoire_logs` est **obligatoire** (aucun repli silencieux vers le dépôt —
herméticité des tests). D16 : aucune identité d'acteur. Si la journalisation échoue après
écriture, la publication le dit honnêtement (« recipe publiée mais non consignée »).

**Interface (D47/ADR-047, spécification rév. 0.24)** : le dépôt passe par la route dédiée
`POST /usine/publication` (write-once, oracles, journal global) ; **sans formulaire dans
l'interface navigateur en 0.2.0** — la section « Déposer une Recipe » a été retirée des
formulaires lors de la refonte du 27 décembre 2026. Limite connue assumée (CHANGELOG), actée par
ADR-047 qui amende ADR-046 pts 3–4. Les formulaires de création et de modification (miroir)
sélectionnent les Recipes par étape (radios natifs, zéro JavaScript, pré-cochage sur le défaut
global ou les valeurs effectuelles ; seuls les écarts sont persistés en `surcharges.recipes`,
validés — motifs D42 + présence au stock — avant tout effet de bord).

**Inscription au registre** : la création d'un projet géré (`/usine/projet-gere`) insère son bloc
au registre par édition chirurgicale du YAML (écriture atomique + relecture de vérification
intégrale, retour arrière en cas d'échec ; surcharges Recipes validées avant écriture).

### 9.3 Référence consignée (D29/D37, amendé D46)

Format unique : `<bundle>@<libellé-de-version>[#<sha256>]` — exemple `010-analysis@v1` ou
`010-analysis@v1#3f2a9c…` (64 hexadécimaux) — **résolue depuis la racine du stock** et non plus
depuis le projet (D46). `resoudre_reference(reference, racine_recettes)` (`executors/goose.py`)
retourne le chemin absolu du point d'entrée et l'empreinte SHA-256 ; toute défaillance de
résolution est **déterministe** (`ErreurExecution` fonctionnelle — le rejeu ne la résout pas :
`blocked` + intervention humaine, §8.4) et n'expose jamais de chemin filesystem : format sans
`@`, noms invalides (D42), absence au stock (« Recipe introuvable »), ou **empreinte divergente**
si la référence est épinglée `#<sha256>` (D29). L'empreinte calculée en l'absence de `#` est
consignée à travers la tâche d'exécution ; la référence du mapping est consignée **telle quelle**
dans l'événement critique « Démarrage et fin des exécutions » (`consigner_demarrage_execution`,
§6.2/D35), sans catégorie neuve ; les Subrecipes du dossier de version sont couvertes par
l'empreinte du bundle publiée (« embarquements compris », D29 satisfait structurellement).

**Durcissement du 27 décembre 2026** : l'empreinte calculée (ou revérifiée lorsque la référence
est épinglée `#<sha256>`) est celle du **manifeste canonique du bundle** (`empreinte_manifeste`,
§9.2) — tous les fichiers du dossier de version, Subrecipes comprises, sont couverts ; l'écart
constaté en 0.2.0 (hachage de `recipe.yaml` seul) est soldé. Tout **lien symbolique** est refusé
au stock atelier : maillons du chemin (`<stock>/<bundle>`, `<dossier>`, `recipe.yaml`) puis tout
élément du bundle (`rglob`) — le stock étant partagé par tous les projets (D46).

## 10. Intégrité, reconstruction et sauvegardes (→ D44 pour les sauvegardes)

### 10.1 Déplacements accidentels (§11.1)

Détection au tick (inventaire vs positions connues du journal) ; un dossier connu déplacé hors des
arcs est **recherché puis remis en place** par l'activité `restore_misplaced_folder`, tracée
(« Déplacements de dossiers »). Identité non établie → abstention, constat persistant exposé à
l'interface (D31). Un glisser-déposer manuel n'autorise jamais rien (§4.2, §9.3).

### 10.2 Suppressions accidentelles (§11.2, D24)

Chemin : constat du manque → investigation §11.1 (recherche d'abord) → sinon reconstruction par
`reconstruct_feature` : nom d'origine, position d'avant suppression (journal critique),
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
d'exploitation documentées au README — la sauvegarde des racines de projets (journaux — actifs
irremplaçables) et du **stock atelier de Recipes** (partagé, irremplaçable en tant que donnée
publiée, doublé d'un versionnage git) relève de l'opérateur (instantanés OS / rsync). Évolution
possible par décision ultérieure.

## 11. Sécurité et confinement (§11.3 — héritage E8)

Primitives V1 étendues aux surfaces nouvelles : confinement des chemins à la racine du projet
(aucune traversée, aucune remontée au dossier parent — D33) — et, pour les Recipes, à la racine
du stock atelier (D46) ; contrôle des liens symboliques (dossiers et fichiers, y compris
`states/<position>`, `.orchestrator/intents/`, `runs/`, verrous ; les répertoires de position liés
sont refusés par le scanner ; le manifeste d'empreinte ne suit jamais un lien ; tout lien
symbolique du stock atelier est refusé à la résolution d'une Recipe — §9.3) ; écritures
sécurisées (temporaire + fsync + `rename` atomique sous verrou) ; verrous `flock`
(`scanner.lock` par projet ; `projet.lock` sérialisant mouvements et modifications concurrentes ;
verrou de configuration dérivé du chemin résolu, hors dépôt, sérialisant les éditions de
`configuration/application.yaml`) ;
protection contre les états partiellement écrits (journal JSONL ligne par ligne, runs atomiques) ;
entrées strictes `extra="forbid"` à tous les étages (D7) ; écoute réseau locale uniquement
(`server.host: 127.0.0.1`, pas d'authentification — décision D5, limite connue).

**Audit de confinement E10.11** : le script `scripts/archive/audit_confinement_e10_11.py` (31
sondes Tier 1, miroir E8) a été exécuté pour E10.11 puis **archivé** après D45/D46 (ses sondes
visaient l'arbre d'avant D45/D46 — `scripts/archive/README.md`) ; les propriétés de confinement
restent couvertes par `tests/test_security_paths.py` et les tests de publication.

**Dettes soldées le 27 décembre 2026 (lot de durcissement)** : lien symbolique sur le point
d'entrée d'une Recipe (refus de tout lien — maillons du chemin et bundle — §9.3) ; empreinte
d'exécution partielle (manifeste canonique du bundle, Subrecipes couvertes — §9.3) ; suppression
de projet (consignation au journal global **avant** `rmtree`, refus si workflows Temporal
ouverts — `workflows_ouverts` du lanceur, retours arrière atomiques) ; concurrence sur
`configuration/application.yaml` (verrou `flock`, retours arrière atomiques) ; journalisation des
modifications du registre (D44 pt 8 — §5.4).

**Dette restante (0.2.0, non bloquante)** : écart de rédaction `factory.projets` (code et YAML)
/ `factory.projects` (ADR-044/D44) à arbitrer (§5.1). Aucune autre dette de sécurité ouverte au
27 décembre 2026.

*(La publication sans formulaire navigateur n'est plus un écart : limite connue assumée, actée par
D47/ADR-047 et la spécification rév. 0.24 — §9.2.)*

## 12. Limites de ressources inter-projets (→ D44, porte G6)

Politique **provisoire** en attente de l'avis du spike G6 : parallélisme borné par
`execution.max_concurrent_workflows` (défaut : 4) côté worker ; séquentialité par projet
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

- **Règle du jalon vert** (D36 pt 2) : suite complète passée à chaque jalon — l'ensemble des
  tests V1 jamais en régression ; ruff et mypy propres ; au moins un test de scénario par critère
  du §15 couvert (matrice complète = livrable E10.11, `docs/matrice-couverture-e10.md`).
- **État 0.2.0** : 975 tests passés + 1 skip documenté (976 collectés ; 37 modules de tests),
  `ruff check src tests scripts` et `mypy src` (52 fichiers) propres.
- **Graphe exécutable (D48/ADR-048)** : invariants G1–G5 et refus d'arcs arrière / sortants de
  `delivery` (`tests/test_features_graphe.py`), validation au chargement sur le workflow résolu
  défauts + projets (`tests/test_configuration_v2.py`), routage du succès `test` et repli
  `blocked` sans successeur effectif (`tests/test_workflows_activites.py`,
  `tests/test_workflows_feature.py`).
- **Routage de `test` (D49/ADR-049)** : `prochaine_etape` sur graphe par défaut, graphe
  personnalisé, ambiguïté et absence de `correction` (`tests/test_features_graphe.py`) ; graphes
  personnalisés admis (correction désactivée, test + correction désactivés) et refus du
  réordonnancement au chargement (`tests/test_configuration_v2.py`) ; `validate_step` sans
  correction et blocage `blocked` d'un test non concluant (`tests/test_workflows_activites.py`,
  `tests/test_workflows_feature.py`).
- **Critères structurés (D51/ADR-051)** : catalogue fermé, preuves/motifs et `not_applicable`
  non bloquant, contrôle en échec avec Recipe + livrable présents → verdict global faux et
  inversement, appréciations `requires_human`, configuration invalide refusée au chargement
  (clé `criteres`, contrôle inconnu/non applicable, appréciation en mode automatique, checklist
  vide, doublons), dimensions du squelette absentes en mode automatique
  (`tests/test_criteres_validation.py`, `test_workflows_taches.py`) ; affichage des verdicts
  à la porte humaine (`tests/test_web_usine.py`) ; transmission du contexte
  (`test_workflows_feature.py`, `test_workflows_activites.py`, `test_executeur_goose.py`).
- **Contexte épinglé (D50/ADR-050)** : `ContexteValidation` gelé et persisté dans la tâche
  (`tests/test_workflows_taches.py`) ; verdict rendu avec le mode et la checklist épinglés
  malgré un changement de configuration pendant la Recipe, graphe relu à la borne et refus
  des contextes absent/invalide/incohérent (`tests/test_workflows_activites.py`) ;
  transmission verbatim par le workflow (`tests/test_workflows_feature.py`) ; empreinte du
  manifeste au lancement et meilleur effort sans stock (`tests/test_executeur_goose.py`).
- **Portes humaines (D52/ADR-052)** : `PorteHumaine` gelée et contrat clos
  (`tests/test_workflows_taches.py`) ; approbation pendant une Recipe sans effet, deux portes
  successives à `gate_id` distincts, refus puis reprise avec nouvelle porte, annulation sans
  `gate_id` (`tests/test_workflows_feature.py`) ; approbation sans porte ouverte / `gate_id`
  divergent / porte d'une autre étape refusée sans signal ni journal, affichage conditionnel
  (`tests/test_web_usine.py`) ; approbation orpheline sans effet puis porte réelle sur serveur
  Temporal réel (`tests/test_temporal_integration.py`, `tests/test_reprises_integration.py`).
- **Arrêt effectif (D53/ADR-053)** : faux binaire Goose en sous-processus réel — arrêt pendant la
  surveillance (thread) tue le leader et son descendant avant la borne, récalcitrant escaladé
  jusqu'à SIGKILL, processus déjà terminé (no-op), aucun fichier écrit après l'arrêt
  (`tests/test_arret_effectif.py`) ; annulation d'activité → `arreter` + confirmation de la fin
  forcée avant propagation, course « annulation avant publication du handle » rattrapée par le
  thread ; configuration `start_activity` (heartbeat 10 s, `WAIT_CANCELLATION_COMPLETED`) et
  rejeu unique (`tests/test_workflows_feature.py`) ; handle joignable pendant la surveillance,
  idempotence, `forcee` (`tests/test_executeur_goose.py`).
- **Réconciliation des orphelins (D54/ADR-054)** : inspecteur de processus injecté — clôture sans
  signal, escalade complète (SIGTERM puis SIGKILL) avec clôture forcée, descendants orphelins
  sans leader, PID réutilisé (aucun signal), blocage sûr avec constat D31 et résolution à la
  clôture, `runs` absent/illisible/symlink, journal illisible, garde mémoïsée et réinitialisée,
  `run_recipe` refusé tant que la réconciliation est bloquée, `servir()` qui refuse de démarrer,
  scanner qui ne résout pas les constats `reconciliation:` (`tests/test_reconciliation.py`).
- **Reprise d'une étape désactivée (D55/ADR-055)** : lanceur — intention `reprise_bloquee`
  rejetée avec motif, aucun signal ni « Reprises », autorisation non soldée, étape réactivée
  avant consommation admise, reprise sans workflow rouvrant vers la pré-blocage
  (`tests/test_workflows_lancement.py`) ; primitive — `RepriseEtapeDesactiveeError` sous verrou,
  dossier intact, étape active permise (`tests/test_features_mouvements.py`) ; activité
  `move_folder` — `ApplicationError` typée non rejouable, aucun événement « Déplacements de
  dossiers » (`tests/test_workflows_activites.py`) ; workflow — redémarrage bloqué avec étape
  désactivée (refus tracé, reprise effective ou annulation) (`tests/test_workflows_feature.py`) ;
  scanner — constat `reprise-etape-desactivee:<nom>` sans intention puis résolution à la
  réactivation (`tests/test_scanner_balayage.py`) ; interface — route de reprise refusée sans
  autorisation, autorisation consignée après réactivation, carte bloquée affichant pré-blocage
  et raison (`tests/test_web_usine.py`).
- **Intention de désactivation relue (D56/ADR-056)** : désactivation puis réactivation pendant
  la Recipe → aucun blocage, trace « intention périmée » (catégorie existante), poursuite vers
  l'étape suivante ; étape toujours désactivée en fin de Recipe → blocage D21 sans validation,
  puis rejeu complet après reprise ; désactivations/réactivations multiples → seule la dernière
  configuration effective compte (`tests/test_workflows_feature.py`) ; `run_recipe` relit la
  configuration effective en fin de Recipe (`etapes_activees`) sans modifier le contexte épinglé
  (`tests/test_executeur_goose.py`).
- **Protocole durable de démarrage (D57/ADR-057)** : échec de démarrage Temporal → intention
  conservée `pending` sans rejet puis reprise de lancement (mouvement non rejoué, un seul
  démarrage) ; workflow déjà ouvert → `consomme` sans rejet ; panne, réponse perdue et crash
  entre mouvement et clôture ; reprise dans la boucle malgré séquence et plafond ; étape
  désactivée → lancement périmé rejeté ; autre occupant → `differe` silencieux
  (`tests/test_workflows_lancement.py`).
- **Commandes humaines durables (D58/ADR-058)** : consignation `en_attente` puis accusé
  `livree`/`non_livree`, refus dans « Refus et motifs » avec motif et observations, commandes
  multiples, événements hors protocole ignorés, Temporal injoignable puis réconciliation
  idempotente, décision inconnue refusée, positions non modifiées
  (`tests/test_commandes_humaines.py`) ; journal inaccessible → aucun signal, Temporal
  injoignable → bandeau honnête puis réconciliation, accusé non consigné puis relivré sans
  doublon, rejeu d'un même `decision_id` ignoré (`tests/test_web_usine.py`,
  `tests/test_workflows_feature.py`, `tests/test_workflows_lancement.py`).
- **Annulation à la fin de Recipe (D59/ADR-059)** : annulation pendant la Recipe dans les trois
  modes (automatique, humain, mixte) → `cancelled` sans validation, porte ni mouvement
  intermédiaire ; annulation pendant la validation traitée avant routage
  (`tests/test_workflows_feature.py`).
- **Collision d'identité entre positions (D60/ADR-060)** : collision `ready` + `completed` →
  constat `collision-identite:f` sans intention, résolu au tick suivant ; collision
  `blocked` + `completed` → aucune intention de reprise ; `localiser_unique` et
  `deplacer_vers` refusent l'ambiguïté sans déplacer de copie ; intention visant un nom en
  collision rejetée avec motif ; annulation web refusée sans signal
  (`tests/test_scanner_balayage.py`, `tests/test_features_mouvements.py`,
  `tests/test_workflows_lancement.py`, `tests/test_web_usine.py`).
- **Réparation différée pendant une exécution (D61/ADR-061)** : déplacement manuel pendant une
  exécution ouverte → constat « réparation différée » sans intention puis intention émise
  après la fin ; intention `remise_en_place` différée puis appliquée ; remise en place directe
  refusée pendant l'exécution sans mouvement journalisé (`tests/test_scanner_balayage.py`,
  `tests/test_workflows_lancement.py`).
- **Création depuis l'interface (D62/ADR-062)** : dossier `states/backlog/<nom>` créé et
  tracé (`source: null`, `cible: backlog`, `creation: true`), description facultative écrite
  au contrat (§9.4), description vide → dossier nu ; noms invalides, doublons (casse, NFD),
  collision d'identité entre positions, description hors bornes, `backlog` absent ou lié par
  lien symbolique → refus sans écriture ni trace ; création tracée puis supprimée → intention
  `reconstruction` vers `backlog` (`tests/test_features_creation.py`,
  `tests/test_web_usine.py`, `tests/test_scanner_balayage.py`).
- **Stock livré** : `tests/test_stock_recipes_livre.py` — garde-fou Tier 1 sur les 49 YAML de
  `recipes/` (placeholders ↔ paramètres, `default` des optionnels, mapping par défaut de
  `configuration/application.yaml` résolu vers le stock).
- **Durcissement (27 décembre 2026)** : tests dédiés au refus des liens symboliques et à
  l'empreinte du manifeste (`test_executeur_goose.py`), au verrou de configuration, à la
  journalisation globale et au refus de suppression (`test_web_usine.py`,
  `test_web_administration.py`).
- Sans Temporal ni Goose pour les Phases 1–2 : `features/`, `journal/`, `scanner/` testés sur
  filesystem temporaire ; le faux-exécuteur (D38 Tier 1) rend les scénarios d'exécution
  déterministes en CI ; vrai Goose réservé à la recette (Tier 3, E10.11).
- Temporal : tests d'intégration sur le serveur de dev local (C1) à partir d'E10.5, avec injection
  de pannes (worker tué en cours de Recipe, dossier supprimé sous exécution, redémarrage avec
  orphelins) ; chaque test isole sa file via `factory.temporal.task_queue`.
- Sondes et scripts : `scripts/concurrency_probe.py` (mouvements E10.2) et `scripts/e2e_demo.sh`
  (démo API V1) restent actifs ; les scripts de recette E10.11 (audit de confinement, parcours
  fonctionnel, sonde multi-projets, spikes G2/G6) sont archivés sous `scripts/archive/` après
  D45/D46 — `scripts/archive/README.md` documente leur reprise par les tests pytest.

## 14. Traçabilité — soldes diffrés par la spécification → conception

| Solde (source) | Répondu en | Décision |
|---|---|---|
| Sérialisation des ticks et validation de l'intention au lancement (§3.5, §14 pt 7 — D32) | §6.1, §6.3 | D40 |
| Représentation du graphe dans la configuration (§3.6) | §5.2 | D44 |
| Traduction en octets de la borne de 100 points de code (§4.1) | §4.4 | D41 |
| Composition de l'identifiant des workflows Temporal (§4.1, D28) | §7.1 (O1 soldé en E10.5) | D39 |
| Mécanisme de stabilisation des copies en cours (§4.2, D27) | §6.2 — pas de fenêtre, revalidation au tick suivant | D40 |
| Structure propre de la tâche d'exécution (§6.2 — D35) | §7.4 (`ExecutionTask`) | D39 |
| Résolution des références, vérification d'empreinte, politique de sélection fine (§6.1/§6.2 — D29) | §9 (amendé D46 : stock atelier) | D42 / D46 |
| Agencement interne du dossier `recipes/` (D37 pt 7) | §9.1 — pas de registre distinct | D42 |
| Valeur et configurabilité de la borne de durée (§8.5 — C5) | §8.3 (validée par G2) | D43 |
| Choix des signaux, suivi technique des processus dans `.orchestrator/` (§8.5) | §8.2, §8.4 — groupe de processus, `runs/`, escalade SIGTERM→SIGKILL, annulation d'activité (D53) | D43 / D53 |
| Mécanisme de réconciliation au redémarrage (§8.5) | §8.5 — journal-mémoire, garde anti-réutilisation de PID, blocage sûr, garde avant toute Recipe | D43 / D54 |
| Limites de ressources entre projets (§8.5 — G6) | §12 | D44 |
| Évolution du schéma `project.yaml` pour la V2 (§9.1 — D34) | §4.3 — aucune évolution, contrat V1 repris tel quel | D44 (constat) |
| Contrôle d'exécution du gel des exigences (§9.4 — D23) | §4.2 — photographie gelée au journal, détection + restauration | D41 |
| Sérialisation exacte de `feature.yaml` (§9.4, §14 pt 5) | §4.2 — format canonique, clés toujours présentes | D41 |
| Bornage éventuel des métadonnées de suivi (§9.4 — D23) | §4.2 — aucun champ ajouté, liste close maintenue | D41 (constat) |
| Confirmation du périmètre du cadencement (§10 — D26) | §6.1 — confirmé, latences bornées documentées | D40 |
| Mécanisme du timer, jitter, comportement sous charge (§10 — D26) | §6.1 — boucle unique, pas de jitter, single-flight par projet | D40 |
| Coordination reconstruction ↔ exécutions en cours (§11.2 — D24) | §10.2 — erreur technique + validation au lancement + intention de reconstruction | D40 (câblage) / D39 (activités) |
| Sauvegardes périodiques (§11.2 — D24) | §10.3 — non mandatées, consignes d'exploitation | D44 |
| Contenu exhaustif des critères de validation (§7.1 — D30) | §5.3 — schéma de configuration ; contenu = travail de configuration du propriétaire, hors conception | D44 (périmètre) |

**Amendements postérieurs (révision du 2026-12-27, hors soldes §14)** : **D45/ADR-045** — §3.1 et
§6.2 amendés (les douze positions regroupées sous `states/` ; `chemin_position` unique ;
attendus du scanner alignés) ; **D46/ADR-046** — §3.2, §5, §7.4, §9.1–§9.3 et §10.3 amendés
(stock atelier `storage.recipes_root`, plus de `recipes/` par projet, référence
`<bundle>@<libellé>[#<sha256>]` résolue depuis le stock, journal global `logs/config-changes.jsonl`,
`task_queue` effective) ; **refonte d'interface du 2026-12-27** — §2.2, §6.3 (retour en backlog
direct, `vers-ready`) ; **D47/ADR-047** — §2.2, §9.2 précisés (formulaires d'administration
refondus avec sélection des Recipes par étape, publication par route dédiée sans formulaire
navigateur — spécification rév. 0.24, amendement d'ADR-046 pts 3–4) ; **D48/ADR-048** — §5.2
et §11 complétés (invariants d'un graphe exécutable — G1–G5, refus au chargement sur le workflow
résolu, §3.5 amendé : pas d'arc arrière hors `correction → test` ; succès `test` dérivé du graphe,
repli `blocked` au lieu d'un échec non rejouable — spécification rév. 0.25) ; **D49/ADR-049** —
§5.2, §7.2 et §7.3 complétés (règle de routage de `test` : `prochaine_etape`, définitions « test
concluant » / « correction nécessaire », portes humaines sans effet sur la cible, réordonnancement
refusé — spécification rév. 0.26) ; **D50/ADR-050** — §7.1, §7.2, §7.3 et §7.4 complétés
(contexte de validation épinglé au début de l'étape : `ContexteValidation`, transport par le
workflow, verdict figé, graphe relu à la borne, empreinte best effort — spécification rév. 0.27) ;
**D51/ADR-051** — §7.1, §7.2, §7.3 et §7.4 complétés (critères structurés en deux natures,
catalogue fermé des contrôles déterministes avec preuves, verdict par critère, plancher distinct
des critères, configuration `controles`/`appreciations`, journal structuré et affichage à la porte
humaine — spécification rév. 0.28) ; **D52/ADR-052** — §7.1, §7.2, §7.3 et §7.4 complétés (portes
humaines identifiées par étape et par run : `PorteHumaine`, query `porte_humaine`, `gate_id` dans
les signaux, décisions orphelines rejetées et consignées, ordres globaux inchangés, interface
conditionnelle — spécification rév. 0.29) ; **D53/ADR-053** — §7.1, §7.2, §7.3, §7.4, §8.1 et
§8.4 complétés (arrêt effectif par annulation d'activité : `start_activity` + heartbeat,
`CancelledError` → `arreter(handle)` + confirmation avant propagation, rejeu unique, handle
conservé pendant la surveillance, `forcee` — spécification rév. 0.30) ; **D54/ADR-054** — §7.1,
§7.2, §7.3, §7.4, §8.1, §8.2, §8.5, §13 et §14 complétés (réconciliation des orphelins au
démarrage : lecture stricte du journal, `runs/` validé, inspection `ps`, garde horodatage ±120 s,
blocage sûr, garde mémoïsée dans `run_recipe`, persistance immédiate des métadonnées —
spécification rév. 0.31) ; **D55/ADR-055** — §3.6, §6.2, §7.2, §7.3, §13 et §14 complétés
(reprise d'une étape désactivée : garde §3.6/D21 vérifiée à la consommation de l'intention
`reprise_bloquee` puis revérifiée sous verrou juste avant le mouvement, refus typé
`reprise_etape_desactivee` sur les deux chemins du workflow, constat
`reprise-etape-desactivee:<nom>`, route de reprise refusée sans autorisation, carte bloquée
enrichie — spécification rév. 0.32) ; **D56/ADR-056** — §3.5, §3.6, §7.2, §7.3, §13 et §14
complétés (intention de désactivation relue à la fin de la Recipe : notification de changement,
`etapes_activees` retourné par `run_recipe` relu en fin de Recipe, intention périmée ignorée avec
trace « intention périmée », blocage D21 si l'étape reste désactivée, seule la dernière
configuration effective compte — spécification rév. 0.33) ; **D57/ADR-057** — §3.6, §5.1, §6.3,
§8.5, §13 et §14 complétés (protocole durable de démarrage : intention d'élection `pending`
comme journal de bord du lancement, statut `differe` sans rejet, reprise de lancement
idempotente, mouvement non rejoué, `WorkflowAlreadyStartedError` → `consomme`, signaux différés
— spécification rév. 0.34) ; **D58/ADR-058** — §7.2, §7.3, §7.4, §12, §13 et §14 complétés
(commandes humaines durables : journal d'abord avec `decision_id` et `livraison: en_attente`,
signal `gate_id` + `decision_id`, accusé `livree`/`non_livree`/`en_attente`, réconciliation par
le lanceur, idempotence `_decisions_vues`, interface honnête — spécification rév. 0.35) ;
**D59/ADR-059** — §4.5, §7.2, §13 et §14 complétés (annulation traitée dès la fin normale de la
Recipe : `_annuler_si_demande` après `run_recipe` et après `validate_step`, avant validation,
routage, porte et mouvement intermédiaire, `_tenter_reprise` gardée — spécification rév. 0.36) ;
**D60/ADR-060** — §4.1, §6.2, §6.3, §7.3, §11.1, §13 et §14 complétés (collision d'identité
entre positions : index global nom → positions, constat `collision-identite:<nom>`, aucune
intention ni élection pour le nom en collision, `localiser_unique`/`FonctionnaliteAmbigueError`,
refus avant toute trace des primitives, du lanceur et des routes web — spécification rév. 0.37) ;
**D61/ADR-061** — §8.5, §10, §11.1, §13 et §14 complétés (réparation d'un déplacement manuel
différée pendant une exécution Goose : `fonctionnalites_en_execution` dérivé du journal,
constat mentionnant le report, aucune intention `remise_en_place` pendant l'exécution, statut
`differe` au lanceur, `ExecutionEnCoursError` avant toute trace, activité rejouable —
spécification rév. 0.38) ; **D62/ADR-062** — §2.2, §4.1, §12, §13 et §14 complétés (création
d'une fonctionnalité depuis l'interface : formulaire explicite, primitive
`features/creation.py`, garde-fous en amont dont l'unicité sur l'index global nom → positions
D60, description facultative au contrat §9.4, dépôt tracé `source: null` / `cible: backlog` /
`creation: true` — spécification rév. 0.39).

## 15. Points ouverts — statut au 27 décembre 2026

| Réf. | Sujet | Statut |
|---|---|---|
| O1 | Acceptation des caractères (espaces, accents) dans les identifiants Temporal | **Soldé en E10.5** (sonde du 2026-12-22 sur C1) : acceptés tels quels (`demo::Mon Projet Café`) ; repli par empreinte défini par D39 mais inutilisé (§7.1) |
| O2 | « Règles de reprise » comme paramètre configurable (§3.4) vs table normative §8.4 (D19) | Lecture retenue : invariant code, aucune surface de configuration ; arbitrage propriétaire possible (§5.1) |
| O3 | Détection de progression au-delà de la borne de durée (flux d'événements Goose) | **Résolu par G2** (6ᵉ passage) : `--output-format stream-json` émet `message` puis `complete` après une bannière non-JSON de 4 lignes ; détection de silence = option d'ADR technique **non implémentée** (§8.3), classification §8.1 inchangée |
| O4 | Valeurs C5 provisoires (7200 s / 60 s) | **Validées par G2** : SIGTERM → mort en 0,02 s, 60 s largement confortable ; valeurs conservées dans la configuration par défaut (§8.3) |
| O5 | Catalogue officiel des canaux d'installation Goose | **Tranché le 2026-12-23 (ADR-038)** : Goose est un prérequis externe, installation hors périmètre fabrique ; plancher 1.57.0 vérifié à chaque lancement (§8.1) |

## 16. État d'avancement et suites

1. **Livré** : E10.1 → E10.11 (jalon vert continu), lot du 27 décembre 2026 (D45/D46 + refonte de
   l'interface), version **0.2.0** (`CHANGELOG.md`, `pyproject.toml`).
2. **Livré le 28 décembre 2026 — livraison 0.2.0 (sections E et F de la recette E10.11)** :
   rapport avant/après de l'audit correctif E10 `docs/rapport-correction-audit-e10.md` ; venv
   frais depuis l'archive (`pip install -e ".[dev]"`) → 975 passed + 1 skipped dont 13
   intégrations Temporal réelles ; venv frais depuis le dépôt → ruff propre, mypy 52 fichiers,
   pytest 975 passed + 1 skipped ; archive `software-factory-v2-e10.zip` reconstruite
   (`scripts/livrer_e10_11.py --force --preuve-venv-frais`), empreinte SHA-256 consignée hors
   archive (`docs/empreinte-livraison-e10.txt`), archive historique conservée intacte sous
   `software-factory-v2-e10-v0.2.0-20261227.zip`. **Reste en option** : épinglage `#<sha256>`
   des références par défaut dans `configuration/application.yaml` (arbitrage propriétaire).
3. **Soldé le 27 décembre 2026 (durcissement)** : refus des liens symboliques du stock atelier,
   empreinte d'exécution sur le manifeste canonique (Subrecipes couvertes), verrou de
   configuration, journalisation globale des changements (registre, intervalle, suppression),
   refus de suppression si workflows Temporal ouverts, tests de cohérence du stock livré.
   **D48/ADR-048** — invariants d'un graphe exécutable validés au chargement (P1-01) et routage du
   succès `test` dérivé du graphe effectif (P1-02) : `motifs_graphe_inexecutable`,
   `motifs_validation_arcs` étendu, `successeur_de_succes`, repli `blocked` de `FeatureWorkflow` ;
   spécification rév. 0.25. **D49/ADR-049** — règle de routage de `test` formalisée et unifiée
   (`prochaine_etape`, P1-02 clos) ; spécification rév. 0.26. **D50/ADR-050** — contexte de
   validation épinglé au début de l'étape (`ContexteValidation`, `run_recipe` → `validate_step`,
   P1-03 clos) ; spécification rév. 0.27. **D51/ADR-051** — critères de validation structurés et
   évalués critère par critère (catalogue fermé des contrôles, appréciations `requires_human`,
   verdicts motivés avec preuve, configuration `controles`/`appreciations`, P1-04 clos) ;
   spécification rév. 0.28. **D52/ADR-052** — portes humaines identifiées par étape et par run
   (`PorteHumaine`, query `porte_humaine`, `gate_id` dans les signaux, décisions orphelines
   rejetées et consignées, interface conditionnelle, P1-05 clos) ; spécification rév. 0.29.
   **D53/ADR-053** — arrêt effectif d'une exécution Goose (annulation d'activité + heartbeat,
   handle conservé pendant la surveillance, escalade réelle et terminaison confirmée avant rejeu
   unique, fin forcée — P0-01 clos) ; spécification rév. 0.30. **D54/ADR-054** — réconciliation
   des orphelins au démarrage et garde avant toute nouvelle Recipe (inspection `ps`, garde
   horodatage ±120 s, blocage sûr, persistance immédiate des métadonnées — P0-02 clos) ;
   spécification rév. 0.31. **D55/ADR-055** — reprise d'une étape désactivée refusée à la
   consommation de l'intention et revérifiée juste avant le mouvement (`verifier_reprise_active`,
   `RepriseEtapeDesactiveeError`, `TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE`, `_tenter_reprise` /
   `_attendre_reprise`, constat `reprise-etape-desactivee:<nom>`, carte bloquée
   pré-blocage + raison — P0-03 clos) ; spécification rév. 0.32. **D56/ADR-056** —
   intention de désactivation relue à la fin de la Recipe (notification, `etapes_activees`
   du résultat de `run_recipe` relu en fin de Recipe, intention périmée ignorée avec trace
   « intention périmée », blocage D21 si l'étape reste désactivée, seule la dernière
   configuration effective compte — P0-04 clos) ; spécification rév. 0.33. **D57/ADR-057** —
   protocole durable de démarrage (intention `pending` comme journal de bord du lancement,
   statut `differe`, reprise de lancement idempotente, exactement-fois natif — P1-06 clos) ;
   spécification rév. 0.34. **D58/ADR-058** — commandes humaines durables (journal d'abord avec
   `decision_id`, signal identifié, accusé, réconciliation périodique, idempotence
   `_decisions_vues`, interface honnête — P1-09 clos) ; spécification rév. 0.35.
   **D59/ADR-059** — annulation traitée dès la fin normale de la Recipe (avant validation,
   routage, porte et mouvement intermédiaire, y compris pendant la validation, `_tenter_reprise`
   gardée — P1-10 clos) ; spécification rév. 0.36. **D60/ADR-060** — collision d'identité entre
   positions (index global nom → positions en passe 2, constat `collision-identite:<nom>` sans
   intention, aucune élection, disposition humaine explicite par `localiser_unique` /
   `FonctionnaliteAmbigueError`, refus explicites des primitives, du lanceur et des routes web —
   P1-07 clos) ; spécification rév. 0.37. **D61/ADR-061** — réparation d'un déplacement manuel
   différée pendant une exécution Goose (`fonctionnalites_en_execution` dérivé du journal,
   constat de report sans intention, lanceur `differe`, `ExecutionEnCoursError` avant toute
   trace, activité rejouable — P1-08 clos) ; spécification rév. 0.38. **D62/ADR-062** —
   création d'une fonctionnalité depuis l'interface (formulaire explicite de la fiche projet,
   primitive `features/creation.py` sous verrou projet, garde-fous en amont — nom valide,
   unicité NFC + casse sur l'index global nom → positions, description conforme §9.4 —,
   description facultative au contrat, dépôt tracé `source: null` / `cible: backlog` /
   `creation: true`, ni signal ni intention — DOC-02 clos) ; spécification rév. 0.39.
4. **Dettes à arbitrer ou à inscrire au plan** : écart de clé `factory.projets` /
   `factory.projects` (§5.1) uniquement (§11) ; boucle `test ↔ correction` sans borne (DOC-06,
   conservée — §8.2/D30) et absence d'authentification (DOC-07, écoute `127.0.0.1` par défaut —
   ADR-005/D5, D16) restent des arbitrages propriétaires documentés. Les maquettes de thèmes sont
   conservées sous `docs/themes/` avec un `README.md` (3 propositions statiques pour l'écran
   usine, non intégrées ; les fichiers `*-projet.html` en erreur 404 ont été supprimés le
   2026-12-27) — l'intégration de thèmes reste une décision à prendre.
