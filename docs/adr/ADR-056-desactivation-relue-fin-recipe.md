# ADR-056 — Intention de désactivation relue à la fin de la Recipe : notification de changement, seule la dernière configuration effective compte

- **Date** : 2026-12-27
- **Statut** : accepté (décision D56 ; issu de l'audit correctif E10 — point P0-04 ; précise
  §3.5/§3.6/D20 et complète ADR-021/D21)
- **Complète** : ADR-021 (point 2 — entrée en ``blocked`` par désactivation d'une étape,
  après terminaison normale d'une Recipe Goose en cours) et ADR-020 (application
  automatique : seule la dernière configuration effective s'applique à la fin de la
  Recipe) — corps inchangés, conformément à la convention du dépôt

## Contexte

Le §3.5 pose que les modifications de configuration s'appliquent immédiatement, qu'une
Recipe Goose déjà en cours termine néanmoins son exécution normalement avant
l'application opérationnelle de la nouvelle configuration, et qu'en cas de plusieurs
modifications successives pendant une exécution, **seule la dernière configuration
effective est appliquée à la fin de la Recipe**. D21/ADR-021 porte l'entrée en
``blocked`` par désactivation d'une étape : le mouvement intervient après terminaison
normale de la Recipe en cours.

Or le signal ``desactivation`` était traité comme une décision irréversible : le
scanner émettait l'intention au constat (étape désactivée occupée), le lanceur envoyait
le signal au workflow ouvert, et ``FeatureWorkflow`` conservait ``_desactivation`` pour
bloquer la fonctionnalité après la fin de la Recipe — **sans relire la configuration
effective**. Si l'étape était réactivée pendant que Goose terminait sa Recipe, la
fonctionnalité était néanmoins conduite en ``blocked`` : blocage inutile, contraire au
§3.5 (dernière configuration effective) et à D21 (blocage seulement si l'étape est
désactivée).

## Décision

1. **Notification de changement, pas décision irréversible** : le signal
   ``desactivation`` reçu par ``FeatureWorkflow`` ne fait que signaler qu'un changement
   de configuration a eu lieu pendant l'exécution ; aucune décision n'est prise à sa
   réception.
2. **Relecture à la fin de la Recipe** : l'activité ``run_recipe`` relit la
   configuration effective **à la fin de la Recipe** (``resoudre_workflow``, §3.5/D20)
   et retourne dans son résultat ``etapes_activees`` — instantané de la dernière
   configuration effective (toutes les modifications intermédiaires sont réduites à cet
   instantané ; le contexte épinglé D50 reste inchangé). Aucune activité nouvelle :
   le catalogue d'activités reste clos (§7.3).
3. **Décision du workflow sur cet instantané** (``FeatureWorkflow``, après la fin
   normale de la Recipe) :
   - **étape de la position courante active** dans l'instantané → l'intention est
     **périmée** : elle est ignorée, une trace technique « intention périmée » est
     consignée (catégorie existante « Erreurs techniques et fonctionnelles », nature
     ``intention périmée``, ``etape``, ``motif`` — D24, D31, aucune catégorie neuve) et
     la fonctionnalité **poursuit selon le graphe courant** (validation puis arc
     suivant, relu à la borne par ``validate_step``) ;
   - **étape toujours désactivée** → traitement **D21** inchangé : blocage
     (``MoveFolder(blocked)``, ``position_pre_blocage`` consignée) après terminaison
     normale de la Recipe, puis attente durable sous autorisation humaine (reprise
     D55, annulation §4.5).
4. **Plusieurs modifications pendant la Recipe** : désactivation, réactivation,
   réorganisation — seule la **dernière configuration effective** compte, parce qu'elle
   seule est relue à la fin de la Recipe. Les signaux multiples sont consommés en un
   seul contrôle (``_desactivation`` remis à ``None`` avant l'évaluation).
5. **Spécification** : révision 0.33 — §3.5 (désactivation : relecture de la dernière
   configuration effective à la fin de la Recipe, intention périmée ignorée) et §3.6
   (ligne « Désactivation d'une étape » de la table des mouvements) précisés.

## Conséquences

- **Positif** : plus de blocage inutile après réactivation de l'étape pendant une
  Recipe ; conformité au §3.5 (seule la dernière configuration effective s'applique à
  la fin de la Recipe) ; le traitement D21 reste appliqué quand l'étape est réellement
  désactivée à la fin ; trace lisible de l'intention périmée (« intention périmée »,
  D24/D31) ; aucune activité ni catégorie nouvelle.
- **Négatif / ruptures** : le résultat de ``run_recipe`` porte une clé supplémentaire
  (``etapes_activees``) — contrat activité ↔ workflow interne, durable dans
  l'historique Temporal (déterminisme du rejeu préservé) ; une désactivation pendant
  une Recipe suivie d'une réactivation n'entraîne plus aucun mouvement.
- **Neutre** : ni le contrat ``feature.yaml`` (§9.4/D23), ni le graphe, ni les
  catégories de journal (§12), ni les compteurs métier ne changent ; le lanceur
  continue de rejeter une intention ``DESACTIVATION_ETAPE`` dont l'étape est déjà
  réactivée à la consommation (« réactivée — intention périmée (§3.5) ») et d'appliquer
  le mouvement direct quand aucun workflow n'est ouvert.
- **Hors périmètre** : P1-06 à P1-10.
- **Traces** : ``DECISIONS.md`` (D56), spécification 03 rév. 0.33, ``CHANGELOG.md``
  0.2.0, ``docs/conception-technique-e10.md`` (§7.2, §7.3, §13, §14, §16), tests
  ``tests/test_workflows_feature.py``, ``tests/test_executeur_goose.py``.
