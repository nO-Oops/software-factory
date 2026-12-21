# ADR-036 — Méthodologie de déploiement d'E10 (jalons, portes, compatibilité V1)

- **Date** : 2026-12-21
- **Statut** : accepté (décision D36, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Note de clarification** (2026-12-21) : le point 10 est complété — les questions C2 et C3 ont été arbitrées par le propriétaire (décisions D37 et D38, ADR-037 et ADR-038) ; corps inchangé, la spécification fait foi.
- **Note de numérotation** (2026-12-21) : la prévision « D37+ » des Conséquences est caduque — D37 et D38 ont été consommés par les arbitrages C2/C3 ; les ADR techniques issus de P0.a démarrent à **D39** (voir `docs/conception-technique-e10.md`). Corps inchangé, la spécification fait foi.

## Contexte

La conclusion de la spécification 03 (révision 0.20, §16) designate la conception technique détaillée comme phase suivante. E8 a démontré la valeur d'une mission incrémentale à livraison reproductible ; la V2 introduit en revanche deux composants externes dont les contrats ne sont pas explorés (Temporal côté déploiement, Goose côté invocation et cycle de vie — spikes annoncés G2 et G6). Le propriétaire devait valider un cadre de déroulement : granularité des jalons, règles de qualité continues, portes face aux incertitudes des spikes, et relation avec le code V1 existant.

## Décision

1. Un plan de **11 jalons (E10.1 → E10.11) groupés en 8 phases (P0 à P7)** est formalisé dans [`docs/plan-jalons-e10.md`](../plan-jalons-e10.md) ; la spécification 03 demeure la seule base fonctionnelle de référence, le plan étant un document de pilotage non normatif.
2. **Règle du jalon vert** : chaque jalon se termine suite complète passée (dont la suite V1, jamais en régression), ruff et mypy propres, au moins un test de scénario par critère du §15 couvert.
3. **Spikes comme portes** : G2 (contrat d'invocation Goose, terminaison d'arbre de processus) conditionne la Phase 3 et notamment E10.7 ; G6 informe les limites de ressources inter-projets. Échec ou surprise → arbitrage du propriétaire avant d'engager les jalons affectés ; les Phases 1–2 (filesystem pur) ne sont pas bloquées.
4. **Extension additive du monolithe existant** (`src/orchestrator/`, nouveaux sous-modules `features/`, `scanner/`, `workflows/`, `activities/`) ; pas de service séparé ; la V1 continue de tourner pendant tout le chantier.
5. **Intentions du scanner persistées en fichiers JSON** dans `.orchestrator/intents/` — aucune base de données applicative (principe 2 de la spécification 03).
6. **Temporal** : serveur de développement local (docker-compose) retenu pour la recette ; les jalons filesystem doivent rester testables sans Temporal.
7. **Bornes chiffrées du §8.5** (durée maximale, délai gracieux) : proposées en conception technique, calées sur les observations de G2, consignées dans l'ADR technique correspondant — jamais enterrées dans le code.
8. **Cycle d'ambiguïté** : toute ambiguïté découverte dans la spécification 03 pendant la conception suit la gouvernance habituelle (nouvelle décision Dxx + ADR + révision du cadrage) ; aucune modification silencieuse.
9. **Recette de Phase 7** : matrice de couverture des critères du §15 (critère → test/script démonstratif), parcours fonctionnel scripté sur un projet de démonstration dédié jetable et tracé, preuve de reproductibilité en venv frais depuis l'archive, livraison `software-factory-v2-e10.zip` + rapport en sections A–F + empreinte consignée hors archive, archives antérieures intanches.
10. **Points volontairement non tranchés** : le format physique et l'hébergement des Recipes (question C2) et la disponibilité de Goose ainsi que sa présence en CI (question C3) restent ouverts ; ils sont renvoyés au spike G2 et à la conception technique. Tant que C3 n'est pas tranché, E10.7 se conçoit derrière le contrat G2 avec un faux-exécuteur déterministe envisageable en recette.

## Conséquences

- Le plan devient la référence de pilotage d'E10, mis à jour au fil des jalons (état, date, commit).
- Aucun impact immédiat sur le code : les Phases 1–2 peuvent démarrer sans attendre C2/C3 ; la Phase 3 est gatée par G2.
- Les prochains ADR techniques (issus de P0.a) porteront la numérotation D37+.
- La suite V1 (236 tests) et la livraison E8 (archive r3, photo de `903a884`) restent valables ; elles seront emportées par la prochaine livraison sans régénération intermédiaire.
