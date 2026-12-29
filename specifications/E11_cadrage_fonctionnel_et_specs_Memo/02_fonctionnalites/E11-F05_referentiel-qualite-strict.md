# E11-F05 — Référentiel qualité strict

**Identifiant de lot :** `referentiel-qualite-strict`  
**Statut :** spécification fonctionnelle détaillée — à valider  
**Cible :** E11

## 1. Finalité

Appliquer des contrôles communs et spécifiques, figés par étape, et empêcher toute progression non conforme.

## 2. Dépendances et prérequis

Workflow E10, critères D30/D50/D51, configuration globale et surcharges projet, mécanisme correction/test.

## 3. Parcours utilisateurs

1. Je consulte les contrôles applicables à une étape.
2. Je distingue résultats automatiques, preuves et validations humaines.
3. Je peux ajouter des contrôles propres au projet sans modifier le socle commun.
4. Je sais pourquoi une étape est autorisée, bloquée ou dirigée vers correction.

## 4. Règles de gestion

- Socle commun obligatoire ; contrôles projet uniquement additifs.
- Chaque contrôle a un identifiant, une étape, une définition, un type, un caractère obligatoire, paramètres et politique d'échec.
- Classification fixée avant lancement : corrigeable par correction/test, intervention humaine, non corrigeable automatiquement, informatif.
- États : passed, failed, not_run, awaiting_human, not_applicable avec justification si autorisé.
- Un contrôle obligatoire failed ou not_run interdit la progression.
- Une validation humaine requise non approuvée interdit la progression.
- Un snapshot immuable des contrôles est capturé au lancement et associé aux preuves.
- Goose ne peut pas déclarer seul la réussite d'un contrôle déterministe.

## 5. Critères d'acceptation

1. [ ] Un projet ne peut pas supprimer/désactiver/affaiblir un contrôle commun.
2. [ ] Les contrôles de l'étape sont figés au lancement.
3. [ ] Une modification du référentiel pendant un run n'affecte pas son snapshot.
4. [ ] Un contrôle obligatoire absent, échoué ou non exécuté bloque.
5. [ ] Un échec classé correctionnable utilise le cycle E10 correction→test lorsque permis.
6. [ ] Les autres échecs suivent leur traitement préconfiguré et sont tracés.
7. [ ] Chaque verdict possède une preuve ou une explication explicite d'absence.

## 6. Scénarios de test minimum

1. Socle commun + contrôles projet ; tentative de désactivation du socle.
2. Modification du référentiel pendant une exécution.
3. État passed/failed/not_run/awaiting_human/not_applicable.
4. Échec correctionnable, échec nécessitant humain, échec non corrigeable.
5. Course entre validation et changement de configuration.

## 7. Limites et points à préciser

- Respecter les décisions E11 D01–D33 et les invariants E10 cités dans le cahier de cadrage.
- Ne pas ajouter de base de données métier, d'authentification, de recherche transversale ou d'export.
- Les contrats de données, routes et composants techniques exacts sont à définir dans la conception technique avant implémentation.
- Tout comportement non spécifié doit être soumis à arbitrage ; ne pas inventer une règle métier.
