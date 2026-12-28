# ADR-068 — Preuves des contrôles qualité et définition de `not_applicable`

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

Le cadrage (§9.3, §17) exige qu'un verdict soit toujours assorti d'une preuve ou d'une
justification explicite, et n'admet `not_applicable` que si le référentiel l'autorise
avec justification enregistrée ; « une absence de preuve ne vaut jamais réussite ».
Le socle E10 fournit déjà le pattern : `VerdictCritere.preuve` = faits observés
sérialisés (chemin, taille, hash), `motif` pour un échec ou un sans objet.

## Décision

1. Format de preuve en phase 1 : **dictionary de faits observés** sérialisé dans le
   résultat de contrôle (sortie de commande tronquée, hash, référence de fichier,
   décision humaine identifiée) — pas de format d'artefact distinct en phase 1.
2. `not_applicable` n'est admis que si la **définition du contrôle le déclare**
   (attribut d'applicabilité du socle/projet) **et** qu'une justification obligatoire
   est enregistrée ; sinon le verdict retombe sur `failed` ou `not_run`.
3. Un contrôle obligatoire `failed` ou `not_run` interdit la progression (E11 §9.5) ;
   une validation humaine requise non approuvée interdit également la progression.
4. Les contrôles humains ne reçoivent jamais de verdict automatique de conformité
   (principe D51 inchangé — Goose ne s'auto-attribue aucun verdict).

## Conséquences

- Schéma homogène pour les résultats E11-F05, rattachés à l'instantané d'étape.
- Extensible par ADR si des preuves-artefacts (rapports fichiers volumineux) deviennent
  nécessaires — la justification d'alors devra expliquer le besoin réel.
