# ADR-058 — Commandes humaines durables : décision consignée d'abord, accusé de livraison et réconciliation

- **Date** : 2026-12-28
- **Statut** : accepté (décision D58 ; issu de l'audit correctif E10 — point P1-09 ; précise
  §7.3/§12/D24 et complète ADR-052/D52)
- **Complète** : ADR-052 (portes humaines identifiées par étape et par run — signaux
  `approbation`/`refus` portant `gate_id`) — corps inchangé, conformément à la convention du
  dépôt

## Contexte

Les routes web d'approbation et de refus envoyaient le signal Temporal **puis** écrivaient
l'événement de journal : si le signal était livré mais que l'écriture du journal échouait,
la décision humaine était appliquée sans trace durable ; inversement, consigner d'abord
sans protocole de livraison aurait enregistré une décision jamais délivrée. Le même risque
existait pour l'autorisation de reprise (`autorisation: deblocage`), signal et consignation
étant deux opérations séparées. L'interface pouvait par ailleurs annoncer un succès sans
garantie de traçabilité durable et de livraison, et un signal perdu n'était jamais rejoué.

## Décision

1. **Commande durable, journal d'abord (D24)** : approbation et refus sont des commandes
   humaines consignées **d'abord** au journal, sous un identifiant `decision_id` (uuid4)
   et avec l'état de livraison `livraison: en_attente`, dans la catégorie §12 inchangée
   (`DECISIONS_HUMAINES` pour une approbation, `REFUS_ET_MOTIFS` pour un refus — motif et
   observations compris, D16 sans identité). Un échec d'écriture refuse l'action : aucun
   signal n'est émis et l'interface annonce l'échec.
2. **Signal identifié** : la charge utile porte `gate_id` (D52) **et** `decision_id`
   (+ `motif` pour un refus). `LanceurTemporal.signaler` ne renvoie `False` que sur
   `RPCStatusCode.NOT_FOUND` (workflow fermé ou inconnu) ; les autres `RPCError`
   remontent comme condition transitoire (Temporal injoignable).
3. **Accusé de livraison** : l'issue de la livraison est consignée dans la même catégorie
   avec le même `decision_id` :
   - `livree` — signal pris en charge par Temporal : le workflow consume la décision à sa
     porte (D52) ;
   - `non_livree` — aucun workflow ouvert (porte fermée entre-temps, §6.3 d) : la commande
     est définitive, jamais rejouée ;
   - `en_attente` — Temporal injoignable ou accusé non consignable après un signal livré :
     aucune écriture définitive, la commande reste en attente et sera rejouée.
4. **Idempotence côté workflow** : `FeatureWorkflow` mémorise les `decision_id` reçus
   (`_decisions_vues`) ; un signal rejoué avec le même identifiant (réconciliation) est
   ignoré silencieusement — pas de doublon, pas de rejet orphelin parasite. Un signal sans
   `decision_id` (tests, historique) reste traité tel quel ; les décisions rejetées
   portent leur `decision_id` dans la trace.
5. **Réconciliation** : l'état des commandes en attente est **recalculé par replay du
   journal** (`workflows/commandes.py::commandes_en_attente`, jamais stocké — D31/D40) ;
   `boucle_lancement` appelle `reconcilier_commandes` à chaque cycle, avant les intentions,
   donc aussi après un redémarrage : chaque commande sans accusé définitif est relivrée
   (idempotente par `decision_id`) puis accusée. Un échec de réconciliation ne stoppe ni le
   projet ni la boucle.
6. **Interface honnête** : un succès n'est annoncé que si la trace durable et l'accusé de
   livraison sont acquis ; sinon bandeau explicite (`non_livree` : porte fermée entre-temps,
   décision marquée non livrée ; `en_attente` : décision consignée avec son `decision_id`
   mais non encore livrée, livraison réessayée automatiquement). L'autorisation de reprise
   conserve sa forme (`autorisation: deblocage`) augmentée d'un `decision_id`.
7. **Spécification** : révision 0.35 — §7.3 (commandes humaines durables, accusé,
   réconciliation, idempotence) et §12 (décisions humaines : `decision_id` et état de
   livraison).

## Conséquences

- **Positif** : plus de décision appliquée sans trace durable ni de trace sans livraison ;
  réconciliation automatique au cycle du lanceur et après redémarrage ; rejeu idempotent
  sans doublon ; l'interface ne ment jamais sur le succès ; aucune catégorie de journal
  neuve, D16 inchangé.
- **Négatif / ruptures** : deux événements par décision (commande `en_attente` puis
  accusé) ; payload des signaux `approbation`/`refus` enrichi de `decision_id` ; le
  workflow conserve un ensemble d'identifiants vus dans son état durable.
- **Neutre** : contrat `feature.yaml`, graphe, portes humaines D52, routing et critères
  inchangés ; l'autorisation de reprise reste portée par son intention et sa détection
  passe 6.
- **Hors périmètre** : P1-07, P1-08, P1-10.
- **Traces** : `DECISIONS.md` (D58), spécification 03 rév. 0.35, `CHANGELOG.md` 0.2.0,
  `docs/conception-technique-e10.md` (§7.2, §7.3, §7.4, §13, §14, §16), tests
  `tests/test_commandes_humaines.py`, `tests/test_web_usine.py`,
  `tests/test_workflows_feature.py`, `tests/test_workflows_lancement.py`.
