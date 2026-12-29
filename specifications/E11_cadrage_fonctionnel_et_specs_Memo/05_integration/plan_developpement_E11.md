# Plan de développement et d'intégration E11

## Principes d'exécution

- Développement additif sur la dernière base E10 validée.
- Aucun remplacement de l'architecture filesystem/Temporal/Goose.
- Pas de base de données métier, pas de recherche globale, pas d'export, pas d'authentification.
- Préserver l'interface serveur Jinja2/HTMX.
- Chaque lot doit être livré avec tests, documentation et mise à jour des décisions/ADR.
- Les commandes mutantes sont idempotentes et vérifiées côté serveur.
- Les migrations de données ne sont introduites que si nécessaires et après approbation.

## Ordre proposé

| Ordre | Lot | Prérequis | Justification |
|---:|---|---|---|
| 0 | Conception technique transversale | Cadrage validé | Contrats de lecture, événements, fraîcheur, alertes, contrôles, routes, sécurité |
| 1 | E11-F08 Configuration | Conception transversale | Définit les paramètres et leurs contrats stricts |
| 2 | E11-F05 Référentiel qualité | E11-F08 | Le contrôle qualité est un invariant de progression et doit être défini avant l'UI de suivi |
| 3 | E11-F04 Observabilité des exécutions | Contrats de journaux et qualité | Fournit les données détaillées et preuves |
| 4 | E11-F06 Catalogue Recipes | Contrats stock/publication | Module autonome appuyé sur le stock global E10 |
| 5 | E11-F07 Diagnostic et réconciliation | Contrats santé/alertes/audit | Les actions de correction exigent les contrats de sécurité et d'idempotence |
| 6 | E11-F03 Actions et alertes | Commandes E10 durables + diagnostics | Regroupe les commandes et le cycle de vie des alertes |
| 7 | E11-F02 Détail projet | Modèles de lecture stabilisés | Présente les quatre onglets |
| 8 | E11-F01 Tableau de bord global | E11-F02 et états de santé/alertes | Agrège les informations consolidées |

L'ordre peut être ajusté en conception si les dépendances réelles du code le justifient, mais aucun lot ne peut contourner les règles de sécurité et de qualité.

## Livrables attendus par lot

- Spécification technique et ADR si un choix architectural est introduit.
- Code applicatif et templates.
- Tests unitaires et d'intégration.
- Tests de concurrence, idempotence et échec de dépendance selon le lot.
- Mise à jour du README et des exemples de configuration.
- Rapport de recette avec preuves.
- Liste des écarts et points non résolus.

## Portes de validation

1. **Porte cadrage** : approbation du cahier fonctionnel et arbitrage des inconnues bloquantes.
2. **Porte conception** : schémas de données, API, événements, stockage, actualisation et sécurité approuvés.
3. **Porte lot** : critères d'acceptation du lot démontrés.
4. **Porte intégration** : recette E10 complète + recette E11 complète.
5. **Porte livraison** : archive propre, empreinte vérifiée, dépendances documentées, procédure de lancement et rollback documentée.

## Risques majeurs

- Agrégation de plusieurs sources sans transaction globale : exposer fraîcheur et cohérence, ne pas prétendre à un instantané atomique si ce n'est pas garanti.
- Temporal indisponible : les actions doivent être désactivées/refusées ; les vues restent explicitement dégradées.
- Volume des logs : pagination/streaming à définir, éviter de charger des logs complets en mémoire.
- Réconciliation dangereuse : pas de correction sans préconditions revalidées.
- Référentiel qualité trop générique : ne pas inventer les contrôles par langage ; commencer par un socle validé et des profils projet.


## Lot complémentaire E11-F09 — Memory Models par projet
Ce lot est à concevoir après stabilisation des contrats transverses de configuration, Recipe, stockage et audit. Il comporte un spike technique préalable pour valider la faisabilité de Memory as a Model, puis le registre des mémoires, les pipelines de corpus, l'évaluation, la validation humaine, la publication versionnée, l'épinglage aux exécutions et la réconciliation en lecture seule. Ne pas engager l'implémentation complète avant décision issue du spike.
