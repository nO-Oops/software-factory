# ADR-069 — Taxonomie, déduplication et résolution des alertes E11

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

E11-D09/D10 fixent trois gravités (critique, avertissement, information), des
notifications dans l'application uniquement, et une résolution seulement après
vérification de la disparition effective de la condition ; la taxonomie exhaustive,
les règles de déduplication et le regroupement étaient laissés ouverts (§7.3, §17).
Le socle E10 fournit la matière première : constats persistants D31
(`collision-identite:*`, `deplacement-manuel:*`, `dossier-manquant:*`,
`reconciliation:*`, `reprise-etape-desactivee:*`), fins anormales/forcées d'exécution,
échecs de contrôles, pannes Temporal.

## Décision

1. Taxonomie initiale courte par **dérivation**, en trois sources : (a) constats
   persistants D31 ; (b) événements techniques (fin anormale/forcée, échec de contrôle
   obligatoire, Temporal injoignable, empreinte de Recipe divergente) ; (c) seuils
   temporels (durée d'exécution supérieure à la borne C5). Table de correspondance
   gravité ← catégorie figée à la revue d'implémentation de E11-F03 ; aucune catégorie
   §12 nouvelle (doctrine D31 respectée).
2. Déduplication par clé = hash normalisé (catégorie stabilisée + sujet + motif) ;
   une alerte active de même clé n'est pas dupliquée : compteur d'occurrences et
   « dernière vue » mis à jour dans le flux.
3. Fenêtre de regroupement : **1 heure** (`alertes.fenetre_regroupement_s`, bornes
   [60 .. 86400]) — paramètre ordinaire.
4. Résolution uniquement après relecture vérifiant la disparition de la condition ;
   date + motif consignés ; aucune suppression depuis l'UI ; historique résolu
   consultable avec filtres locaux (gravité, projet, catégorie, période).
5. Stockage : flux append-only dédiés — `.orchestrator/alertes/alertes.jsonl` par
   projet, `logs/alertes-usine.jsonl` pour les composants ; état courant obtenu par
   rejeu du flux (jamais de fichier d'état autoritaire — esprit D58).

## Conséquences

- REC-010 couvert ; volumes bornés par la déduplication ; extensibilité sans rupture
  (tables de correspondance versionnées, flux append-only).
