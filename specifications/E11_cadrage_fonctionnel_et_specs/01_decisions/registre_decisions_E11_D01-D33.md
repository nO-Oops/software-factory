# Registre des décisions E11

**Version :** 0.1 — 28 décembre 2026  
**Statut :** décisions recueillies et consolidées ; les détails non arbitrés sont listés dans le cadrage.

## D01 — Page d'accueil globale

La page d'accueil présente l'ensemble des projets de la Software Factory.

## D02 — Vue globale détaillée

Chaque projet présente son état, les volumes, la distribution par position, l'activité et les alertes.

## D03 — Compteurs et barre de distribution

Combiner compteurs par position et barre visuelle ; la barre est une distribution, pas un pourcentage d'avancement. `blocked`, `completed`, `cancelled` sont séparés.

## D04 — Détail projet par onglets

Quatre onglets : Workflow, Fonctionnalités, Activité, Alertes. En-tête projet persistant.

## D05 — Actualisation automatique et manuelle

Actualisation périodique et bouton d'actualisation immédiate ; aucun bouton ne déclenche d'action métier.

## D06 — Intervalle global UI

Un intervalle global s'applique à toutes les vues ; indépendant du scanner E10. Valeur initiale à arbitrer (10 s proposé, non confirmé).

## D07 — Actions directes depuis l'interface

Approbation, refus, reprise, annulation et arrêt d'exécution disponibles sous réserve de validité côté serveur.

## D08 — Confirmation détaillée

Les actions sensibles présentent objet, position, contexte, conséquences, risques et motif éventuel avant confirmation.

## D09 — Alertes actives et historique

Conserver les alertes actives et résolues avec ouverture, résolution, gravité et liens aux événements.

## D10 — Notifications dans l'application uniquement

Aucune notification système, push ou e-mail.

## D11 — Synthèse des exécutions et accès logs

Synthèse lisible par défaut, accès complémentaire aux journaux techniques complets disponibles en lecture seule.

## D12 — Conservation différenciée

Historique métier durable ; logs techniques détaillés à durée limitée configurable. Durée exacte à arbitrer.

## D13 — Socle qualité commun et contrôles projet

Contrôles communs obligatoires, complétés par des contrôles propres au projet.

## D14 — Traitement selon catégorie d'échec

Cycle correction→test pour les échecs classés corrigeables ; sinon blocage/intervention humaine selon la classification préalable.

## D15 — Référentiel qualité central et compléments projet

Le socle est administré globalement ; les projets peuvent ajouter des contrôles sans affaiblir le socle.

## D16 — Contrôles épinglés au lancement

Instantané immuable des contrôles et paramètres au début de chaque étape ; les changements n'affectent que les étapes suivantes.

## D17 — Catalogue Recipes liste et fiches

Vue liste consultable et fiche détaillée par version.

## D18 — Catalogue administrable

Publication d'une version et gestion de disponibilité depuis le catalogue ; pas d'éditeur de Recipe.

## D19 — Indisponibilité immédiate

Une version indisponible sort immédiatement des nouvelles sélections ; les exécutions engagées continuent avec leur référence épinglée.

## D20 — Publication avec contrôle et validation humaine

Contrôles automatiques préalables obligatoires, rapport, puis approbation humaine explicite avant publication write-once.

## D21 — Diagnostic santé intégré

Diagnostic de Temporal, Goose, scanner, exécutions, filesystem et cohérence affiché dans la vue globale et Alertes.

## D22 — Actions de diagnostic manuelles

L'opérateur peut relancer un scan, revérifier la santé, lancer un diagnostic de réconciliation et vérifier les processus.

## D23 — Scan manuel indépendant

Un scan manuel ajoute un passage sans modifier l'échéance du scanner périodique.

## D24 — Réconciliation avec corrections approuvées

Proposer les corrections, expliquer risques, demander validation, revalider juste avant application ; aucune réparation automatique.

## D25 — Historique intégral des diagnostics

Conserver diagnostics, incohérences, propositions, décisions, refus, corrections et vérification postérieure.

## D26 — Configuration centralisée

Un seul écran Configuration avec sections par domaine.

## D27 — Application immédiate

Chaque modification validée est enregistrée et appliquée immédiatement ; pas de brouillon groupé.

## D28 — Historique consultatif

Anciennes valeurs consultables, pas de restauration automatique ; retour arrière par nouvelle modification.

## D29 — Confirmation renforcée des paramètres sensibles

Confirmation détaillée pour qualité, règles d'échec, conservation et paramètres diagnostic/réconciliation.

## D30 — Mono-utilisateur local

Pas d'authentification ni comptes ; conserver l'écoute locale par défaut et aucune exposition réseau implicite.

## D31 — Pas de recherche transversale

Aucun moteur de recherche global ni indexation ; filtres locaux de listes permis.

## D32 — Pas d'export

Aucun export de données ou de rapports.

## D33 — Interface moderne et sobre

Cartes et indicateurs utiles, tableaux lisibles, couleurs sémantiques, navigation cohérente, sans animations décoratives.

