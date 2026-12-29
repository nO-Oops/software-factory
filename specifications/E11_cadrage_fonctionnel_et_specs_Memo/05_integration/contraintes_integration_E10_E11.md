# Contraintes d'intégration E11 avec E10

## Composants existants à réutiliser

- `orchestrator/web/usine.py` : routes et rendu HTML existants, à étendre sans déplacer les responsabilités métier dans les templates.
- `orchestrator/services/` : services applicatifs, à privilégier pour les cas d'usage.
- `orchestrator/features/` : domaine fonctionnalités, positions, graphes, Recipes et contrôles.
- `orchestrator/scanner/` : scanner périodique et intentions ; le scan manuel doit réutiliser le même pipeline sans replanifier le tick.
- `orchestrator/workflows/` : Temporal, activités, commandes, lancement et réconciliation.
- `orchestrator/journal/` : événements append-only et écritures durables.
- `storage.recipes_root` : stock partagé global.
- `configuration/application.yaml` : configuration stricte et centralisée existante.

## Contraintes non négociables

1. Les templates ne prennent aucune décision métier.
2. Toute commande est validée par un service côté serveur.
3. Toute écriture filesystem passe par les primitives de sécurité existantes.
4. Ne jamais utiliser un état Temporal comme substitut à la position filesystem.
5. Ne jamais interpréter une erreur de lecture comme une collection vide ou un statut sain.
6. Ne jamais permettre à l'UI de déplacer directement un dossier.
7. Les événements métier restent durables et append-only.
8. Les snapshots de validation et de Recipe restent épinglés au run.
9. Les actions de réconciliation doivent être idempotentes et revalidées au moment de l'application.
10. Pas de base de données applicative ajoutée.
11. Pas d'authentification, de moteur de recherche global ni d'export.
12. Pas de changement silencieux du graphe E10.

## Questions techniques à résoudre dans le document de conception

- Comment construire des vues de lecture cohérentes sans introduire une base de données ?
- Quelles données peuvent être lues depuis les journaux, les manifests, les suivis de runs et Temporal ?
- Comment exposer la fraîcheur de chaque source ?
- Quel format durable pour les alertes et leur résolution ?
- Où stocker les définitions du socle qualité et les surcharges projet ?
- Comment produire un snapshot immuable et versionné des contrôles ?
- Comment conserver les résultats et preuves sans gonfler les journaux métier ?
- Quel protocole de publication et de validation humaine des Recipes ?
- Comment déclencher un scan immédiat sans décaler la boucle périodique ?
- Comment proposer une correction de réconciliation et revalider ses préconditions ?
- Comment purger les logs techniques sans toucher aux traces métier ?
- Quels tests d'intégration exigent un Temporal réel et lesquels restent simulés ?


## E11-F09 — Contraintes Memory Models
- Respecter l'isolation des projets et ne jamais résoudre une mémoire à partir d'un identifiant non rattaché au projet courant.
- Conserver le filesystem et les artefacts versionnés comme références des corpus ; ne pas introduire une base métier sans décision d'architecture spécifique.
- Enregistrer les manifestes, empreintes, versions et décisions de publication.
- Les candidats sont immuables après snapshot ; les changements ultérieurs génèrent une nouvelle candidate.
- Une publication exige une validation humaine et doit être atomique.
- Les exécutions épinglent les versions utilisées ; aucune bascule à chaud.
- Le service de réconciliation est en lecture seule.
- La technologie Memory as a Model doit faire l'objet d'un spike comparatif avant sélection de l'architecture d'entraînement/inférence.
