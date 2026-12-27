# ADR-051 — Critères de validation structurés et évalués critère par critère

- **Date** : 2026-12-27
- **Statut** : accepté (décision D51 ; issue de l'audit correctif E10 — point P1-04 et
  clarification DOC-05 ; précise §7.1/D30 et complète ADR-050/D50)
- **Amende** : ADR-044 pt 9 (forme des critères configurables) et ADR-050 (champs du
  contexte épinglé) — corps inchangés, conformément à la convention du dépôt

## Contexte

`criteres_effectifs()` construisait une liste de chaînes libres mêlant contrôles
déterministes et dimensions d'appréciation. `validate_step` consignait cette liste
dans `criteres_appliques`, mais le verdict déterministe reposait sur le seul trio
« Recipe conclue + marqueur `livrable.md` présent + exigences gelées lisibles » :
aucun critère n'était évalué individuellement, et une checklist pouvait être
journalisée comme « appliquée » sans qu'aucun élément ait été vérifié (P1-04).
La configuration `ReglesValidation.criteres: list[str]` était purement déclarative et
ambiguë : impossible de distinguer un contrôle exécutable d'une appréciation humaine,
aucun format structuré n'existait (DOC-05).

## Décision

1. **Deux natures formalisées** (§7.1) :
   - **contrôle déterministe exécutable** — identifiant d'un **catalogue fermé**
     possédé par la Software Factory (`features/controles.py`), évalué sur des faits
     observables (filesystem, contrat gelé) par une activité propriétaire ; il ne reçoit
     jamais le succès de la Recipe comme entrée (« celui qui exécute ne juge pas son
     résultat », §7.1) ;
   - **dimension d'appréciation** — libellé libre, verdict **toujours**
     `requires_human`, recueilli à la porte humaine (modes humain/mixte §7.2), jamais
     converti en `passed` par la machine.
2. **Catalogue fermé initial** — les deux contrôles déjà présents dans le squelette,
   formalisés sans inventer de critère métier (contenu et sémantique à valider par le
   propriétaire) :
   - `livrable_present` : marqueur `livrable.md` présent dans le dossier de l'étape
     (§3.1) — preuve `{"chemin", "taille"}` ; applicable aux sept étapes ;
   - `exigences_gelees_lisibles` : contrat gelé lisible et critères d'acceptation non
     vides (§4.3) — preuve `{"criteres_gelees", "empreinte_contrat"}` ; applicable à
     `test` et `delivery`.
   Tout ajout au catalogue est une décision propriétaire : un moteur d'évaluation
   dédié, jamais une chaîne libre inventée par la Software Factory.
3. **Verdict par critère** (`VerdictCritere`, gelé, `extra="forbid"`) :
   `id`, `nature` (`controle` | `appreciation`), `libelle`, `verdict` (`passed` |
   `failed` | `not_applicable` | `requires_human`), `preuve` ou `motif`. Un contrôle
   inconnu du catalogue (contexte altéré) ou une exception d'évaluation produit
   `failed` motivé ; un `not_applicable` n'est ni `passed` ni bloquant.
4. **Plancher distinct des critères** : le plancher §3.1 (Recipe conclue + marqueur
   `livrable.md` présent) conditionne le verdict global mais ne rend **aucun** critère
   satisfait. `deterministe_valide = plancher tenu ET aucun contrôle en échec ET aucune
   appréciation en mode automatique`.
5. **Configuration structurée** : `ReglesValidation.criteres` (chaînes libres) est
   remplacé par `controles: list[str]` (identifiants du catalogue) et
   `appreciations: list[str]` ; la clé historique `criteres` est refusée avec un
   message explicite. Dès que l'un des deux champs est fourni, **tout** le bloc
   configuré prime (le champ omis vaut liste vide — jamais complété silencieusement,
   D44 pt 9) ; sinon le squelette s'applique. Validation au chargement : identifiants
   connus et applicables à l'étape, doublons et libellés vides refusés, checklist
   explicitement vide refusée, appréciations incompatibles avec le mode effectif
   `automatique` refusées, ancre humaine `delivery` inchangée (D30).
6. **Dimensions du squelette « le cas échéant »** : les dimensions d'appréciation du
   squelette ne s'appliquent qu'aux modes humain/mixte (§7.2) ; une étape passée en
   `automatique` par la configuration ne les porte pas (défense dans `validate_step` :
   une appréciation en mode automatique rend le verdict global faux, routage §8.4
   existant).
7. **Contexte épinglé (D50) ajusté** : `ContexteValidation.controles` et
   `.appreciations` remplacent `.criteres` ; `criteres_source`, `livrable_attendu` et
   `exigences_gelees_requises` sont conservés.
8. **Trace et porte humaine** : l'événement « Résultats des validations » (§12,
   catégorie inchangée) porte `criteres` (verdicts structurés avec preuve/motif),
   `controles_en_echec` et `motif_echec` ; `criteres_appliques` disparaît. L'écran
   projet (`/usine/<slug>/journal`) affiche les verdicts de l'étape courante avec
   statut francisé, preuve/motif, les `requires_human` mises en évidence avant la
   décision — zéro JavaScript (D3).
9. **Spécification** : révision 0.28 — §7.1, paragraphe « Critères structurés et
   verdicts ».

## Conséquences

- **Positif** : chaque critère porte un verdict motivé et une preuve ; une checklist
  n'est plus journalisée sans évaluation ; les appréciations ne peuvent plus passer
  pour des contrôles ; le format configuré est explicite et validé au chargement
  (doctrine D7).
- **Négatif / ruptures** : configuration `criteres` remplacée sans alias (pré-0.2.0,
  aucun déploiement) ; le schéma de l'événement « Résultats des validations » change
  (`criteres_appliques` → `criteres`) ; les étapes en mode `automatique` ne
  reçoivent plus les dimensions du squelette.
- **Neutre** : catalogue des étapes, graphe, contrat `feature.yaml` (§9.4/D23),
  catégories de journaux (§12), ancre humaine `delivery` (D30) inchangés ; le routage
  `prochaine_etape` (D49) reste inchangé.
- **Hors périmètre** : exécution d'une « suite verte » par un moteur de tests (nouveau
  contrôle dédié, décision propriétaire) ; P1-05 (identification de la porte et rejet
  des signaux prématurés).
- **Traces** : `DECISIONS.md` (D51), spécification 03 rév. 0.28, `CHANGELOG.md` 0.2.0,
  `docs/conception-technique-e10.md` (§7.1, §7.2, §7.3, §7.4, §13, §16), tests
  `tests/test_criteres_validation.py`, `tests/test_workflows_taches.py`,
  `tests/test_workflows_activites.py`, `tests/test_executeur_goose.py`,
  `tests/test_web_usine.py`.
