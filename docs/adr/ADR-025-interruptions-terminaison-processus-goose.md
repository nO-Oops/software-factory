# ADR-025 — Interruptions et terminaison des processus Goose

- **Date** : 2026-12-19
- **Statut** : accepté (décision D25, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Amendement** : ADR-053 (décision D53, 2026-12-27) — canal d'arrêt effectif par annulation d'activité Temporal (heartbeat, escalade réelle sur le groupe, confirmation avant rejeu) ; ADR-054 (décision D54, 2026-12-27) — réconciliation des orphelins au démarrage (garde horodatage, blocage sûr, garde avant toute nouvelle Recipe) — spécification rév. 0.30/0.31. Corps inchangé.
- **Complété par** : ADR-061 (décision D61, 2026-12-28) — réparation d'un déplacement manuel différée pendant une exécution : `fonctionnalites_en_execution` dérivé du journal (démarrage sans fin, D24/D25) — spécification rév. 0.38. Corps inchangé.

## Contexte

Le point 8 du §14 du cadrage V2 laissait ouverte la gestion des interruptions et de la terminaison des processus Goose. Les décisions D21 et D22 conditionnent les mouvements vers `blocked` et `cancelled` à la « terminaison normale d'une Recipe Goose en cours » : un processus suspendu — vivant mais sans terme — rendrait ces attentes indéfinies et immobiliserait le projet (§5.1, une seule fonctionnalité à la fois par projet). Le §8.1 classe déjà « interruption de processus » parmi les erreurs techniques, mais ne couvre ni l'exécution sans terme ni l'arrêt voulu par l'utilisateur ; aucun code de gestion de subprocess n'existe côté V1 (domaine vierge). Le sujet se situe à l'intersection des spikes G2 (contrat d'invocation Goose) et G6 (PoC Temporal).

## Décision

1. Une exécution sans terme — processus vivant, sans progression ni achèvement — est une erreur technique (§8.1 enrichi). Toute interruption conduit au rejeu de l'étape entière (§8.4, décision D19) : aucun état partiel n'est sauvé, les protections du §11.3 et le remplacement des livrables (§8.3) s'appliquent.
2. Chaque exécution est soumise à une borne de durée, au-delà de laquelle elle est traitée comme erreur technique. Valeur et configurabilité relèvent de la conception technique ; une borne de durée n'est pas un compteur de tentatives (§8.2 inchangé).
3. L'utilisateur peut arrêter l'exécution en cours depuis l'interface (§13), par échelle d'escalade : signal gracieux, délai borné, terminaison forcée. Chaque cran est consigné aux journaux (§12), sans identité d'acteur (D16). Les attentes « après terminaison normale » (§3.5, §3.6, §4.5) trouvent leur fin assurée.
4. La terminaison porte sur l'ensemble de l'arbre de processus de l'exécution, Subrecipes gérées en interne par Goose incluses (§6.2) ; ce principe sera validé en conception technique par le spike G2.
5. Au redémarrage de Software Factory ou d'un worker Temporal, les exécutions démarrées sans fin enregistrée sont rapprochées de la réalité du filesystem et les processus orphelins neutralisés avant toute relance ; mécanisme en conception technique, sur la base du journal-mémoire (D24).
6. Le cycle de vie des processus Goose appartient aux activités Temporal : lanceur unique (D12), gestion technique des erreurs (§13) ; Software Factory ne met fin à aucun processus en dehors de ces activités.
7. Les catégories « Démarrage et fin des exécutions » du §12 sont portées critiques : aucune exécution ne démarre sans son événement de démarrage ; toute terminaison — normale, anormale ou forcée — porte son événement de fin.

## Conséquences

- Point 8 du §14 résolu ; §8.5 créé, §8.1 enrichi, §12 durci, cellules « terminaison normale » du §3.6 complétées d'un renvoi, responsabilité de l'interface complétée au §13, critère compagnon ajouté au §15 ; spécification en révision 0.10.
- Risque de deadlock des mouvements D21/D22 écarté : la fin de l'attente est assurée (borne de durée, arrêt humain, terminaison forcée).
- Dérivations assumées au-delà des axes arbitrés : montée en criticité des catégories « Démarrage et fin des exécutions » (§12) et complément de la ligne « Interface utilisateur » au §13 — réparations de cohérence, réversibles.
- Domaine vierge côté code : aucun héritage V1 (aucun subprocess dans `src/`) ; mécanique entièrement à concevoir, validée par les spikes G2/G6.
- Hors périmètre du cadrage : valeurs numériques, choix des signaux, suivi technique des processus (fichier d'identification éventuel dans `.orchestrator/`), limites de ressources entre projets — conception technique.
- Preuves prévues : sonde d'exécution sans terme (borne de durée déclenchée), sonde d'arrêt depuis l'interface (échelle gradée, traces complètes), sonde de réconciliation au redémarrage (orphelin neutralisé avant relance), sonde d'arbre de processus (descendants terminés) — méthodologie E8.7.
