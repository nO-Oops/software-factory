# ADR-055 — Reprise d'une étape désactivée : configuration effective vérifiée à la consommation et juste avant le mouvement

- **Date** : 2026-12-27
- **Statut** : accepté (décision D55 ; issu de l'audit correctif E10 — point P0-03 ; précise
  §3.6/§8.4 et complète ADR-021/D21)
- **Complète** : ADR-021 (point 5 — garde dérivée : la reprise n'est admise que si la
  position pré-blocage figure dans le graphe effectif) — corps inchangé, conformément à
  la convention du dépôt

## Contexte

Le §3.6 et le point 5 de D21/ADR-021 posent que la position cible d'une sortie de
``blocked`` doit figurer dans le graphe effectif du projet : si l'étape pré-blocage est
désactivée, la reprise n'est pas admise et la fonctionnalité demeure en ``blocked``.
Or la validation TOCTOU de l'intention ``REPRISE_BLOQUEE`` (``workflows/lancement.py``)
vérifiait seulement que le dossier était en ``blocked`` et qu'une position pré-blocage
était consignée — pas que cette position est encore activée dans la configuration
effective. Le workflow redéplaçait ensuite le dossier vers la position pré-blocage et
rejouait l'étape, par le chemin de redémarrage (workflow fermé) comme par le chemin de
reprise d'un workflow déjà ouvert (§8.4) : une étape désactivée pouvait ainsi être
reprise, et le dossier sortait de ``blocked`` contrairement à la garde du §3.6.

## Décision

1. **À la consommation de l'autorisation** (``workflows/lancement.py``,
   ``_valider_toctou``) : l'intention ``REPRISE_BLOQUEE`` exige que
   ``document.position_pre_blocage`` appartienne à ``workflow_resolu.etapes_activees``
   (configuration relue au chargement — §3.5/D20). Sinon l'intention est **rejetée**
   avec un motif clair (« étape pré-blocage « X » désactivée dans la configuration
   effective — reprise non admise (§3.6/D21) », trace « intention périmée » dans une
   catégorie existante, fichier en ``rejected/``) : aucun signal, aucun démarrage de
   workflow, aucun événement « Reprises ». L'autorisation humaine consignée
   (``autorisation: deblocage``) reste **non soldée** : elle n'est pas consommée comme
   une reprise effective, n'est pas réécrite, et la reprise sera de nouveau admise dès
   la réactivation de l'étape (D21 ne crée pas de sortie automatique).
2. **Primitive de mouvement** (``features/mouvements.py``) : ``deplacer_vers`` reçoit
   ``etapes_activees`` (configuration effective fournie par l'appelant) et
   ``verifier_reprise_active(cible, etapes_activees)`` lève
   ``RepriseEtapeDesactiveeError`` (sous-classe de ``MouvementRefuseError``) si la cible
   d'une sortie de ``blocked`` n'est pas activée — **sous verrou, juste avant le rename**.
   ``deplacer_fonctionnalite`` applique la même garde **avant toute trace de mouvement**
   (D24 : aucun événement « Déplacements de dossiers » pour un rename qui n'aura pas lieu).
3. **Activité MoveFolder** (``workflows/activites.py``) : elle relit la configuration
   effective à la borne (``resoudre_workflow``, D20), transmet
   ``workflow_resolu.etapes_activees`` à la primitive, et traduit le refus en
   ``ApplicationError(type="reprise_etape_desactivee", non_retryable=True)`` — contrat
   activité ↔ workflow (``TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE``).
4. **Workflow FeatureWorkflow** : les **deux chemins** sont couverts —
   - redémarrage depuis ``blocked`` (phase 1, workflow rouvert par le lanceur) :
     ``_tenter_reprise`` tente le mouvement ; un refus laisse le dossier en ``blocked``
     et ``_attendre_reprise`` reprend l'attente d'une nouvelle autorisation ;
   - reprise signalée dans un workflow ouvert : ``_bloquer_et_attendre`` se termine par
     ``_attendre_reprise`` qui, à chaque autorisation consommée, n'effectue la sortie que
     si ``_tenter_reprise`` réussit.
   Sur refus : le motif clair est consigné dans « Refus et motifs » (``nature:
   reprise_refusee``, ``motif``, ``etape_pre_blocage`` — journal d'abord, D24), le signal
   est consommé et l'attente continue (ou l'annulation depuis ``blocked`` s'applique,
   §4.5) — jamais de boucle serrée, jamais de déplacement hors de ``blocked``.
5. **Scanner** (passe 6, ``scanner/balayage.py``) : lorsqu'une autorisation non soldée
   vise un dossier bloqué dont l'étape pré-blocage est désactivée dans le workflow
   résolu, aucune intention ``REPRISE_BLOQUEE`` n'est émise ; un constat persistant D31
   ``reprise-etape-desactivee:<nom>`` (catégorie existante « Refus et motifs ») affiche
   le motif, résolu automatiquement à la réactivation de l'étape (l'intention est alors
   émise au tick suivant).
6. **Interface** (``web/usine.py``) : ``POST /usine/{slug}/{nom}/reprise`` refuse avec un
   motif clair et ne consigne aucune autorisation si l'étape pré-blocage est désactivée
   dans la configuration effective ; la carte d'une fonctionnalité bloquée affiche
   l'étape pré-blocage et la raison du blocage (``feature.yaml``, D21).
7. **Spécification** : révision 0.32 — §3.6 (table des mouvements, ligne
   ``blocked → position pré-blocage``) et §8.4 (canal de détection) précisés : la garde
   est vérifiée à la consommation de l'autorisation **et revérifiée juste avant le
   mouvement** ; en cas de refus, le dossier reste en ``blocked``, l'autorisation n'est
   pas consommée comme une reprise effective et le motif est affiché.

## Conséquences

- **Positif** : la garde du §3.6/D21 est effective sur les deux chemins (workflow ouvert
  et redémarrage) et à tous les niveaux (consommation, primitive sous verrou, activité,
  workflow, scanner, interface) ; aucun déplacement hors de ``blocked``, aucune trace de
  mouvement erronée (D24) ; le motif est lisible au journal (« Refus et motifs »), en
  constat persistant (interface) et sur la carte bloquée ; la réactivation de l'étape
  suffit à rendre la reprise possible sans nouvelle autorisation.
- **Négatif / ruptures** : une autorisation visant une étape désactivée produit un rejet
  ou un refus tracé (comportement voulu) ; une intention ``REPRISE_BLOQUEE`` persistante
  visant une étape désactivée n'est plus ré-émise à chaque tick (constat à la place).
- **Neutre** : aucune catégorie de journal nouvelle (D31), aucun compteur métier, aucun
  contrat ``feature.yaml`` (§9.4/D23), aucun graphe ni arc modifié, aucune activité
  nouvelle (le refus passe par ``move_folder`` et un ``ApplicationError`` typé).
- **Hors périmètre** : P0-04 (intention de désactivation périmée après réactivation),
  P1-06 à P1-10.
- **Traces** : ``DECISIONS.md`` (D55), spécification 03 rév. 0.32, ``CHANGELOG.md``
  0.2.0, ``docs/conception-technique-e10.md`` (§7.2, §7.3, §13, §14, §16), tests
  ``tests/test_features_mouvements.py``, ``tests/test_workflows_activites.py``,
  ``tests/test_workflows_lancement.py``, ``tests/test_workflows_feature.py``,
  ``tests/test_scanner_balayage.py``, ``tests/test_web_usine.py``.
