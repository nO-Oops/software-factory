# Matrice de recette fonctionnelle E11

| ID | Domaine | Scénario | Résultat attendu | Lot |
|---|---|---|---|---|
| REC-001 | Dashboard | Plusieurs projets avec états variés | Tous visibles et compteurs exacts | F01 |
| REC-002 | Dashboard | Fonctionnalités blocked/completed/cancelled | Compteurs séparés, exclus de la barre | F01 |
| REC-003 | Dashboard | Source filesystem indisponible | Données marquées périmées/indisponibles | F01 |
| REC-004 | Projet | Navigation quatre onglets | Contexte projet conservé | F02 |
| REC-005 | Projet | Projet sans activité | État vide explicite, pas d'erreur masquée | F02 |
| REC-006 | Commandes | Approbation de porte ouverte | Commande livrée et tracée | F03 |
| REC-007 | Commandes | Signal périmé ou porte fermée | Refus sans effet métier | F03 |
| REC-008 | Commandes | Double clic / retry | Un seul effet métier | F03 |
| REC-009 | Commandes | Arrêt pendant Recipe | Processus terminé selon E10, résultat tracé | F03 |
| REC-010 | Alertes | Ouverture puis résolution | Alerte conservée dans historique | F03 |
| REC-011 | Run | Run terminé avec logs | Fiche et synthèse cohérentes | F04 |
| REC-012 | Run | Logs purgés | Fiche métier disponible, logs signalés absents | F04 |
| REC-013 | Qualité | Contrôle obligatoire échoué | Progression bloquée ou correction selon classification | F05 |
| REC-014 | Qualité | Contrôle obligatoire non exécuté | Progression interdite | F05 |
| REC-015 | Qualité | Modification référentiel pendant run | Snapshot courant inchangé | F05 |
| REC-016 | Qualité | Projet tente de retirer contrôle commun | Modification refusée | F05 |
| REC-017 | Recipe | Publication sans approbation humaine | Candidate non publiée | F06 |
| REC-018 | Recipe | Contrôle publication échoué | Publication interdite | F06 |
| REC-019 | Recipe | Version indisponible | Exclue des nouveaux lancements, historique conservé | F06 |
| REC-020 | Diagnostic | Temporal inaccessible | Santé unavailable/unknown, jamais healthy | F07 |
| REC-021 | Scanner | Scan manuel | Scan additionnel, échéance périodique inchangée | F07 |
| REC-022 | Réconciliation | Proposition non approuvée | Aucun changement filesystem/workflow | F07 |
| REC-023 | Réconciliation | État changé après proposition | Revalidation échoue, correction refusée | F07 |
| REC-024 | Réconciliation | Fonctionnalité en exécution active | Aucune réparation qui la déplace | F07 |
| REC-025 | Configuration | Valeur invalide | Rejet atomique sans changement partiel | F08 |
| REC-026 | Configuration | Paramètre sensible | Confirmation détaillée obligatoire | F08 |
| REC-027 | Configuration | Retour à une ancienne valeur | Nouvelle modification historisée, pas restauration | F08 |
| REC-028 | Périmètre | Recherche globale demandée | Aucun moteur transversal présent | Tous |
| REC-029 | Périmètre | Export demandé | Aucun export présent | Tous |
| REC-030 | Non-régression | Recette E10 complète | Aucun invariant E10 régressé | Tous |

## Règles de preuve de recette

- Chaque ligne doit être associée à un test automatisé, un test d'intégration ou une preuve manuelle reproductible.
- Les tests E10 restent exécutés avant la recette E11.
- Les scénarios de course et d'idempotence sont obligatoires pour les commandes et réconciliations.
- Les tests ne doivent pas dépendre d'un Temporal ou Goose de production ; utiliser les doubles déterministes pour la CI, puis une recette d'intégration contrôlée.
