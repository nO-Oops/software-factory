# ADR-073 — Événements E11 : flux append-only séparés, catégories §12 closes

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

Le cadrage (§14.3) exige une trace durable de toute action opérateur, publication,
changement de configuration, décision qualité et correction de réconciliation « dans
les journaux prévus ». Le journal métier E10 (§12) a onze catégories **closes**
(doctrine D31 — aucune catégorie nouvelle). E11 produit néanmoins des artefacts
nouveaux : alertes, diagnostics, ticks de scan, cycles de vie Recipes, historique
config. Emplacement et schémas étaient ouverts (§17).

## Décision

1. Les artefacts E11 vivent dans des **flux JSONL append-only dédiés**, séparés du
   journal métier :
   - par projet (espace machine `.orchestrator/`, compatible racine close §9.1) :
     `alertes/alertes.jsonl`, `diagnostics/diagnostics.jsonl`,
     `logs/executions/<run-id>.{sortie,erreurs}.log` ;
   - niveau application : `logs/alertes-usine.jsonl`, `logs/scans.jsonl`,
     `logs/diagnostics-usine.jsonl`, `recipes/_publications.jsonl` ;
   - la configuration continue d'être consignée dans `logs/config-changes.jsonl`
     (mécanisme ADR-015/ADR-020 étendu aux sections E11).
2. Sérialisation canonique héritée d'`EvenementJournal` : UTC ISO-8601 suffixé `Z`,
   UTF-8 non échappé, ordre de clés fixe, parseur strict.
3. Le journal métier §12 conserve ses onze catégories closes — **aucune catégorie
   nouvelle** ; ces flux sont des supports de vue et d'audit, jamais requis pour le
   rejeu Temporal, reconstructibles là où l'est possible, non autoritaires.

## Conséquences

- Doctrine D31 préservée ; REC-030 (non-régression) protégée ; évolution des flux
  possible sans toucher §12 ; réversibilité forte (flux additionnels).
