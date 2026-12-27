# ADR-050 — Contexte de validation épinglé au début de l'étape

- **Date** : 2026-12-27
- **Statut** : accepté (décision D50 ; issue de l'audit correctif E10 — point P1-03 ; précise §7.1/D30)
- **Complète** : ADR-030 (épinglage des critères et modes, D30) ; précise la lecture de D20
  (relecture de la configuration aux bornes d'étape)
- **Amendement** : ADR-051 (décision D51, 2026-12-27) — les champs `criteres` du
  contexte épinglé deviennent `controles` et `appreciations` (critères structurés et
  évalués critère par critère, spécification rév. 0.28). Corps inchangé, conformément
  à la convention du dépôt.

## Contexte

`run_recipe` relisait la configuration au lancement et inscrivait dans la `ExecutionTask`
(relevé dans `runs/<run-id>.json`, suivi technique jetable) la référence de Recipe, le
mode et les critères d'acceptation gelés du contrat. `validate_step`, exécuté après la
Recipe, **relisait à son tour** la configuration et recalculait le mode et la checklist
effective.

Une modification de configuration intervenue pendant la Recipe (fichier
`configuration/application.yaml`, surcharge projet) pouvait donc changer le mode ou les
critères appliqués au verdict d'une étape dont la Recipe avait été lancée sous d'autres
règles — contraire au principe d'épinglage de D30 (§7.1 : « les critères et les modes
sont épinglés à chaque lancement »). Le fichier de run ne conservait pas d'instantané
complet des critères de validation effectifs.

## Décision

1. **Instantané immuable** : au début de chaque étape, `run_recipe` résout une seule fois
   un `ContexteValidation` (modèle Pydantic gelé, `extra="forbid"`, dans
   `workflows/taches.py`) comportant : étape, référence de Recipe épinglée, empreinte du
   manifeste canonique (**meilleur effort**), mode de validation, checklist effective,
   source de la checklist (`configuration` | `squelette`), livrable attendu et
   rattachement aux exigences gelées (squelette §7.1).
2. **Empreinte best effort** : `empreinte_recipe` est le SHA-256 du manifeste canonique
   du bundle, résolu depuis le stock atelier (refus des liens symboliques, revérification
   du `#<sha256>` éventuel — D42/D46) ; en cas de résolution impossible (référence
   absente, exécuteur factice sans stock), `None` est consigné et le classement
   fonctionnel/technique de l'échec reste celui de l'exécuteur (`ErreurExecution` → §8.4).
3. **Transport par le workflow** : `run_recipe` retourne le contexte sérialisé dans son
   résultat d'activité (durable dans l'historique Temporal — rejeu déterministe) et
   `FeatureWorkflow` le transmet **verbatim** à `validate_step` (5ᵉ paramètre
   obligatoire). Aucune relecture de configuration pour mode, checklist ou squelette dans
   `validate_step` : contexte absent, non conforme ou d'une autre étape →
   `ApplicationError` non rejouable.
4. **Persistance et trace** : le contexte est porté par `ExecutionTask.contexte_validation`
   (`runs/<run-id>.json`) et l'événement de démarrage reçoit `empreinte_recipe`,
   `criteres_validation` et `criteres_source` ; l'événement « Résultats des validations »
   porte la checklist réellement utilisée, sa source, la référence et l'empreinte
   (catégories §12 inchangées, aucun événement neuf).
5. **Bornes d'étape (D20)** : seul le **graphe de routage** est relu à la borne
   (`resoudre_workflow` + `construire_graphe_effectif`) ; la nouvelle configuration
   s'applique à l'étape suivante (sa Recipe, son mode, sa checklist, ses arcs).
6. **Spécification** : révision 0.27 — §7.1, paragraphe « Contexte de validation épinglé ».

## Conséquences

- **Positif** : le verdict d'une étape est rendu avec les règles en vigueur au lancement
  de sa Recipe ; la cohérence entre mode épinglé (porte humaine), checklist et contrôles
  est garantie ; l'instantané est durable (historique Temporal) et tracé (run + journal).
- **Négatif / risques** : un changement de configuration pendant une Recipe n'agit qu'à
  l'étape suivante pour le verdict (par conception) — le graphe de routage, lui, suit la
  configuration de la borne ; la signature de `validate_step` change (5ᵉ paramètre
  obligatoire) : les workflows ouverts avant mise à jour n'ont pas de contexte dans leurs
  résultats d'activité rejoués — sans objet en 0.2.0 (aucun workflow en production).
- **Neutre** : catalogue des étapes, arcs, contrat `feature.yaml` (§9.4/D23), catégories
  de journaux (§12) inchangés ; `criteres_effectifs` et le squelette §7.1 sont réutilisés
  par `contexte_validation`.
- **Hors périmètre** : P1-04 (évaluation des critères structurés — le contexte accueillera
  un champ structuré sans changer le principe), P1-05 (portes humaines liées au run),
  DOC-05 (format structuré des critères).
- **Traces** : `DECISIONS.md` (D50), spécification 03 rév. 0.27, `CHANGELOG.md` 0.2.0,
  `docs/conception-technique-e10.md` (§7.2, §7.3, §7.4, §13, §16), tests
  `tests/test_workflows_taches.py`, `tests/test_criteres_validation.py`,
  `tests/test_workflows_activites.py`, `tests/test_workflows_feature.py`,
  `tests/test_executeur_goose.py`.
