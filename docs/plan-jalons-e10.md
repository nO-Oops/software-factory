# Plan de jalons — Software Factory V2 (E10)

- **Date** : 2026-12-21
- **Nature** : document de pilotage — ni spécification normative ni engagement de délai. La base fonctionnelle de référence demeure la spécification 03 (`specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md`, révision 0.20).
- **Gouvernance méthodologique** : décision D36, ADR-036 (`docs/adr/ADR-036-methodologie-deploiement-e10.md`).
- **Statut de validation** : plan validé par le propriétaire le 2026-12-21 ; C2 et C3 arbitrés le même jour (décisions D37 et D38, ADR-037 et ADR-038) — voir le journal des décisions (§2 ci-dessous).

---

## 1. Principes directeurs

1. **Jalon vert** : chaque jalon se termine avec la suite complète de tests passée (dont les tests V1 existants, jamais en régression), ruff et mypy propres, et au moins un test de scénario par critère du §15 de la spécification 03 couvert.
2. **Indépendance progressive** : les Phases 1 et 2 (fondations filesystem, scanner) n'utilisent ni Temporal ni Goose — elles avancent même si les spikes échouent ; seule la Phase 3 est gardée par G2.
3. **Filesystem, source de vérité** (principe 2 de la spécification 03) : aucune base de données applicative, y compris pour les intentions du scanner (fichiers JSON dans `.orchestrator/intents/` — décision C4).
4. **Compatibilité V1 permanente** : extension additive du monolithe existant (`src/orchestrator/`), la V1 continue de tourner pendant toute la durée du chantier (décision B1).
5. **Spikes comme portes** : un échec ou une surprise de G2 (ou de G6) entraîne arrêt et arbitrage du propriétaire avant d'engager les jalons concernés (règle D1).
6. **Traçabilité des paramètres** : toute valeur technique inventée en conception (bornes, formats, tampons) est consignée dans l'ADR technique correspondant — jamais enterrée dans le code (règle D3). Toute ambiguïté découverte dans la spécification 03 suit le cycle habituel : nouvelle décision Dxx + ADR + révision du cadrage — aucune modification silencieuse (règle D2).

## 2. Journal des décisions d'arbitrage (propriétaire, 2026-12-21)

| Réf. | Sujet | Décision actée |
|---|---|---|
| A1 | Formalisation du plan | Ce document, `docs/plan-jalons-e10.md` (pilotage, non normatif) |
| A2 | Acte de gouvernance | Décision D36 + ADR-036 (méthodologie) |
| A3 | Granularité | 11 jalons E10.1 → E10.11, groupés en 8 phases |
| B1 | Embranchement architectural | Extension **additive du monolithe existant** ; pas de service séparé ; nouveaux sous-modules (`features/`, `scanner/`, `workflows/`, `activities/`) |
| C1 | Temporal | Serveur de dev local (docker-compose) pour la recette ; les jalons filesystem doivent être testables sans Temporal |
| C2 | Format et hébergement des Recipes | **ARBITRÉ 2026-12-21 (D37)** : `recipes/` à la racine de chaque projet géré, non partagé entre projets ; immuabilité write-once + empreintes SHA-256 calculées et revérifiées par la SF ; référence `<chemin>@<libellé>#<sha256>` consignée aux journaux (D29) ; invocation par chemin local ; agencement interne diffré en conception ; à terme via l'interface d'administration (portée E10.10) |
| C3 | Disponibilité de Goose / CI | **ARBITRÉ 2026-12-21 (D38)** : plancher 1.57.0, binaire autonome, doctrine anti-dérive (`goose update` interdit en recette) ; CI Tier 1 = faux-exécuteur déterministe derrière le contrat G2 (fixtures in-tree), lane nocturne optionnelle Tier 2, Tier 3 = vrai Goose pour la recette E10.11 ; catalogue officiel des canaux à confirmer à l'ouverture |
| C4 | Support des intentions du scanner | Fichiers JSON dans `.orchestrator/intents/` (cohérent « filesystem source de vérité ») |
| C5 | Bornes chiffrées §8.5 | Proposées en conception technique, calées sur les observations du spike G2, consignées en ADR |
| D1 | Porte G2/G6 | Surprise ou échec → arbitrage owner avant les jalons affectés ; Phases 1–2 non bloquées |
| D2 | Ambiguïté du cadrage | Cycle Dxx + ADR + révision de la spécification 03 |
| D3 | Paramètres techniques | Consignés dans l'ADR technique correspondant |
| E1 | Matrice de couverture §15 | Livrable de la Phase 7 : chaque critère d'acceptation → test/script qui le démontre |
| E2 | Projet de recette | Projet de démonstration dédié, jetable et tracé |

