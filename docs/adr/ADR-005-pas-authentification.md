# ADR-005 — Aucune authentification en V1

- **Date** : 2026-12-18
- **Statut** : accepté (décision D5)

## Contexte

Le §12 du cahier des charges fixe un socle de sécurité minimal. Pour un
prototype local mono-utilisateur, une couche d'authentification complète
compte (sessions, rôles, gestion de secrets) disproportionnée.

## Décision

**Pas d'authentification ni d'autorisation en V1.** Mesures compensatoires :

- bind par défaut `127.0.0.1` (jamais d'exposition réseau par défaut) ;
- acteur des événements d'audit fixé à `system` ;
- réponses d'erreur sobres : aucun chemin interne ni traceback divulgué.

## Conséquences

- Acceptable pour un usage local ; **traitement obligatoire avant toute
  exposition réseau** (proxy inverse authentifié ou mécanisme intégré).
- L'acteur `system` sera remplacé par un acteur réel quand l'authentification
  arrivera ; le format JSONL de l'historique ne changera pas.
