# ADR-054 — Réconciliation des processus Goose orphelins au démarrage

- **Date** : 2026-12-27
- **Statut** : accepté (décision D54 ; issu de l'audit correctif E10 — point P0-02 ; précise
  §8.5/D25 et complète ADR-043/D43)
- **Amendement** : P0-R1 (2026-12-28, recontrôle E10) — voir la section dédiée en pied
  de document ; décision D63
- **Amende** : ADR-025 (point 5 — hygiène au redémarrage) et ADR-043 (points 2 et 6 —
  suivi technique ``runs/`` et réconciliation différée) — corps inchangés, conformément
  à la convention du dépôt

## Contexte

Le journal critique « Démarrage et fin des exécutions » (D25) et le suivi technique
``.orchestrator/runs/<run-id>.json`` (D43 : ``pid``, ``pgid``, horodatage ``debut``,
``goose_version``) existaient, mais aucune routine de démarrage ne rapprochait les runs
démarrées sans événement de fin de la réalité : les processus orphelins d'un crash
pouvaient continuer à écrire dans le dossier et une nouvelle Recipe pouvait être lancée
sans neutralisation préalable (§8.5). Par ailleurs, la fenêtre entre ``Popen`` et la
persistance des métadonnées laissait un crash sans identifiant durable exploitable.

## Décision

1. **Module dédié ``workflows/reconciliation.py``** — séquence sûre pour chaque
   ``run_id`` démarré sans événement de fin (lecture stricte du journal
   ``EcrivainJournal`` — journal corrompu → blocage global ``journal:illisible``) :
   1. lecture validée de ``runs/<run-id>.json`` (``ExecutionTask``) — lien symbolique
      refusé (§11.3), fichier absent ou illisible → identité non établie ;
   2. inspection du groupe de processus via ``ps -axo pid=,pgid=,lstart=,command=``
      (``LC_ALL=C``) — macOS n'a pas ``/proc`` et ``ps eww``/``ps -E`` n'exposent pas
      l'environnement d'un processus ; primitives OS **injectables**
      (``InspecteurProcessus`` : ``lister``, ``signaler``, ``dormir``, ``horloge``)
      pour les tests Tier 1 ; ``ps`` indisponible → table vide → clôture sans signal ;
   3. **garde anti-réutilisation de PID** : l'identité du leader n'est établie que si
      ``pid`` et ``pgid`` correspondent **et** si ``lstart`` tombe dans la fenêtre
      ``debut ± 120 s`` (``TOLERANCE_HORODATAGE_S``) ; jamais de signal sur la seule
      foi d'un PID ; ``lstart`` illisible → identité non établie.
2. **Décisions par run** :
   - groupe absent → processus déjà terminé → clôture technique (``ANORMALE``), aucun
     signal ;
   - leader vérifié **ou** descendants orphelins du groupe (membres d'un même groupe
     sans leader : un groupe n'appartient qu'à ses propres membres) → **escalade
     complète** SIGTERM → grâce bornée (C5) → SIGKILL, sondage jusqu'à disparition
     complète du groupe (descendants compris), puis clôture ``FORCEE`` avec crans
     consignés ;
   - leader vivant hors fenêtre d'identité (PID réutilisé par un processus sans
     rapport) → **aucun signal OS**, clôture ``ANORMALE`` + résolution « PID réutilisé » ;
   - exécuteur sans processus (factice, ``executer != "goose"``) → clôture technique
     ``ANORMALE`` sans signal ;
   - **identité non établie** (``runs`` absent/illisible/symlink, ``pid``/``pgid``
     absents, neutralisation insuffisante — vivant après SIGKILL) → **blocage sûr** :
     constat D31 persistant ``reconciliation:<run-id>`` (catégorie existante
     ``ERREURS_TECHNIQUES_FONCTIONNELLES``, aucune catégorie neuve), run laissé ouvert,
     aucun signal arbitraire.
3. **Clôture et résolution** : la clôture passe par l'événement critique de fin (D25,
   ``issue`` + ``resolution`` + ``pid``/``pgid`` + ``escalade`` éventuelle), met à jour
   le suivi jetable ``runs/`` et résout le constat ``reconciliation:<run-id>`` éventuel.
   Le balayage du scanner ignore le préfixe réservé ``PREFIXE_CONSTAT_RECONCILIATION``
   (``scanner/balayage.py``) : seule la réconciliation résout ses constats.
4. **Au démarrage du service** (``workflows/worker.py``, ``servir``) :
   ``reconcilier_projets(reglages.factory)`` s'exécute **avant** le scanner et le
   lanceur ; si le rapport est bloquant (``en_attente`` non vide), le service ne démarre
   pas (``ReconciliationBloqueeError``) — aucune nouvelle exécution n'est lancée.
   Les racines réconciliées sans blocage sont mémoïsées.
