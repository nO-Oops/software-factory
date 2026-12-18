# ADR-009 — Métadonnées contrôlées et bornées

- **Date** : 2026-12-18
- **Statut** : accepté (décision D9)

## Contexte

Le champ `metadata` du modèle logique (§5.1) laissait place à toute structure
YAML libre : risque de cartes profondes, de volumes excessifs ou d'y déposer
des secrets.

## Décision

Forme contrôlée, validée symétriquement à la lecture et à l'écriture :

- carte **plate** : `dict[str, str | list[str]]`, profondeur 1 maximum ;
- ≤ 32 clés ; chaînes ≤ 500 caractères ; listes ≤ 32 éléments ;
- plafond global de taille du manifeste (1 Mio) à la lecture
  (protection contre les bombes YAML, avec `yaml.safe_load` exclusif).

## Conséquences

- Sérialisation prévisible, affichage simple dans l'UI (zone JSON).
- Aucun encouragement au dépôt de secrets (rappelé dans la documentation) ;
  les formes non conformes sont refusées (422) avec des messages explicites.
- Les bornes sont des constantes exportées et testées individuellement.
