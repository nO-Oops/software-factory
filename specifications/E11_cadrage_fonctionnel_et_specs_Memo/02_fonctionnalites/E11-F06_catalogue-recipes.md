# E11-F06 — Catalogue et administration des Recipes

**Identifiant de lot :** `catalogue-recipes`  
**Statut :** spécification fonctionnelle détaillée — à valider  
**Cible :** E11

## 1. Finalité

Rendre le stock global de Recipes consultable et administrable sans éditeur intégré.

## 2. Dépendances et prérequis

Stock global E10-D46, publication write-once, hash SHA-256, oracles Goose, journal global.

## 3. Parcours utilisateurs

1. Je parcours les Recipes sous forme de liste et ouvre une fiche détaillée.
2. Je consulte versions, hash, entrées/sorties et historique d'utilisation.
3. Je soumets une nouvelle version à des contrôles automatiques puis à une validation humaine.
4. Je rends une version indisponible pour les nouveaux lancements.

## 4. Règles de gestion

- Le stock global application-level storage.recipes_root est la source de vérité.
- Les versions publiées sont immuables et write-once.
- Une nouvelle version n'écrase jamais une version publiée.
- Publication : contrôles automatiques puis validation humaine explicite.
- Un échec automatique interdit la publication ; refus humain conserve la candidate non publiée.
- Indisponibilité immédiate pour nouvelles sélections ; exécutions engagées continuent avec référence épinglée.
- Pas d'éditeur navigateur ni de génération autonome de Recipes.

## 5. Critères d'acceptation

1. [ ] La vue liste et la fiche détaillée exposent les métadonnées réellement disponibles.
2. [ ] Le hash du bundle et les empreintes des fichiers sont vérifiés selon E10.
3. [ ] Un contrôle de publication échoué bloque.
4. [ ] Sans approbation humaine, aucune candidate n'est publiée.
5. [ ] Une version publiée ne peut pas être modifiée ou écrasée.
6. [ ] Une version indisponible reste consultable et exclue des nouveaux lancements.
7. [ ] Les exécutions historiques conservent leur référence exacte.

## 6. Scénarios de test minimum

1. Candidate valide, invalide, hash divergent, Subrecipe absente.
2. Refus humain, validation humaine, tentative de republication identique.
3. Version rendue indisponible pendant qu'un run l'utilise.
4. Stock global indisponible ou corrompu.

## 7. Limites et points à préciser

- Respecter les décisions E11 D01–D33 et les invariants E10 cités dans le cahier de cadrage.
- Ne pas ajouter de base de données métier, d'authentification, de recherche transversale ou d'export.
- Les contrats de données, routes et composants techniques exacts sont à définir dans la conception technique avant implémentation.
- Tout comportement non spécifié doit être soumis à arbitrage ; ne pas inventer une règle métier.
