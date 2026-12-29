# E11-F07 — Diagnostic technique et réconciliation contrôlée

**Identifiant de lot :** `diagnostic-et-reconciliation`  
**Statut :** spécification fonctionnelle détaillée — à valider  
**Cible :** E11

## 1. Finalité

Montrer la santé des composants et permettre des diagnostics et corrections supervisés.

## 2. Dépendances et prérequis

Scanner E10, Temporal, Goose executor, réconciliation orphelins D54, journal, mouvements sous verrou.

## 3. Parcours utilisateurs

1. Je vois la santé de Temporal, Goose, scanner, exécutions et filesystem.
2. Je déclenche une vérification ou un scan manuel supplémentaire.
3. Je lance un diagnostic de cohérence et examine les corrections proposées.
4. Je valide ou refuse chaque correction et consulte l'historique complet.

## 4. Règles de gestion

- État de santé : healthy, degraded, unavailable ou unknown selon contrat à préciser ; erreur de vérification ne vaut jamais healthy.
- Scan manuel ajoute un passage et ne change pas le calendrier périodique.
- Réconciliation diagnostique avant toute correction.
- Chaque correction proposée comporte justification, préconditions, risque et effet attendu.
- Validation humaine explicite par correction ; revalidation juste avant application.
- Aucune réparation automatique.
- Opération sur une fonctionnalité engagée ou processus incertain refusée/différée.
- Historique durable des diagnostics, propositions, décisions et résultats.

## 5. Critères d'acceptation

1. [ ] Une source injoignable est affichée comme indisponible/unknown.
2. [ ] Un scan manuel ne décale pas le prochain scan périodique.
3. [ ] Un diagnostic sans approbation ne modifie rien.
4. [ ] Une correction devenue non sûre est refusée après revalidation.
5. [ ] Une fonctionnalité utilisée par un run actif n'est jamais déplacée.
6. [ ] Les refus et corrections différées sont conservés dans l'historique.

## 6. Scénarios de test minimum

1. Temporal/Goose/scanner/filesystem disponibles ou indisponibles.
2. Scan manuel en parallèle d'un tick périodique.
3. Réconciliation sans incohérence, avec incohérence sûre, avec incohérence dangereuse.
4. Exécution active, processus orphelin, identité PID non établie.
5. Crash avant/après approbation et idempotence de commande.

## 7. Limites et points à préciser

- Respecter les décisions E11 D01–D33 et les invariants E10 cités dans le cahier de cadrage.
- Ne pas ajouter de base de données métier, d'authentification, de recherche transversale ou d'export.
- Les contrats de données, routes et composants techniques exacts sont à définir dans la conception technique avant implémentation.
- Tout comportement non spécifié doit être soumis à arbitrage ; ne pas inventer une règle métier.
