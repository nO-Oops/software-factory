# Spike G6 (P0.c) — limites de ressources inter-projets

> **Document historique** — état arrêté au **22 décembre 2026** (spike clôturé). Le script est archivé sous `scripts/archive/spike_g6_limites_projets.py` (voir `scripts/archive/README.md`). Les décisions D45/D46/D47 et la version 0.2.0 sont décrites dans [`CHANGELOG.md`](../CHANGELOG.md).

**Statut : clôturé le 22 décembre 2026 — D1 levée (aucune surprise sur deux passages).**
Livrable du jalon : **avis écrit** (§5) ; câblage des bornes → arbitrage du propriétaire.
Politique provisoire sous mesure : conception §12 / ADR-044 point 7.

## 1. Politique provisoire (§12, D44 pt 7)

- parallélisme borné par `execution.max_concurrent_workflows` (défaut proposé : **4**)
  côté worker ;
- séquentialité par projet structurelle (§5.1 — jamais contournée par le parallélisme) ;
- **aucune limite OS** (cgroups/ulimit) introduite à ce stade ;
- si G6 montre un risque de famine ou d'épuisement entre projets → limites OS par ADR
  technique ; surprise ou échec → arbitrage du propriétaire (porte D1).

## 2. Audit de code — faits vérifiés sans exécution

