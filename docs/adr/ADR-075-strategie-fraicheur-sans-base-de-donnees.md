# ADR-075 — Stratégie de fraîcheur et de cohérence des sources sans base de données

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

Invariant E10 n°5 : pas de base de données métier ; tout cache de lecture éventuel doit
être reconstructible et non autoritaire. Le cadrage (§4.1, §14.1, §14.5, §17) exige
que chaque vue expose sa fraîcheur, signale les lectures partielles, ne masque jamais
une erreur de source, et qu'aucune commande ne puisse reposer sur un instantané
périmé. L'agrégation multi-sources n'a pas de transaction globale (risque déclaré §15).

## Décision

1. Calcul **à la demande** par requête des modèles de lecture (listings filesystem,
   rejeux de journaux ciblés, queries Temporal best-effort) — pas d'index persistant.
2. Cache mémoire **court** clé par mtime des sources consultées : reconstructible,
   jamais présenté comme frais en cas de doute ; invalide dès qu'un mtime bouge.
3. Contrat `ModeleFraicheur` par source : dernière lecture réussie (horodatage),
   état ∈ {ok, périmé, erreur, inconnu}, drapeau partiel, message brut — rendu
   visible dans chaque carte/ligne/tableau concerné.
4. Aucune promesse d'instantané atomique inter-sources ; les vues affichent la
   fraîcheur par source et le caractère potentiellement incohérent entre sources.
5. Toute commande mutante est revalidée côté serveur au moment de sa consommation ;
   un instantané périmé motive un refus propre avec actualisation de l'écran (D07).

## Conséquences

- Cohérence honnête sans base de données (invariant préservé) ; performances suffisantes
  pour un mono-poste (volumétrie visée du cadrage §5) ; REC-003 couvert.