## 3. Phases et jalons

Les poids sont indicatifs (S ≤ jalon court ; M = sprint-intermédiaire ; L = plusieurs incréments ; XL = principal porteur de risque).

### Phase 0 — Prérequis (avant code)

| Item | Contenu | Sortie attendue |
|---|---|---|
| **P0.a Conception technique** | Soldes diffrés par la spécification 03 : sérialisation des ticks et validation de l'intention au lancement (§14 point 7), sérialisation exacte du `feature.yaml`, topologie Temporal, format et hébergement des Recipes (**C2**), empreintes, suivi des processus dans `.orchestrator/`, bornes de durée et délais gracieux (**C5**), sauvegardes (§11.2), limites de ressources inter-projets | Document de conception + ADR techniques |
| **P0.b Spike G2** | Contrat d'invocation Goose : lancement par référence épinglée, capture des événements début/fin, terminaison de l'arbre de processus complet avec escalade gracieuse → forcée (§8.5), visibilité des Subrecipes ; tranche aussi **C2/C3** | PoC exécutable + contrat écrit. Porte de sortie D1 |
| **P0.c Spike G6** (parallélisable) | Faisabilité des limites de ressources entre projets | Avis écrit |

> **Avancement** — P0.a livré le 21 décembre 2026 : document de conception [`docs/conception-technique-e10.md`](conception-technique-e10.md) (traçabilité de tous les soldes diffrés par la spécification 03, §14 du document) + ADR techniques **D39 → D44** (`docs/adr/ADR-039-*.md` … `ADR-044-*.md`) — **validés par le propriétaire le 21 décembre 2026** (statut « accepté » ; l'arbitrage O2 suit la lecture retenue : règles de reprise = invariant code, pas de surcharge projet). Les spikes P0.b (G2) et P0.c (G6) restent à ouvrir. **E10.1 livré le 21 décembre 2026** (jalon vert : suite complète passée — 416 tests dont 180 nouveaux, ruff et mypy propres) : paquet `src/orchestrator/features/` (positions §3.1 ; noms NFC/jumeaux §4.1-D28 ; contrat `feature.yaml` canonique et gel positionnel §9.4-D41/D23 ; admission recalculée jamais stockée §4.2-D27 ; graphe des transitions avec les sept interdictions en invariants code §3.6-D13/D44 ; entité fonctionnalité à position dérivée du chemin §9.2-D17 ; lecteur `project.yaml` au contrat V1 tel quel D34 ; reconnaissance `recipes/` l'agencement étant le registre D42) + section `factory:` de la configuration (extension additive — la V1 tourne sans ; plancher d'intervalle 5 s D26 ; bornes C5 provisoires 7200 s/60 s et parallélisme 4 D43/D44 ; activation limitée aux sept étapes d'exécution D44 ; matrice des modes §7.2-D30 avec ancre humaine de `delivery` §7.4 non supprimable ; registre de projets aux racines ancrées sur le dépôt D33/D44 ; résolution des surcharges par héritage dynamique §3.4). **E10.2 livré le 21 décembre 2026** (jalon vert : suite complète passée — 453 tests dont 37 nouveaux, ruff et mypy propres) : module `src/orchestrator/features/mouvements.py` — primitives de déplacement détenues exclusivement par la SF (§9.3) : `verrou_projet` (flock doctrine V1, timeout 5 s / sondage 0.05 s, espace machine `.orchestrator/locks/projet.lock`) ; `deplacer_vers` (arc validé contre le graphe effectif §3.6 ou les arcs structurels — décision D14, verrou humain `delivery → completed` D17, annulation §4.5/D22 depuis toute position sauf `completed` ; entrée en `blocked` depuis les sept étapes d'exécution avec **position pré-blocage écrite avant le mouvement** D21 ; sortie vers la position consignée uniquement, champs nullifiés après le rename selon l'invariant §9.4) ; `revenir_en_backlog` (remède §4.2 réservé aux dossiers **jamais admis**, verdict recalculé D27) ; `localiser` (parcours des positions connues). Garanties §11.3/E8.1 : confinement structurel composante par composante, liens symboliques refusés jamais suivis, `os.rename` atomique sous verrou, écritures de contrat temporaire → fsync → `os.replace`. Erreurs dédiées (`MouvementRefuseError`, `FonctionnaliteIntrouvableError`, `VerrouIndisponibleError`) sur la hiérarchie V1, protections V1 réutilisées (`StorageError`, `UnsafePathError`). Tracé journal : la consignation JSONL précède le mouvement via la couche activités (E10.3/E10.5, ADR-039) — le moteur est la primitive filesystem pure (C1). **E10.3 livré le 22 décembre 2026** (jalon vert : suite complète passée — 491 tests dont 38 nouveaux, ruff et mypy propres) : paquet `src/orchestrator/journal/` — journal JSONL append-only par projet `<racine>/.orchestrator/journal/events.jsonl` (§12, conception §3.1), séparé du journal V1 (aucun partage de fichier) ; onze catégories §12 en ensemble clos (`CategorieJournal` — aucune catégorie ajoutée, D31 point 5) ; criticité portée : « Transitions » et « Déplacements de dossiers » (D24 — l'événement précède tout mouvement) et « Démarrage et fin des exécutions » (D25 — helpers `consigner_demarrage_execution`/`consigner_fin_execution` à clés garanties `run_id`/`phase`, types de terminaison normale/anormale/forcée, détection `executions_sans_termine` pour §8.5) ; catégories critiques écrites de façon synchrone (flush + fsync), ajout atomique en mode O_APPEND sans verrou projet (aucune interblocade avec le moteur de mouvements) ; conservation sans suppression automatique (§12) — aucune API de purge, rotation ou troncature exposée (test d'introspection), conservation indépendante du remplacement des livrables (§8.3) ; constats persistants consignés une fois jusqu'à résolution (D31/ADR-031) : `consigner_constat` saute les constats déjà ouverts (sonde de non-répétition testée sur cinq ticks), `resoudre_constat` marque la résolution (toute transformation mettant fin au constat), `constats_ouverts` reflète l'état courant recalculé ; replay strict (`lire_evenements` — ligne non conforme : `CorruptProjectDataError`, messages sans fuite de chemin) ; confinement §11.3/E8.1 : liens symboliques refusés sur l'espace machine, le dossier journal et le fichier ; horodatages UTC à la seconde suffixés `Z` (convention V1, source unique `utc_now`) ; sérialisation canonique JSONL — ordre de clés fixe, Unicode non échappé, contrat clos `extra="forbid"` (D7) ; base du curseur incrémental (`taille_octets` — cache recalculable D40, câblage au scanner en E10.4). **E10.4 livré le 22 décembre 2026** (jalon vert : suite complète passée — 527 tests dont 37 nouveaux + 1 skip documenté, ruff et mypy propres) : paquet `src/orchestrator/scanner/` — détecteur pur (D12) : ne mute jamais le filesystem des fonctionnalités, n'écrit que dans l'espace machine (intentions C4, constats §12/D31, curseur D40) ; sept passes déterministes (D40/conception §6.2) : inventaire racine (§9.1 — élément inattendu signalé, jamais supprimé), listing/noms/jumeaux (§4.1/D28 au niveau répertoire), admission recalculée en `ready` (§4.2/D7 — verdicts jamais stockés D27), cohérence position/graphe (étape désactivée occupée → intention `desactivation_etape` §3.5/D21 ; invariants §9.4 vérifiés à chaque passe ; déplacements manuels hors arcs §11.1 — identifié par le journal → intention `remise_en_place`, non identifié → abstention, jamais de mouvement arbitraire), suppressions (§11.2/D24 — le journal est la mémoire indépendante → intention `reconstruction`), reprises autorisées (§8.4 — événements « Reprises »/« Décisions humaines » non soldés, convention `autorisation: "deblocage"` → intention `reprise_bloquee`), élection (§§5.1–5.3 — ordre alphabétique des points de code, gardes dérivées du filesystem : aucune étape d'exécution occupée ni `blocked` — aucune lecture d'état Temporal) ; contrat d'intentions C4 clos (conception §6.3 — `intent_id` uuid4, six natures sans ajout, clés canoniques `from`/`to`, `tick_id`) avec émission à création exclusive et déduplication par couple (projet, fonctionnalité) — idempotence D40 ; single-flight non bloquant (`locks/scanner.lock`, « missed tick » sûr par idempotence §10) ; constats D31 : catégories existantes du §12 (ensemble clos, aucune catégorie neuve), écriture une fois jusqu'à résolution + résolution automatique à la disparition de la condition (sonde de non-répétition testée sur cinq ticks) ; boucle asyncio unique : configuration relue à chaque cycle (§15/D20 — l'intervalle s'applique au tick suivant), registre de projets D44, arrêt gracieux §8.5, projet en échec constaté sans stopper les autres ; curseur de journal (cache recalculable D40, jamais une vérité concurrente §11.2) ; confinement §11.3/E8.1 : liens symboliques refusés sur l'espace machine, les répertoires d'étape et les fichiers pending ; conventions de journal documentées pour E10.5/E10.8 (mouvements : catégorie « Déplacements de dossiers » avec charge utile `source`/`cible` ; autorisation de débllocage : « Reprises »/« Décisions humaines » avec `autorisation: "deblocage"`) ; skip documenté : jumeaux physiques impossibles sur un filesystem macOS insensible à la casse et à la normalisation — détection couverte au niveau pur (E10.1) et sonde runtime qui l'exécutera sur filesystem distinctif (CI Linux). **E10.5 (intentions + câblage Temporal) est le prochain jalon.**

