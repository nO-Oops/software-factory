# ADR-001 — Le statut `archived` est terminal en V1

- **Date** : 2026-12-18
- **Statut** : accepté (décision D1, arbitrage utilisateur)

## Contexte

Le cycle de vie V1 compte quatre statuts : `draft`, `active`, `blocked`,
`archived`. La question de la restauration depuis `archived` (réactivation,
duplication…) restait ouverte dans le cahier des charges (§15.2).

## Décision

La restauration est **hors V1**. `archived` est un état terminal :
`ALLOWED_TRANSITIONS[ARCHIVED]` est vide et toute transition depuis
`archived` est refusée (`InvalidTransitionError` → HTTP 409).

## Conséquences

- Machine à états simple, entièrement couverte par tests (matrice complète).
- Aucune donnée n'est détruite à l'archivage : tout reste dans
  `projects/<id>/` (cf. ADR-002).
- Une réactivation future sera une extension additive (ajout de transitions
  et d'un type d'événement) sans migration de données.
