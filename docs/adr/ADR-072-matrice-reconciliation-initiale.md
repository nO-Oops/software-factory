# ADR-072 — Matrice initiale des incohérences et corrections proposées (réconciliation E11)

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

E11-D24 impose une réconciliation en sept temps (collecter, classifier, proposer,
décider, revalider, appliquer, vérifier) sans réparation automatique ; la matrice
exacte des incohérences était ouverte (§11.4, §17). Le socle E10 fournit les
primitives sûres : escalade d'orphelins D54/D63, `remise_en_place` différée D61,
collisions D60 (disposition humaine exclusive), réconciliation des commandes D58,
verrous et TOCTOU §11.3.

## Décision

Matrice initiale à six cas (extensible par ADR) :

| Incohérence détectable | Correction proposée | Garde |
|---|---|---|
| Run ouvert sans processus vivant (orphelin) | clôture technique via escalade D54 | identité pid+pgid+lstart établie (±120 s) |
| Déplacement manuel constaté, exécution terminée | `remise_en_place` (primitive existante) | refus si exécution ouverte (D61) |
| Collision d'identité multi-positions | **aucune correction automatique** — rappel de la disposition humaine | D60 inchangé |
| Intention pending périmée/bloquée | rejet tracé (mécanisme lanceur existant) | revalidation TOCTOU |
| Fin de run absente au journal mais processus vivant | **investigation seule** (pas de correction) | blocage sûr D63 |
| Écart workflows Temporal ↔ journal | proposition prudente (réconciliation commandes D58) | idempotence `decision_id` |

Chaque proposition porte justification, préconditions, risque et effet attendu ;
décision humaine explicite **par correction** ; revalidation des préconditions juste
avant application (état changé ⇒ refus/différé, REC-023) ; toute opération visant une
fonctionnalité en exécution active est refusée ou différée (REC-024) ; identité de
processus incertaine ⇒ blocage. Historique intégral (E11-D25) : diagnostics,
observations, propositions, décisions y compris refus, corrections appliquées ou
différées, vérification postérieure.

## Conséquences

- REC-022/023/024 couverts ; aucune surface de réparation automatique ; réversibilité
  forte (matrice = données de diagnostic versionnées par ADR).