### Phase 1 — Fondations filesystem (ni Temporal ni Goose)

- **E10.1 — Modèle de domaine et configuration** *(M)* : entité fonctionnalité (positions dérivées du graphe §3.6), parseur/validateur du contrat `feature.yaml` (liste close, `extra="forbid"`, gel après `analysis`, invariant `position_pre_blocage`), normalisation NFC + validité/jumeaux des noms (§4.1, D28), lecteur du `project.yaml` racine (D34), reconnaissance du dossier `recipes/` racine (D37), extensions de configuration (étapes activées, surcharges par projet, modes de validation, intervalle). *§15 : création en `backlog`, admission `ready`, contrat conforme, noms invalides détectés/tracés.*
- **E10.2 — Moteur de déplacements contrôlés** *(L)* : primitives de mouvement détenues exclusivement par la Software Factory (§9.3), atomicité (rename + verrous flock), écriture préalable de `position_pre_blocage` (D21), gestion `blocked`/`cancelled`, dépôts directs (régime non-électible §4.2), confinement sécurité hérité d'E8.1 étendu (§11.3). Sondé par une variante de `concurrency_probe.py` adaptée aux mouvements.
- **E10.3 — Journaux de déplacements et conservation** *(M)* : JSONL append-only par projet (§12), catégories critiques « Transitions » et « Déplacements de dossiers » (D24), événements début/fin obligatoires (D25), constats persistants loggués une seule fois (D31), doctrine best-effort assumée et testée (manifeste avant journal).

