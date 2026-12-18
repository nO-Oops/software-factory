# ADR-004 — Temporal absent du code V1

- **Date** : 2026-12-18
- **Statut** : accepté (décision D4)

## Contexte

Le cahier des charges (§9) discute de la place éventuelle de Temporal pour
orchestrer des travaux futurs. Introduire l'orchestrateur dès la V1 alourdirait
un produit dont le périmètre est limité à la gestion des projets.

## Décision

**Aucun code Temporal en V1** : pas de dossiers `workflows/`, `activities/`
ni `workers/`, aucune dépendance vers l'orchestrateur.

## Conséquences

- Zéro dépendance d'infrastructure au-delà de FastAPI et du filesystem.
- La frontière de modules stricte (`api → services → models ← filesystem`)
  constitue le point de branchement futur : un worker Temporal consumerait
  `ProjectService` sans toucher aux couches inférieures.
- Aucun impact sur les contrats HTTP existants si l'orchestration revient.
