# Journal des versions

Ce projet adhère aux principes de [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
et au versionnage sémantique. Les décisions de conception sont consignées dans
`DECISIONS.md` et `docs/adr/` ; la spécification de référence porte sa propre
révision (actuellement **0.24**).

## [0.2.0] — 2026-12-27

Première version du cœur fonctionnel V2 : pipeline validé de bout en bout
(moteur factice déterministe), stock de Recipes au niveau de l'application,
interface d'administration complète.

### Ajouté

- Regroupement des douze positions sous `states/` à la racine projet
  (ADR-045/D45, spécification rév. 0.22) — helpers centralisés
  `repertoire_etats()` / `chemin_position()`.
- Stock atelier de Recipes unique au niveau de l'application
  (`storage.recipes_root`, défaut `recipes/` à la racine du dépôt —
  ADR-046/D46, spécification rév. 0.23) : une seule version disponible par
  étape, partagée par tous les projets ; traçage global des publications au
  journal `logs/config-changes.jsonl` (append-only, fsync).
- Réglages `storage.recipes_root` et `logging.root` ancrés sur la racine du
  dépôt ; `factory.temporal.task_queue` rendu effectif (le lanceur et le
  worker lisent la configuration).
- Formulaires d'administration — création et modification miroir — avec
  sélection des Recipes par étape : boutons radio natifs mutuellement exclusifs
  (zéro JavaScript, D3), pré-cochés sur le défaut global (création) ou les
  valeurs effectuelles (modification) ; seuls les écarts sont persistés en
  `surcharges.recipes` (§3.4/D44) ; validation stricte avant tout effet de
  bord (patterns D42 + présence réelle au stock) — ADR-047/D47.
- Scénarios d'intégration Temporal isolés : file de tâches dédiée par
  exécution, stock et journaux hermétiques (plus de vol de workflows par un
  worker partagé).

### Modifié

- Squelette projet : plus de dossier `recipes/` projet (D46) — racine close
  réduite à `states/`, `project.yaml`, `.orchestrator/` ; whitelist du scanner
  alignée.
- Résolution des références de Recipes depuis le stock atelier (paramètre
  d'exécuteur `racine_recettes`) ; erreur explicite si absente.
- `publier_recipe` cible le stock et exige `repertoire_logs` (plus de repli
  silencieux vers le dépôt).
- Section « Déposer une Recipe » retirée des formulaires : la publication
  passe par la route dédiée `POST /usine/publication` (write-once §9.2, oracles
  Goose, empreinte SHA-256 consignée au journal global) — ADR-047/D47,
  spécification rév. 0.24.

### Archivé

- Cinq scripts d'acceptation E10 placés sous `scripts/archive/` (audit de
  confinement, parcours fonctionnel, sonde de concurrence multi-projets,
  spikes G2/G6), avec charte et mapping vers leurs équivalents pytest.
  Conservés : `concurrency_probe.py`, `livrer_e10_11.py`, `e2e_demo.sh`.

### Sécurité

- Stock atelier de Recipes : `resoudre_reference` refuse tout lien symbolique
  (maillons du chemin, `recipe.yaml`, tout élément du bundle) et calcule
  l'empreinte d'exécution sur le manifeste canonique du bundle — Subrecipes
  comprises, alignée sur l'empreinte publiée (§9.2).
- Configuration applicative (`configuration/application.yaml`) : éditions du
  registre et de l'intervalle sérialisées par verrou `flock` (verrou système
  hors dépôt, mode 0600, `O_NOFOLLOW`, attente 5 s) ; retours arrière
  désormais atomiques (`mkstemp` + `fsync` + `os.replace`).
- Changements de configuration consignés au journal global
  `logging.root/config-changes.jsonl` : création de projet, modification des
  surcharges, intervalle de scan, suppression de projet — suppression physique
  refusée sans trace au journal ; suppression refusée si des workflows Temporal
  sont encore ouverts pour le projet (`workflows_ouverts` du lanceur).

### Vérifié

- Pipeline de bout en bout sur projet live : backlog → ready → élection →
  Temporal → sept étapes exécutées avec références épinglées (D29) → portes
  humaines → delivery → approbation → completed (workflow Temporal COMPLETED,
  six exécutions à terminaison normale).
- Sept Recipes méthodologiques validées aux doubles oracles Goose
  (`goose recipe validate` + `--render-recipe`), résolvables avec empreintes.
- Stock livré : test de cohérence `tests/test_stock_recipes_livre.py` sur
  les 49 YAML de `recipes/` (placeholders ↔ paramètres, `default` des
  optionnels, mapping par défaut résolu vers le stock).
- Suite de tests : 795 passés / 1 skip légitime ; ruff et mypy clean
  (48 fichiers sourcés).

### Limites connues

- Moteur d'exécution encore `factice` par défaut ; le basculement `goose`
  reste à répéter une fois avant production.
- Publication des Recipes sans interface navigateur (route API uniquement —
  ADR-047/D47).
- Pas d'authentification (ADR-005/D5) : usage local mono-propriétaire assumé.

## [0.1.0] — 2026-12-23

Base V1 + jalons E10.1 à E10.11 (« recette finale » : scripts d'acceptation,
matrice de couverture §15, traçabilité). Voir `docs/rapport-recette-e10.md`
et `docs/matrice-couverture-e10.md`.