### Phase 2 — Le détecteur

- **E10.4 — Scanner périodique** *(L)* : tick planificateur (défaut 60 s, plancher 5 s, valeur globale statique, changement pris en compte au tick suivant sans révision — D20/D26), détecteur pur émettant des intentions **sans mutation** (D12), idempotence garantie, parcours limité à la racine du projet (D33). Détections : dossiers nouveaux/déplacés/manquants/incohérents, recalcul d'admission à `ready` (D27), étape désactivée occupée → intention `blocked` (D21), nom invalide/jumeau → disposition humaine (§4.1). Intentions écrites dans `.orchestrator/intents/` (C4). Latences bornées documentées (§10).

### Phase 3 — Exécuteur et orchestration (Temporal entre en scène)

- **E10.5 — Traitement des intentions et câblage Temporal** *(XL)* : launcher unique (D12), exactement-fois par identifiant de workflow, sérialisation des ticks et validation de l'intention au lancement (solde §14 pt 7 tel que conçu en P0.a), séquentialité par projet (§5.1), sélection alphabétique (§5.2), blocage global et levée (§5.3), mouvements via les primitives E10.2, modifications de config prises en compte après la Recipe en cours (§3.5). Validation : serveur Temporal réel (C1) + injection de pannes.
- **E10.6 — Reprise par position** *(L)* : taxonomie erreur technique / échec fonctionnel (§8.1), aucun comptateur de tentatives (§8.2), reprise uniquement sur autorisation depuis l'interface détectée au tick suivant, granularité étape entière, boucle `correction → test` obligatoire, circuit de reprise de `delivery`, remplacement des livrables à la reprise (§8.3) — table du §8.4 implémentée cellule par cellule, test par cellule.
- **E10.7 — Moteur d'exécution et cycle de vie Goose** *(XL, dépend de G2)* : activités Temporal propriétaires du cycle de vie Goose (§13), référence de Recipe épinglée au lancement et consignée aux journaux (§6.2, D29), horizon par lancement (retries et rejeux à la règle uniforme), exécution sans terme classée erreur technique avec borne de durée (C5), arrêt depuis l'interface avec escalade gracieuse → forcée, terminaison de l'arbre de processus complet Subrecipes compris, hygiène de redémarrage (journal comme mémoire indépendante — D24). Si C3 reste négatif en CI : faux-exécuteur déterministe derrière le contrat G2.

