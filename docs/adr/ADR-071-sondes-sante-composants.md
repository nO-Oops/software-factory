# ADR-071 — Contrats de santé et sondes des composants E11

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

E11-D21 impose un indicateur de santé global et le détail des incidents, sur six
composants (Temporal, Goose, scanner, exécutions, filesystem, orchestration) ; le
glossaire E11 fixe le contrat minimal (sain / dégradé / indisponible / inconnu) et la
règle absolue « une vérification non exécutée ou échouée ne doit jamais être
interprétée comme saine » ; commandes et sources étaient à préciser (§11.1, §17).

## Décision

Sondes courtes, mises en cache quelques secondes (TTL ≈ 5 s, reconstructible),
déclenchables à la demande (E11-D22) :

| Composant | Sonde | Preuve de « sain » |
|---|---|---|
| Temporal | connexion gRPC + ping court (délai `diagnostic.delai_sonde_temporal_s`, défaut 3 s, bornes [1..30]) | handshake réussi |
| Goose | présence du binaire + `goose --version` face au plancher 1.57 (D38) | version ≥ plancher |
| Scanner | dernier tick dans `logs/scans.jsonl` face à l'échéance attendue | tick récent (< 2 × intervalle) sans erreur |
| Exécutions | runs ouverts (journal) confrontés aux processus (`InspecteurProcessus`, D54/D63) | aucun run ouvert orphelin/anormal |
| Filesystem | listing + stat des racines inscrites au registre (lecture seule) | racines lisibles, collisions signalées |
| Orchestration | comparaison best-effort workflows ouverts (query Temporal) ↔ runs ouverts (journal) | écarts ≤ `diagnostic.tolerance_ecarts_orchestration` (défaut 0, bornes [0..100]), sinon « dégradé » + détail |

Règles : état ∈ {sain, dégradé, indisponible, inconnu} ; toute vérification impossible
⇒ `inconnu`/`indisponible`, jamais `sain` ; santé technique et état métier sont deux
dimensions distinctes (§4.1 du cadrage).

## Conséquences

- REC-020 couvert ; coûts de sondes bornés (délais, cache) ; paramètres sensibles
  (confirmation D29) ; extensible par ADR pour de nouvelles sondes.
