# Registre des lots fonctionnels E11

| ID | Dossier proposé | Intitulé | Priorité | Dépendances principales |
|---|---|---|---|---|
| E11-F01 | `tableau-de-bord-global` | Tableau de bord global | Haute | E10 stable  |
| E11-F02 | `detail-projet-et-navigation` | Détail projet et navigation par onglets | Haute | E11-F01  |
| E11-F03 | `actions-operationnelles-et-alertes` | Actions opérationnelles et gestion des alertes | Haute | Commandes E10-D52/D58  |
| E11-F04 | `observabilite-des-executions` | Observabilité des exécutions | Haute | Runs E10, journal JSONL, contexte validation D50, logs Goose, livrables filesystem. |
| E11-F05 | `referentiel-qualite-strict` | Référentiel qualité strict | Haute | Workflow E10, critères D30/D50/D51, configuration globale et surcharges projet, mécanisme correction/test. |
| E11-F06 | `catalogue-recipes` | Catalogue et administration des Recipes | Haute | Stock global E10-D46, publication write-once, hash SHA-256, oracles Goose, journal global. |
| E11-F07 | `diagnostic-et-reconciliation` | Diagnostic technique et réconciliation contrôlée | Haute | Scanner E10, Temporal, Goose executor, réconciliation orphelins D54, journal, mouvements sous verrou. |
| E11-F08 | `configuration-centralisee` | Console de configuration E11 | Haute | Configuration Pydantic existante, journaux de configuration E10, référentiel qualité, diagnostic. |

> Ce registre est un plan de lots, pas une liste de tâches prêtes à lancer dans E10. Chaque lot doit être découpé après conception technique en fonctionnalités atomiques avec description et critères d'acceptation propres.

- **E11-F09 — Memory Models par projet** : deux mémoires indépendantes (conception et développement), reconstruction contrôlée, versions épinglées et réconciliation en lecture seule.