### Phase 4 — Validation et boucle humaine

- **E10.8 — Validations par type de tâche** *(L)* : squelette de critères des sept types (§7.1), contrôles déterministes jamais délégués à Goose (« celui qui exécute le travail ne juge pas son résultat »), modes défaut Humain/Automatique/Mixte + surcharges projet sans supprimer l'approbation humaine obligatoire de `delivery` (§7.4), flux d'approbation/refus → `blocked` (§7.3), `completed` seulement après approbation (§4.4), annulation depuis tout état sauf `completed` avec levée du blocage global (§4.5, D22).

### Phase 5 — Intégrité et reconstruction

- **E10.9 — Déplacements et suppressions accidentels** *(L)* : enquête d'abord (§11.1), restauration des déplacements, reconstruction depuis les catégories critiques du journal (§11.2, D24) — nom/identifiant/position restaurés, `feature.yaml` conforme, contenus gelés restitués tels quels après `analysis`, cas pré-gel → YAML vide conforme + régime non-électible jusqu'à complétion humaine, livrables régénérés plutôt que copiés, tout tracé, visibilité journal/interface uniquement (pas de notifications — D5/D16), `integrity_check` durci sans jamais supprimer automatiquement.

### Phase 6 — Interface

- **E10.10 — Interface web** *(L)* : poursuite HTMX/Jinja2 (htmx vendorisé, zéro CDN — doctrine D3) : vue des fonctionnalités par position, motifs de non-admission visibles, constats persistants, formulaires d'approbation/refus, autorisations de reprise, bouton d'arrêt avec retour d'escalade, retour manuel en `backlog` des non-admis (atomique/tracé/loggué), annulation, réglage de l'intervalle. Glisser-déposer manuel n'autorise jamais rien (§4.2). Écrans projets V1 préservés. Portée enrichie de la vision propriétaire (D37) : assistant de création de projet avec dépôt de Recipes — validation (`goose recipe validate`, `--render-recipe`), emprientement SHA-256, écriture write-once, traçage initial au journal.

### Phase 7 — Durcissement et livraison (miroir d'E8)

- **E10.11 — Recette finale et livraison** *(M)* : audit de confinement sur toutes les surfaces nouvelles, probes de concurrence multi-projet (scanner vs exécuteurs), revue sécurité, README et ADR mis à jour, puis :
  - **matrice de couverture §15** (chaque critère → test/script qui le démontre — E1) ;
  - parcours fonctionnel scripté sur un **projet de démonstration dédié, jetable et tracé** (E2) ;
  - preuve de reproductibilité en venv frais depuis l'archive ;
  - livraison `software-factory-v2-e10.zip` + rapport en sections A–F + empreinte consignée **hors archive** ; archives antérieures intanches.

## 4. Dépendances

```
P0.a ──┬──> E10.1 ──> E10.2 ──> E10.3 ──> E10.4 ──> E10.5 ──┬──> E10.6 ──> E10.8 ──> E10.10 ──> E10.11
P0.b ──┘                                        (G2 ici) └──> E10.7 ─────┘          E10.9 ╱
P0.c (parallèle, informel)                                                         ↗
```

Première valeur démontrable dès la fin d'E10.4 : le scanner voit, diagnostique et trace — sans encore exécuter.

## 5. Livrables de traçabilité

- Spécification 03 (référence fonctionnelle) — révisions et historique inchangés par ce plan ;
- D36 / ADR-036 (méthodologie), D37 / ADR-037 (Recipes par projet), D38 / ADR-038 (Goose et CI) au registre et à l'index ;
- ce document, mis à jour au fil des jalons (case cochée, date, commit) ;
- ADR techniques issus de P0.a (numérotation **D39+** — D37 et D38 ayant été consommés par les arbitrages C2/C3 du 2026-12-21).
