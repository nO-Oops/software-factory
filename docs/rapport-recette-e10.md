# Rapport de recette E10.11 — Software Factory V2 (sections A–F)

> **Document historique** — état arrêté au **23 décembre 2026** (E10.11) pour les sections A à D, avant D45 à D62 : les compteurs cités sont ceux du document. Les sections **E** (reproductibilité venv frais) et **F** (livraison + empreinte) ont été exécutées et renseignées le **28 décembre 2026**, après la correction de l'audit correctif E10 — voir [`rapport-correction-audit-e10.md`](rapport-correction-audit-e10.md). À la version 0.2.0, la suite compte **975 tests passés + 1 skip documenté** — voir [`CHANGELOG.md`](../CHANGELOG.md) et [`conception-technique-e10.md`](conception-technique-e10.md). Les scripts de recette cités sont archivés sous `scripts/archive/`.

Référence : [ADR-036 pt 9](adr/ADR-036-methodologie-deploiement-e10.md) — recette de
Phase 7 ; [spécification 03](../specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md)
(§15 critères d'acceptation, §11.3 sécurité). Jalon vert : suite complète passée
(**684 tests + 1 skip documenté** à la date du document ; **975 + 1** à la version 0.2.0), ruff et mypy propres (52 fichiers source).

Date d'ouverture : 23 décembre 2026. Rédaction : session E10.11 — les sections C à F
consignent les observations des scripts de recette exécutés sur le serveur réel (C1).

## A. Périmètre et méthode

- **Périmètre** : jalons E10.1 → E10.10 livrés et commités (domaine `features/`,
  journaux §12, scanner D40, topologie Temporal D39, exécuteurs G2/§8.1, critères §7.1,
  interface usine + assistant D37), plus les portes P0.b (G2 — contrat d'invocation
  Goose, D1 levée) et P0.c (G6 — limites inter-projets, plafond câblé côté lanceur).
- **Méthode** : jalon vert continu (ADR-036 pt 2) ; chaque critère du §15 démontré par
  au moins un test déterministe — [`docs/matrice-couverture-e10.md`](matrice-couverture-e10.md)
  (livrable E1, 30 critères mappés). Recette sur serveur réel : scripts de la section
  ci-dessous, moteur factice (Tier 1) par défaut ; Tier 3 (`--goose`) documenté § D.
- **Hygiène** : aucun worker concurrent sur la file `software-factory` pendant les
  recettes (leçon E10.5) ; terminaison de tous les identifiants en fin de sonde
  (leçon G6) ; projets de démonstration jetables dans des scratchs imprimés.

## B. Audit de confinement et revue sécurité

Script : [`scripts/archive/audit_confinement_e10_11.py`](../scripts/archive/audit_confinement_e10_11.py)
— 31 sondes déterministes (Tier 1 : arbres temporaires, aucune dépendance Temporal/Goose),
exécutées le 23 décembre 2026. **Résultat : 30/31 sondes passées, 1 observation non
bloquante, 0 échec.** Rapport JSON : `/tmp/audit-e10-11.json`.

Verdicts par bullette du §11.3 :

| Exigence §11.3 | Verdict | Démonstrations (sondes) |
|---|---|---|
| Confinement des chemins | **Conforme** | `s2-lien-espace-machine`, `s3-*` (espace machine lié — refusé), `s5-traversee-refusee`, `s5-absolu-refuse`, `s7-reference-traversee` (motifs sans fuite de chemin — convention E8.1) |
| Protection contre les traversées | **Conforme** | `s4-nom-traversal` (nom = composante simple, jamais un chemin), `s5-*`, `s8-slug-inconnu-honnete` (routes : réponse honnête, jamais 5xx) |
| Contrôle des liens symboliques | **Conforme — 1 observation** | `s2-*` (journal), `s3-lien-repertoire-etape` (constat D31, jamais suivi), `s4-lien-dossier-fonctionnalite` (`localiser` refuse) ; **observation** `s7-observation-lien-recette` : un lien sur le point d'entrée d'une Recipe déposée **à la main** sous `recipes/` est suivi par la résolution D42 — atténué : `recipes/` n'est peuplé que par `publier_recipe` (write-once §9.2, sondes `s5-write-once`, `s6-*`), et l'accès en écriture à la racine du projet est déjà une frontière de confiance. Recommandation (non bloquante) : durcissement futur — refuser `is_symlink()` sur le point d'entrée résolu. |
| Écritures sécurisées | **Conforme** | `s5-empreinte-canonique` (SHA-256 64 hex, manifeste trié par octets), `s5-invalide-apres-ecriture` (validation **avant** toute écriture — D38 pt 4, aucun déchet), `s6-write-once-racine` (write-once D37) |
| Gestion des accès concurrents | **Conforme** | `s4-verrou-exclusif` (flock projet — second acquéreur refusé), single-flight scanner (D40, testé suite), plafond `max_concurrent_workflows` côté lanceur (câblage G6, tests + sonde § C) |
| États partiellement écrits | **Conforme** | `s2-replay-strict` (ligne corrompue → `CorruptProjectDataError`, sans fuite), doctrine D24 (journal avant mouvement — tests d'intégration), écritures atomiques mkstemp+fsync+replace (suite V1/E8.1) |

Balayage statique (sondes S1) : aucune injection de shell (`shell=True`, `os.system`,
`eval(`/`exec(`, pickle — bannis), aucun appel réseau dans `src/`, doctrine D3 vérifiée
(aucune URL externe dans les gabarits ni la feuille Tailwind compilée — test automatique
`test_tailwind_vendorise_ne_charge_rien_de_externe`).

**Revue sécurité — notes de modèle** : outil local mono-poste, sans authentification
(ADR-005 — assumé, interface sur localhost) ; Temporal en serveur de dev local (C1) ;
Goose prérequis externe (O5 — plancher 1.57.0 vérifié à chaque lancement, D38 pt 1) ;
aucune identité d'acteur dans les journaux (D16 — sondes web + parcours § D) ;
confidentialité : les motifs d'erreur n'exposent jamais de chemin absolu (convention
E8.1 — sondes S2/S7).

### Écarts de traçabilité relevés en revue du journal Tier 3 puis corrigés

La relecture du journal du passage Tier 3 (50 événements) a révélé deux écarts au §12,
corrigés dans la foulée et couverts par tests dédiés :

- **Approbations de portes non consignées** — le §12 impose la catégorie « Décisions
  humaines » ; les refus (§7.3) et autorisations de reprise (§8.4) étaient consignés,
  les approbations de portes (dont l'ancre delivery D30) n'étaient que des signaux.
  Corrigé : la route d'approbation consigne `decision: "approbation"` après délivrance
  du signal (miroir exact du refus — sans workflow ouvert, aucune entrée fantôme) ;
  clé distincte de `autorisation: "deblocage"` — la détection passe 6 du scanner
  (`_deblocages_non_soldes`) est inchangée. Test : `test_approbation_consigne_decision_humaine`.
- **Catégorie « Livraisons » jamais portée** — définie au contrat (§12) mais aucune
  consignation ne l'émettait. Corrigé : `deplacer_fonctionnalite` (primitive partagée
  activité + lanceur) consigne `Livraisons {source: delivery, cible: completed}` avant
  le mouvement (convention D24) — l'arc unique vers `completed` suit l'approbation
  humaine (§7.4/D30, verrou D17). Test : `test_move_folder_completed_consigne_livraisons`.

Vérifications croisées : suite complète **686 passed + 1 skip** (chaînes d'intégration
Temporal incluses — compteur à la date d'E10.11 ; **975 passed + 1 skip** à la version 0.2.0), ruff `src/ tests/ scripts/` et mypy propres, parcours Tier 1
revérifié **9/9** avec les nouveaux événements au journal (5 approbations consignées +
1 livraison, détection §8.4 inchangée). Le passage Tier 3 documenté en § D précède ces
correctifs — purement additifs (traçabilité), sans incidence sur les exécutions, les
validations ou les mouvements.

## C. Probes de concurrence multi-projet (scanner vs exécuteurs)

Script : [`scripts/archive/probe_concurrence_multi_projet.py`](../scripts/archive/probe_concurrence_multi_projet.py)
— P projets × N fonctionnalités, vrai service (worker + `boucle_scanner` 5 s +
`boucle_lancement` 1 s), plafond `< P` pour exercise le report silencieux (D44 pt 7) ;
échantillonnage filesystem 0,15 s (vérité terrain D24) ; approbation de `delivery` par
signal dès le gate (§7.4) pour libérer la capacité ; hygiène : terminaison de tous les
identifiants.

Commande (serveur C1 requis, aucun worker concurrent) :

```bash
podman start temporal   # si nécessaire — ports 7233/8233
.venv/bin/python scripts/archive/probe_concurrence_multi_projet.py \
    --projets 6 --par-projet 2 --plafond 4 --duree-max 300
```

Critères démontrés : §5.1 (séquentialité par projet), §5.2 (ordre alphabétique),
§12/D44 pt 7 (plafond — jamais dépassé à l'échantillonnage), interference scanner vs
exécuteurs (aucune anomalie de déplacement, toutes les chaînes en `completed/`).

**Observations — exécution du 23 décembre 2026 (utilisateur, serveur C1 réel)** :

- **Verdict : code 0 — aucune violation.** Plafond observé : **4** (borné 4 — atteint
  puis respecté à chaque échantillon) ; séquentialité §5.1 tenue (jamais deux
  fonctionnalités simultanées dans un projet) ; ordre §5.2 conforme (élections
  `f-a*` avant `f-b*` dans chaque projet) ; **12/12 chaînes complétées en 8,6 s**
  (6 projets × 2 fonctionnalités, moteur factice).
- Rapport JSON : `…/T/probe-concurrence-e10-ce1veyrl/rapport-observations.json`.
- Le report silencieux des élections différées (D44 pt 7) est exercé : `plafond < P`
  ⇒ les deux projets en surnombre attendent pending, puis sont élus dès libération.

Antécédent G6 (clôturé — [`docs/rapport-spike-g6.md`](rapport-spike-g6.md)) : ~1,2 Mo
RSS par workflow ouvert, 6/6 chaînes au gate en 1,6–2,1 s, aucune famine — la borne
4 conservée (D43/D44), câblée côté lanceur depuis `166e50b`.

## D. Parcours fonctionnel scripté (projet dédié, jetable et tracé — E2)

Script : [`scripts/archive/parcours_fonctionnel_e10.py`](../scripts/archive/parcours_fonctionnel_e10.py)
— 9 étapes vérifiées, décisions humaines par la **surface web réelle** (routes `/usine`,
lanceur réel `LanceurTemporalReel`), ticks scanner pilotés à la main (déterminisme) :
projet géré (§9.1/D37) → incomplète non électible (§4.2/D31) → complétion/élection
(D27) → TOCTOU + workflow ouvert (§6.3) → approbation analysis (§7.2/§7.3) → refus
motivé → `blocked` + position pré-blocage (§7.3/D21) → reprise par canal journal
(§8.4, D16 — aucune intention émise par l'interface) → portes specifications/
architecture/test-mixte → ancre delivery (§7.4/D30) → `completed` (D17 — mouvement
avant clôture) → traçabilité §12/D16 + empreinte SHA-256 du journal consignée.

Commande (Tier 1 — moteur factice, déterministe) :

```bash
.venv/bin/python scripts/archive/parcours_fonctionnel_e10.py --delai-gate 20
```

Tier 3 (recette avec Goose réel — O5) : `--goose` publie sept Recipes minimales par la
route `/usine/publication` (oracle `goose recipe validate` + rendu **avant toute
écriture**, §9.2/D38 pt 4) puis exécute la même chaîne avec `moteur: goose`. Prérequis :
Goose ≥ 1.57.0 installé (prérequis externe — installation hors périmètre fabrique),
fournisseur configuré côté Goose. Le contenu des Recipes Tier 3 reste calibré par le
propriétaire ; si l'agent ne produit pas le livrable `livrable.md`, la validation
échoue honnêtement (§7.1 — « celui qui exécute le travail ne juge pas son résultat »).

```bash
.venv/bin/python scripts/archive/parcours_fonctionnel_e10.py --goose --delai-goose 600
```

**Observations — Tier 1 (factice), exécution du 23 décembre 2026** :

- **Verdict : 9/9 étapes passées.** Projet jetable conservé pour inspection :
  `…/T/parcours-e10-vmsenyt1/projet` ; journal : **43 événements**, empreinte SHA-256
  `27fb154c0d17615f75f23f727c5abcc28860a282a44a6001a2bb631d9f15b3cc`.
- Chaîne complète démontrée : création en backlog par dépôt → incomplète non électible
  (§4.2/D31) → complétion sur place, élection (D27) → TOCTOU §6.3 + workflow ouvert →
  approbation web `analysis` (§7.2) → **refus motivé → `blocked`, position pré-blocage
  écrite avant le mouvement (§7.3/D21)** → reprise par canal journal (D16 — aucune
  intention émise par l'interface ; passe 6 du scanner → lanceur) → retour en position
  pré-blocage → portes `specifications`/`architecture` (humain) et `test` (mixte —
  contrôles automatiques avant l'approbation) → **ancre `delivery` humaine (§7.4/D30)**
  → `completed` (mouvement avant clôture, §4.4/D17) → catégories §12 présentes, D16
  vérifiée (aucune identité d'acteur), empreinte consignée.

**Trois bugs de script corrigés en cours de recette** (le produit a été éprouvé correct
— le journal du premier passage atteste que D21 était respecté : la reprise avait ramené
la fonctionnalité en position pré-blocage réelle) : champ du contrat `Intention` =
``kind`` (et non ``nature``) ; contrôle de consommation pending asservi au renommage
post-dispatch (course) ; gabarit Recipe substitué par ``.replace()`` et non
``str.format()`` (les accolades minijinja ``{{ salutation }}`` étaient échappées —
l'oracle refusait alors « Unnecessary parameter definitions »).

**Tier 3 (`--goose`)** : le correctif de gabarit est vérifié **contre l'oracle Goose
réel** — rendu contenant la référence minijinja intacte, verdict `valider_recipe` =
« valide ».

Premier passage Tier 3 (23 décembre, exécution propriétaire) : **publication des sept
Recipes réussie** via la route `/usine/publication` (oracle réel — correctif d'échappement
validé), incomplète non électible ✓, élection ✓ — puis **aucune exécution démarrée**. Le
journal trace la cause : « intention périmée — workflow déjà ouvert — exactement-fois natif
(D12/D39) ». Le script réemployait un slug fixe (`parcours`) : l'identifiant de workflow
`parcours::f-parcours-1` portait déjà un passage antérieur **achevé**, et l'exactly-once
natif de Temporal (`ALLOW_DUPLICATE_FAILED_ONLY`) refuse à juste titre une nouvelle
ouverture. **Le produit a fait exactement ce qu'il doit** (D12/D39 démontré en conditions
réelles) ; le défaut était du script. Corrigé : slug unique par exécution
(`parcours-<hex>`), revérifié Tier 1 — **9/9 étapes**, empreinte du journal
`db5bca7fa1a31fd5f1a01e84c1471d0f32acbfeb89c5703937403beddaa251fb`.

Deuxième passage Tier 3 (23 décembre, exécution propriétaire — slug unique) :
**9/9 étapes passées avec Goose réel**. Journal : 50 événements, empreinte SHA-256
`3e8dfe67343dfcbe03d1aa5cc32d6fca6fb680ee54e0cc4e9f4e76289732d080` ; sept exécutions
LLM réelles tracées (14 événements départ/retour D25, sept « Résultats des Recipes »
`succes: true`, sept validations déterministes §7.1), portes humaines par l'interface
(§7.2/§7.3), refus → `blocked` (D21) → reprise par canal journal (§8.4/D16), ancre
delivery (§7.4/D30) → `completed` (D17). La revue de ce journal a révélé les deux
écarts §12 corrigés (§ B ci-dessus) — traçabilité additive, sans incidence sur cette
chaîne ; une ré-exécution Tier 3 sur code final reste facultative, à la main du
propriétaire.

## E. Preuve de reproductibilité en venv frais

Script : [`scripts/livrer_e10_11.py`](../scripts/livrer_e10_11.py) `--preuve-venv-frais`
— extraction de l'archive dans un scratch, venv **frais**, `pip install -e ".[dev]"`,
suite complète (le marqueur `temporal` saute proprement si le serveur C1 est injoignable).

```bash
.venv/bin/python scripts/livrer_e10_11.py --force --preuve-venv-frais
```

**Observations du 28 décembre 2026** — exécuté sur l'archive livrée (après commit du lot 7) :

- archive extraite dans un scratch, venv **frais** créé, `pip install -e ".[dev]"` ;
- **suite complète du venv frais : 975 passed, 1 skipped** — dont **13 intégrations Temporal
  réelles** (serveur C1 joignable — conteneur podman `temporal`, port 7233) et 962 tests
  Tier 1 + 1 skip documenté (sonde des jumeaux physiques sur filesystem insensible à la
  casse — macOS) ; durée ≈ 35–40 s ;
- vérification indépendante dans un venv frais créé depuis le dépôt (`python3 -m venv`,
  `pip install -e ".[dev]"`) : `ruff check src tests scripts` → *All checks passed!* ;
  `mypy src` → 52 fichiers, aucune erreur ; `python -m pytest -q` → **975 passed,
  1 skipped** (34,84 s) ; `-m temporal` → 13 passed ; `-m "not temporal"` → 962 passed,
  1 skipped.

*(Attendu à la date du document : 684 passed + 1 skip, hors intégrations Temporal si serveur absent.)*

## F. Livraison et empreinte

- Archive : `software-factory-v2-e10.zip` à la racine du dépôt — contenu trié
  (reproductibilité), exclusions : `.venv`, `node_modules`, caches, `projects/`
  (données d'exécution), journaux V1, archives antérieures.
- Empreinte SHA-256 **consignée hors archive** : `docs/empreinte-livraison-e10.txt`
  (ADR-036 pt 9 — l'empreinte ne peut pas être porté par l'archive elle-même).
- Archives antérieures **intanches** : le script refuse d'écraser la cible sans
  `--force` et ne mute aucun autre `*.zip`.

```bash
.venv/bin/python scripts/livrer_e10_11.py            # construction + empreinte
```

**Observations du 28 décembre 2026** — exécuté après le commit du lot 7 :

- archive reconstruite : `software-factory-v2-e10.zip` — contenu trié, exclusions inchangées
  (`.venv`, `node_modules`, caches, `projects/`, `logs/`, archives, empreinte hors archive) ;
  la taille et l'empreinte SHA-256 courantes sont consignées **hors archive** dans
  [`docs/empreinte-livraison-e10.txt`](empreinte-livraison-e10.txt) (ADR-036 pt 9 — l'empreinte
  ne peut pas être portée par l'archive elle-même) ;
- **archive historique préservée** : l'ancienne cible (construite le 2026-12-27T18:32:14Z —
  228 fichiers, 708 133 octets, SHA-256 `380153bd222d0be47aa7f1800065e87c7e38754af5f7dce3f899ac5edc191409`)
  a été renommée `software-factory-v2-e10-v0.2.0-20261227.zip` ; contenu et empreinte
  inchangés ; le script la liste comme archive antérieure intacte ;
- aucune autre archive `*.zip` n'a été modifiée.

---

## Verdict de recette

| Section | État au 23 décembre 2026 |
|---|---|
| A — Périmètre et méthode | **Livré** (matrice E1 : 30 critères mappés) |
| B — Audit confinement + sécurité | **Livré** — 30/31 sondes, 1 observation non bloquante documentée |
| C — Probes concurrence multi-projet | **Livré** — verdict 0 : plafond 4/4, §5.1/§5.2 conformes, 12/12 chaînes en 8,6 s |
| D — Parcours fonctionnel scripté | **Livré (Tier 1 + Tier 3)** — Tier 1 : 9/9 ×3, empreintes consignées ; Tier 3 (Goose réel) : **9/9**, sept exécutions LLM tracées, empreinte `3e8dfe67…` ; deux écarts §12 relevés en revue du journal, corrigés et revérifiés (§ B) ; premier passage Tier 3 bloqué par l'exactly-once natif (bug de script — slug fixe — produit correct D12/D39) |
| E — Reproductibilité venv frais | **Livré (28 déc. 2026)** — venv frais depuis l'archive : `pip install -e ".[dev]"`, **975 passed + 1 skipped** (13 intégrations Temporal réelles, 962 Tier 1 + 1 skip) ; venv frais depuis le dépôt : ruff propre, mypy 52 fichiers, pytest 975 passed + 1 skipped |
| F — Livraison + empreinte | **Livré (28 déc. 2026)** — archive `software-factory-v2-e10.zip` reconstruite (contenu trié), empreinte SHA-256 hors archive (`docs/empreinte-livraison-e10.txt`) ; archive historique `software-factory-v2-e10-v0.2.0-20261227.zip` intacte (SHA-256 `380153bd…` inchangé) |