# ADR-021 — `blocked` : nœud du graphe et position du workflow

- **Date** : 2026-12-19
- **Statut** : accepté (décision D21, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Note de clôture** (2026-12-20) : la latence d'intervention citée comme ouverte (§14.12) a été bornée depuis par l'intervalle fixé au §10 (décision D26) ; le sort du workflow Temporal actif dont l'arc disparaît du graphe effectif reste diffré en conception technique ; corps inchangé, la spécification fait foi.
- **Remplace** : ADR-011 (doctrine du drapeau)
- **Amende** : ADR-018 (paragraphe « Surcouches » et interdiction 6 du §3.6)
- **Complété par** : ADR-055 (décision D55 — garde de reprise : configuration effective vérifiée à la consommation et juste avant le mouvement) ; ADR-056 (décision D56 — entrée en `blocked` par désactivation : intention relue à la fin de la Recipe, une étape réactivée l'annule) — corps inchangé.

## Contexte

Le point 2 du §14 du cadrage V2 demandait de représenter le cas où une étape est désactivée alors que le dossier se trouve déjà dans cette étape. La doctrine D11 (ADR-011) répondait par une surcouche : « le drapeau suspend, la position localise ». Trois limites ont motivé la révision : (1) la même information vivait à trois endroits — position du dossier, drapeau dans `feature.yaml`, marqueur latéral — avec risque de divergence ; (2) le cas du §14.2 n'avait pas de destination tangible dans le catalogue fixe ; (3) la détection (§10) et le contrôle d'intégrité (§11) dépendaient d'un croisement lieu × drapeau. L'utilisateur a proposé de promouvoir `blocked` au rang de nœud du graphe et de position du workflow, puis a arbitré quatre points : direction confirmée, retour vers la position pré-blocage, sortie uniquement par autorisation interface, arrêt global maintenu hors `blocked`.

## Décision

1. `blocked` est un nœud du graphe des transitions (§3.6) et une position du workflow : un répertoire supplémentaire au côté de `completed` (§3.1, §9.1), non terminal, de suspension traversante.
2. Entrées en `blocked` : échec fonctionnel hors `test` (§8.4), refus humain en `delivery` (§7.3), désactivation d'une étape alors que le dossier s'y trouve (§3.4, §3.5 — point 2 du §14 résolu). Le mouvement par désactivation intervient après terminaison normale d'une Recipe Goose en cours.
3. Sortie unique : `blocked → position pré-blocage`, mouvement atomique réalisé par les activités Temporal prédéfinies (§13), uniquement sur autorisation humaine explicite depuis l'interface (§7.3, §8.2). Aucune sortie automatique, y compris lors de la réactivation d'une étape désactivée : l'application automatique des configurations (D20) ne crée pas de sortie de `blocked`.
4. La position pré-blocage est enregistrée dans `feature.yaml` avant le mouvement (invariant de reprise) ; contrainte portée sur le §14.5 (structure de `feature.yaml`, encore ouverte).
5. Garde dérivée : la reprise n'est admise que si la position pré-blocage figure dans le graphe effectif du projet ; si l'étape cible est désactivée, la fonctionnalité demeure en `blocked`.
6. L'arrêt global du projet (§5.3) reste un interrupteur de traitement : il suspend le travail sans transférer de dossiers vers `blocked`.
7. La réintégration promise au §3.5 (« une étape réactivée doit être réintégrée dans les parcours concernés ») s'opère au moment de la reprise autorisée, non automatiquement.

## Conséquences

- Remplacement formel de D11/ADR-011 : la formule « le drapeau suspend, la position localise » est retirée de la spécification ; la doctrine D17 (« un drapeau compense l'absence de position ») perd son application à `blocked`.
- Amendement d'ADR-018 : l'interdiction 6 (« aucun arc vers ou depuis `blocked` ») est remplacée par l'unicité de l'arc sortant sous garde humaine ; le paragraphe « Surcouches » du §3.6 est réécrit en « Position `blocked` ».
- Cascade rédactionnelle (révision 0.7) : §3.1, §3.6, §5.3, §7.3, §8.2, §8.4, §9.1 (arborescence) ; point 2 du §14 annoté comme spécifié ; critère compagnon ajouté au §15.
- Source de vérité unique : le lieu est l'état ; le rename atomique suffit, comme pour tout autre arc. La coordination « interface → drapeau → scanner » est remplacée par la détection scanner de la présence en `blocked` (canal de détection unique inchangé, décision D12).
- Nouveau risque d'intégrité : écart entre la position pré-blocage enregistrée et la réalité (dossier supprimé pendant le blocage, par exemple) — territoire du §14.6, ouvert.
- Difficultés résiduelles du §14.2 non couvertes par cette décision : sort du workflow Temporal actif dont l'arc disparaît du graphe effectif (conception technique, §13) ; latence d'intervention bornée par l'intervalle de scan (§14.12, ouvert). L'utilisateur reste l'acteur assigné au dénouement via le §5.3.
- Preuves prévues en conception technique : sonde d'entrée/sortie de `blocked` (rename atomique, invariant d'enregistrement préalable), sonde de garde (reprise refusée si la cible est désactivée), sonde de non-sortie automatique après réactivation (méthodologie E8.7).