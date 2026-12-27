# ADR-022 — L'annulation transfère la fonctionnalité vers le répertoire terminal `cancelled`

- **Date** : 2026-12-19
- **Statut** : accepté (décision D22, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Amende** : ADR-018 (le graphe gagne un nœud terminal `cancelled` et une septième interdiction ; le reste de D18 demeure entier)
- **Complété par** : ADR-059 (décision D59 — annulation traitée dès la fin normale de la Recipe, avant validation, routage, porte et tout mouvement intermédiaire) — corps inchangé.

## Contexte

Le point 4 du §14 du cadrage V2 laissait l'annulation d'une fonctionnalité non spécifiée, et le §3.6 portait la mention « reste à spécifier ». La doctrine établie par D21 (« le lieu est l'état », source de vérité unique) interdisait de représenter l'annulation par un drapeau ou un champ YAML : cela réintroduirait la double représentation supprimée. Les alternatives ont été écartées honnêtement : la suppression manuelle du dossier heurterait le §11.2 (suppression accidentelle et reconstruction) et détruirait les livrables au regard du §12 (conservation des journaux) ; une zone tampon hors de l'arborescence pollutionnerait le périmètre projet ; un drapeau YAML irait à l'encontre de D21. L'utilisateur a validé l'application des recommandations portant sur un répertoire terminal `cancelled`.

## Décision

1. Un répertoire terminal `cancelled` est ajouté au côté de `completed` et `blocked` (§3.1, §9.1). Il constitue un nœud terminal du graphe des transitions (§3.6), sans arc sortant (septième interdiction).
2. L'annulation est une décision humaine explicite depuis l'interface Software Factory (§9.3) ; aucun mécanisme automatique ne l'initie. Elle est admise depuis toute position, à l'exception de `completed` (terminal, interdiction 3), y compris `blocked`.
3. Le mouvement vers `cancelled` intervient après terminaison normale d'une Recipe Goose en cours et est réalisé exclusivement par Software Factory, comme tout autre arc (§13).
4. Le dossier reste intact dans `cancelled` : livrables conservés, journaux préservés (§12). Aucune réouverture n'est possible ; toute évolution donne lieu à une nouvelle fonctionnalité dans `backlog` (§4.4).
5. Annuler une fonctionnalité suspendue en `blocked` lève l'arrêt global du projet qui en découlait (§5.3) ; aucune autre fonctionnalité n'est déplacée.

## Conséquences

- Fermeture du point 4 du §14 ; la mention « reste à spécifier » du §3.6 est supprimée ; la frontière d'annulation du §8.4 est refermée et la table de reprise gagne une ligne `cancelled`.
- Choix rédactionnel au-delà du littéral validé, signalé à l'utilisateur : l'exclusion de `completed` comme position d'origine est dictée par l'interdiction 3 (validée en D18) — une fonctionnalité livrée ne se rétracte pas.
- Symétrie assumée : `completed` et `cancelled` sont les deux états absorbants terminaux, alimentés sous verrous humains différents (approbation de livraison contre décision d'annulation).
- Cascade rédactionnelle (révision 0.8) : §3.1, §3.6 (nœuds, bloc « Annulation vers `cancelled` », interdiction 7), §4.5 créé, §5.3, §8.4, §9.1 (arborescence), point 4 du §14 annoté, critères compagnons au §15. Mention « Complément » ajoutée au bloc métadonnées d'ADR-018 (corps inchangé).
- Preuves prévues en conception technique : sonde d'annulation depuis `blocked` levant l'arrêt global, sonde d'intégrité du dossier (contenu inchangé avant/après), sonde de refus d'annulation depuis `completed` (méthodologie E8.7).
- Difficultés résiduelles : la conjonction annulation/exécution en cours est réglée par la règle de terminaison ; la mécanique détaillée (activité Temporal, journalisation) relève de la conception technique.
