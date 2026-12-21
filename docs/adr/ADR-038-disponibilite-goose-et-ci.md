# ADR-038 — Disponibilité de Goose et stratégie CI

- **Date** : 2026-12-21
- **Statut** : accepté (décision D38, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

La Phase 3 d'E10 (moteur d'exécution) dépend de Goose, dont la disponibilité n'était pas tranchée (question C3 du plan D36). Preuves primaires collectées sur la machine du propriétaire : Goose 1.57.0 installé en binaire Mach-O arm64 autonome (~177 Mo) dans `~/.local/bin`, avec sous-commande `goose update` — source de dérive de version. Capacités CLI vérifiées : `run --recipe <nom ou chemin>`, `--params`, `--sub-recipe`, `--render-recipe`, `recipe validate`. Le catalogue officiel des canaux d'installation n'a pu être consulté au moment de l'arbitrage (accès documentation indisponible dans la session) ; il est marqué « à confirmer ».

## Décision

1. **Version plancher** : 1.57.0 (testée localement), révisée après le spike G2 si le contrat d'invocation exige davantage. `goose --version` consigné aux journaux à chaque lancement (traçabilité).
2. **Doctrine anti-dérive** : `goose update` interdit pendant les recettes ; toute montée de version est un événement gouverné impliquant une nouvelle version plancher testée.
3. **Installation sur machines cibles** : binaire autonome via canal officiel (motif observé chez le propriétaire). Catalogue officiel des canaux à confirmer à l'ouverture du chantier (P0.b).
4. **CI continue — Tier 1 (défaut)** : faux-exécuteur déterministe derrière le contrat G2, alimenté par des fixtures dorées hébergées dans le dépôt fabrique ; `--render-recipe` et `goose recipe validate` servent d'oracles de fidélité. Hermetique, rapide, sans secrets.
5. **Lane nocturne optionnelle — Tier 2** : vrai Goose avec binaires mis en cache, scénarios dorés limités ; conditionné à la gestion des secrets fournisseurs LLM et aux coûts.
6. **Recette — Tier 3 (E10.11)** : vrai Goose sur machine dédiée, parcours scripté démontrant les critères du §15.
7. Si Goose s'avère non installable dans les environnements CI, le Tier 1 devient le défaut absolu (repli déjà prévu au point 10 de l'ADR-036).

## Conséquences

- Journal de décisions du plan complété (C2/C3) ; point 10 de l'ADR-036 clos par note d'en-tête.
- Le spike G2 se recentre sur le contrat d'invocation (résolution, rendu, signaling, arbre de processus) — il ne porte plus la question d'hébergement (tranchée par D37).
- Les fixtures dorées entrent dans le périmètre de tests du dépôt fabrique (règle du jalon vert applicable).
- La recette réelle suppose la fourniture d'une machine dédiée (propriétaire, ère P0.b).