1. **`max_concurrent_workflows` n'est consommé nulle part** : `grep -rn "max_concurrent"
   src/` ne renvoie que la définition (`config.py:200`, `Field(default=4, ge=1)`).
   Aucune borne de parallélisme n'est câblée aujourd'hui — **classe d'écart identique
   aux surcharges projet C5** (ADR-043, relevé en E10.7). La politique §12 est donc
   provisoire deux fois : valeur non calibrée **et** point d'application absent.
2. **Bornes réelles en l'état de l'architecture** :
   - séquentialité par projet **structurelle** — le lanceur consomme au plus une élection
     par projet et par cycle (§5.2), gardes dérivées du filesystem (§5.1 — aucune étape
     d'exécution occupée, aucun `blocked`) ; auditée et testée en E10.5 (29 tests) ;
   - pool de threads `asyncio.to_thread` par défaut (`min(32, cpu+4)`) — les activités
     s'exécutent dans ce pool ; aucune limite Temporal SDK n'est posée côté worker ;
   - **aucun plafond sur le nombre de workflows ouverts** : K projets × 1 fonctionnalité
     active = K workflows simultanés sur la file unique `software-factory` (D39 pt 3).
3. **Conséquence structurelle pour l'avis** : `FeatureWorkflow` est séquentiel par
   fonctionnalité (boucle RunRecipe → ValidateStep, §7.2 — jamais deux étapes en cours
   pour un même dossier). Donc **le nombre de workflows ouverts borne le nombre
   d'exécutions Goose simultanées** (une au plus par workflow, une au plus par projet
   via §5.1). Une borne appliquée **côté lanceur** (au moment d'ouvrir un workflow)
   sous-tend donc la borne worker — y compris pour la charge Goose réelle.
4. **Workflows ouverts au-delà des étapes en cours** : un workflow `blocked` reste ouvert
   (attente durable §8.4/E10.6) ; le comptage filesystem dérivé (dossiers occupés dans
   les sept étapes d'exécution + `blocked/`) est donc un proxy fidèle des workflows
   ouverts — sans aucune lecture d'état Temporal (doctrine des gardes dérivées du
   filesystem, §5.1).

## 3. Dispositif de la sonde

`scripts/archive/spike_g6_limites_projets.py` — serveur Temporal de dev réel (C1, conteneur
podman `temporal`, port 7233), moteur **factice** (D38 Tier 1 — déterministe, aucune
charge Goose) :

- **K = P × N workflows** (défaut 3 projets × 2 fonctionnalités = **6 > plafond proposé
  de 4** — démontre l'absence d'application), ouverts par `start_workflow` dans la forme
  canonique du lanceur (identifiant `<slug>::<nom>`, file `software-factory`,
  ALLOW_DUPLICATE_FAILED_ONLY — D39 pt 2/pt 3) ;
- chaque chaîne factice traverse les sept étapes et **s'arrête à la porte humaine de
  `delivery`** : les K workflows restent ouverts — état stable mesurable. La matrice §7.2
  par défaut pose des portes humaines (analysis/specifications/architecture HUMAIN, test
  MIXTE) — la sonde les passe en **validation automatique** sur les six premières étapes
  (elle mesure des ressources, pas le jugement) ; l'ancre humaine de `delivery` (§7.4/D30)
  est conservée ;
- mesures : **RSS** du processus (worker inclus) base/pic/étale + delta par
  fonctionnalité, **threads actifs** au pic (vs pool estimé), durée jusqu'au gate par
  chaîne (filesystem — vérité terrain D24), **introspection statique** des paramètres de
  concurrence du `Worker` temporalio (point d'application côté SDK) ;
- hygiène serveur : tous les identifiants terminés en `finally`, jamais bloquant.

Exécution (l'utilisateur garde la main — pattern P0.b) :

```bash
.venv/bin/python scripts/archive/spike_g6_limites_projets.py            # 3 projets × 2
.venv/bin/python scripts/archive/spike_g6_limites_projets.py --projets 5 --par-projet 3
```

Codes de sortie : 0 = toutes les chaînes au gate, 1 = anomalie (fenêtre dépassée),
2 = environnement inutilisable (serveur injoignable). Rapport JSON :
`rapport-observations.json` dans le scratch imprimé.

**Périmètre assumé** : le factice ne reproduit pas la charge Goose (mémoire/CPU sous
modèle réel) — hors portée de cette sonde ; le calibrage sous charge réelle relève de
la recette Tier 3 (E10.11). L'avis s'appuie sur l'empreinte par workflow, la structure
de séquentialité (§2 pt 3) et l'absence de famine observable côté lanceur.

## 4. Observations

### Premier passage (22 décembre 2026) — fixture défectueuse, diagnostic utile

| Sonde | Résultat | Lecture (contrat) |
|---|---|---|
| serveur joignable | ✓ sonde exécutée | C1 vérifié (conteneur podman `temporal`) |
| K lancés / au gate | 6 lancés / **0 au gate** — `positions_fin` : 6/6 en `analysis` | les chaînes ont traversé RunRecipe+ValidateStep puis se sont arrêtées à la **première porte humaine §7.2** (analysis = HUMAIN) — fixture sans surcharge `validation`, **pas une anomalie de sonde** ; comportement des portes confirmé empiriquement |
| RSS base / pic / delta | 75 280 Ko → 82 080 Ko — **≈ 1 133 Ko par fonctionnalité** | empreinte par workflow ouvert (état Temporal + activités) — trivial à l'échelle de la borne proposée |
| threads au pic vs pool estimé | pic **4** (pool par défaut estimé 14, cpu 10) | concurrence d'activités modeste sous factice — le pool par défaut n'est pas un goulot |
| durée moyenne jusqu'au gate | n/a — chaînes arrêtées en analysis (fixture) | second passage requis |
| paramètres de concurrence du Worker SDK | **exposés** : `max_concurrent_activities`, `max_concurrent_workflow_tasks`, `max_concurrent_local_activities`, limites de débit (`max_activities_per_second`…) | **l'option (b) côté worker est applicable** — le SDK temporalio Python offre un point d'application natif (valeurs par défaut non bornées — à vérifier en §5) |

**Correction de fixture appliquée** : validation automatique sur les six premières étapes
(delivery conserve l'ancre humaine §7.4/D30).

### Second passage (22 décembre 2026) — complet, code de sortie 0

| Sonde | Résultat | Lecture (contrat) |
|---|---|---|
| K lancés / au gate | **6/6 en `delivery`** (fenêtre totale 4,2 s) | **aucun plafond appliqué** — K = 6 > borne provisoire de 4 : politique D44 pt 7 non câblée confirmée empiriquement |
| RSS base / pic / delta | 75 424 Ko → 82 464 Ko — **≈ 1 173 Ko par workflow ouvert** | empreinte triviale : même 50 workflows ≈ 60 Mo — la valeur « 4 » n'est pas contestée par l'empreinte |
| threads au pic vs pool estimé | pic **6** (pool par défaut estimé 14, cpu 10) | sous factice : le pool n'est pas un goulot — cf. §5 pt 3 pour la charge Goose réelle |
| durée jusqu'au gate par chaîne | **1,63 – 2,11 s** (moyenne 1,86) sur les six | chaînes homogènes — **aucune famine observable** entre les trois projets |
| paramètres de concurrence du Worker SDK | exposés (passage 1) — `max_concurrent_activities`, `max_concurrent_workflow_tasks`… | option (b) applicable mais granularité inadaptée (§5 pt 4) |

## 5. Avis écrit — limites de ressources inter-projets (livrable G6)

**Verdict D1 : levée — aucune surprise.** Cet avis est une évaluation de capacité, pas un
contrat externe ; les deux passages n'ont révélé aucun fait incompatible avec la politique
§12/D44 pt 7.

1. **La politique provisoire est non câblée** (constat §2 pt 1, confirmé empiriquement
   §4) : `max_concurrent_workflows` n'est consommé nulle part. Bornes réelles en
   l'état : séquentialité structurelle par projet (§5.1/§5.2) + pool de threads
   `asyncio.to_thread` par défaut (`min(32, cpu+4)`). Six workflows simultanés sur trois
   projets ont tourné sans qu'aucune limite n'intervienne.

2. **Empreinte mesurée triviale** : ≈ 1,2 Mo RSS par workflow ouvert (factice) ; pic de
   threads 6 pour six chaînes actives. La valeur provisoire « 4 » n'est pas contestée par
   l'empreinte — elle est défendable **structurellement** (pt 3) et doit seulement être
   **appliquée**.

3. **Le risque réel sous charge Goose** (Tier 3 — extrapolation documentée, hors portée
   de cette sonde) : chaque `RunRecipe` en vol occupe **un thread du pool pendant toute
   la durée d'exécution** (`surveiller` attend le processus, jusqu'à `max_duration_s` =
   7200 s). Sans plafond : P projets × une fonctionnalité active = P attentes longues ;
   au-delà du pool (≥ 6 même à cpu = 2), les activités courtes (`move_folder`,
   `validate_step`) s'empilent derrière des attentes de deux heures — c'est le scénario
   d'**épuisement** qu'anticipe le §12. Avec un plafond à 4 : ≤ 4 attentes longues + de
   la marge pour les activités courtes, y compris sur une machine à 2 CPU.

4. **Point d'application recommandé : côté lanceur** (option a du cadre initial) —
   comptage filesystem dérivé des workflows ouverts (dossiers occupés dans les sept
   étapes d'exécution + `blocked/`, attente durable §8.4), **report silencieux des
   élections** (pending conservé — doctrine §5.1 : « sans rejet ni trace »), aucune
   lecture d'état Temporal (doctrine des gardes dérivées du filesystem). Ce point
   **sous-tend le worker** : le workflow étant séquentiel par fonctionnalité (§7.2 —
   jamais deux étapes en cours), le nombre de workflows ouverts **borne les exécutions
   Goose simultanées** (une au plus par workflow, une au plus par projet via §5.1).
   Les paramètres SDK du Worker (`max_concurrent_activities`…) existent mais bornent
   **toutes** les tâches d'activité au global (y compris les courtes) — granularité
   inadaptée ; défense en profondeur seulement, non recommandé comme borne principale.

5. **Équité inter-projets** : aucune famine observable (chaînes homogènes 1,6–2,1 s sur
   trois projets). Sous pression soutenue du plafond, l'ordre de consommation alphabétique
   (§5.2) pourrait favoriser les projets premiers de l'alphabet — mitigation possible :
   rotation équitable par projet. **Raffinement, non bloquant.**

6. **Limites OS** (cgroups/ulimit) : **non introduites à ce stade** (§12) — empreinte
   mesurée négligeable ; le facteur de charge (mémoire/CPU des modèles réels) relève de
   la recette Tier 3 (E10.11), qui revisitera si un épuisement y est observé.

7. **Écart de même classe** : les surcharges projet C5 (`SurchargesProjet.max_duration_s`
   / `grace_period_s`, ADR-043) sont également non consommées (relevé E10.7). Arbitrage
   unique recommandé : câbler les deux, ou acter le global seul par ADR.

**Recommandation** : câbler `max_concurrent_workflows` **côté lanceur** (garde filesystem
dérivée + report silencieux des élections), valeur par défaut **4 conservée** (provisoire
— calibrage sous charge Goose réelle à la recette Tier 3/E10.11). Véhicule d'implémentation
— jalon ou ADR — : **arbitrage du propriétaire** (la politique §12 étant provisoire par
construction, D44 pt 7).

## 6. Prochaines étapes

1. ~~exécuter la sonde~~ — deux passages effectués (22 décembre 2026) ;
2. ~~remplir §4~~ — observations complètes ci-dessus ;
3. ~~rédiger l'avis + verdict D1~~ — §5, **D1 levée** ;
4. ~~mettre à jour `docs/plan-jalons-e10.md`~~ — note de clôture P0.c ;
5. **arbitrage du propriétaire** : câblage des bornes (`max_concurrent_workflows` côté
   lanceur, et surcharges C5 projet — écart de même classe) : jalon correctif ou ADR ?