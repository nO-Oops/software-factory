# ADR-029 — Versionnement des Recipes et reproductibilité des exécutions

- **Date** : 2026-12-20
- **Statut** : accepté (décision D29, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Note de clarification** (2026-12-21) : la localisation de la consignation de la référence a été précisée depuis (décision D35, ADR-035, spécification en révision 0.20) — la référence est consignée aux journaux d'exécution (§12, catégories existantes, sans catégorie neuve), la structure propre de la tâche d'exécution côté orchestrateur relevant de la conception technique ; corps inchangé, la spécification fait foi.

## Contexte

Le point 10 du §14 du cadrage V2 laissait ouverts le versionnement des Subrecipes et la reproductibilité des exécutions. Le §6 posait déjà quatre principes (Recipes versionnées explicitement et immuables ; référence exacte conservée par la tâche ; absence de rétroactivité ; Subrecipes internes à Goose) mais laissait ouverte la dernière phrase du §6.2 : « Le versionnement du graphe complet des Subrecipes reste à préciser. » Le principe 10 du §2 déclare les tâches plates ; le §9.4 exclut les références de Recipes du contrat `feature.yaml` et renvoie l'épinglage des versions au point 10. La tension : la reproductibilité dépend aussi des entrailles des Recipes, que Software Factory ne gère pas. Côté dépôt, aucune Recipe n'existe (vérifié) et la V1 n'a jamais lancé Goose : domaine entièrement papier, validé ultérieurement par le spike G2 (contrat d'invocation). Avec un moteur d'exécution probabiliste, la reproductibilité forte (identité bit-à-bit) est hors d'atteinte ; les pièces disponibles sont les références par tâche (§6.2), les exigences gelées (§4.3) et les journaux conservés indépendamment des livrables (§12).

## Décision

1. La référence est la désignation explicite attachée à chaque version publiée d'une Recipe ; Software Factory la sélectionne (§6.1), la transmet à Goose et la consigne telle quelle, au niveau de la tâche d'exécution (§9.4), pour chaque lancement.
2. L'immuabilité s'entend contractuellement : une référence désigne un seul état de contenu, à jamais, embarquements compris. La vérification d'empreinte relève de la conception technique.
3. Horizon d'épinglage par lancement : chaque exécution établit sa référence à son démarrage ; les mises à jour n'affectent que les lancements ultérieurs (compatibles avec D20, sans révision). Les retries techniques (§8.1, interdiction 5) et le rejeu d'une étape après incident (§8.4, D19) suivent la même règle uniforme — aucune fixation particulière pour les reprises ; l'hétérogénéité inter-lancements d'une fonctionnalité est légitime et auditable.
4. Doctrine de couverture transitive : le graphe complet des Subrecipes est couvert par la référence immuable de la Recipe qui le porte ; leur versionnement individuel reste interne à Goose (principe 10) ; la phrase ouverte du §6.2 est close par cette décision. Les Subrecipes demeurent dans l'arbre de processus pour la terminaison (D25) tout en restant hors de la gestion des tâches.
5. Reproductibilité entendue comme traçabilité et comparabilité : références épinglées, exigences gelées (§4.3), journaux complets (§12) permettent d'explorer, d'auditer et de comparer toute exécution passée ; la régénération strictement identique est exclue explicitement.
6. Frontières diffrées en conception technique et au spike G2 : hébergement et distribution des Recipes, résolution des références, vérification d'empreinte, politique de sélection fine, observabilité des Subrecipes.

## Conséquences

- Point 10 du §14 résolu ; §6 entièrement spécifié (plus aucune phrase ouverte) ; §6.2 complété de quatre paragraphes à leads gras, renvoi du §9.4 mis à jour, critère compagnon ajouté au §15 ; spécification en révision 0.14.
- Lot le plus léger de la série : aucun contrat clos touché (D23 intact), aucune topologie changée, aucune valeur chiffrée introduite.
- Éléments assumés au-delà du littéral : définition contractuelle de l'immuabilité (embarquements compris), règle uniforme des rejeux (pont entre §6.2 et §8.4/D19 — point le plus discutable, alternative « fixation au premier essai » écartée car seul cas particulier du système), exclusion explicite de la régénération strictement identique — réversibles.
- Artefacts datés du 2026-12-20 (premiers de la série, jusqu'ici tous datés du 19 décembre) — datage honnête au moment de la matérialisation.
- Inchangés : graphe du §3.6, arborescence du §9.1, contrat `feature.yaml` (D23), catégories et criticités du §12 (aucune catégorie neuve), §11.
- Alternatives écartées : épinglage par fonctionnalité (coûterait un amendement du contrat clos D23 et retarderait les upgrades), empreinte de contenu au cadrage (mécanisme), traçabilité individuelle des Subrecipes (traverserait le principe 10), reproductibilité forte (impossible), fixation au premier essai (cas particulier isolé), différé total en conception technique.
- Preuves prévues : sonde de consignation de référence (chaque lancement journalise sa référence), sonde d'uniformité en reprise (rejeu après incident rétablit sa référence comme tout lancement), sonde de traçabilité (exécution passée reconstituée depuis références et journaux) — méthodologie E8.7 ; validation réelle de l'invocation par le spike G2.