5. **Garde avant toute nouvelle Recipe** : l'activité ``run_recipe`` appelle
   ``assurer_reconcilie(racine, slug, reglages)`` au début de ``_executer_recipe``,
   avant tout lancement — mémoïsée par racine résolue sous verrou threading (activités
   exécutées en threads), rejouée si bloquée (une résolution humaine entre-temps
   débloque) ; blocage → ``ApplicationError`` **rejouable** (erreur technique §8.1).
   ``reinitialiser_reconciliation()`` remet l'état mémoïsé (tests). Temporal conserve
   l'historique des workflows : au redémarrage du worker, le rejeu de l'activité est
   couvert par cette garde avant toute nouvelle exécution.
6. **Fenêtre ``Popen`` → métadonnées réduite** : ``ExecuteurGoose.lancer`` appelle le
   callback ``sur_metadonnees`` (contrat étendu, D53) immédiatement après ``Popen`` et
   ``getpgid`` ; ``run_recipe`` y persiste ``pid``/``pgid``/``goose_version`` dans
   ``runs/<run-id>.json`` (écriture atomique mkstemp + fsync + ``os.replace``,
   ``ecrire_suivi_run`` partagée avec la réconciliation). Un crash résiduel entre
   ``Popen`` et l'écriture laisse un run sans suivi → blocage sûr (point 2).
7. **Spécification** : révision 0.31 — §8.5 « Hygiène au redémarrage » précisé
   (séquence, garde anti-réutilisation, blocage sûr, garde avant toute Recipe).

## Conséquences

- **Positif** : aucun processus orphelin ne survit à un redémarrage sans être neutralisé
  ou signalé ; aucun signal OS n'est émis sur un PID potentiellement réutilisé ; un
  orphelin dont l'identité n'est pas établie bloque sûrement le service et toute
  nouvelle Recipe (constat D31, intervention humaine) ; aucune catégorie de journal ni
  compteur métier nouveau ; la mémoire indépendante reste le journal (D24/D25), ``runs/``
  n'est qu'un suivi recalable.
- **Négatif / ruptures** : le démarrage du service peut être refusé tant qu'un constat
  ``reconciliation:<run-id>`` n'est pas résolu (comportement voulu) ; l'inspection
  repose sur ``ps`` POSIX (cible macOS/Linux) ; ``runs/<run-id>.json`` doit exister
  pour tout run ``goose`` démarré (sinon blocage sûr).
- **Neutre** : graphe, contrat ``feature.yaml`` (§9.4/D23), catégories §12, bornes C5,
  portes humaines (D52), contexte épinglé (D50), critères (D51) inchangés ; arrêt
  effectif D53 (ADR-053) partage l'escalade et le suivi ``runs/``.
- **Hors périmètre** : P1-07 (collision d'identité inter-positions), P1-08 (réparation
  concurrente pendant Recipe active), P0-03/P0-04.
- **Traces** : ``DECISIONS.md`` (D54), spécification 03 rév. 0.31, ``CHANGELOG.md``
  0.2.0, ``docs/conception-technique-e10.md`` (§8.2, §8.5, §13, §14, §16), tests
  ``tests/test_reconciliation.py``, ``tests/test_arret_effectif.py``.

## Amendement — P0-R1 (2026-12-28, recontrôle E10)

Le point 1.2 de la Décision retenait « ``ps`` indisponible → table vide → clôture sans
signal ». Le recontrôle a établi que cette assimilation viole le principe de blocage sûr
du présent ADR (point 2, « identité non établie ») : une panne d'inspection clôturait un
run orphelin comme « groupe absent » sans avoir vérifié ni neutralisé son processus,
autorisant une exécution concurrente dans le même dossier — précisément le risque que
P0-02 devait éliminer.

**Décision amendée** :

1. ``lister_processus`` distingue strictement *inspection réussie* (table, éventuellement
   vide) et *inspection impossible* : ``ErreurInspectionProcessus`` est levée si ``ps``
   est inexécutable (``OSError``), dépasse son délai (``TimeoutExpired``), sort avec un
   code non nul, ou renvoie une sortie inexploitable (stdout non vide sans aucune ligne
   analysable).
2. La réconciliation ne clôture un run « groupe absent » que sur **inspection complète
   réussie**. Toute panne d'inspection — y compris **en cours d'escalade** (la sondage
   ne peut alors pas conclure « groupe vide ») — suit la voie du blocage sûr existante :
   constat persistant ``reconciliation:<run-id>``, run laissé ouvert, aucun signal
   arbitraire, service non démarré et aucune nouvelle Recipe autorisée
   (``ReconciliationBloqueeError``, garde rejouée à chaque tentative).
3. Conséquence assumée : tant que ``ps`` reste inutilisable **alors que** des runs
   orphelins candidats existent, le démarrage est refusé — la sûreté prime sur la
   disponibilité (c'est le principe même du blocage sûr). Sans run candidat, aucune
   inspection n'est tentée : l'indisponibilité de ``ps`` ne bloque rien.

Corps des points 1 à 7 inchangés par ailleurs, conformément à la convention du dépôt.
Traces : décision D63, tests Tier 1 dédiés de ``tests/test_reconciliation.py``
(inspection injectée — file de pannes). La spécification n'est pas amendée : §8.5 renvoie
explicitement le mécanisme à la conception technique, et l'entrée 0.31 de son journal des
révisions ne codifie pas la clause fautive.
