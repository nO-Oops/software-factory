# ADR-048 — Invariants d'un graphe exécutable

- **Date** : 2026-12-27
- **Statut** : accepté (décision D48 ; issue de l'audit correctif E10 — point P1-01 ; amende le §3.5 et précise §3.4/§3.6)
- **Complète** : ADR-044 (validation des arcs en configuration, D44) ; **amende** : lecture du §3.5 retenue jusqu'ici (arcs arrière admis)

## Contexte

La validation de configuration (D44/ADR-044) ne rejetait que les arcs interdits par le
§3.6 (`motifs_validation_arcs`) : les nœuds structurels, les arcs ciblant `backlog` ou
`ready` hors décision D14, l'interdiction 1 (`correction → delivery`), l'interdiction 4
(contournement d'étape), les arcs `X → X` et les doublons. Des graphes **acceptés au
chargement** pouvaient ainsi être non exécutables :

- `delivery` désactivable (`enabled_steps` sans `delivery`, ou liste vide) — l'ancre
  humaine finale (§7.4/D30) et l'unique sortie structurelle `delivery → completed`
  (D17) devenaient inatteignables ;
- `transitions` partielles ou incohérentes : `ready` sans successeur effectif, étape
  sans successeur (impasse) ou avec plusieurs successeurs sans condition de routage ;
- branche `test` incohérente (successeur de succès absent, boucle `test ↔ correction`
  incomplète, `correction` activée sans `test`) ;
- étapes activées inatteignables depuis `ready` ;
- arcs arrière admis (§3.5) : en présence d'une chaîne linéaire, ils introduisent un
  cycle non exécutable (ambiguïté ou `delivery` inatteignable) — et `delivery → test`,
  accepté puis ignoré par le code ;
- à l'exécution, `validate_step` retournait `prochaine_etape = None` et `FeatureWorkflow`
  levait une `ApplicationError` non rejouable : la fonctionnalité restait **immobilisée
  dans une étape active** sans workflow ouvert.

Par ailleurs, la branche de succès de `test` était codée en dur (`test → delivery`) au
lieu de suivre le graphe effectif (point P1-02 de l'audit, corrigé dans le même lot).

## Décision

1. **Refus d'arcs (niveau arc, `motifs_validation_arcs`)** :
   - aucun arc sortant de `delivery` en configuration — seul `delivery → completed` existe,
     structurel (D17) ;
   - tout arc vers une étape antérieure (`_ORDRE[cible] < _ORDRE[source]`) est refusé,
     **sauf `correction → test`** — seul cycle exécutable : la boucle `test ↔ correction`
     (§3.3). Le retour vers une étape antérieure passe par la porte humaine (refus ou
     échec fonctionnel → `blocked` → reprise autorisée vers la position pré-blocage,
     §8.4/D21) et non par un arc arrière permanent.
2. **Invariants du graphe effectif (`motifs_graphe_inexecutable`)** — contrôle du graphe
   **résolu** (`construire_graphe_effectif`, compression des étapes désactivées comprise) :
   - **G1** `delivery` obligatoirement activée (et au moins une étape activée) ;
   - **G2** `ready` possède exactement un successeur effectif (contrôle remonté de
     l'élection à la consommation, §5.1/§6.3, qui est conservé en défense) ;
   - **G3** toute étape activée hors `test` (branchement §3.3) et `delivery` (verrou
     structurel D17) possède exactement un successeur effectif — ni impasse, ni ambiguïté ;
   - **G4** branche `test` : le succès mène à `delivery` (unique successeur hors
     `correction`) ; `correction` activée ⇔ `test` activée, avec `test → correction` et
     `correction → test` effectifs ; sans `correction` activée, un échec de `test` est un
     échec fonctionnel routé vers `blocked` (§7.2/§8.4) ;
   - **G5** toute étape activée est atteignable depuis `ready` dans le graphe effectif.
3. **Validation au chargement** : les invariants sont contrôlés par `FactorySettings`
   (doctrine D7) sur le workflow par défaut puis sur chaque projet du registre
   (`WorkflowGlobal` + `SurchargesProjet` résolus — une surcharge partielle ne peut être
   jugée seule). Le motif nomme le niveau fautif et joint tous les motifs ; une
   configuration non exécutable bloque le démarrage et n'est jamais découverte à
   l'exécution.
4. **Exécution** : `validate_step` dérive la branche de succès de `test` du graphe
   effectif (`successeur_de_succes`, plus de `delivery` codé en dur — P1-02). En défense
   en profondeur, un succès sans successeur effectif ne lève plus d'`ApplicationError`
   non rejouable : `FeatureWorkflow` route vers `blocked` + attente durable (§8.4/D21),
   reprise humaine après correction de la configuration.
5. **Spécification** : révision 0.25 — §3.4 (paragraphe « Invariants d'un graphe
   exécutable »), §3.5 amendé (retour vers une étape antérieure), §3.6 (paragraphe
   « Graphe exécutable », interdiction 2 précisée).

## Conséquences

- **Positif** : une configuration acceptée est exécutable — l'échec est découvert au
  démarrage avec un motif explicite, jamais par un workflow bloqué sur une étape active ;
  pas de cycle ni de route ambiguë sans condition ; l'ancre humaine de `delivery` est
  structurellement protégée ; le routage `test` suit le graphe.
- **Négatif / risques** : des configurations jusque-là acceptées sont désormais refusées
  au démarrage (transitions partielles, `delivery` désactivée, arcs arrière autres que
  `correction → test`). Le message joint tous les motifs et nomme le niveau (défauts
  globaux ou projet). `correction` reste désactivable — l'échec de `test` est alors routé
  vers `blocked` (§8.4).
- **Neutre** : catalogue des étapes, topologie Temporal, contrat `feature.yaml` (§9.4),
  catégories de journaux (§12), représentation des arcs (`[from, to]`) inchangés.
- **Hors périmètre** : P1-03/P1-04 de l'audit (épinglage du contexte de validation au
  lancement, évaluation des critères configurés) ; les graphes personnalisés restent
  bornés par le catalogue nominal (le réordonnancement complet demanderait une autre
  décision).
- **Traces** : `DECISIONS.md` (D48), spécification 03 rév. 0.25, `CHANGELOG.md` 0.2.0,
  `docs/conception-technique-e10.md` (§5.2, §5.3, §11, §13, §16), tests
  `tests/test_features_graphe.py`, `tests/test_configuration_v2.py`,
  `tests/test_workflows_feature.py`.
