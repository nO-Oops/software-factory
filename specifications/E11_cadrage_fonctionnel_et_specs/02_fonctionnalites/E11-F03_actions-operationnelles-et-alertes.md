# E11-F03 — Actions opérationnelles et gestion des alertes

**Identifiant de lot :** `actions-operationnelles-et-alertes`  
**Statut :** spécification fonctionnelle détaillée — à valider  
**Cible :** E11

## 1. Finalité

Permettre les décisions et interventions autorisées depuis l'interface, avec confirmation et traçabilité.

## 2. Dépendances et prérequis

Commandes E10-D52/D58 ; workflows Temporal ; journal append-only ; E11-F02.

## 3. Parcours utilisateurs

1. Je peux approuver ou refuser une porte humaine ouverte.
2. Je peux reprendre une fonctionnalité bloquée si les gardes E10 le permettent.
3. Je peux annuler une fonctionnalité ou arrêter réellement un run.
4. Je consulte les alertes actives et l'historique des alertes résolues.

## 4. Règles de gestion

- Toute commande est revalidée côté serveur au moment de sa consommation.
- Les commandes humaines conservent l'identifiant durable decision_id/gate_id et l'accusé de livraison E10.
- Le succès n'est annoncé qu'après confirmation durable et livraison.
- Un refus exige un motif ; une annulation demande un motif recommandé.
- Arrêt = terminaison effective du processus Goose selon le protocole E10, pas seulement signal UI.
- Alertes : gravité critique, avertissement, information ; actives et résolues conservées.
- Une alerte n'est résolue qu'après vérification de la disparition de sa condition.

## 5. Critères d'acceptation

1. [ ] Une action invalide au moment du clic est refusée sans effet et avec explication.
2. [ ] Les dialogues affichent projet, fonctionnalité, position, conséquences et motif éventuel.
3. [ ] Un double clic ou retry ne produit pas deux effets métier.
4. [ ] Chaque commande produit une trace durable et son issue.
5. [ ] Les alertes résolues restent consultables et ne peuvent pas être effacées depuis l'UI.
6. [ ] Aucune notification externe n'est émise.

## 6. Scénarios de test minimum

1. Porte humaine fermée, signal périmé, décision déjà reçue, Temporal indisponible.
2. Reprise d'étape désactivée, fonctionnalité en collision, fonctionnalité déjà annulée.
3. Arrêt pendant une Recipe et course fin Recipe/signal.
4. Déduplication et résolution d'alertes.

## 7. Limites et points à préciser

- Respecter les décisions E11 D01–D33 et les invariants E10 cités dans le cahier de cadrage.
- Ne pas ajouter de base de données métier, d'authentification, de recherche transversale ou d'export.
- Les contrats de données, routes et composants techniques exacts sont à définir dans la conception technique avant implémentation.
- Tout comportement non spécifié doit être soumis à arbitrage ; ne pas inventer une règle métier.
