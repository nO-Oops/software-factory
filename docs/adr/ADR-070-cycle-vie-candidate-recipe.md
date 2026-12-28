# ADR-070 — Cycle de vie d'une candidate Recipe et dépôt navigateur

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

E11-D18/D19/D20 imposent publication contrôlée (contrôles automatiques puis validation
humaine explicite), write-once, indisponibilité immédiate pour les nouveaux usages ;
les statuts exacts étaient ouverts (§10.4, §17). D47 avait retiré le formulaire
navigateur de publication (limite connue 0.2.0 — la route `POST /usine/publication`
existe sans formulaire) ; E11-F06 demande de publier une candidate depuis le catalogue.

## Décision

1. Ensemble de statuts **clos**, dérivé par rejeu d'un flux append-only
   `recipes/_publications.jsonl` (aucun registre autoritaire) :
   `deposee` → `controles_reussis` | `controles_echoues` → `validee` | `refusee` →
   `publiee` ; `publiee` → `indisponible` → (`remise_disponible` | conservée pour
   consultation).
2. Dépôt navigateur par **formulaire multipart** reprenant les champs de la route
   existante (`bundle`, `libellé`, `fichier`, `sub_recipes`, `specifications`) — la
   limite D47 est ainsi levée pour E11-F06 ; la création/modification de contenu reste
   hors application (aucun éditeur — E11 §3.2).
3. Un contrôle automatique échoué interdit la publication ; un refus humain conserve
   la candidate non publiée ; une correction produit une nouvelle candidate/version —
   aucune version publiée n'est écrasée (write-once inchangé).
4. Indisponibilité (D19) : exclusion immédiate de toute nouvelle sélection au point de
   lancement ; les exécutions engagées continuent avec leur référence épinglée ; la
   version n'est jamais supprimée physiquement ; remise à disposition = action
   explicite tracée.

## Conséquences

- REC-017/018/019 couverts ; état dérivable et reconstructible ; réversibilité bonne
  (flux append-only, statuts clos évolutifs par ADR).
