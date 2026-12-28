# E11-F01 — Tableau de bord global

**Identifiant de lot :** `tableau-de-bord-global`  
**Statut :** spécification fonctionnelle détaillée — à valider  
**Cible :** E11

## 1. Finalité

Donner une vision consolidée et fiable de tous les projets dès l'ouverture de l'application.

## 2. Dépendances et prérequis

E10 stable ; modèle de lecture des projets et positions ; état des sources ; E11-F02 pour la cohérence des composants visuels.

## 3. Parcours utilisateurs

1. En tant qu'opérateur, je vois tous les projets gérés sans ouvrir chacun d'eux.
2. Je vois les volumes par position et les états structurels séparément.
3. Je repère le projet actif, les blocages, les alertes et les données périmées.
4. Je peux ouvrir directement le détail d'un projet.

## 4. Règles de gestion

- Les compteurs sont dérivés des dossiers sous states/ et non stockés comme état métier.
- La barre représente la distribution des neuf étapes opérationnelles, pas un taux de complétion.
- blocked, completed et cancelled sont affichés séparément.
- Une collision de nom, une lecture partielle ou une source indisponible est signalée ; aucune donnée ambiguë n'est attribuée arbitrairement.
- L'état global est calculé par règles explicites et explicables ; sa taxonomie finale est à confirmer en conception.
- Afficher séparément dernière actualisation, dernier scan et dernière activité métier.

## 5. Critères d'acceptation

1. [ ] La page d'accueil liste tous les projets enregistrés.
2. [ ] Pour chaque projet, les compteurs correspondent à l'inventaire filesystem validé.
3. [ ] La barre exclut blocked/completed/cancelled et affiche clairement sa nature de distribution.
4. [ ] Une source indisponible ou des données périmées sont visiblement signalées.
5. [ ] Le clic sur un projet ouvre sa vue détaillée.
6. [ ] Aucun rafraîchissement ne modifie un dossier, un workflow ou une Recipe.

## 6. Scénarios de test minimum

1. Projet vide, projet avec fonctionnalités dans toutes les positions, projet bloqué.
2. Filesystem inaccessible, manifeste invalide, inventaire partiel.
3. Collision d'identité entre positions.
4. Actualisation réussie puis échec : dernier instantané marqué périmé.

## 7. Limites et points à préciser

- Respecter les décisions E11 D01–D33 et les invariants E10 cités dans le cahier de cadrage.
- Ne pas ajouter de base de données métier, d'authentification, de recherche transversale ou d'export.
- Les contrats de données, routes et composants techniques exacts sont à définir dans la conception technique avant implémentation.
- Tout comportement non spécifié doit être soumis à arbitrage ; ne pas inventer une règle métier.
