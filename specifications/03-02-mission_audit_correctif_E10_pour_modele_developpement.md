# Revue indépendante E10 — Software Factory V2
## Rapport d'audit et mission corrective destinée au modèle de développement

**Référence auditée :** archive utilisateur `software-factory(1).zip`  
**Version applicative annoncée :** 0.2.0  
**Spécification de référence :** `specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md` (révision annoncée 0.24)  
**Décisions :** `DECISIONS.md`, D1 à D47 et ADR-001 à ADR-047  
**Date de la revue :** 27 décembre 2026  
**Nature :** audit statique approfondi et préparation d'une mission corrective — aucun fichier source du projet n'a été modifié.

---

# 1. Synthèse exécutive

L'E10 constitue une base sérieuse : séparation Software Factory / Temporal / Goose, position métier matérialisée par le filesystem, journal append-only, graphe configurable, scanner périodique, stock de Recipes partagé et versionné, contrôle des chemins, tests nombreux et livrable reproductible.

La revue révèle néanmoins plusieurs défauts fonctionnels et d'orchestration qui doivent être corrigés avant de considérer E10 comme une base fiable pour E11.

**Verdict : E10 est utilisable comme base de travail, mais ne doit pas être considéré comme entièrement conforme tant que les points P0 et P1 de ce rapport ne sont pas corrigés et testés.**

Les risques les plus importants sont :

1. Le bouton d'arrêt ne termine pas le processus Goose en cours ; l'exécuteur ne peut pas être arrêté pendant `surveiller`.
2. La réconciliation des processus Goose orphelins au redémarrage, pourtant exigée par D25 / §8.5, n'est pas implémentée.
3. Une fonctionnalité bloquée sur une étape désactivée peut être autorisée à reprendre et relancer cette étape désactivée.
4. Un signal de désactivation déjà envoyé reste appliqué même si l'étape est réactivée avant la fin de la Recipe ; la dernière configuration effective n'est donc pas toujours respectée.
5. Le graphe peut accepter des configurations ambiguës ou non exécutables ; certaines transitions personnalisées sont ignorées par le code de validation, en particulier en `test`.
6. Les critères de validation configurés sont consignés, mais leur contenu n'est pas réellement évalué par un moteur de critères ; le contrôle déterministe effectif est essentiellement la réussite de la Recipe et la présence de `livrable.md`.
7. Les critères et le mode de validation ne sont pas épinglés de façon cohérente au début de l'étape : `run_recipe` et `validate_step` relisent séparément la configuration.
8. Une erreur d'ouverture Temporal après le déplacement `ready → étape` peut laisser une fonctionnalité dans une étape d'exécution sans workflow ouvert et sans mécanisme automatique de récupération.
9. Les doublons d'un même nom de fonctionnalité dans deux positions différentes ne sont pas détectés comme une collision globale d'identité.
10. Les décisions humaines peuvent être signalées avant que la porte de validation correspondante soit réellement ouverte.

Ces constats ne remettent pas en cause tous les éléments d'E10. Ils identifient les zones à fiabiliser avant extension du périmètre.

---

# 2. Périmètre et méthode

## 2.1 Éléments examinés

- Cahier fonctionnel E10 et historique de révisions.
- Registre `DECISIONS.md`.
- ADR-001 à ADR-047.
- Conception technique E10.
- Rapport de recette et matrice de couverture.
- Modules Python `features`, `scanner`, `workflows`, `executors`, `journal`, `web`, `config`.
- Tests automatisés présents dans `tests/`.
- Archive livrable imbriquée `software-factory-v2-e10.zip`.

## 2.2 Vérifications exécutées

- Inventaire de l'archive et de son arborescence.
- Lecture croisée spécification / décisions / ADR / code.
- Inspection statique des chemins critiques Temporal, Goose, scanner, transitions et validation.
- Compilation syntaxique de `src/`, `tests/` et `scripts/` avec Python 3.13 : **réussie** (`compileall`).
- Vérification de l'empreinte SHA-256 du livrable imbriqué : **conforme** à `docs/empreinte-livraison-e10.txt`.
- Vérification de l'hygiène de l'archive livrable imbriquée : 228 entrées, aucune occurrence de `__pycache__`, `.DS_Store`, `node_modules`, `.pyc`, `.venv`, `projects/` ou `logs/`.

## 2.3 Limites de vérification

