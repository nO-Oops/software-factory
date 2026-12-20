# ADR-030 — Critères de validation par type de tâche

- **Date** : 2026-12-20
- **Statut** : accepté (décision D30, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Note de rectification** (2026-12-20, décision D32) : la formule « §14 intégralement résolu — cadrage fonctionnel clos » des Conséquences est rectifiée — le point 7 du §14 (synchronisation scanner↔Temporal) laisse un solde diffré en conception technique ; voir ADR-032. Corps inchangé.

## Contexte

Le point 11 du §14 du cadrage V2 laissait ouverte la définition précise des critères de validation par type de tâche. Le chapitre 7 posait déjà quatre étages : critères définis par Software Factory pour chacun des types, catalogue initial de sept types avec clause de souveraineté (les Recipes ne peuvent pas modifier les critères métier) ; modes hybrides (automatique, humain, mixte) ; refus humain acheminant vers `blocked` (D21) ; validation finale de `delivery` obligatoirement humaine suivie de la séquence de livraison (D17). Le §3.4 rangeait « Critères de validation » et « Mode de validation » parmi les paramètres configurables, défaut global et surcharge projet. Le §12 portait déjà la catégorie « Résultats des validations ». Manquaient : le contenu des critères — le catalogue nommait sept types sans rien définir ; l'arbiteur de la sortie de boucle test↔correction (« aucune correction nécessaire », §3.3) ; la frontière avec les critères d'acceptation gelés par fonctionnalité (§4.3). Côté V1 : rien au-delà de la validation de transitions. Risques encourus : confondre les deux étages (acceptation/validation), ou placer dans la spécification ce que le texte positionne en configuration.

## Décision

1. Squelette uniforme de tout jeu de critères : livrable attendu de l'étape (§3.1), contrôles déterministes applicables, dimensions d'appréciation, rattachement aux exigences gelées (§4.3) lorsqu'ils y relèvent ; le contenu exhaustif relève de la configuration (§3.4).
2. Matrice des modes par défaut : humain pour `analysis`, `specifications`, `architecture` ; automatique pour `development` et `correction` ; mixte pour `test` ; humain pour `delivery` (ancre §7.4). Compensation assumée : un `development` mécaniquement valide atteint `test` et peut y consommer des cycles avant `correction` — acceptable car la boucle du §3.3 existe pour cela.
3. Échec de contrôle automatique = échec fonctionnel (§8.1 : « validation métier échouée »), absorbé par les règles de reprise existantes (§8.2), dont le passage en `blocked` lorsqu'une intervention humaine est nécessaire ; aucun chemin neuf. Suite rouge en `test` = « correction nécessaire » (arc §3.3 existant).
4. Séparation exécuteur/juge : les contrôles automatiques sont effectués par les contrôles de Software Factory via des activités Temporal prédéfinies (§13), jamais par Goose ni par la Recipe évaluée (clause de souveraineté du §7.1 étendue).
5. Régime : configuration globale avec surcharge projet possible (§3.4) ; la surcharge n'ôte jamais l'ancre §7.4 et ne permet pas à une Recipe de modifier les critères métier ; épinglage par lancement comme les références de Recipes (D29), effets aux lancements ultérieurs seulement (D20) ; jamais dans `feature.yaml` (liste close, D23).
6. Frontière des deux étages : critères d'acceptation (par fonctionnalité, gelés §4.3) et critères de validation (par type de tâche, possédés par Software Factory) ; contact en `test` et `delivery`, qui mesurent les résultats au regard des exigences gelées.
7. Sortie de boucle : les critères de `test` définissent « aucune correction nécessaire » (§3.3) ; aucun compteur, aucune borne (§8.2 ; défi C1 parké). Coquille du catalogue réparée (`specifications`).

## Conséquences

- Point 11 du §14 résolu ; §14 intégralement résolu — cadrage fonctionnel clos ; §7 complété (cinq paragraphes au §7.1, bloc « Modes par défaut » au §7.2), §7.3 et §7.4 intacts, critère compagnon ajouté au §15 ; spécification en révision 0.15.
- Lot des plus sobres en nouveauté : aucun contrat clos touché (D23 intact), aucune topologie changée, aucun chemin neuf, aucun compteur ; la sémantique des échecs est entièrement absorbée par le §8.1/§8.2 préexistant.
- Éléments assumés au-delà du littéral : matrice des modes par défaut (éditoriale, justifiée cellule par cellule), extension de l'épinglage aux critères (analogie D29 appuyée sur la juxtaposition dans la liste des paramètres du §3.4), réparation de la coquille du catalogue — réversibles.
- Inchangés : graphe du §3.6 et ses sept interdictions, arborescence du §9.1, contrat `feature.yaml`, §11, catégories du §12 (aucune neuve).
- Alternatives écartées : checklists exhaustives dans la spécification (configuration mal placée, risque d'invention de règles métier), différé total (le point 11 demande une définition), `development` en mode mixte (pause supplémentaire par fonctionnalité — proposée comme cellule alternative), échec automatique acheminant directement en `blocked` hors §8.2 (dupliquerait un mécanisme existant), compteur ou borne sur la boucle (défi C1 parké).
- Preuves prévues : sonde des modes par défaut (chaque type validé selon son mode), sonde d'échec automatique (échec fonctionnel, reprise §8.2), sonde de sortie de boucle (suite verte et aucune anomalie → `delivery`), sonde d'épinglage (changement en cours de vie affectant seulement les lancements ultérieurs) — méthodologie E8.7.