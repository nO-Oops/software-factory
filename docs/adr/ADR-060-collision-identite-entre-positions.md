# ADR-060 — Collision d'identité entre positions : constat global, aucune intention, disposition humaine explicite

- **Date** : 2026-12-28
- **Statut** : accepté (décision D60 ; issu de l'audit correctif E10 — point P1-07 ; précise
  §4.1/§9.2/§11.1 et complète ADR-028)
- **Complète** : ADR-028 (validité et collisions des noms de dossiers — jumeaux d'un même
  répertoire) et ADR-040 (passes du scanner, contrat d'intentions) — corps inchangés,
  conformément à la convention du dépôt

## Contexte

Le nom de dossier est l'identifiant unique de la fonctionnalité (§4.1/§9.2). Les doublons
étaient calculés **par répertoire de position** (passe 2 du scanner, jumeaux D28) : un même
nom présent dans deux répertoires `states/<position>/` différents n'était signalé par aucun
constat global, et `localiser()` retournait la **première** occurrence rencontrée dans l'ordre
d'énumération des positions. L'identité devenait ambiguë : le second dossier était masqué,
les intentions et les actions humaines pouvaient porter sur une copie choisie
arbitrairement, voire émettre des intentions contradictoires pour un même nom.

## Décision

1. **Index global nom → positions** construit en passe 2 du scanner (après le listing des
   sept positions, ordre déterministe) : tout nom présent dans **plusieurs** positions est
   une collision d'identité.
2. **Constat global** : `collision-identite:<nom>` (catégorie « Refus et motifs », préfixe
   ajouté à `_PREFIXES_REFUS`, aucune catégorie neuve), message listant les positions en
   présence et exigeant une disposition humaine explicite. Constat persistant D31 : consigné
   une fois, résolu au tick suivant quand l'unicité est rétablie.
3. **Aucune intention pour ce nom** : le wrapper `emettre_intention` du balayage ignore toute
   intention dont la fonctionnalité est en collision (élection, désactivation, remise en
   place, reprise, reconstruction) ; les candidats d'élection sont en outre exclus. Aucun
   mouvement ni suppression automatique d'une copie ; les constats habituels (contrat,
   invariants) restent émis.
4. **Disposition humaine explicite et sûre** :
   - `positions_du_nom` / `localiser_unique` (`features/mouvements.py`) — `localiser_unique`
     lève `FonctionnaliteAmbigueError` (sous-classe de `MouvementRefuseError`) dès que le nom
     occupe plusieurs positions, sans jamais choisir de copie ;
   - la primitive `deplacer_vers` refuse l'ambiguïté (le contrôle « destination déjà
     occupée » garde son message prioritaire), `deplacer_fonctionnalite` (journal d'abord —
     refus **avant** toute trace D24), `remise_en_place` et `revenir_en_backlog` passent par
     `localiser_unique` ;
   - le lanceur rejette toute intention `pending` visant un nom en collision, avec un motif
     explicite (« identité en collision … disposition humaine explicite requise (§4.1) ») et
     la trace « intention périmée » ;
   - les routes web refusent l'action avec un message explicite : approbation/refus (porte
     vérifiée via `localiser_unique`), reprise, annulation (avant tout signal et tout
     mouvement), retour en `backlog` (avant l'écriture du journal), passage `backlog → ready`.
     La résolution est une disposition de l'opérateur (retrait ou renommage manuel d'une
     copie) ; le constat ouvert puis résolu en est la trace.
5. **Spécification** : révision 0.37 — §4.1 (collision d'identité entre positions) et §10
   (constat global, aucune intention pour le nom en collision).

## Conséquences

- **Positif** : l'ambiguïté d'identité n'est plus masquée par l'ordre des positions ; aucune
  intention, aucun mouvement ni aucune décision humaine ne s'applique à une copie choisie
  arbitrairement ; constat persistant visible et résolu automatiquement à la disparition de
  la condition ; aucune catégorie de journal ni activité nouvelle.
- **Négatif / ruptures** : toute action automatique ou humaine sur un nom en collision est
  refusée (attendu : la disposition est manuelle) ; un workflow ouvert dont une copie
  apparaît ailleurs verra ses mouvements refusés tant que la collision n'est pas résolue.
- **Neutre** : le graphe, le contrat `feature.yaml` (§9.4), les jumeaux D28 (même répertoire)
  et le canal d'intentions C4 inchangés.
- **Hors périmètre** : P1-08, DOC-02.
- **Traces** : `DECISIONS.md` (D60), spécification 03 rév. 0.37, `CHANGELOG.md` 0.2.0,
  `docs/conception-technique-e10.md` (§6.2, §6.3, §7.3, §13, §14, §16), tests
  `tests/test_scanner_balayage.py`, `tests/test_features_mouvements.py`,
  `tests/test_workflows_lancement.py`, `tests/test_web_usine.py`.