La suite pytest n'a pas pu être exécutée indépendamment dans l'environnement de revue : la dépendance `temporalio` n'y était pas installée et l'accès réseau nécessaire à son installation n'était pas disponible. Ruff et mypy n'étaient pas non plus installés.

Par conséquent :
- les compteurs « 795 passed / 1 skipped » et « ruff / mypy clean » du CHANGELOG et des rapports sont **des résultats déclarés par le projet**, pas des résultats reproduits pendant cet audit ;
- les défauts ci-dessous sont fondés sur l'inspection du code et des contrats documentés ;
- les tests de correction devront être exécutés dans un environnement frais disposant des dépendances déclarées et, pour les tests d'intégration, d'un serveur Temporal réel.

---

# 3. Constats prioritaires

## P0 — Bloquants avant E11

### P0-01 — L'arrêt utilisateur ne termine pas le processus Goose en cours

**Références :**
- `src/orchestrator/web/usine.py`, route `POST /usine/{slug}/{nom}/arret`.
- `src/orchestrator/workflows/feature.py`, signal `arret` et boucle d'exécution.
- `src/orchestrator/workflows/activites.py`, `run_recipe`.
- `src/orchestrator/executors/goose.py`, méthodes `surveiller` et `arreter`.
- ADR-025 / §8.5.

**Constat :**

La route web envoie uniquement un signal Temporal `arret`. Le workflow attend le retour de l'activité `run_recipe`, puis remet `_arret` à `False` et recommence l'étape. Il n'appelle pas `ExecuteurRecipe.arreter(handle)`.

De plus, `ExeciteurGoose.surveiller()` retire le handle de `_en_cours` dès son entrée, avant d'attendre la fin du processus. Un appel concurrent à `arreter(handle)` ne retrouve donc plus l'exécution dans `_en_cours`.

En pratique, l'utilisateur ne peut pas interrompre le processus Goose en cours. Il peut attendre jusqu'à la borne maximale configurée, puis le workflow peut relancer l'étape. Cela ne correspond pas à l'escalade SIGTERM → délai de grâce → SIGKILL promise par D25 / §8.5.

**Correction attendue :**

- Concevoir un canal d'annulation/arrêt effectif de l'activité vers le processus Goose.
- Garder le handle accessible pendant toute la période de surveillance.
- Faire en sorte que l'arrêt déclenche réellement l'escalade sur le groupe de processus.
- Attendre et confirmer la terminaison de l'arbre de processus avant tout déplacement ou rejeu.
- Consigner les crans d'escalade et la terminaison dans les journaux.
- Éviter qu'un signal d'arrêt déjà consommé soit interprété comme une demande de relance infinie.

**Tests obligatoires :**
- Arrêt pendant une Recipe longue : le processus et ses descendants terminent avant expiration de la borne maximale.
- Arrêt idempotent.
- Processus déjà terminé au moment de l'arrêt.
- Processus récalcitrant : SIGTERM puis SIGKILL.
- Aucun fichier n'est modifié par un processus après le déplacement du dossier.
- Vérifier le résultat fonctionnel exact après arrêt : étape rejouée ou autre traitement conforme au contrat.

### P0-02 — Réconciliation des processus Goose orphelins absente au redémarrage

**Références :**
- `src/orchestrator/workflows/activites.py`, `run_recipe` et `runs/<run-id>.json`.
- `src/orchestrator/workflows/taches.py`.
- `src/orchestrator/executors/goose.py`.
- ADR-025 / §8.5.

**Constat :**

Le code écrit `pid` et `pgid` dans `runs/<run-id>.json`, mais aucune routine de démarrage n'a été identifiée pour parcourir les exécutions commencées sans événement de fin, vérifier les processus encore vivants, neutraliser les orphelins et réconcilier le journal avant toute relance.

Un crash peut également survenir après le `Popen` mais avant la persistance des métadonnées PID/PGID. Le processus pourrait alors survivre sans identifiant durable exploitable.

**Correction attendue :**

