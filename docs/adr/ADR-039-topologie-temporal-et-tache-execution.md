# ADR-039 — Topologie Temporal : un workflow par fonctionnalité et structure de la tâche d'exécution

- **Date** : 2026-12-21
- **Statut** : accepté (décision D39, conception technique E10 — P0.a ; validé par le propriétaire le 2026-12-21)
- **Amendement** : ADR-052 (décision D52, 2026-12-27) — signaux d'approbation/refus rattachés à une porte humaine identifiée (étape + run), query `porte_humaine` et méthode `porte_humaine` du lanceur ; les ordres globaux (annulation, arrêt, désactivation) restent non liés à une porte — spécification rév. 0.29. Corps inchangé.
- **Complété par** : ADR-057 (décision D57 — protocole durable de démarrage, reprise de lancement idempotente, exactement-fois natif) ; ADR-058 (décision D58 — commandes humaines durables, signaux portant `decision_id`) ; ADR-059 (décision D59 — annulation traitée dès la fin normale de la Recipe) — corps inchangé.

## Contexte

La spécification 03 (révision 0.21) fixe la doctrine D12 — scanner détecteur pur, Temporal lanceur unique, un workflow par fonctionnalité identifié par l'identifiant de la fonctionnalité (sémantique exactement-fois native) — mais diffré à la conception technique : la topologie Temporal, la composition de l'identifiant des workflows (§4.1, renvoi de D28), la structure propre de la tâche d'exécution côté orchestrateur (§6.2, renvoi de D35) et le détail du solde §14 point 7 côté lancement. La contrainte C1 du plan (ADR-036) impose par ailleurs que les jalons filesystem restent testables sans Temporal, le serveur de développement local n'étant retenu que pour la recette.

## Décision

1. **Unité de workflow** : un `FeatureWorkflow` Temporal par fonctionnalité, ouvert à la première élection (`ready → analysis`) et clôturé lorsque la fonctionnalité atteint `completed` ou `cancelled`. Les portes humaines (approbation, refus, autorisation de reprise, arrêt) et la position `blocked` sont des **attentes durables sur signaux** — pas de minuterie métier sur les portes humaines (seule l'attente d'une Recipe est bornée, §8.5).
2. **Identifiant de workflow** : `<slug-projet>::<nom-de-dossier-NFC>` — le slug du registre est `[a-z0-9-]`, le nom de fonctionnalité étant déjà contraint par la liste blanche du §4.1 (lettres, chiffres, espaces, tirets, soulignés). L'exactement-fois est natif : un second lancement sur le même identifiant est refusé par Temporal tant que le workflow est ouvert. **Point ouvert O1** : l'acceptation exacte des caractères (espaces, accents) sera vérifiée en E10.5 sur le serveur de dev ; repli déterministe défini d'ores et déjà — `<slug-projet>::<sha256-du-nom-NFC-en-premiers-32-hex>` avec correspondance consignée aux journaux.
3. **File de tâches** : unique (`software-factory`). La séquentialité par projet (§5.1) est **structurelle** — règle d'élection dérivée du filesystem (aucune autre fonctionnalité n'occupe une étape d'exécution) plus garde au lancement — et non portée par des files distinctes.
4. **Activités prédéfinies (§13)** : catalogue limité à `JournalWrite`, `MoveFolder` (primitives de mouvement détenues exclusivement par la Software Factory, §9.3), `RunRecipe` (cycle de vie Goose via le contrat d'exécuteur, ADR-043), `ValidateStep` (contrôles déterministes du §7.1, jamais délégués à Goose), `RestoreMisplacedFolder` (§11.1) et `ReconstructFeature` (§11.2). Aucune activité Git : aucune étape du cadrage courant n'en assigne (§13, conditionnel prospectif de D32).
5. **Structure de la tâche d'exécution** (solde §6.2/D35) : une `ExecutionTask` porte `run_id`, projet, fonctionnalité, étape, référence de Recipe épinglée (`<chemin>@<libellé>#<sha256>`, D37/D42), critères et mode épinglés au lancement (D30), version de Goose consignée (D38) et horodatages début/fin. Elle est sérialisée dans les événements critiques « Démarrage et fin des exécutions » (§12, D25) et dans `runs/<run-id>.json` (suivi technique). Elle ne touche pas au contrat `feature.yaml` (liste close, D23) ni aux catégories du §12.
6. **Modifications de configuration en cours d'exécution** (§3.5, D20) : le graphe effectif et les critères/Recipes sont relus à **chaque borne d'étape** ; la Recipe en cours termine normalement ; seule la dernière configuration effective s'applique ensuite.
7. **Annulation** (§4.5, D22) : signal depuis l'interface ; le workflow attend la terminaison normale d'une Recipe en cours (fin assurée par l'escalade du §8.5, ADR-043), puis `MoveFolder(cancelled)` et clôture ; levée de l'arrêt global si la fonctionnalité était en `blocked`.
8. **Serveur de recette** (C1) : `docker-compose.temporal.yaml` à la racine du dépôt fabrique (serveur de développement, port 7233, namespace `default`) ; les Phases 1–2 n'importent pas `temporalio`.

## Conséquences

- Soldes clos : topologie Temporal, composition de l'identifiant (§4.1/D28), structure de la tâche d'exécution (§6.2/D35), solde §14 point 7 côté lancement (câblé avec l'ADR-040).
- Jalons E10.5 et E10.7 s'appuient sur ce cadre ; le point ouvert O1 se solde en E10.5 (repli déjà spécifié, sans ambiguïté à arbitrer).
- Nouvelle dépendance du dépôt : `temporalio` (client/worker) ; la V1 reste inchangée (extension additive, décision B1).
- La séquentialité par projet ne dépend d'aucun état Temporal : le filesystem demeure la source de vérité (§9.2, principe 1).