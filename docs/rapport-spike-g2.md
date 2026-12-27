# Spike G2 (P0.b) — contrat d'invocation Goose sur le CLI réel

> **Document historique** — état arrêté au **22 décembre 2026** (spike clôturé). Le script PoC est archivé sous `scripts/archive/spike_g2_contrat_invoquer.py` (voir `scripts/archive/README.md`). Les décisions D45/D46/D47 et la version 0.2.0 sont décrites dans [`CHANGELOG.md`](../CHANGELOG.md).

- **Ouverture** : 22 décembre 2026 — **clôturé le même jour** (six passages du PoC)
- **Statut** : contrat validé sur le CLI réel 1.57.0 — **D1 levée, aucune surprise** ; O3 résolu
  (sixième passage : flux `message`/`complete`) ; ne reste que l'arbitrage propriétaire O5
  (avant E10.11 Tier 3)
- **Porte de sortie** : **D1** — surprise ou échec → arbitrage du propriétaire avant E10.7
- **Périmètre** (plan §3, P0.b) : lancement par référence épinglée, capture des événements
  début/fin, terminaison de l'arbre de processus complet avec escalade gracieuse → forcée
  (§8.5), visibilité des Subrecipes ; tranche aussi **O5** (canaux d'installation, D38 pt 3)
  et revérifie les bornes provisoires **C5** (O4).

## 1. Surface CLI — faits vérifiés

Goose **1.57.0** installé sur la machine du propriétaire (`~/.local/bin/goose`, binaire
autonome — D38). Surface explorée le 22 décembre 2026 (`goose --help`, `goose run --help`,
`goose info`) : **conforme à ADR-038** (`run --recipe <nom ou chemin>`, `--params`,
`--sub-recipe`, `--render-recipe`, `recipe validate`) et **étendue** par les découvertes
suivantes, dont deux déterminantes pour le contrat :

| Capacité | Forme CLI 1.57.0 | Usage au contrat (E10.7) |
|---|---|---|
| Exécution par Recipe | `goose run --recipe <NOM ou CHEMIN_ABSOLU>` | référence épinglée → chemin absolu résolu (D42) |
| Paramètres | `--params CLE=VALEUR` (répétable) | paramètres d'étape (`parametres`) |
| Subrecipes | `--sub-recipe <chemin local ou GitHub>` (répétable) | D37 pt 4 — même dossier que le bundle |
| Rendu (oracle) | `--render-recipe` — imprime la Recipe rendue sans l'exécuter | fidélité avant exécution (D38 pt 4) ; remplace le paramètre |
| Explication | `--explain` — titre, description, paramètres | consignation au journal (traçabilité) |
| Exécution automatisée | `--no-session` — sans fichier de session | hygiène des runs automatisés (§8.5) |
| **Flux d'événements** | `--output-format text \| json \| stream-json` | événements début/fin + **matière de O3** (détection de silence) |
| Statistiques | `--stats` — statistiques de génération après run | consignation optionnelle au journal |
| Validation (oracle) | `goose recipe validate` | fixtures dorées CI Tier 1 (D38 pt 4) |
| Version | `goose --version`, `goose info` | plancher 1.57.0 (D38 pt 1) — consigné à chaque lancement |

**Anti-dérive** : `goose update` existe (avec `--canary`) — **interdit en recette** (D38 pt 2) ;
toute montée de version est un événement gouverné impliquant une nouvelle version plancher testée.

### Schéma Recipe 1.57.0 — extraction statique de la table de chaînes du binaire

Après les erreurs de schéma des premier et second passages (la validation serde révèle ses
champs requis un par un : « missing field `key` », puis « missing field `input_type` »), le
schéma complet a été extrait **sans exécuter Goose** (`strings` sur le binaire installé) :

- **RecipeParameter** (6 champs — « struct RecipeParameter with 6 elements ») : `description`,
  `key`, `input_type` (`string | number | boolean | date | file | select`), `requirement`
  (`required | optional | user_prompt`), `default`, `options` ;
- **Recipe** (13 champs) : `version`, `title`, `description`, `instructions`, `prompt`,
  `extensions`, `settings` (`goose_provider`, `goose_model`, `max_turns`), `activities`,
  `author`, `parameters`, `response` (`json_schema`), `sub_recipes`, `retry` ;
- **SubRecipe** : `name`, `path`, `values`, `sequential_when_repeated` observés (struct à
  5 éléments — cinquième champ non identifié) ;
- **RetryConfig natif** : `max_retries`, `timeout_seconds`, `on_failure_timeout_seconds`
  (variables d'environnement `GOOSE_RECIPE_RETRY_TIMEOUT_SECONDS`,
  `GOOSE_RECIPE_ON_FAILURE_TIMEOUT_SECONDS`) — la SF conserve sa propre politique de rejeu
  (§8.1/§8.3 — Temporal) ; le moteur SF ne fixe pas ces variables ;
- **Rendu** : moteur de templates **minijinja** (Jinja2) présent dans le binaire — syntaxe
  d'interpolation `{{ paramètre }}` (à confirmer par le rendu du prochain passage) ;
- **GOOSE_MODE** : `Auto` (défaut), `Approve`, `Smart Approve`, `Chat` — modes d'usage des
  outils ; constat pour E10.7, sans effet sur le contrat d'invocation lui-même.

## 2. Contrat attendu (§8.1) → mapping CLI réel

Le contrat minimal de conception (`lancer` / `surveiller` / `arreter`) se mappe sans friction
sur la surface observée — le PoC en valide chaque maillon :

| Élément du contrat | Mapping CLI réel (à confirmer par observations §4) |
|---|---|
| `lancer(reference, dossier_fonctionnalité, parametres)` → handle | résolution `<bundle>@<libellé>#<sha256>` (D42) → chemin absolu `recipes/<bundle>/<libellé>/recipe.yaml` + revérification SHA-256 → `Popen(["goose", "run", "--recipe", <absolu>, "--params", ..., "--no-session"], start_new_session=True)` → handle `{pid, pgid, run_id, référence épinglée}` consigné dans `runs/<run-id>.json` (§8.2 — suivi technique jetable) |
| `surveiller(handle)` → événements début/fin | code de sortie + flux `stream-json` (O3) ; **les événements critiques début/fin du journal restent propriété des activités SF** (D25 — Goose n'est pas la mémoire indépendante) |
| `arreter(handle, escalade)` | SIGTERM au **groupe de processus** (`start_new_session` — pgid == pid de l'enfant) → délai borné `grace_period_s` (C5 : 60 s provisoires) → SIGKILL au groupe ; **chaque cran consigné aux journaux**, sans identité d'acteur (D16, §8.4 conception) |
| Arbre complet, Subrecipes compris (§6.2/D25) | terminaison par groupe (`killpg`) — l'inventaire `ps` du PoC observe les enfants réels (serveurs MCP, outils) pendant l'exécution |
| Référence épinglée au lancement et consignée (D29) | empreinte SHA-256 calculée/revérifiée à `lancer` (rôle du spike selon `features/recipes.py`) ; référence + version Goose consignées au journal |

## 3. PoC — `scripts/archive/spike_g2_contrat_invoquer.py`

Script autonome (stdlib uniquement, aucun secret lu ni écrit) : il crée son propre projet de
démonstration au D42 dans un scratch, exécute six sondes et écrit un rapport d'observations
JSON + un résumé lisible.

```bash
.venv/bin/python scripts/archive/spike_g2_contrat_invoquer.py [--dossier-scratch DIR]
                                                      [--delai-signal S]   # défaut 3 s
                                                      [--grace-s S]        # défaut 15 s (C5 prod : 60)
```

| Sonde | Ce qu'elle observe | Contrat validé |
|---|---|---|
| `version` | `goose --version`, comparaison au plancher 1.57.0 (D38 pt 1) | traçabilité de version au lancement |
| `empreinte` | résolution `<bundle>@<libellé>#<sha256>` → chemin absolu + revérification | référence épinglée (D42/D29) |
| `validate` | `goose recipe validate` sur fixture valide **et** YAML invalide | oracle de schéma (D38 pt 4) ; codes de sortie d'échec |
| `rendu` | `--render-recipe --params salutation=PONG-RENDU` + `--explain` | fidélité du rendu, remplacement de paramètres (D38 pt 4) |
| `resolution_impossible` | `--recipe <chemin absent>` — rendu d'erreur et code de sortie | chemin d'échec de résolution (réf. épinglée cassée) |
| `dynamique` | run réel en **groupe de processus** : inventaires `ps` (arbre complet), flux `stream-json`, puis SIGTERM au groupe → délai mesuré jusqu'à mort, escalade SIGKILL bornée si besoin | signaling et escalade (§8.5/C5) ; arbre Subrecipes/MCP (D25) ; **O3** |

## 4. Observations

### Premier passage — 22 décembre 2026 (défaut de fixture corrigé depuis)

Exécution par le propriétaire : `.venv/bin/python scripts/archive/spike_g2_contrat_invoquer.py`
(rapport JSON conservé dans le scratch `spike-g2-h_qkkg62`). Les faits bruts d'abord, les
verdicts ensuite (§5) — c'est l'ordre de preuve exigé par la porte D1.

| Sonde | Faits observés | Lecture contrat |
|---|---|---|
| `version` | 1.57.0, code 0 — plancher D38 atteint | traçabilité de version au lancement : exploitable |
| `empreinte` | référence `<bundle>@<libellé>#<sha256>` résolue en chemin absolu, revérifiable | référence épinglée (D42/D29) : **validée** |
| `validate` | fixture au schéma 1.57.0 incomplet → code 1 : « parameters[0]: missing field `key` » ; YAML invalide → code 1 : « title: invalid type: sequence, expected a string » | **oracle de schéma confirmé** — messages explicites et actionnables (D38 pt 4) ; le champ de paramètre est `key` (pas `name`) — fixture corrigée depuis |
| `rendu` / `explain` | codes 1 sur la même erreur de schéma (`missing field key`) | fidélité du rendu non encore observée — second passage requis |
| `resolution_impossible` | code 1 : « Failed to read recipe file <absolu> : No such file or directory (os error 2) » | chemin d'échec de résolution : **validé** — rendu d'erreur clair, code non nul |
| `dynamique` | Goose terminé avant le signal (code 1 — même erreur de schéma au démarrage) ; arbre observé à t = 0 (processus Goose, ppid = script sonde) | signaling / arbre complet / flux `stream-json` non encore observés — second passage requis |

**Enseignement retenu pour le contrat** : les erreurs de Goose sont explicites, en une ligne
sur stderr, avec code de sortie non nul — l'activité `RunRecipe` d'E10.7 peut les consigner
telles quelles aux journaux (D25) sans analyse supplémentaire.

### Second passage — 22 décembre 2026 (nouveau champ requis révélé)

« parameters[0]: missing field `input_type` » — la validation serde confirme le schéma
extrait depuis (§1) ; fixture complétée en conséquence (`input_type: string`,
`requirement: optional`, interpolation Jinja2 `{{ salutation }}`).

### Troisième passage — 22 décembre 2026 (schéma validé ; prompt headless révélé)

| Sonde | Faits observés | Lecture contrat |
|---|---|---|
| `validate` | valide → **code 0** : « ✓ recipe file is valid » ; invalide → code 1 | oracle de schéma **validé** — succès net sur stdout, erreurs sur stderr |
| `render` | code 0 ; **paramètre remplacé = True** — `{{ salutation }}` → « PONG-RENDU » ; recette rendue réémise en YAML avec `version: 1.0.0` injecté | fidélité Jinja2 **validée** (D38 pt 4) — `--render-recipe` oracle fiable |
| `explain` | code 0 ; titre, description, paramètres avec type/exigence/défaut + **paramètre intégré `recipe_dir`** (chemin absolu du dossier de la recette) | métadonnées consignables au journal ; une Recipe peut référencer son propre dossier (assets, Subrecipes) |
| `resolution_impossible` | code 1 : « Failed to read recipe file … (os error 2) » | revalidé ✓ |
| `dynamique` | session créée sur le modèle configuré (Qwen4-35B-A3B-oQ6h-mtp, provider `custom_mac-studio-eth-8000` — connectivité non prouvée, l'erreur survient avant tout appel modèle) puis **code 1 : « no text provided for prompt in headless mode »** ; stdout contaminé par la bannière ASCII malgré `--output-format stream-json` (lignes non-JSON) | l'invocation headless **exige un prompt explicite** (`-t`, `-i` ou stdin) — fixture corrigée ; **stdout n'est pas du JSONL pur** : la capture d'événements d'E10.7 doit filtrer les lignes non-JSON (ou évaluer `--quiet`) |

**Deux enseignements pour le contrat** :
1. Invocation headless canonique : `goose run --recipe <absolu> [--params CLE=VALEUR]…` —
   la Recipe est une **configuration d'agent** ; son prompt provient du champ `prompt:` du
   schéma (`-t/--text` est **mutuellement exclusif** avec `--recipe`, quatrième passage) ;
   sémantique `instructions` vs `prompt` : à confirmer en E10.7 ;
2. Sous `stream-json`, stdout contient la bannière de démarrage — le parseur du PoC classe
   déjà les lignes non-JSON (`<non-json>`) ; E10.7 héritera de ce filtrage.

### Quatrième passage — 22 décembre 2026 (conflit clap : `--recipe` × `--text`)

Code de sortie **2** — erreur d'usage (distincte des erreurs d'exécution, code 1) :
« the argument `--recipe <...>` cannot be used with `--text <TEXT>` ». Le prompt ne vient
donc pas de `-t` lorsqu'une Recipe est fournie : il provient du **champ `prompt:`** du
schéma (ou de stdin) — fixture corrigée en conséquence (`instructions` = consignes d'agent,
`prompt:` = tour utilisateur avec interpolation Jinja2). `cwd` au dossier de la
fonctionnalité conservé (contrat).

**Fait contrat** : code 2 = erreur d'usage CLI (arguments), distinct de l'échec d'exécution
(code 1) — E10.7 peut distinguer « mauvaise configuration » d'« échec du run ».

### Cinquième passage — 22 décembre 2026 (signaling : données définitives)

| Fait | Observation | Lecture contrat |
|---|---|---|
| Survie | Goose vivant à t = 3 s (6 inventaires `ps`, t = 0 → 2,77 s) — appel modèle local en cours, aucune erreur avant signal | le run headless avec `prompt:` de la Recipe atteint bien l'exécution |
| **SIGTERM → mort** | **0,02 s**, code de sortie -15 (tué par le signal), escalade **gracieuse** — SIGKILL jamais nécessaire | **C5/O4 validés** : `grace_period_s = 60 s` est une borne largement confortable (marge de plus de trois ordres de grandeur) |
| Arbre de processus | un **processus unique** sur tous les inventaires (goose, ppid = script sonde) — aucun enfant MCP/extension observé sur ce run | `killpg` demeure le mode terminaison canonique (défensif — Subrecipes/extensions peuvent engendrer des enfants) ; l'arbre peut être monoprocessus |
| `cwd` | la bannière confirme le dossier de travail = dossier de fonctionnalité (`fonctionnalite-demo`) | contrat respecté : le moteur tourne dans le dossier de la fonctionnalité |
| `stream-json` stdout | 4 lignes, **toutes non-JSON** (bannière ASCII) — aucun événement émis avant le signal | O3 résolu partiellement : stdout non JSONL pur confirmé (filtrage obligatoire) ; structure d'événements en attente d'un run complété naturellement |

**Statut O3** : `--output-format stream-json` existe et la contamination par la bannière est
confirmée (filtrage des lignes non-JSON obligatoire), mais aucun événement JSON n'a été observé
avant le SIGTERM. Un run se terminant naturellement (modèle local répondant) la révélerait —
sixième passage possible : `--delai-signal 120` (borné, ~2 min).

### Sixième passage — 22 décembre 2026 (complétion naturelle : O3 résolu)

`--delai-signal 120` : le modèle local (Qwen4-35B-A3B, provider `custom_mac-studio-eth-8000`)
**a répondu** — le run s'est terminé naturellement avant tout signal, **code de sortie 0**.

| Fait | Observation | Lecture contrat |
|---|---|---|
| Code de sortie succès | **0** — terminaison naturelle, aucun signal | codes de sortie complets : 0 = succès, 1 = échec d'exécution, 2 = erreur d'usage |
| Structure `stream-json` | lignes 0-3 : bannière ASCII (non-JSON) ; puis **7 événements `{"type":"message"}`** (streaming de la réponse — fragments de raisonnement puis texte « PONG-SPIKE-G2 ») et **1 événement `{"type":"complete"}`** (`total_tokens`, `input_tokens`, `output_tokens`) | **O3 résolu** : flux JSONL exploitable après filtrage — `message` = progression, `complete` = fin de run ; statistiques de tokens consignables au journal (D25) |
| Sémantique `instructions` vs `prompt:` | le raisonnement du modèle confirme : « the system prompt says I'm an invocation probe » — `instructions:` = consignes d'agent (système), `prompt:` = tour utilisateur | sémantique confirmée empiriquement — recettes E10.7 : travail en `instructions`, tâche ponctuelle en `prompt:` |
| Détection de silence (§8.3) | horodatages des événements + dernier événement vu = signal de progression ; `complete` = terme | ADR technique possible sans changer la classification §8.1 : silence (aucun `message`/`complete`) = erreur technique → rejeu de l'étape |

**Verdict O3 : résolu.** La contamination par la bannière est systématique (4 lignes) — la
capture d'événements filtre les lignes non-JSON ; la structure `message`/`complete` suffit pour
la détection de silence (ADR §8.3, optionnelle) et la consignation des statistiques au journal
(D25).

## 5. Verdicts et points ouverts

- **O3 — flux d'événements Goose** : **résolu** (sixième passage). Le flux `stream-json`,
  après filtrage de la bannière (4 lignes non-JSON, systématiques), est un JSONL exploitable :
  événements `{"type":"message"}` (progression — streaming de la réponse) et
  `{"type":"complete"}` (terme du run + statistiques de tokens). La détection de silence peut
  reposer sur ce flux par ADR technique (§8.3, optionnel) — horodatage du dernier événement =
  signal de progression ; la classification §8.1 est inchangée (une exécution sans terme reste
  une erreur technique). Verdict : **résolu**.
- **O4 / C5 — bornes 7200 s / 60 s** : délai SIGTERM → mort mesuré = **0,02 s** (escalade
  gracieuse ; SIGKILL jamais nécessaire). Les 60 s de `grace_period_s` provisoires constituent
  une borne largement confortable — **confirmées en l'état**, aucune révision par ADR technique
  nécessaire (D36 pt 7). `max_duration_s = 7200 s` demeure une borne de politique (non testée
  directement — un run complet de recette ne relève pas du spike). Verdict : **validés**.
- **O5 — catalogue officiel des canaux d'installation** : **clos le 23 décembre 2026 par
  décision propriétaire**. Arbitrage : « Goose doit être un prérequis à son utilisation —
  l'installation n'est pas gérée par la fabrique, mais elle doit être prise en compte. »
  Prise en compte déjà en place : plancher de version consigné et vérifié à chaque lancement
  (D38 pt 1), échec explicite classé §8.1 en son absence (« prérequis externe ≥ 1.57.0 »),
  Tier 1 (faux-exécuteur) par défaut — la recette Tier 3 s'entend donc sur une machine où
  le propriétaire a installé Goose. Le catalogue des canaux n'a plus d'objet pour la
  fabrique ; le README (E10.11) documentera le prérequis. Verdict : _clos — propriétaire_.
- **Porte D1** : **aucune surprise identifiée sur six passages** — la surface CLI observée
  est conforme au contrat attendu de conception (§8.1) et à ADR-038 ; le mapping §2 est validé
  point par point (référence épinglée, oracles `validate`/`--render-recipe`, codes de sortie
  distingués — 0 succès, 1 échec d'exécution, 2 erreur d'usage, signaling au groupe avec grace
  mesurée). **D1 levée — E10.7 débloqué** ; les points restants (O3 run de complétion, O5)
  sont des précisions et non des obstacles au contrat.

## 6. Portée pour E10.7 (moteur d'exécution et cycle de vie Goose)

Le contrat étant validé (§2, §4-§5) : `goose.py` (exécuteur réel derrière le contrat
`ExecuteurRecipe`, D38) implémente exactement le mapping du tableau §2 — invocation canonique
`goose run --recipe <absolu> [--params CLE=VALEUR]…`, prompt porté par le champ `prompt:` de la
Recipe, `cwd` au dossier de la fonctionnalité ; le point de bascule reste `EXECUTEUR` au niveau
module dans `activites.py` (le faux-exécuteur demeure le défaut CI Tier 1 — fixtures dorées +
oracles `--render-recipe`/`recipe validate`). Les activités Temporal conservent la propriété du
cycle de vie (D12/§8.5) : c'est `RunRecipe` qui applique l'escalade SIGTERM → grace bornée →
SIGKILL par groupe (`killpg`), chaque cran consigné (D16) ; les erreurs une ligne de stderr
sont consignables telles quelles aux journaux (D25).

## 7. Prochaines étapes

1. ~~Exécuter le PoC~~ — **fait** (cinq passages, 22 décembre 2026 ; §4).
2. ~~Émettre le verdict D1~~ — **D1 levée, aucune surprise** (§5) ; C5/O4 validés en l'état.
3. ~~O3 run de complétion~~ — **fait** (sixième passage, `--delai-signal 120`) : code de
   sortie 0 au succès, structure d'événements `message`/`complete` — O3 résolu (§4-§5).
   L'ADR de détection de silence reste optionnel, à porter en E10.7 si souhaité (§8.3).
4. **O5** : ~~confirmation du catalogue officiel des canaux~~ — **clos le 23 décembre 2026**
   (décision propriétaire : prérequis externe, installation hors périmètre fabrique).
5. **E10.7** (moteur d'exécution et cycle de vie Goose) : **débloqué** — implémenter `goose.py`
   selon le mapping §2/§6.