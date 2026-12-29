# E11-F09 — Memory Models par projet

## Objectif
Fournir à chaque projet deux mémoires spécialisées indépendantes : une mémoire de conception et une mémoire de développement. Les modèles exécutifs du projet interrogent ces mémoires sans mélanger les corpus ni les projets.

## Périmètre fonctionnel
- Registre des deux Memory Models par projet.
- Définition et inspection des corpus de conception et de développement.
- Manifeste de sources, empreintes et instantané immuable par candidate.
- Préparation, évaluation, approbation/refus et publication contrôlée.
- Versionnement indépendant et conservation des versions antérieures.
- Épinglage des versions utilisées au démarrage d'une exécution.
- Signalement d'indisponibilité, d'obsolescence et d'échec.
- Service de réconciliation en lecture seule entre les deux mémoires.
- Historique auditable des reconstructions, évaluations et validations.

## Hors périmètre / interdictions
- Pas de mémoire commune entre projets dans cette version.
- Pas de mémoire globale partagée entre les rôles.
- Pas de modification automatique des spécifications à partir du code.
- Pas de modification automatique du code à partir des résultats de réconciliation.
- Pas de publication automatique d'une candidate.
- Pas d'injection de changements dans un corpus candidat déjà figé.
- Pas d'assimilation présumée de Memory as a Model à un simple RAG.

## Corpus conception
Cahier des charges, exigences, spécifications, décisions/ADR, architecture, conception technique, contrats API, modèles de données, critères d'acceptation, référentiels qualité et documentation de conception validée. Les logs, temporaires, artefacts de build et versions historiques sont exclus du corpus actif par défaut.

## Corpus développement
Code source, modules, dépendances, configuration non secrète, documentation technique, résultats de tests, contrôles qualité, anomalies, diagnostics et corrections. La mémoire distingue l'état courant, le dernier état qualité contextualisé et l'historique. Secrets et données non nécessaires exclus.

## Cycle d'une candidate
1. Détection des changements.
2. Instantané immuable et manifeste de sources.
3. Empreintes du corpus.
4. Construction de la candidate.
5. Évaluation automatisée.
6. Validation humaine explicite.
7. Publication atomique ou refus.
8. Conservation de l'historique.

Les modifications du corpus après l'instantané alimentent une candidate ultérieure. Elles ne changent jamais la candidate en cours.

## Règles d'exécution
Les versions exactes des mémoires utilisées sont épinglées au démarrage. Une exécution en cours ne bascule pas automatiquement sur une mémoire publiée ultérieurement. Les Recipes déclarent les types de mémoire nécessaires ; la Factory fournit les références exactes et vérifie l'appartenance au projet.

## Réconciliation
Le service compare les connaissances des deux mémoires et produit des écarts sourcés : spécifié/non implémenté, implémenté/non spécifié, divergence de contrat, décision d'architecture non reflétée, couverture de test insuffisante. Il est strictement en lecture seule et ne corrige rien automatiquement.

## Affectation aux tâches
| Tâche | Conception | Développement |
|---|---|---|
| Analyse | Obligatoire | Selon besoin |
| Spécification | Obligatoire | Selon besoin |
| Architecture | Obligatoire | Selon besoin |
| Développement | Obligatoire | Obligatoire |
| Test | Obligatoire | Obligatoire |
| Correction | Obligatoire | Obligatoire |
| Livraison | Obligatoire | Obligatoire |

## Critères d'acceptation
- Deux mémoires indépendantes par projet.
- Isolation inter-projets vérifiée.
- Corpus et versions distincts.
- Instantané candidat immuable.
- Évaluation et approbation humaines obligatoires.
- Refus/échec sans changement de la mémoire active.
- Versions épinglées aux exécutions.
- Résultats de tests contextualisés.
- Réconciliation en lecture seule et traçable.
- Obsolescence et indisponibilité explicitement signalées.

## Spike technique obligatoire
Avant de figer les contrats techniques, comparer un Memory Model paramétrique spécialisé à une baseline RAG/documentaire sur un corpus représentatif et un jeu de questions de référence. Mesurer fidélité, couverture, contradictions, traçabilité, robustesse, latence, coûts et reproductibilité. La faisabilité, les ressources et les performances ne sont pas présumées.
