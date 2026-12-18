# ADR-002 — Stockage plat `projects/<project_id>/`

- **Date** : 2026-12-18
- **Statut** : accepté (décision D2)

## Contexte

Le cahier des charges (§6) recommande l'arborescence `projects/<id>/` mais
laissait ouvertes des variantes organisant les répertoires par statut
(`projects/actifs/`, `projects/archives/`…).

## Décision

Stockage **plat** : un répertoire par projet directement sous la racine de
stockage. Le statut vit **uniquement** dans `projects/<id>/project.yaml` ;
l'archivage ne déplace ni ne renomme quoi que ce soit.

## Conséquences

- Source de vérité unique et localisée par projet ; pas de désynchronisation
  entre arborescence et contenu.
- Les transitions de statut sont de simples réécritures atomiques du
  manifeste : pas de mouvement de répertoire pendant les mutations.
- Le listage parcourt la racine ; le rapport d'intégrité (F7) agrège les
  anomalies par répertoire sans heuristique de classement.
