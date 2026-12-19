# ADR-026 — Intervalle de scan : valeur initiale et contraintes

- **Date** : 2026-12-19
- **Statut** : accepté (décision D26, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

Le point 12 du §14 du cadrage V2 laissait ouverte la « valeur initiale et contraintes de l'intervalle de scan » ; le §10 déclarait l'intervalle configurable sans fixer de valeur. Quatre engagements du corpus dépendent du tick du scanner : élection d'un dossier déposé dans `ready` (§5.2, décision D14), remise en marche après débloquage (§8.4), détection d'une suppression accidentelle au tick suivant (critère du §15, décision D24), détection des déplacements manuels hors arcs (§3.6). Le scanner étant idempotent (§10) et Temporal offrant une sémantique exactement-fois par identifiant de fonctionnalité (D12), un tick raté ou doublé se répare seul : l'intervalle est un bouton de commodité, pas un bouton de correction. Domaine vierge côté code : aucun scanner n'existe dans la V1 (`src/`). Précédent utile : la V1 charge déjà sa configuration applicative depuis `configuration/application.yaml`, en sections typées.

## Décision

1. La valeur initiale de l'intervalle de scan est de 60 secondes, exprimée en secondes entières (§10).
2. Un plancher de 5 secondes est imposé ; aucune borne haute n'est imposée, une valeur longue n'ayant d'autre coût qu'une latence de détection accrue (§10).
3. Une seule valeur s'applique à toute l'usine, portée par la configuration applicative ; aucun réglage par projet n'est prévu — esprit des contrats clos (D23, D7), le différentiel par projet étant diffréré.
4. Le réglage est statique : aucune adaptation automatique de l'intervalle selon l'activité n'est prévue.
5. Une modification de l'intervalle est appliquée automatiquement, sans révision (D20) : elle prend effet au tick suivant, sans effet de bord sur les exécutions en cours, grâce à l'idempotence du scanner (§10) et au lanceur unique (D12).
6. Le cadencement borde les latences d'entrée et de détection (élections `ready`, reprises après débloquage, détections des suppressions et des déplacements manuels) ; il ne borde pas l'avancement entre étapes à l'intérieur d'une fonctionnalité en traitement, confié à son workflow Temporal (D12). Cette limite de périmètre sera confirmée en conception technique.
7. Relèvent de la conception technique : mécanisme du timer, jitter, comportement sous charge.

## Conséquences

- Point 12 du §14 résolu ; §10 complété, renvois des §8.2 et §8.4 mis à jour (§14.12 → §10), critère compagnon ajouté au §15 ; spécification en révision 0.11.
- Latences maximales bornées à 60 secondes pour les quatre engagements cités ; ajustables vers le plancher de 5 secondes par simple configuration si les démonstrations l'exigent.
- Compris dans la proposition validée globalement : critère compagnon au §15 et mise à jour du renvoi du §8.4 — réparations de cohérence, réversibles.
- Domaine vierge côté code : aucun scanner en V1, rien à hériter ; la preuve viendra d'une sonde de changement d'intervalle à chaud (méthodologie E8.7).
- Alternatives écartées : filesystem watcher (exclu par le §10), cadencement adaptatif (complexité non justifiée par les scénarios), réglage par projet (prématuré, en friction avec la doctrine des contrats clos), différé total en conception technique (le point 12 demande littéralement une valeur initiale et des contraintes).