- Ajouter une procédure de réconciliation exécutée avant d'autoriser les nouveaux lancements.
- Définir une séquence sûre : lecture stricte du journal, rapprochement démarrage/fin, validation PID/PGID et garde anti-réutilisation, neutralisation contrôlée, consignation de la résolution.
- Réduire la fenêtre entre création du processus et persistance de ses métadonnées.
- Prévoir le cas où le worker redémarre mais le serveur Temporal conserve l'historique du workflow.
- Ne jamais tuer un processus sur la seule base d'un PID potentiellement réutilisé : vérifier l'identité du processus et son groupe.
- Définir le comportement si la réconciliation ne peut pas établir l'identité du processus : blocage sûr et signalement, pas de signal OS arbitraire.

**Tests obligatoires :**
- Crash simulé après démarrage et avant écriture du fichier `runs`.
- Crash après écriture PID/PGID mais avant événement de fin.
- Processus déjà mort.
- PID réutilisé par un processus sans rapport.
- Descendants Goose encore actifs.
- Redémarrage worker et redémarrage complet de l'application.
- Aucune nouvelle Recipe ne démarre avant la fin de la réconciliation.

### P0-03 — Reprise possible d'une étape désactivée

**Références :**
- `src/orchestrator/workflows/lancement.py`, validation de `NatureIntention.REPRISE_BLOQUEE`.
- `src/orchestrator/workflows/feature.py`, phase de redémarrage depuis `blocked` et `_bloquer_et_attendre`.
- §3.6, §8.4, D21.

**Constat :**

La validation TOCTOU d'une intention `REPRISE_BLOQUEE` vérifie que le dossier est dans `blocked` et qu'une position pré-blocage est présente, mais ne vérifie pas que cette position est encore activée dans le graphe effectif.

Le workflow redéplace ensuite le dossier vers la position pré-blocage et rejoue l'étape. Le chemin de reprise dans un workflow déjà ouvert fait de même.

Or le §3.6/D21 précise que si l'étape pré-blocage est désactivée, la reprise n'est pas admise et la fonctionnalité doit rester en `blocked`.

**Correction attendue :**

- Vérifier la configuration effective au moment de la consommation de l'autorisation de reprise.
- Vérifier à nouveau cette condition juste avant le mouvement `blocked → position_pre_blocage`.
- Si l'étape est désactivée, conserver le dossier en `blocked`, ne pas consommer l'autorisation comme une reprise effective et afficher un motif clair.
- Couvrir les deux cas : workflow Temporal encore ouvert et redémarrage d'un workflow fermé.

**Tests obligatoires :**
- Étape pré-blocage désactivée avant autorisation.
- Étape désactivée entre l'émission de l'intention et sa consommation.
- Étape réactivée avant consommation : reprise permise selon la configuration effective.
- Aucun déplacement hors `blocked` si l'étape est toujours désactivée.

### P0-04 — Une intention de désactivation périmée peut bloquer après réactivation

**Références :**
- `src/orchestrator/scanner/balayage.py`, émission `DESACTIVATION_ETAPE`.
- `src/orchestrator/workflows/lancement.py`, dispatch du signal `desactivation`.
- `src/orchestrator/workflows/feature.py`, traitement de `_desactivation` après `run_recipe`.
- §3.5 / D20 / D21.

**Constat :**

Le scanner vérifie l'état de configuration au moment où il émet l'intention. Si l'étape est désactivée, le lanceur envoie un signal au workflow ouvert. Si l'étape est réactivée pendant que Goose termine sa Recipe, le workflow conserve néanmoins `_desactivation` et bloque la fonctionnalité après la fin de la Recipe.

Le workflow ne relit pas la dernière configuration effective avant d'appliquer ce signal. Une modification intermédiaire peut donc provoquer un blocage inutile alors que l'étape est de nouveau active.

**Correction attendue :**

- Traiter le signal comme une notification de changement, pas comme une décision irréversible.
- À la fin de la Recipe, relire la configuration effective.
- Si l'étape est réactivée, ignorer l'intention périmée et poursuivre selon le graphe courant.
- Si elle reste désactivée, appliquer le traitement défini par D21.
- Plusieurs modifications pendant la Recipe doivent être réduites à la dernière configuration effective.

**Tests obligatoires :**
- Désactivation puis réactivation pendant une Recipe : aucun blocage final.
- Désactivation maintenue jusqu'à la fin : traitement prévu par D21.
- Désactivation/réactivation/réorganisation multiples : seule la dernière configuration est appliquée.

---

## P1 — Défauts majeurs à corriger avant clôture de la stabilisation

### P1-01 — Validation du graphe insuffisante : arcs ambigus et graphes non exécutables acceptés

