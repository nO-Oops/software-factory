# ADR-074 — Pagination et volumétrie des vues E11

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

Le cadrage (§6.3) admet pagination et filtres locaux « si la volumétrie le nécessite »
sans chiffres validés (§17) ; le risque déclaré (§15) est de charger des logs complets
en mémoire. Les filtres locaux ne constituent pas un moteur de recherche transversal
(E11-D31 — exclus).

## Décision

1. Pagination côté serveur à **50 éléments par page** pour les listes (fonctionnalités,
   activité, alertes, catalogue) — `affichage.elements_par_page`, bornes [10..200].
2. Logs techniques : affichage plafonné aux **200 dernières lignes** par défaut avec
   navigation par plages — `affichage.lignes_logs_affichees`, bornes [20..2000] ;
   aucune lecture intégrale en mémoire (plafonds de lectureoctets bornés).
3. Filtres locaux par liste uniquement (gravité, projet, catégorie, période pour les
   alertes ; bundle, étape, statut, date pour le catalogue) — aucun index transversal.

## Conséquences

- UX et mémoire bornées quelle que soit la volumétrie ; paramètres exposés dans la
  section « préférences d'affichage » de la console F08 (ordinaires — D29) ;
  révisables par configuration.
