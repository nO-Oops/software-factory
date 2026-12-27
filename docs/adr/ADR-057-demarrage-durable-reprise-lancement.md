# ADR-057 — Protocole durable de démarrage : l'intention d'élection pending est le journal de bord du lancement

- **Date** : 2026-12-28
- **Statut** : accepté (décision D57 ; issu de l'audit correctif E10 — point P1-06 ; précise
  §3.6/§5.1/D12/D39 et complète ADR-040/D40)
- **Complète** : ADR-040 (validation au lancement, contrat d'intentions) et ADR-012/ADR-039
  (Temporal seul lanceur, exactement-fois natif) — corps inchangés, conformément à la
  convention du dépôt

## Contexte

Le lanceur d'élection déplaçait le dossier `ready → première étape` **avant** d'appeler
`start_workflow` (`_dispatch`), puis consommait l'intention par un rename atomique
`pending/ → consumed/`. Si le démarrage Temporal échouait pour une raison technique
(serveur indisponible, timeout, erreur réseau) après le mouvement, l'intention partait en
`rejected/` avec le motif « intention périmée » et le dossier restait dans une étape
d'exécution **sans workflow ouvert** : fonctionnalité orpheline. Le scanner voyait alors
une étape occupée et n'émettait plus d'élection (séquentialité §5.1 dérivée du
filesystem), sans intention générale permettant de rouvrir le workflow autrement qu'en
envoyant arbitrairement la fonctionnalité en `blocked`. Un crash entre le mouvement et le
rename produisait la même orpheline, et une réponse `start_workflow` perdue était
interprétée comme un rejet (« workflow déjà ouvert ») alors que le lancement était
effectif. Le même défaut affectait les signaux `reprise` / `desactivation` : un Temporal
injoignable produisait un rejet à tort ou une exception non traitée.

## Décision

1. **Journal de bord du lancement** : l'intention d'élection `pending` reste le journal de
   bord du lancement jusqu'à son rename `consumed/`. Une défaillance technique du démarrage
   n'est **jamais** un rejet : elle produit un résultat `differe` (`ResultatConsommation`
   gagne le statut `differe`), l'intention reste `pending`, sans rename ni trace
   « intention périmée » — ce n'est pas une intention métier périmée, seulement une
   condition transitoire réessayée au cycle suivant.
2. **Échec de démarrage** : toute exception levée par `lanceur.demarrer` (Temporal
   indisponible, timeout, erreur réseau) → `differe` avec motif ; le mouvement déjà
   effectué n'est pas rejoué au cycle suivant.
3. **Reprise de lancement idempotente** : à la consommation d'une élection `pending`
   dont le dossier a déjà été déplacé dans une étape d'exécution (`_valider_toctou`),
   le lanceur reconnaît une **reprise de lancement** (`reprise_lancement`) :
   - la position réelle du dossier devient la cible du workflow ;
   - l'étape doit être active dans la configuration effective, sinon rejet « lancement
     périmé (§3.5/D21) » (le scanner émettra l'intention de désactivation D21) ;
   - aucun autre occupant ni arrêt global ne doit exister (`_occupation_racine(ignorer=nom)`) :
     sinon attente silencieuse `differe` (l'intention reste `pending`, rien n'est perdu) ;
   - `_dispatch` **ne rejoue pas le mouvement** et retente uniquement `lanceur.demarrer` ;
   - si Temporal répond `WorkflowAlreadyStartedError` (`demarrer` → `None`), le lancement
     est effectif : statut `consomme` (exactement-fois natif, D12/D39), plus de faux rejet.
4. **Boucle de lancement** : `_election_en_reprise` reconnaît ces intentions avant le
   contrôle de séquence §5.1 et du plafond ; une reprise passe donc même si le dossier
   occupe déjà sa première étape (il est déjà compté dans le filesystem) et n'incrémente
   pas le compteur `ouverts`.
5. **Signaux différés** : pour `reprise_bloquee` et `desactivation_etape`, une exception
   de `signaler` (Temporal injoignable) → `differe` (intention conservée `pending`,
   nouvelle tentative au cycle suivant) ; `signaler` ne renvoie `False` que sur
   `RPCStatusCode.NOT_FOUND` (workflow fermé ou inconnu, §6.3 d) et laisse remonter les
   autres `RPCError`.
6. **Crash entre mouvement et rename** : couvert par le même mécanisme — l'intention
   `pending` survit et la consommation suivante reprend le lancement sans dupliquer le
   workflow ni déplacer à nouveau le dossier.
7. **Spécification** : révision 0.34 — §3.6 (arc `ready → analysis` : protocole durable
   de démarrage, reprise de lancement idempotente) et §5.1 (une reprise de lancement ne
   consomme ni la séquentialité ni le plafond).

## Conséquences

- **Positif** : plus de fonctionnalité orpheline dans une étape d'exécution sans
  workflow ; une panne Temporal de démarrage ne rejette plus l'intention et se répare au
  cycle suivant ; aucun workflow dupliqué (exactement-fois natif conservé) ; aucune
  intention perdue ni trace de rejet parasite ; le filesystem reste la seule source de
  vérité (aucun état Temporal lu pour la reprise, D39 pt 3) ; aucun nouveau fichier
  d'état ni catégorie de journal neuve.
- **Négatif / ruptures** : un statut supplémentaire `differe` dans `ResultatConsommation` ;
  `LanceurTemporal.signaler` laisse désormais remonter les `RPCError` autres que
  `NOT_FOUND` (conditions transitoires) ; la fonctionnalité occupe sa première étape sans
  workflow ouvert pendant la fenêtre de reprise (comportement déjà inhérent au protocole).
- **Neutre** : contrat `feature.yaml` (§9.4/D23), graphe, catégories de journal (§12),
  compteurs métier et D16 inchangés ; le comptage des workflows ouverts (§12/D44 pt 7)
  reste dérivé du filesystem.
- **Hors périmètre** : P1-07 à P1-10.
- **Traces** : `DECISIONS.md` (D57), spécification 03 rév. 0.34, `CHANGELOG.md` 0.2.0,
  `docs/conception-technique-e10.md` (§6.3, §8.5, §13, §14, §16), tests
  `tests/test_workflows_lancement.py`.