**Références :** `src/orchestrator/features/graph.py`, `src/orchestrator/config.py`, §3.4 et §3.6.

**Constat :**

La validation rejette les arcs explicitement interdits, les doublons, les contournements d'étapes et les nœuds structurels. Elle ne garantit cependant pas :
- un successeur effectif unique pour chaque étape lorsqu'un successeur est requis ;
- l'absence de cycles non intentionnels ;
- l'atteignabilité de `delivery` ou d'un état terminal ;
- l'absence d'étapes activées orphelines ;
- la cohérence de la branche `test` avec les arcs configurés.

Le code de `validate_step` retourne `None` en cas de successeur ambigu ou absent ; `FeatureWorkflow` lève ensuite une `ApplicationError` non rejouable. Le dossier reste dans une étape d'exécution, ce qui bloque le projet, sans parcours clair de récupération.

**Correction attendue :**

- Définir les invariants d'un graphe exécutable et les valider au chargement de configuration.
- Rejeter une configuration qui crée plusieurs successeurs possibles sans condition de routage définie.
- Rejeter ou signaler les nœuds activés inatteignables.
- Définir explicitement le cas d'une étape `delivery` désactivée : soit l'interdire (cohérent avec l'approbation finale obligatoire), soit spécifier et implémenter une autre ancre humaine de livraison.
- Définir le comportement lorsque toutes les étapes sont désactivées.
- Ne pas laisser un workflow échouer avec une fonctionnalité immobilisée dans un état actif sans mécanisme de reprise.

### P1-02 — La logique de `test` ignore des transitions personnalisées

**Références :** `src/orchestrator/workflows/activites.py`, fonction `validate_step`.

**Constat :**

En cas de succès déterministe en `test`, le code choisit explicitement `delivery` si `delivery` est dans les cibles. Il ne traite pas les autres successeurs personnalisés du graphe. Si un nouveau graphe prévoit une autre étape après `test`, ou un retour configuré vers une étape antérieure, cette transition peut être ignorée ou provoquer un `prochaine_etape=None`.

**Correction attendue :**

- Ne pas coder en dur `test → delivery` comme seul successeur de succès.
- Définir une règle métier explicite pour distinguer la branche « correction nécessaire » de la branche « test concluant ».
- La branche « correction nécessaire » doit continuer à cibler `correction` lorsque cet arc est actif.
- La branche « test concluant » doit suivre le successeur effectif validé par le graphe, avec une seule destination déterministe.
- Ajouter des tests de graphe personnalisé, y compris réordonnancement et étapes désactivées.

### P1-03 — Critères et modes de validation pas réellement épinglés au début de l'étape

**Références :** `src/orchestrator/workflows/activites.py`, `run_recipe` et `validate_step`; `src/orchestrator/config.py`; §7.1 / ADR-030 / D30.

**Constat :**

`run_recipe` lit une configuration et consigne un mode dans le fichier de run. `validate_step`, exécuté après la Recipe, relit la configuration à son tour. Les critères effectifs sont donc potentiellement différents de ceux en vigueur au démarrage de l'étape si une modification de configuration intervient pendant l'exécution.

Le fichier de run conserve les critères d'acceptation de la fonctionnalité, mais pas un instantané complet des critères de validation effectifs. Cela ne satisfait pas le principe d'épinglage de D30.

**Correction attendue :**

- Résoudre au début de chaque étape un contexte immuable : référence Recipe, empreinte, mode, checklist/critères effectifs et configuration de validation.
- Transmettre ce contexte à `run_recipe` et `validate_step`, ou le persister dans l'objet de run.
- La validation de l'étape doit utiliser exactement ce contexte, même si la configuration globale ou projet change pendant la Recipe.
- La nouvelle configuration s'applique à l'étape suivante, conformément à D20/D30.
- Tracer les critères réellement utilisés dans l'événement de validation.

### P1-04 — Les critères configurés sont enregistrés mais ne sont pas évalués

**Références :** `src/orchestrator/features/criteres.py`, `src/orchestrator/workflows/activites.py::validate_step`, §7.1, §7.2, ADR-030.

**Constat :**

`criteres_effectifs()` construit une checklist. `validate_step` renvoie cette checklist dans `criteres_appliques`, mais le verdict déterministe repose essentiellement sur :
- le succès de la Recipe ;
- la présence du marqueur de livrable `livrable.md` ;
- la présence des critères d'acceptation gelés pour certains types.

Les critères configurés ne sont pas interprétés comme des contrôles exécutables et aucune évaluation critère par critère n'est réalisée. Une checklist peut donc être journalisée alors que le moteur ne l'a pas réellement vérifiée.

**Correction attendue :**

- Distinguer formellement les contrôles déterministes exécutables des dimensions d'appréciation humaine.
- Donner aux contrôles déterministes un format structuré et exécutable, plutôt que des chaînes libres ambiguës.
- Pour chaque critère, enregistrer `passed`, `failed`, `not_applicable` ou `requires_human`, avec preuve/motif.
- Ne jamais marquer un critère comme satisfait simplement parce que la Recipe a réussi ou que `livrable.md` existe.
- Si un critère ne peut pas être automatisé, l'afficher dans la porte humaine et exiger une décision humaine.
- Conserver l'ancre humaine de `delivery`.

Ne pas inventer de nouveaux critères métier : le propriétaire doit valider leur contenu et leur sémantique.

### P1-05 — Décisions humaines acceptées avant l'ouverture de la porte de validation

**Références :** `src/orchestrator/web/usine.py`, routes approbation/refus ; `src/orchestrator/workflows/feature.py`, signaux `approbation` et `refus`.

**Constat :**

Les routes web délivrent un signal au workflow ouvert, sans vérifier que la fonctionnalité est effectivement à une porte `humain` ou `mixte` après validation déterministe. Les signaux sont de simples booléens conservés par le workflow.

Une approbation envoyée pendant l'exécution de Goose peut rester mémorisée et satisfaire immédiatement la porte humaine qui s'ouvre plus tard. L'utilisateur pourrait donc approuver un résultat qu'il n'a pas encore vu. Un refus prématuré peut également bloquer la fonctionnalité avant la présentation du résultat.

**Correction attendue :**

- N'accepter approbation/refus que lorsque le workflow a explicitement ouvert la porte correspondante.
- Utiliser un identifiant de porte / run / étape pour éviter les signaux tardifs ou réutilisés.
- Rejeter une décision qui ne correspond pas à la porte active.
- Rendre l'état de la porte visible à l'interface et vérifier côté serveur, pas seulement masquer les boutons.
- Ajouter des tests de signaux envoyés pendant Recipe, entre deux étapes, après fermeture du workflow et après une porte déjà consommée.

### P1-06 — Déplacement `ready → étape` avant démarrage Temporal : fenêtre de fonctionnalité orpheline

**Références :** `src/orchestrator/workflows/lancement.py`, `_dispatch` pour `ELECTION`, `consommer_intention`.

**Constat :**

Le lanceur déplace le dossier de `ready` vers sa première étape avant d'appeler `start_workflow`. Si le démarrage Temporal échoue pour une raison technique (serveur indisponible, timeout, erreur réseau) après le déplacement, l'intention est rejetée et le dossier reste dans une étape d'exécution sans workflow ouvert.

Le scanner voit alors une étape occupée et interdit toute nouvelle élection. Il n'existe pas d'intention générale permettant de recréer le workflow pour une fonctionnalité déjà dans une étape active sans l'envoyer arbitrairement en `blocked`.

**Correction attendue :**

- Définir un protocole durable de démarrage couvrant le mouvement et `start_workflow`.
- Prévoir une intention de lancement/réconciliation idempotente pour un dossier déjà déplacé mais sans workflow ouvert.
- Ne pas considérer une erreur réseau de démarrage comme une intention métier périmée.
- Garantir qu'un retry de consommation ne duplique pas le workflow et ne perd pas la fonctionnalité.
- Ajouter une sonde crash/failure injection entre le mouvement et l'ouverture Temporal.

### P1-07 — Collision d'identité entre positions non détectée

**Références :** `src/orchestrator/scanner/balayage.py`, passe 2 ; `src/orchestrator/features/mouvements.py::localiser`; §4.1 / §5.1 / §9.2.

**Constat :**

Les doublons sont calculés par répertoire de position. Le scanner ne signale pas explicitement un même nom de fonctionnalité présent dans deux répertoires `states/<position>/` différents.

Or le nom de dossier est l'identifiant unique de la fonctionnalité. `localiser()` retourne la première occurrence rencontrée dans l'énumération des positions, ce qui rend l'identité ambiguë et peut masquer le second dossier.

**Correction attendue :**

- Construire un index global `nom → positions` pendant la passe 2.
- Si un nom apparaît dans plusieurs positions, signaler une collision globale et ne lancer aucune intention pour ce nom.
- Ne déplacer ni supprimer automatiquement l'une des copies.
- Exiger une disposition explicite, traçable et sûre.
- Ajouter tests de doublons cross-position, y compris `blocked` et `completed`.

### P1-08 — Réparation automatique d'un déplacement manuel potentiellement concurrente avec Goose

**Références :** `src/orchestrator/scanner/balayage.py`, passe 4 ; `src/orchestrator/workflows/lancement.py`, dispatch `REMISE_EN_PLACE`; `src/orchestrator/executors/goose.py`.

**Constat :**

La remise en place d'un dossier déplacé manuellement est exécutée directement par le lanceur, sous verrou filesystem. Le verrou protège les mouvements Software Factory, mais l'exécution Goose n'est pas protégée par ce verrou pendant toute sa durée.

Le scanner peut donc constater un dossier déplacé hors de sa position pendant qu'un processus Goose travaille encore dans son répertoire. La remise en place peut intervenir pendant que le processus conserve son `cwd` ou des chemins ouverts, créant un risque d'écriture après réparation ou dans un emplacement inattendu.

**Correction attendue :**

- Définir une coordination entre réparation d'intégrité et activité en cours.
- Ne jamais déplacer un dossier pendant qu'une Recipe peut encore écrire dedans.
- Détecter si un workflow/exécution est actif via un mécanisme durable cohérent avec D12/D39, ou différer la réparation jusqu'à une borne d'étape sûre.
- Éviter de se baser uniquement sur le `flock` de mouvement, car Goose ne le détient pas.
- Tester le déplacement manuel pendant une Recipe longue.

### P1-09 — Événement humain et signal Temporal non transactionnels

**Références :** `src/orchestrator/web/usine.py`, routes approbation/refus/reprise ; §12 / D24 / D25.

**Constat :**

Les routes envoient le signal Temporal puis écrivent l'événement de journal. Si le signal est livré mais que l'écriture du journal échoue, la décision humaine a été appliquée sans trace durable. Inversement, changer simplement l'ordre peut enregistrer une décision qui n'a finalement pas été délivrée.

Le même risque existe pour l'autorisation de reprise, où signal et consignation sont deux opérations séparées.

**Correction attendue :**

- Introduire un protocole idempotent de commande durable (par exemple événement/commande en attente consommé par le lanceur), ou une séquence avec identifiant de décision, accusé de réception et état de livraison.
- Ne pas annoncer une décision comme réussie si sa traçabilité durable n'est pas garantie.
- Réconcilier les commandes en attente après redémarrage.
- Garder l'interface sans identité d'acteur si D16 reste inchangée.

### P1-10 — Annulation reçue pendant une Recipe traitée trop tard

**Références :** `src/orchestrator/workflows/feature.py`, boucle `run`.

**Constat :**

Si l'annulation arrive pendant `run_recipe`, le workflow ne vérifie pas immédiatement `_annulation` après le retour de l'activité. Il peut exécuter `validate_step`, puis éventuellement déplacer le dossier vers l'étape suivante avant de constater l'annulation au tour suivant.

**Correction attendue :**

- Après terminaison normale de la Recipe, traiter l'annulation avant toute validation et avant tout mouvement vers l'étape suivante.
- Garantir que le mouvement vers `cancelled` intervient après la fin du processus Goose et sans étape intermédiaire inutile.
- Tester annulation pendant les étapes automatiques, humaines et mixtes.

---

# 4. Points de clarification / cohérence documentaire

### DOC-01 — Version de spécification

L'en-tête du cahier affiche `0.23`, alors que l'historique commence par une révision `0.24`, que le README et le CHANGELOG indiquent 0.24. Corriger l'en-tête et vérifier les références croisées.

### DOC-02 — Création d'une fonctionnalité depuis l'interface

Le §4.1 prévoit création depuis l'interface ou dépôt manuel. Dans `src/orchestrator/web/usine.py`, les routes couvrent les décisions, l'administration projet, la publication Recipe et les mouvements `backlog → ready`, mais aucune route de création de fonctionnalité n'a été identifiée. Soit l'interface de création doit être implémentée, soit le périmètre doit être explicitement limité au dépôt manuel.

### DOC-03 — Politique de désactivation / réactivation

Le §3.5 dit que la dernière configuration effective s'applique après la Recipe en cours ; le §3.6 précise qu'une reprise d'une étape pré-blocage désactivée reste refusée. Les tests doivent exprimer clairement ces deux règles, sans les confondre :
- si l'étape a été réactivée avant la borne d'application, le signal de désactivation est périmé ;
- si la fonctionnalité est déjà `blocked` et l'étape encore désactivée au moment de l'autorisation, elle reste bloquée.

### DOC-04 — `delivery` désactivable

La configuration autorise la désactivation de `delivery`, alors que §7.4 impose une approbation humaine finale et le passage `delivery → completed`. Le comportement de cette configuration doit être arbitré ou interdit explicitement.

### DOC-05 — Critères configurables : texte ou spécification exécutable

Les critères sont actuellement des chaînes de texte. La spécification distingue contrôles déterministes et dimensions d'appréciation. La conception doit définir un format permettant de savoir sans ambiguïté lesquels sont exécutables et lesquels sont soumis à une décision humaine.

### DOC-06 — Boucle de correction sans borne

La boucle `test → correction → test` est volontairement sans compteur. Ce choix est conforme à la décision antérieure, mais il peut immobiliser le projet indéfiniment si les critères de test ne deviennent jamais satisfaits. Ne pas ajouter de compteur sans arbitrage propriétaire ; documenter le risque et conserver la possibilité d'une intervention humaine/annulation.

### DOC-07 — Authentification

L'absence d'authentification est assumée par ADR-005 pour un usage local mono-propriétaire. Vérifier que le serveur reste lié à localhost par défaut et documenter qu'une exposition réseau nécessite une décision de sécurité distincte.

### DOC-08 — Publication Recipe sans formulaire

D47 documente correctement la publication par route dédiée sans formulaire navigateur. C'est une limite connue, non un défaut bloquant du cœur workflow.

---

# 5. Éléments jugés conformes ou solides

Les points suivants sont confirmés par inspection et/ou vérifications exécutées :

- Séparation des responsabilités entre Software Factory, Temporal, Goose et filesystem.
- Scanner périodique sans watcher et séparation scanner détecteur / lanceur Temporal.
- Graphe des transitions avec plusieurs interdictions encodées.
- Stock atelier de Recipes partagé, référence versionnée et empreinte SHA-256.
- Contrôle des liens symboliques dans le stock Recipe et résolution de référence.
- Verrou projet et mouvements physiques sous contrôle Software Factory.
- Journal append-only et événements de déplacement consignés avant mouvement.
- `feature.yaml` à liste close et gel positionnel.
- Séquentialité par projet dérivée du filesystem.
- Plafond global `max_concurrent_workflows` désormais câblé côté lanceur.
- Paramètres de durée et de grâce résolus avec surcharge projet.
- Archive livrable imbriquée propre (228 entrées, sans caches ou données runtime).
- SHA-256 du livrable conforme au fichier d'empreinte.

Ces points ne doivent pas être réécrits inutilement pendant les corrections.

---

# 6. Mission de développement — ordre d'exécution demandé

Le modèle de développement doit traiter les corrections dans l'ordre suivant.

## Lot 1 — Processus Goose et arrêt durable (P0-01, P0-02)

1. Reconcevoir le canal d'arrêt réel du processus.
2. Corriger la gestion du handle pendant `surveiller`.
3. Implémenter la réconciliation des processus orphelins au redémarrage.
4. Ajouter les tests de processus et de descendants.
5. Vérifier qu'aucun processus ne continue à écrire après déplacement du dossier.

## Lot 2 — Configuration dynamique et reprise (P0-03, P0-04)

1. Vérifier l'étape pré-blocage active au moment de la reprise.
2. Ne pas sortir de `blocked` si l'étape reste désactivée.
3. Revalider le signal de désactivation après la fin de la Recipe.
4. Appliquer uniquement la dernière configuration effective.
5. Ajouter des tests de course sur désactivation / réactivation / reprise.

## Lot 3 — Graphe et transitions (P1-01, P1-02)

1. Définir les invariants d'un graphe exécutable.
2. Rejeter les graphes ambigus, inatteignables ou non terminaux.
3. Définir le cas de `delivery` désactivé.
4. Supprimer le routage `test` codé en dur au profit de la règle métier validée.
5. Tester plusieurs configurations personnalisées.

## Lot 4 — Validation (P1-03, P1-04)

1. Épingler Recipe, mode et critères au démarrage de l'étape.
2. Persister cet instantané dans le run.
3. Implémenter l'évaluation des critères déterministes structurés.
4. Présenter les critères d'appréciation humaine dans la porte de validation.
5. Enregistrer les résultats critère par critère.
6. Ne pas inventer de critères métier : demander arbitrage si le contenu manque.

## Lot 5 — Décisions humaines et résilience (P1-05, P1-06, P1-09, P1-10)

1. Lier chaque approbation/refus à une porte et un run actifs.
2. Rejeter les décisions prématurées ou périmées.
3. Rendre les commandes humaines durables et idempotentes.
4. Réparer la fenêtre entre mouvement initial et ouverture Temporal.
5. Traiter l'annulation immédiatement après la terminaison de la Recipe.

## Lot 6 — Intégrité et interface (P1-07, P1-08, DOC-02)

1. Détecter les doublons d'identité entre positions.
2. Empêcher la réparation d'un déplacement manuel pendant une Recipe active.
3. Implémenter la création de fonctionnalité depuis l'interface, ou faire corriger explicitement la spécification après arbitrage propriétaire.

## Lot 7 — Documentation et livraison

1. Corriger les incohérences de version documentaire.
2. Mettre à jour ADR / DECISIONS / spécification / conception technique / matrice de couverture.
3. Ajouter un test déterministe pour chaque défaut corrigé.
4. Exécuter pytest complet, ruff, mypy dans un venv frais.
5. Exécuter les intégrations Temporal réelles pertinentes.
6. Produire un rapport avant/après, avec commandes et résultats.
7. Construire une nouvelle archive propre et son SHA-256.
8. Ne pas écraser les archives historiques sans demande explicite.

---

# 7. Contraintes impératives pour le modèle de développement

- Ne pas modifier le périmètre fonctionnel sans accord.
- Ne pas ajouter de compteur métier de tentatives.
- Ne pas introduire de base de données applicative.
- Ne pas donner à Goose la responsabilité des déplacements de dossiers ou des opérations Git.
- Ne pas rendre les décisions humaines automatiques.
- Ne pas ajouter d'étapes personnalisées au catalogue.
- Conserver le filesystem comme source de vérité de la position.
- Conserver Temporal comme orchestrateur durable.
- Conserver les Recipes immuables et leur empreinte.
- Ne pas modifier les décisions D1 à D47 sans proposer un nouvel arbitrage/ADR et signaler explicitement la contradiction.
- Ne pas faire de « correctif » qui masque une incohérence en changeant silencieusement le cahier fonctionnel.
- Préserver les tests et fonctionnalités conformes existants.
- Ne pas annoncer une correction comme terminée sans test qui reproduit le défaut avant correction et passe après correction.
- Toute correction doit être idempotente, sûre au redémarrage et protégée contre les courses scanner / Temporal / Goose.

## Livrables attendus du modèle

1. Code corrigé.
2. Tests de non-régression et tests de défauts reproduits.
3. Mise à jour documentaire cohérente.
4. Rapport de correction listant chaque P0/P1 avec fichiers touchés et preuve.
5. Résultat complet pytest / ruff / mypy.
6. Archive finale propre et empreinte SHA-256.
7. Liste explicite des points non corrigés et des arbitrages encore requis.

---

# 8. Critère de clôture

E10 ne sera considéré stabilisé pour passage à E11 que lorsque :

- tous les P0 sont corrigés ;
- tous les P1 sont corrigés ou font l'objet d'un arbitrage explicite du propriétaire ;
- les tests de concurrence, de redémarrage, d'arrêt de processus et de configuration dynamique passent ;
- la suite complète et les outils qualité sont reproduits dans un environnement propre ;
- la documentation et l'archive correspondent exactement au code livré.

**Instruction finale :** commencer par confirmer la compréhension de chaque constat, reproduire les défauts avec des tests ciblés, puis corriger lot par lot. Ne pas réécrire l'architecture entière et ne pas traiter les points de clarification documentaire comme des autorisations de changer le comportement métier.
