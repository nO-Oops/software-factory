# ADR-020 — Application automatique des modifications de configuration, sans gestion de révision pour le moment

- **Date** : 2026-12-19
- **Statut** : accepté (décision D20, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Complété par** : ADR-056 (décision D56 — intention de désactivation relue à la fin de la Recipe : seule la dernière configuration effective s'applique, une intention périmée est ignorée) — corps inchangé.

## Contexte

Le point 9 du §14 du cadrage V2 demandait la spécification de la gestion des modifications de configuration pendant une exécution et de la prévention des courses concurrentes entre scanner et Temporal. Les textes et décisions antérieurs fournissaient déjà des assises : §3.5 (application immédiate, Recipes en cours terminées normalement, seule la dernière configuration effective applicable, anciennes configurations non restaurables, journal minimal date + nature) ; D15 (journal append-only avec différence avant/après, traçable mais jamais restaurable) ; D16 (aucune identité d'acteur) ; D12 (scanner = détecteur pur émettant des intentions, Temporal seul lanceur, identifiant de workflow = identifiant de fonctionnalité, sémantique exactement-fois native) ; §10 (idempotence du scanner). L'arbitrage utilisateur du 2026-12-19 tranche le fond du point 9.

## Décision

- **Application automatique** : toute modification de configuration s'applique automatiquement et immédiatement, sans approbation humaine préalable. Les règles d'exécution du §3.5 demeurent inchangées (Recipe en cours terminée normalement ; seule la dernière configuration effective s'applique à la fin de la Recipe).
- **Aucune gestion de révision pour le moment** : ni versions restaurables, ni retour arrière, ni magasin de versions. Position provisoire, explicitement reconsidérable ; toute évolution future passera par un nouvel ADR.
- **Le journal D15 demeure** : il conserve la date, la nature et la différence avant/après de chaque modification, sans identité d'acteur (D16). Distinction héritée de D15 : tracer une modification n'est pas la gérer comme une révision.
- **Prévention des courses** : elle repose sur les décisions existantes — scanner émetteur d'intentions seulement (D12), identifiant de workflow = identifiant de fonctionnalité (exactement-fois natif), idempotence du scanner (§10). Lecture dérivée consignée : tout lecteur observe le dernier état effectif et la décision se prend à la consommation de l'intention (lancement, admission), non à son émission. Les détails d'implémentation (sérialisation des ticks, validation de l'intention au lancement) sont différés à la conception technique.
- **Alignement documentaire effectué dans la même révision** : la liste minimale du journal du §3.5 (date, nature) était restée en retrait de D15/ADR-015 ; la différence avant/après y est ajoutée, mettant la spécification en cohérence avec une décision déjà actée.

## Conséquences

- La spécification 03 passe de la révision 0.5 à la révision 0.6 : §3.5 précisé (application automatique, absence de révision provisoire, prévention des courses, journal aligné sur D15), point 9 du §14 annoté comme spécifié.
- Le point 9 du §14 est résolu au niveau cadrage ; les détails d'implémentation relèvent de la conception technique.
- Cohérence avec les décisions existantes : D15 inchangée (le journal persiste) ; D12 renforcée (fondement unique de la prévention des courses) ; D16 appliquée (journal sans identité) ; « une étape désactivée doit être abandonnée immédiatement » (§3.5) reste orienté vers §14.2 (ouvert).
- Preuves prévues à l'implémentation : sonde démontrant que deux modifications successives pendant une exécution ne laissent qu'un seul état effectif à la fin de la Recipe (méthodologie E8.7) ; sonde de concurrence sur des ticks de scanner répétées (même méthodologie).