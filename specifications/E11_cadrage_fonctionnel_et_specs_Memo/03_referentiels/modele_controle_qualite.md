# Modèle de définition d'un contrôle qualité

> Modèle conceptuel à transformer en schéma technique strict lors de la conception. Ne pas utiliser tel quel en production.

```yaml
id: "exemple-controle"
name: "Nom lisible du contrôle"
stage: "development"
scope: "common"          # common ou project
mandatory: true
kind: "deterministic"    # deterministic ou human
failure_policy: "block"  # correction_test, human_block, block, informational
execution:
  command: null
  timeout_s: null
  working_directory: null
evidence:
  required: true
  expected:
    - "référence du rapport ou sortie vérifiable"
applicability:
  rule: "à définir"
parameters: {}
```

## Règles du modèle

- Les contrôles `common` sont non supprimables et non désactivables par un projet.
- Les contrôles `project` sont additifs.
- `failure_policy` est fixé avant le lancement.
- Les contrôles déterministes doivent produire un résultat calculable et une preuve.
- Les contrôles humains ne sont jamais validés par Goose.
- Le snapshot d'étape fige le contrôle, ses paramètres, son caractère obligatoire et sa politique d'échec.
- Les noms de champs et les valeurs de l'énumération sont des propositions de conception, pas un contrat déjà adopté.
