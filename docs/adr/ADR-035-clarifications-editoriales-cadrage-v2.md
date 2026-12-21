# ADR-035 — Clarifications éditoriales du cadrage V2 (lot post-relecture 0.19)

- **Date** : 2026-12-21
- **Statut** : accepté (décision D35, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

La relecture croisée menée après la révision 0.19 du cadrage V2 (elle-même issue de la relecture post-E8, qui avait donné D34) a relevé quatre points de formulation. Chacun relève d'un texte déjà gouverné par la doctrine existante, mais mal adressé ou mal libellé :

1. **Boucle de renvois §6.2 ↔ §9.4** : le §6.2 situait la consignation de la référence de Recipe « au niveau de la tâche d'exécution (§9.4) », tandis que le §9.4 excluait ces références en renvoyant au §6.2 ; la notion de « tâche d'exécution » restait indélocalisée. La réponse existait pourtant au registre : D29 (« références consignées aux journaux sans catégorie neuve ») et les catégories d'exécution du §12 (« Démarrage et fin des exécutions », « Résultats des Recipes »).
2. **Table du §8.4** : la colonne « Échec fonctionnel » logeait le refus humain — que l'introduction du §8.4 classe pourtant parmi les « interventions humaines », troisième origine distincte — et ne traitait pas de l'échec de contrôle déterministe en `delivery` (possible par surcharge projet, §7.1), seul couvert par la règle générale placée après la table.
3. **Nullités du §9.4** : formulées positionnellement (« Non nul à partir de `ready` »), alors que la phrase d'ouverture du contrat fixe une efficacité à l'admission (« prend effet dès l'admission dans `ready` ») ; lecture tendue avec le §11.2, qui reconstruit un `feature.yaml` vide avant gel au bénéfice du régime des dossiers non admis (§4.2).
4. **Colonne « Ordre » du §3.1** : descriptrice du parcours nominal, mais susceptible d'être lue comme un rang normatif ou configurable, après la purge doctrinale opérée par D32 au §3.4 (vestige de la liste ordonnée, contraire à D13).

## Décision

Lot de clarifications éditoriales, sans innovation normative — quatre reformulations adossées à la doctrine existante :

1. §3.1 : légende ajoutée — la numérotation décrit le parcours nominal (§3.2) et n'est pas un paramètre configurable ; le workflow est un graphe de transitions autorisées (§3.4, décision D13).
2. §6.2 : la référence de Recipe est consignée telle quelle, pour chaque lancement, aux journaux d'exécution (§12, catégories existantes, sans catégorie neuve, décision D29) ; la structure propre de la tâche d'exécution côté orchestrateur relève de la conception technique (§16). L'exclusion du §9.4 est alignée (renvois §12 et §6.2). La boucle de renvois est cassée.
3. §8.4 : colonne renommée « Échec fonctionnel ou refus humain » ; cellule `delivery` complétée — refus humain (§7.3) d'une part, échec de contrôle déterministe suivi de la règle générale (`blocked`) d'autre part.
4. §9.4 : nullités de `description` et `criteres_acceptation` reformulées « Non nul(es) dès l'admission dans `ready` (§4.2) », alignées sur la phrase d'ouverture du contrat et sur le régime des dossiers non admis (§4.2, §11.2).
5. Spécification révisée en 0.20 ; ligne D35 au registre (`DECISIONS.md`) ; présent ADR indexé.

## Conséquences

- Lot sobre : aucune topologie changée, aucun arc, aucune interdiction, aucune catégorie de journaux neuve, aucune valeur chiffrée, aucun contrat §9.4 élargi.
- Cohérence restaurée entre §6.2, §9.4, §12 et le registre (D29) ; la table du §8.4 devient exhaustive selon sa propre promesse ; les nullités du §9.4 se lisent désormais au même pied que leur phrase d'ouverture.
- Preuves prévues : relecture croisée ciblée — légende du §3.1, phrase du §6.2 sans renvoi au §9.4, exclusion du §9.4 citant le §12, colonne et cellule du §8.4, cellules de nullité du §9.4, en-tête en révision 0.20, ligne D35 cohérente entre DECISIONS.md, index ADR et corps du présent ADR — méthodologie E8.7.
- Artefact de livraison : l'archive E8 embarquant la spécification, une régénération (archive r3, révision 3 du rapport) accompagne le lot afin de maintenir la cohérence dépôt/livraison ; code, tests et configuration strictement inchangés depuis `85c3a10`.