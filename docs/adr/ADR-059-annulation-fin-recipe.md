# ADR-059 — Annulation traitée dès la fin normale de la Recipe

- **Date** : 2026-12-28
- **Statut** : accepté (décision D59 ; issu de l'audit correctif E10 — point P1-10 ; précise
  §4.5/D22 et complète ADR-022)
- **Complète** : ADR-022 (annulation vers le répertoire terminal `cancelled`) — corps
  inchangé, conformément à la convention du dépôt

## Contexte

D22/ADR-022 pose que le mouvement vers `cancelled` intervient après terminaison normale
d'une Recipe Goose en cours. Or `FeatureWorkflow.run` ne vérifiait `_annulation` qu'au tour
de boucle suivant : lorsqu'une annulation arrivait pendant `run_recipe`, le workflow
exécutait encore `validate_step`, pouvait déplacer le dossier vers l'étape suivante ou
`correction` (mouvement intermédiaire) et ouvrait éventuellement une porte humaine avant
de constater l'annulation au tour suivant. Le dossier pouvait ainsi transiter par une
position inutile — voire être validé — avant d'être annulé, et la Recipe n'était pas la
seule barrière : l'annulation reçue pendant `validate_step` n'était pas traitée avant le
routage.

## Décision

1. **Helper unique** : `FeatureWorkflow._annuler_si_demande(slug, nom)` applique
   l'annulation demandée — `MoveFolder(cancelled)` (qui lève l'arrêt global si la
   fonctionnalité était en `blocked`, §4.5) puis clôture par `"cancelled"` — et retourne
   `True`. Aucun déplacement intermédiaire n'a lieu.
2. **Trois points de contrôle** :
   - au début de chaque tour de boucle (comportement antérieur conservé) ;
   - **immédiatement après la fin normale de `run_recipe`** — avant la désactivation D56,
     la validation, le routage, l'ouverture d'une porte ou tout mouvement vers l'étape
     suivante : le processus Goose est terminé, l'annulation est appliquée sans étape
     intermédiaire ;
   - **après `validate_step`**, avant le routage, les portes humaines et le mouvement
     suivant — une annulation reçue pendant la validation n'entraîne ni routage ni porte.
3. **Reprise bloquée** : `_tenter_reprise` refuse toute reprise si une annulation est
   demandée (`if self._annulation: return False`) : depuis `blocked`, le dossier partira
   en `cancelled` sans mouvement intermédiaire vers la position pré-blocage.
4. **Terminaison de la Recipe** : la Recipe en cours va toujours à son terme (fin normale
   ou arrêt effectif §8.5/D53) ; le mouvement vers `cancelled` n'intervient qu'une fois le
   processus Goose terminé.
5. **Spécification** : révision 0.36 — §4.5 (l'annulation est traitée dès la fin normale
   de la Recipe, avant validation, routage, porte et tout mouvement intermédiaire) et §3.6
   (ligne « Annulation vers `cancelled` »).

## Conséquences

- **Positif** : aucune validation, aucune ouverture de porte et aucun mouvement
  intermédiaire après une annulation pendant une Recipe ; traitement identique dans les
  trois modes de validation (automatique, humain, mixte) ; comportement uniforme depuis
  toute position, y compris `blocked` ; aucune catégorie de journal ni activité nouvelle.
- **Négatif / ruptures** : une annulation reçue pendant la Recipe ne produit plus de
  validation ni de mouvement vers l'étape suivante (attendu, mais visible dans les
  journaux : seul l'événement d'annulation suit).
- **Neutre** : le mouvement vers `cancelled` reste réalisé exclusivement par Software
  Factory (§9.3), le dossier reste intact (§4.5/D22), le graphe et le contrat
  `feature.yaml` inchangés.
- **Hors périmètre** : P1-06 à P1-09.
- **Traces** : `DECISIONS.md` (D59), spécification 03 rév. 0.36, `CHANGELOG.md` 0.2.0,
  `docs/conception-technique-e10.md` (§7.2, §13, §14, §16), tests
  `tests/test_workflows_feature.py`.
