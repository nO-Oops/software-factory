# ADR-053 — Arrêt effectif d'une exécution Goose par annulation d'activité

- **Date** : 2026-12-27
- **Statut** : accepté (décision D53 ; issu de l'audit correctif E10 — point P0-01 ; précise
  §8.5/D25 et complète ADR-043/D43)
- **Amende** : ADR-025 (points 3 et 6 — arrêt depuis l'interface et propriétaire du cycle
  de vie) et ADR-043 (point 5 — arrêt depuis l'interface) — corps inchangés,
  conformément à la convention du dépôt

## Contexte

Le signal Temporal ``arret`` (§8.5) se contentait de poser un booléen dans
``FeatureWorkflow`` : le workflow attendait la fin de l'activité ``run_recipe`` (jusqu'à
la borne de durée, 7200 s par défaut) puis rejouait l'étape. Aucune activité n'appelait
``ExecuteurRecipe.arreter(handle)`` : le processus Goose n'était jamais interrompu et
l'escalade SIGTERM → grâce → SIGKILL promise par D25/§8.5 n'avait aucun déclencheur.

Côté exécuteur, ``ExeciteurGoose.surveiller`` retirait le handle de ``_en_cours`` dès
son entrée, avant l'attente du processus : un appel concurrent à ``arreter(handle)`` ne
retrouvait plus l'exécution et devenait un no-op silencieux. Le message de la route
``POST /usine/{slug}/{nom}/arret`` annonçait pourtant une interruption en cours.

## Décision

1. **Canal d'arrêt : annulation d'activité Temporal.** ``FeatureWorkflow`` lance
   ``run_recipe`` par ``workflow.start_activity`` avec ``heartbeat_timeout`` (10 s —
   ``_HEARTBEAT_RECIPE``) et ``cancellation_type = WAIT_CANCELLATION_COMPLETED`` ; il
   attend par ``wait_condition`` la fin de l'activité **ou** le signal ``arret``. Si le
   signal arrive pendant l'exécution : il est consommé **une seule fois**
   (``_arret = False``), l'activité est annulée (``tache.cancel()``) et sa confirmation
   attendue avant de rejouer l'étape exactement une fois (``continue``) — jamais de
   boucle. Si le signal arrive avec la fin de la Recipe, il est consommé et l'étape est
   rejouée sans annulation.
2. **Activité ``run_recipe`` : cœur synchrone en thread + heartbeat.** Le corps
   synchrone ``_executer_recipe`` s'exécute dans un thread (``asyncio.to_thread`` — les
   attentes de processus sont bloquantes) pendant qu'une boucle asyncio bat le
   heartbeat toutes les 0,5 s (``INTERVALLE_HEARTBEAT_S``) : Temporal ne délivre une
   demande d'annulation à une activité en cours qu'en réponse à ses heartbeats. Sur
   ``asyncio.CancelledError`` : ``_demander_arret`` (drapeau partagé ``arret_demande``
   sous verrou + ``executeur.arreter(handle)``), puis ``_confirmer_terminaison`` (attend
   la fin du thread — surveillance résolue, journal écrit, crans d'escalade consignés ;
   une annulation supplémentaire est absorbée) avant de propager l'annulation.
3. **Course « annulation avant publication du handle ».** Le drapeau ``arret_demande``
   est relu sous verrou juste après ``executeur.lancer(...)`` : si l'annulation est
   arrivée pendant l'amorçage (handle pas encore publié), le thread d'exécution applique
   lui-même ``executeur.arreter(handle)`` avant d'entrer en surveillance — aucun
   processus orphelin.
4. **Contrat d'exécuteur étendu (D43)** : ``ResultatExecution.forcee: bool = False``
   (terminaison forcée → ``TypeFinExecution.FORCEE`` ; un succès ne porte jamais de
   terminaison forcée) ; ``lancer(..., sur_metadonnees=None)`` (callback de persistance
   immédiate des métadonnées, D54). L'exécuteur factice marque l'échec sur arrêt
   ``forcee=True``.
5. **``ExeciteurGoose``** : le handle reste dans ``_en_cours`` **pendant toute la
   surveillance**, accès protégé par ``threading.Lock`` (surveillance, arrêt et lecture
   des métadonnées). ``arreter`` est idempotent et sans effet si le handle est inconnu ou
   le processus déjà terminé (``poll() is not None``). Un objet ``_ArretEnCours``
   (``demande``, ``crans``, ``termine``) porte le suivi : l'escalade (SIGTERM au groupe
   → grâce C5 → SIGKILL au groupe) est exécutée une seule fois, les crans posés puis
   l'événement levé ; la surveillance qui constate la demande attend les crans avant de
   classer et retourne un échec technique forcé dont le motif porte les crans
   (« interruption par arrêt (§8.5) — … », D16 — sans identité d'acteur). Une borne de
   durée dépassée est également une terminaison forcée. ``_retirer`` libère handle et
   arrêt à la résolution.
6. **Journal et suivi** : l'événement critique de fin porte l'issue
   (normale/anormale/forcée) et le motif (crans compris) ; ``runs/<run-id>.json`` est
   mis à jour. Aucune catégorie de journal nouvelle, aucun compteur métier.
7. **Interface** : la route ``POST /usine/{slug}/{nom}/arret`` garde son contrat
   (signal ``arret``) ; son message et sa docstring sont alignés sur l'effet réel
   (interruption par escalade, rejeu de l'étape une fois la terminaison confirmée).
8. **Spécification** : révision 0.30 — §8.5 « Arrêt depuis l'interface » précisé
   (canal d'annulation d'activité, confirmation de terminaison avant rejeu, rejeu unique).

## Conséquences

- **Positif** : l'arrêt utilisateur interrompt réellement le groupe de processus Goose
  (descendants compris) avant la borne de durée ; la terminaison est confirmée et
  consignée avant tout rejeu ou déplacement ; un signal d'arrêt déjà consommé n'entraîne
  jamais de boucle de relance ; le handle reste joignable pendant la surveillance ;
  aucun état partiel sauvé (§8.3), aucune catégorie de journal ni compteur ajouté.
- **Négatif / ruptures** : le contrat ``ExecuteurRecipe`` gagne ``sur_metadonnees`` et
  ``ResultatExecution.forcee`` (faux exécuteurs de tests adaptés) ; ``run_recipe``
  devient un wrapper asynchrone (le corps synchrone reste testable) ; un worker dont le
  heartbeat cesse au-delà de 10 s fait échouer l'activité (reprise technique native).
- **Neutre** : graphe, contrat ``feature.yaml`` (§9.4/D23), catégories §12, bornes C5
  (7200 s / 60 s), portes humaines (D52), contexte épinglé (D50), critères (D51)
  inchangés.
- **Hors périmètre** : P1-10 (annulation traitée dès la fin de Recipe — la Recipe en
  cours va à son terme avant ``cancelled``), P1-09 (transactionnalité signal/journal),
  P0-04 (désactivation périmée), P0-02/D54 (réconciliation, ADR-054).
- **Traces** : ``DECISIONS.md`` (D53), spécification 03 rév. 0.30, ``CHANGELOG.md``
  0.2.0, ``docs/conception-technique-e10.md`` (§7.2, §8.2, §8.5, §13, §16), tests
  ``tests/test_arret_effectif.py`` (sous-processus réel + annulation d'activité),
  ``tests/test_executeur_goose.py``, ``tests/test_workflows_feature.py``.
