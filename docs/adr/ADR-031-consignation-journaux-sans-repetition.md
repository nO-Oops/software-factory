# ADR-031 — Consignation des constats persistants sans répétition aux ticks

- **Date** : 2026-12-20
- **Statut** : accepté (décision D31, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

Au moment de la clôture du cadrage, la relecture des lots D27 et D28 a révélé une faille adjacente : le principe « consigné une fois, suivi jusqu'à résolution, sans répétition aux ticks du scanner » était énoncé au §4.1 pour les noms de dossiers invalides constatés en `backlog` (décision D28), mais pas au §4.2 pour les motifs de non-admission (décision D27). Lu au pied de la lettre, un dossier non admis pendant deux heures aurait généré environ cent vingt entrées dupliquées dans la catégorie « Refus et motifs » (§12), au cadencement fixé par D26. Le risque n'était pas seulement volumétrique : des journaux saturés de doublons nuisent à la lisibilité de la mémoire indépendante sur laquelle reposent la reconstruction (§11.2, décision D24) et la réconciliation au redémarrage (§8.5, décision D25).

## Décision

1. Une règle d'écriture des journaux est posée au §12 : un constat persistant — dossier non admis (§4.2), nom de dossier invalide (§4.1), anomalie de déplacement (§3.6) — est consigné une fois et suivi jusqu'à sa résolution, sans répétition aux ticks du scanner.
2. L'interface reflète l'état courant, recalculé à chaque tick, et non des événements répétés : la visibilité ne dépend pas de la répétition de la trace.
3. La résolution est toute transformation qui met fin au constat : complétion des informations, retour en `backlog`, annulation, suppression ou disparition de la condition détectée.
4. Le §4.2 reçoit un renvoi vers cette règle ; la formulation locale du §4.1 (noms invalides en `backlog`) est préservée comme mémoire vivante du principe, sans duplication.
5. Aucune catégorie ni criticité nouvelle n'est créée au §12 : il s'agit d'une règle d'écriture, non d'un type d'événement ; « Refus et motifs », « Transitions » et « Déplacements de dossiers » conservent leur régime.

## Conséquences

- §12 complété de la règle d'écriture, §4.2 renvoyé ; spécification en révision 0.16 ; remises en souffrance soldées, cadrage fonctionnel clos sans changement de périmètre.
- Micro-lot : aucun graphe, aucune topologie, aucun contrat touché ; aucune valeur chiffrée introduite.
- Choix assumé : généralisation de la règle au §12 plutôt que duplication au §4.2 — simplicité systémique, source unique du comportement des journaux ; réversible.
- Annotations d'archivage : notes de clôture ajoutées en métadonnées des ADR-014, 018, 019, 021 et 023 (frontières citées comme ouvertes résolues depuis par D20, D21, D22, D24, D26, D27, D28, D29) ; corps inchangés, aucune décision nouvelle pour ces annotations — elles référencent des décisions existantes, dans l'esprit des lignes Amendement/Complément de l'ADR-018.
- Alternatives écartées : duplication locale de la règle au §4.2 (duplication du principe, risque de divergence entre formulations) ; édition légère sans décision (romprait l'invariant de traçabilité selon lequel tout changement sémantique porte sa décision) ; différé en conception technique (la faille est textuelle, soluble maintenant).
- Preuves prévues : sonde de non-répétition (dossier persistant non admis ⇒ une seule entrée jusqu'à résolution), sonde de visibilité d'interface (état courant affiché sans événements répétés) — méthodologie E8.7.