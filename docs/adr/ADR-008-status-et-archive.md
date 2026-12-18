# ADR-008 — `/status` et `/archive` : deux points d'entrée, une seule règle

- **Date** : 2026-12-18
- **Statut** : accepté (décision D8)

## Contexte

Le §7 du cahier des charges liste à la fois `POST /projects/{id}/status` et
`POST /projects/{id}/archive`. Deux routes pour un même résultat criaient le
risque de règles divergentes (validations, événements, codes d'erreur).

## Décision

`POST /projects/{id}/archive` est une **façade mince** : elle délègue au même
méthode de service que `/status` avec `target=archived`. La règle de transition,
les erreurs et l'événement émis (`project_archived`) sont identiques.

## Conséquences

- Source unique de vérité pour la règle ; équivalence vérifiée par test
  (même événement, même effet persisté).
- Ergonomie conservée : le cas d'usage « archiver » dispose de sa route
  expressive sans dupliquer la logique.
