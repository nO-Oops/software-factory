# ADR-052 — Portes humaines identifiées par étape et par run

- **Date** : 2026-12-27
- **Statut** : accepté (décision D52 ; issu de l'audit correctif E10 — point P1-05 ; précise
  §7.3/§7.4/D30 et complète ADR-039/D39 et ADR-047/D47)
- **Amende** : ADR-039 (signaux de porte, query ``porte_humaine``, méthode ``porte_humaine``
  du lanceur) et ADR-047 (interface de décision) — corps inchangés, conformément à la
  convention du dépôt
- **Complété par** : ADR-058 (décision D58 — commandes humaines durables : `decision_id`
  dans les signaux `approbation`/`refus`, accusé de livraison, réconciliation par le
  lanceur, idempotence côté workflow) — corps inchangé

## Contexte

``FeatureWorkflow`` mémorisait approbations et refus comme des booléens posés par des
signaux au payload ignoré. À la porte humaine (``wait_condition``), toute approbation
reçue n'importe quand — pendant ``run_recipe``, pendant ``validate_step``, pendant un
blocage précédent — satisfaisait la condition à la première porte atteinte : une
approbation portant sur un résultat qu'aucun humain n'avait vu pouvait valider la
porte suivante (``delivery`` comprise, ancre humaine D30). Côté web, les routes ne
vérifiaient que l'existence d'un workflow ouvert et la page projet affichait les
boutons approbation/refus quelle que soit la position.

## Décision

1. **Porte humaine identifiée et éphémère** : ``id = "<étape>#<run_id>"``, le
   ``run_id`` étant celui de la Recipe dont le résultat a été validé (retourné par
   ``run_recipe``, durable dans l'historique Temporal, identique au rejeu). Une
   réexécution de l'étape (reprise après ``blocked``, rejeu technique) crée un nouveau
   run donc une nouvelle porte : aucune décision ne survit à la fenêtre qu'elle visait.
   Modèle gelé ``PorteHumaine`` (``id``, ``etape``, ``run_id``, ``mode``) dans
   ``workflows/taches.py``.
2. **Cycle de vie dans ``FeatureWorkflow``** : la porte est posée après un verdict
   déterministe valide et uniquement pour les modes ``humain`` et ``mixte`` ; elle est
   fermée dès la décision consommée, avant tout mouvement, et systématiquement remise à
   ``None`` au blocage ou à l'annulation. La query Temporal ``porte_humaine`` la renvoie
   pendant l'attente, ``None`` partout ailleurs.
3. **Décisions rattachées à la porte** : les signaux ``approbation`` / ``refus`` portent
   ``gate_id`` ; le workflow ne les consomme que si ``gate_id == porte.id``. Toute
   décision orpheline (sans ``gate_id``, d'une porte close/ancienne, arrivée pendant une
   Recipe, un blocage ou une étape automatique) est **sans effet** et consignée rejetée
   dans la catégorie existante « Décisions humaines » (``decision`` =
   ``approbation_rejetee`` / ``refus_rejete``, ``motif``, ``gate_id``,
   ``etape_courante``, ``porte_courante``) via l'activité ``journal_write`` — journal
   d'abord (D24). Les doublons pour la porte consommée sont rejetés de même.
4. **Ordres globaux non liés à une porte** : ``annulation`` (§4.5, depuis toute
   position), ``arret`` (§8.5), ``desactivation`` (§3.5/D21) restent globaux ;
   ``reprise`` reste portée par son ``intent_id`` (volet transactionnel : P1-09).
   ``annulation`` interrompt l'attente de porte sans ``gate_id``.
5. **Interface** : la page projet n'affiche approbation/refus que si la porte est
   ouverte **et** correspond à l'étape où se trouve la fonctionnalité, avec la mention
   « porte ouverte — étape · run » et un champ caché ``gate_id`` ; sinon « Aucune porte
   humaine ouverte » (l'arrêt reste proposé sur les étapes d'exécution). Les routes
   ``POST approbation`` / ``refus`` interrogent la porte (query via la nouvelle méthode
   ``porte_humaine`` du lanceur), refusent sans signal ni consignation si aucune porte
   n'est ouverte, si elle ne correspond pas à la position ou si le ``gate_id`` soumis
   diverge ; la décision consignée porte ``gate_id``, ``etape`` et ``run_id``
   (``DECISIONS_HUMAINES`` ; ``REFUS_ET_MOTIFS`` pour un refus).
6. **Lanceur** : le protocole ``LanceurTemporal`` gagne
   ``porte_humaine(slug, nom) -> dict[str, str] | None`` ; l'implémentation réelle
   interroge la query Temporal et renvoie ``None`` de façon best effort (workflow
   fermé/inconnu, serveur injoignable, réponse inattendue) — jamais un crash d'écran.
7. **Spécification** : révision 0.29 — §7.3 (paragraphe « Porte humaine »), §12
   (référence de porte dans les décisions).

## Conséquences

- **Positif** : une décision ne peut plus s'appliquer qu'à la porte qui l'a motivée ;
  une approbation prématurée est sans effet et tracée ; l'interface ne propose plus de
  décision sans porte ouverte ; aucune nouvelle catégorie de journal ni compteur
  métier ; le rejeu Temporal est déterministe (identité dérivée du ``run_id`` d'activité).
- **Négatif / ruptures** : payload des signaux ``approbation``/``refus`` désormais
  obligatoire (``gate_id``) ; états internes booléens supprimés ; les tests et
  intégrations qui signalaient un payload vide sont adaptés ; un workflow ouvert au
  moment d'une mise à jour de code doit être drainé (sans objet en 0.2.0, aucun
  workflow en production).
- **Neutre** : graphe, contrat ``feature.yaml`` (§9.4/D23), catégories de journaux
  (§12), ancre humaine ``delivery`` (D30), routage ``prochaine_etape`` (D49),
  contexte de validation épinglé (D50) et critères structurés (D51) inchangés.
- **Hors périmètre** : P1-09 (transactionnalité signal/journal des décisions), P1-06
  (fenêtre ``ready → étape`` / échec Temporal), P1-10.
- **Traces** : ``DECISIONS.md`` (D52), spécification 03 rév. 0.29, ``CHANGELOG.md``
  0.2.0, ``docs/conception-technique-e10.md`` (§7.2, §7.3, §7.4, §13, §16), tests
  ``tests/test_workflows_feature.py``, ``tests/test_web_usine.py``,
  ``tests/test_workflows_taches.py``, ``tests/test_temporal_integration.py``,
  ``tests/test_reprises_integration.py``.
