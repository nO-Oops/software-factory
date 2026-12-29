# E11-F02 — Détail projet et navigation par onglets

**Identifiant de lot :** `detail-projet-et-navigation`  
**Statut :** spécification fonctionnelle détaillée — à valider  
**Cible :** E11

## 1. Finalité

Présenter les informations d'un projet dans quatre rubriques distinctes et cohérentes.

## 2. Dépendances et prérequis

E11-F01 ; services de lecture E10 ; historique d'événements ; règles d'actualisation D05/D06.

## 3. Parcours utilisateurs

1. En tant qu'opérateur, j'ouvre un projet et retrouve son état global dans l'en-tête.
2. Je consulte séparément Workflow, Fonctionnalités, Activité et Alertes.
3. Je navigue vers une fonctionnalité ou une exécution depuis la rubrique correspondante.

## 4. Règles de gestion

- Les quatre onglets sont Workflow, Fonctionnalités, Activité, Alertes.
- L'en-tête projet et son état restent visibles quel que soit l'onglet.
- Les fonctionnalités sont listées dans l'ordre alphabétique défini par E10.
- Les filtres éventuels sont locaux à la liste affichée ; aucun moteur de recherche transversal.
- Les positions E10 et les états structurels sont rendus sans réinterprétation.

## 5. Critères d'acceptation

1. [ ] Les quatre onglets sont accessibles et conservent le contexte du projet.
2. [ ] L'onglet Workflow affiche les positions et la distribution.
3. [ ] Fonctionnalités affiche identité, position et accès au détail.
4. [ ] Activité affiche une chronologie datée.
5. [ ] Alertes affiche les alertes actives et résolues du projet.
6. [ ] Une erreur d'une source est visible dans l'onglet concerné sans être présentée comme une liste vide normale.

## 6. Scénarios de test minimum

1. Navigation entre onglets et retour au tableau de bord.
2. Projet sans fonctionnalité, projet avec historique volumineux.
3. Historique indisponible, événement illisible, données périmées.

## 7. Limites et points à préciser

- Respecter les décisions E11 D01–D33 et les invariants E10 cités dans le cahier de cadrage.
- Ne pas ajouter de base de données métier, d'authentification, de recherche transversale ou d'export.
- Les contrats de données, routes et composants techniques exacts sont à définir dans la conception technique avant implémentation.
- Tout comportement non spécifié doit être soumis à arbitrage ; ne pas inventer une règle métier.
