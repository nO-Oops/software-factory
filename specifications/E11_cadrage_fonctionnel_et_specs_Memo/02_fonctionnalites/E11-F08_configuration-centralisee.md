# E11-F08 — Console de configuration E11

**Identifiant de lot :** `configuration-centralisee`  
**Statut :** spécification fonctionnelle détaillée — à valider  
**Cible :** E11

## 1. Finalité

Regrouper les paramètres E11, appliquer immédiatement les changements valides et conserver un historique consultatif.

## 2. Dépendances et prérequis

Configuration Pydantic existante, journaux de configuration E10, référentiel qualité, diagnostic.

## 3. Parcours utilisateurs

1. Je consulte les paramètres E11 dans un écran unique organisé en sections.
2. Je modifie un paramètre et vois s'il est appliqué immédiatement ou épinglé à un run.
3. Je consulte l'historique des valeurs sans restaurer une ancienne configuration.
4. Je confirme explicitement une modification sensible après lecture de ses conséquences.

## 4. Règles de gestion

- Configuration centralisée ; pas de brouillon groupé.
- Validation stricte, clés inconnues refusées, pas de repli silencieux.
- Paramètres ordinaires appliqués immédiatement.
- Paramètres sensibles exigent dialogue détaillé.
- Historique consultatif : date, paramètre, ancienne/nouvelle valeur, périmètre et résultat.
- Pas de restauration automatique ; retour arrière par nouvelle saisie.
- Les snapshots de contrôle en cours restent inchangés.

## 5. Critères d'acceptation

1. [ ] Une configuration invalide est rejetée sans effet partiel.
2. [ ] Une modification ordinaire prend effet immédiatement après enregistrement.
3. [ ] Une modification sensible n'est appliquée qu'après confirmation.
4. [ ] L'historique est append-only et non restaurable.
5. [ ] Les paramètres E10 existants ne sont pas dupliqués ni rendus contradictoires.
6. [ ] Les valeurs non encore arbitrées (intervalle UI, rétention logs) ne sont pas inventées.

## 6. Scénarios de test minimum

1. Validation stricte et clé inconnue.
2. Modification ordinaire et sensible.
3. Changement pendant une exécution avec snapshot épinglé.
4. Historique corrompu ou indisponible.

## 7. Limites et points à préciser

- Respecter les décisions E11 D01–D33 et les invariants E10 cités dans le cahier de cadrage.
- Ne pas ajouter de base de données métier, d'authentification, de recherche transversale ou d'export.
- Les contrats de données, routes et composants techniques exacts sont à définir dans la conception technique avant implémentation.
- Tout comportement non spécifié doit être soumis à arbitrage ; ne pas inventer une règle métier.
