# ADR-066 — Conservation des logs techniques E11 : purge seule, 30 jours, paresseuse

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

La décision E11-D12 distingue l'historique métier (durable) des logs techniques
détaillés (durée limitée configurable) ; le cadrage (§8.3, §17) n'avait validé aucun
chiffre. Constat de l'étude : les captures stdout/stderr de Goose sont aujourd'hui
éphémères (`executors/goose.py` — `mkstemp` supprimés après l'exécution, seul un tail
stderr survit au motif) ; E11-F04 devra les persister dans l'espace machine avant de
pouvoir les purger. Risque dominant : croissance disque sur un poste unique.

## Décision

1. Politique de **purge seule** — pas d'archivage compressé en phase 1 (un archivage
   ultérieur passerait par un nouvel ADR).
2. Durée de conservation par défaut : **30 jours** (`conservation.jours_conservation_logs`,
   bornes [1 .. 3650]).
3. Purge **paresseuse planifiée** : à chaque démarrage de l'application puis au plus
   une fois par heure à la lecture (`conservation.purge_a_la_lecture`) — aucun
   démon supplémentaire.
4. Pas de plafond de taille par fichier en phase 1 (volumétrie mono-poste) ; la
   mesure de l'occupation disque sera revisitée si la recette Tier 3 le montre.
5. La purge ne touche **jamais** : journal métier §12, suivis `runs/<run-id>.json`,
   instantanés qualité, preuves durables, historiques E11 (alertes, diagnostics,
   publications). Une fiche d'exécution survit à la purge de ses logs avec la mention
   explicite « détail technique expurgé » (REC-012).
6. Ces paramètres sont **sensibles** (E11-D29) : confirmation détaillée obligatoire.

## Conséquences

- Occupation disque bornée sans intervention ; réversibilité forte (configuration).
- Lot E11-F04 implémentera la persistance des captures puis ce cycle de purge.
- Alternative écartée : archivage zip quotidien (complexité et restaurabilité non
  mandateées par le cadrage).
