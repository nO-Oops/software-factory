# ADR-049 — Règle de routage de l'étape `test`

- **Date** : 2026-12-27
- **Statut** : accepté (décision D49 ; issue de l'audit correctif E10 — point P1-02 ; précise §3.3 et §3.6)
- **Complète** : ADR-048 (invariants d'un graphe exécutable, D48) ; n'amende aucun corps existant

## Contexte

L'audit correctif E10 (P1-02) relevait que la branche de succès de l'étape `test`
était codée en dur (`prochaine = DELIVERY if DELIVERY in cibles else None`) et que la
distinction entre « test concluant » et « correction nécessaire » n'était pas
formalisée comme règle métier.

L'ADR-048 (D48) a retiré le codage en dur (`successeur_de_succes`) et borné les graphes
admissibles (arcs nominaux, refus des arcs arrière hors `correction → test`). Il restait
à :

- énoncer la règle de routage comme règle **métier** unique, hors commentaire de code ;
- unifier son implémentation dans une fonction pure, testable en isolation, y compris
  sur des graphes personnalisés construits hors configuration ;
- démontrer par des tests qu'un succès de `test` ne mène plus nécessairement à
  `delivery` par codage (le routeur suit le graphe) et qu'un réordonnancement est
  refusé au chargement (option A de l'arbitrage D48).

## Décision

1. **Définitions** :
   - **test concluant** : verdict déterministe positif de `validate_step` — Recipe
     conclue, marqueur livrable présent, exigences gelées disponibles (§7.1/D30), puis
     critères déterministes satisfaits ;
   - **correction nécessaire** : tout autre résultat en `test` ;
   - les portes humaines d'un mode `humain` ou `mixte` s'appliquent **après** le
     contrôle automatique et ne changent pas la cible : un refus conduit à `blocked`
     (§7.3), une approbation suit la cible calculée.
2. **Règle de routage** (`prochaine_etape(etape, valide, graphe)` dans
   `features/graph.py`, seule implémentation) :
   - `valide` vrai : `delivery` → aucune cible (l'ancre humaine D17 déplace vers
     `completed` après approbation, §7.4) ; toute autre étape → unique successeur
     effectif hors `correction` (`test → delivery` dans le graphe par défaut) ;
   - `valide` faux en `test` : `correction` si l'arc effectif `test → correction`
     existe (§3.3, boucle obligatoire) ; sinon aucune cible (échec fonctionnel →
     `blocked` + reprise, §8.4) ;
   - `valide` faux hors `test` : aucune cible (`blocked`, §8.4) ;
   - succès sans successeur unique : aucune cible (défense en profondeur — un graphe
     exécutable garantit l'unicité au chargement, D48).
3. **Réordonnancement** : non admis (option A). Les graphes personnalisés valides sont
   les sous-ensembles d'étapes activées (reconnexion par compression), l'activation ou
   non de `correction`, les Recipes, critères et modes. Toute tentative de
   réordonnancement ou de contournement est refusée au chargement (arcs arrière,
   contournement d'étape, sortie de `delivery`).
4. **Implémentation** : `validate_step` appelle `prochaine_etape` ; le workflow est
   inchangé (il consomme déjà `deterministe_valide` et `prochaine_etape`). Quand P1-04
   exécutera les critères structurés, le verdict déterministe les intégrera sans changer
   la règle.
5. **Spécification** : révision 0.26 — §3.3 (paragraphe « Distinction des deux
   branches »), §3.6 arc `test → delivery` annoté « successeur de succès par défaut ».

## Conséquences

- **Positif** : une seule règle explicite, pure et testée ; plus aucun nom d'étape
  autre que `test` (branchement) et `delivery` (verrou humain) ne porte de sémantique
  de routage ; la spécification et le code disent la même chose ; les tests
  personnalisés prouvent le suivi du graphe et le refus du réordonnancement.
- **Négatif / risques** : `correction` reste désactivable ; un test non concluant est
  alors routé vers `blocked` (§8.4) — comportement documenté et testé. Aucun autre
  impact : catalogues, arcs, contrats et journaux inchangés.
- **Neutre** : `successeur_de_succes` (D48) est conservé et réutilisé par
  `prochaine_etape`.
- **Hors périmètre** : P1-03 (épinglage du contexte de validation au lancement),
  P1-04 (évaluation des critères structurés), P1-05 (portes humaines liées au run).
- **Traces** : `DECISIONS.md` (D49), spécification 03 rév. 0.26, `CHANGELOG.md` 0.2.0,
  `docs/conception-technique-e10.md` (§7.2, §7.3, §13, §16), tests
  `tests/test_features_graphe.py`, `tests/test_configuration_v2.py`,
  `tests/test_workflows_activites.py`, `tests/test_workflows_feature.py`.
