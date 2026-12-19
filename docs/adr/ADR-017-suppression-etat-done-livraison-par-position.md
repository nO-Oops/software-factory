# ADR-017 — Suppression de l'état `done` : la livraison est la position dans `completed`

- **Date** : 2026-12-19
- **Statut** : accepté (décision D17, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

Le §7.4 du cadrage fonctionnel V2 (révision 0.1) listait, après approbation humaine de la livraison, quatre actions dont « La fonctionnalité passe à `done` ». Cet état apparaissait exactement une fois dans tout le document, sans jamais être défini : absent du tableau des étapes (§3.1), de la source de vérité (§9.2) et des critères d'acceptation (§15) — un vocabulaire résiduel.

Or le §9.2 établit que la position physique du dossier détermine la position métier et que les métadonnées ne peuvent pas la contredire. L'état `done` était donc soit redondant (synonyme de « situé dans `completed` »), soit contradictoire (état persistant susceptible de diverger de la position). Dans les deux cas, il imposait un mécanisme de réconciliation permanent pour une redondance supprimable à la source.

L'ordre d'origine (« le workflow est clôturé » avant « le dossier est déplacé ») laissait par ailleurs un trou de récupération : si la clôture réussissait et que le déplacement échouait, plus aucun acteur durable n'aurait effectué le mouvement (cf. atomicité des déplacements §9.3, angle mort G5).

Cette tension (T7 identifiée lors de l'analyse critique) conditionnait le schéma de `feature.yaml` (§14.5, point P0).

## Décision

Arbitrage utilisateur, appliqué intégralement :

- **Suppression de l'état `done`** : le déplacement vers `completed` constitue la livraison ; la position du dossier est l'état métier (§9.2) ; aucun état persistant supplémentaire n'est créé. §7.4 réécrit (spécification en révision 0.3).
- **Inversion de l'ordre** : le déplacement est effectué d'abord ; le workflow Temporal n'est clôturé qu'après la réussite du déplacement. Si le déplacement échoue, le workflow reste vivant et la reprise technique (§8) s'applique.
- **Traçabilité explicite** : l'approbation humaine, le déplacement et la clôture sont tracés dans les journaux ; une entrée « Livraisons » est ajoutée à la liste du §12.
- **Doctrine achevée depuis D11** : « un drapeau compense l'absence de position ; il ne doublonne jamais une position existante ». Bloqué ou annulé (pas d'armoire physique) → drapeau ; livré (armoire physique existe) → position seule.

## Conséquences

- La spécification 03 passe en révision 0.3 : §7.4 réécrit, §12 renforcé, note de révision en tête du document.
- Contrainte positive sur §14.5 (P0) : les « métadonnées de suivi » de `feature.yaml` ne porteront aucun état de livraison persisté ; ce point P0 se trouve débloqué.
- Scanner (§10) et sélection des fonctionnalités (§5) : l'exclusion des fonctionnalités livrées repose uniquement sur la position — triviale et sans divergence possible.
- Cohérence sous crash : un seul mouvement atomique (§9.3/G5) ; la fenêtre de divergence entre vérité physique et vérité métier se réduit à la durée du déplacement lui-même.
- Besoin d'affichage (« Terminé », « Livrée ») : projection calculée depuis la position, jamais persistée — réemploi du patron `edition_possible` établi en E8.2.
- Clarification pour la migration V1↔V2 (G1) : `completed` (V2, fonctionnalité, terminale, non réouvrable selon §4.4, évolutive via une nouvelle fonctionnalité dans `backlog`) ne doit pas être confondu avec `archived` (V1, projet, terminal en lecture seule selon D1).
- Déplacement manuel vers `completed` sans approbation : la position répond immédiatement (livré) et l'absence des événements d'approbation et de validation fait remonter une anomalie d'intégrité à enquêter (§11.2).