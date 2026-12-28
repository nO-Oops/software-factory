# ADR-067 — Socle qualité commun E11 : inventaire initial minimal non-inventif

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

Les décisions E11-D13/D15 établissent un référentiel à deux niveaux (socle commun
obligatoire + contrôles projet additifs) ; le cadrage (§9.5, §17) refuse d'inventer
l'inventaire métier (« le cadrage fixe la politique, pas encore l'inventaire
technique exhaustif »). Le socle E10 existe : catalogue fermé D51 (`livrable_present`
sur les sept étapes, `exigences_gelees_lisibles` sur test/delivery) et empreinte
SHA-256 de Recipe déjà calculée au lancement (D50). Doctrine D51 : la Software
Factory ne complète jamais silencieusement le contenu métier.

## Décision

1. Socle initial minimal, composé uniquement de faits observables déjà formalisés :
   - `livrable_present` — marqueur livrable présent (sept étapes d'exécution) ;
   - `exigences_gelees_lisibles` — exigences gelées lisibles (test, delivery) ;
   - `empreinte_recipe_verifiee` — intégrité de la référence épinglée au démarrage
     (fait observable produit par le mécanisme D50, aucune innovation métier).
2. Hébergement : fichier dédié `configuration/qualite-commune.yaml`, schéma strict
   propre (`extra="forbid"`), empreinté SHA-256 indépendamment d'`application.yaml`
   (l'instantané d'étape embarque version/empreinte du socle — E11-D16).
3. Les projets ne peuvent que **ajouter** des contrôles ; retirer, désactiver ou
   affaiblir un contrôle du socle est refusé (REC-016, testé).
4. L'enrichissement du socle (langages, étapes supplémentaires) relève du
   propriétaire — jamais complété silencieusement par la fabrique.

## Conséquences

- E11-F05 livre un cadre strict avec un contenu vrai et traçable dès le premier jour.
- Réversibilité forte : fichier versionné, évolution par nouvelle empreinte.
- Alternative écartée : socle étendu deviné par langage (violerait D51 et le §17).
