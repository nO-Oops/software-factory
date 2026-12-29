# Software Factory V2 — E11
## Cahier de cadrage fonctionnel

**Version :** 0.1  
**Date :** 28 décembre 2026  
**Statut :** proposition consolidée à valider avant conception technique  
**Référence de départ :** dernière archive E10 fournie, spécification fonctionnelle E10 v0.39 et décisions D01–D62 présentes dans cette archive.

---

## 1. Objet du document

Ce document définit le périmètre fonctionnel d'E11, intitulé **Pilotage opérationnel de la Software Factory**. E11 apporte une interface de pilotage centralisée permettant à l'opérateur de comprendre l'activité des projets, de suivre les exécutions, de contrôler la qualité, d'administrer le catalogue partagé de Recipes et de diagnostiquer les incidents techniques.

E11 est une évolution additive de la Software Factory V2. Il ne remplace pas le moteur d'orchestration E10 et ne doit pas introduire une seconde source de vérité métier.

Le présent document formalise les 33 décisions prises au cours du cadrage. Les points explicitement laissés à préciser sont identifiés comme tels : ils ne doivent pas être transformés en choix techniques implicites par le modèle de développement.

## 2. Objectifs

E11 doit permettre à l'opérateur de :

1. connaître l'état global de la Factory et de chacun de ses projets ;
2. comprendre la répartition des fonctionnalités dans les positions du workflow ;
3. accéder au détail d'un projet par rubriques clairement séparées ;
4. consulter les exécutions, leurs paramètres épinglés, leurs journaux et leurs livrables ;
5. appliquer un référentiel qualité strict, commun et complété par projet ;
6. consulter et administrer le catalogue global des Recipes ;
7. détecter les incidents techniques et conduire des diagnostics contrôlés ;
8. exécuter directement les actions métier autorisées depuis l'interface ;
9. administrer les paramètres E11 dans une console centralisée.

## 3. Périmètre fonctionnel

### 3.1 Inclus

- Tableau de bord global de tous les projets.
- Cartes ou lignes détaillées par projet : état, volumes, distribution par position, activité et alertes.
- Barre de distribution des fonctionnalités et compteurs par position.
- Vue détaillée d'un projet organisée en quatre onglets : Workflow, Fonctionnalités, Activité, Alertes.
- Actualisation automatique périodique globale et actualisation manuelle.
- Actions opérationnelles : approbation, refus, reprise, annulation et arrêt d'exécution.
- Dialogues de confirmation détaillés pour les actions sensibles.
- Gestion des alertes actives et de leur historique.
- Fiches d'exécution, synthèse des journaux et accès aux logs détaillés.
- Conservation durable des traces métier et conservation limitée configurable des logs techniques.
- Référentiel qualité commun obligatoire et contrôles additionnels par projet.
- Instantané immuable des contrôles applicables au lancement d'une étape.
- Blocage strict en cas de contrôle obligatoire échoué ou non exécuté.
- Catalogue de Recipes en vue liste et fiches détaillées.
- Administration du catalogue : publication contrôlée et validation humaine, indisponibilité immédiate pour les nouveaux usages.
- Diagnostic de santé de Temporal, Goose, scanner, exécutions, filesystem et cohérence d'orchestration.
- Actions de diagnostic manuelles : scan supplémentaire, nouvelle vérification de santé, réconciliation proposée, vérification des processus.
- Réconciliation avec proposition de corrections et décision humaine.
- Historique intégral des diagnostics et des décisions de réconciliation.
- Console de configuration centralisée avec application immédiate et historique consultatif.
- Confirmation renforcée pour les paramètres sensibles.

### 3.2 Explicitement exclus

- Authentification et gestion de comptes : le modèle mono-utilisateur local E10 est conservé.
- Moteur de recherche transversal ou indexation globale.
- Export de données ou de rapports (CSV, JSON, PDF, etc.).
- Notifications par e-mail, push ou système d'exploitation ; notifications dans l'application uniquement.
- Création ou édition du contenu des Recipes dans un éditeur navigateur.
- Amélioration autonome des Recipes par IA.
- Réparation automatique des incohérences.
- Fonctionnement multi-utilisateur ou gestion des rôles.
- Nouvelle orchestration concurrente de plusieurs fonctionnalités dans un même projet.
- Modification du workflow E10 ou des règles métier de reprise sans décision distincte.
- Base de données applicative introduite pour le tableau de bord.

Les filtres locaux nécessaires à l'usage d'une liste (par exemple filtrer les alertes affichées) ne constituent pas un moteur de recherche transversal.

## 4. Fondations E10 à préserver

E11 doit respecter les invariants suivants, sauf décision formelle ultérieure :

1. **Filesystem :** source de vérité de la position métier. Le dossier d'une fonctionnalité sous `states/<position>/` détermine sa position.
2. **Temporal :** orchestration durable, signaux, attentes, reprises et historique technique. Il ne remplace pas le filesystem comme autorité de position.
3. **Goose :** agent d'exécution des Recipes. Il ne déplace jamais lui-même les dossiers et ne réalise pas directement les opérations Git de la Factory.
4. **Opérations contrôlées :** les mouvements de dossiers et opérations Git passent par les activités prédéfinies de la Software Factory.
5. **Pas de base de données métier :** les vues E11 agrègent les sources existantes (filesystem, journaux append-only, suivi des runs et informations Temporal disponibles). Tout cache de lecture éventuel doit être reconstructible et non autoritaire.
6. **Mono-utilisateur local :** pas d'authentification E11 ; écoute locale par défaut et aucune exposition réseau implicite.
7. **Une fonctionnalité active par projet :** la séquentialité E10 est préservée.
8. **Identité d'une fonctionnalité :** le nom du dossier est l'identifiant ; pas de renommage applicatif.
9. **Recipes :** stock global partagé au niveau application (`storage.recipes_root`), versions publiées immuables, empreintes SHA-256 vérifiées et référence exacte épinglée à l'exécution.
10. **Interface :** conserver l'approche serveur E10 fondée sur FastAPI, Jinja2 et HTMX, sauf arbitrage technique séparé. Pas de chaîne Node/SPA introduite par défaut.
11. **Scanner :** périodique, détecteur et producteur d'intentions durables. Une relance manuelle E11 ajoute un passage sans modifier l'échéance périodique.
12. **Workflow :** graphe E10 validé, positions `backlog`, `ready`, `analysis`, `specifications`, `architecture`, `development`, `test`, `correction`, `delivery`, `completed`, `blocked`, `cancelled`.

### 4.1 Règle de lecture des données

Chaque écran doit distinguer :
- la **position métier** constatée dans le filesystem ;
- l'**état d'orchestration** observé dans Temporal ;
- la **fraîcheur des données** présentées ;
- la **santé du composant source**.

Une indisponibilité de Temporal ou une erreur de lecture du filesystem ne doit jamais être convertie en état normal, en zéro activité ou en succès. L'écran conserve éventuellement les dernières données valides, mais les marque explicitement comme périmées ou incomplètes.

## 5. Utilisateurs et contexte d'utilisation

L'utilisateur cible est l'opérateur unique de la Software Factory, sur la machine locale qui héberge l'application. Il consulte le tableau de bord, suit l'avancement, traite les décisions humaines, examine les contrôles et intervient sur les diagnostics.

Aucune identité personnelle n'est ajoutée aux événements : la traçabilité repose sur la date, l'objet, l'action, le contexte et le résultat, conformément à E10-D16.

## 6. Architecture fonctionnelle des écrans

### 6.1 Navigation principale

L'application comporte au minimum :
- **Vue globale** : page d'accueil.
- **Détail projet** : quatre onglets.
- **Exécution** : fiche détaillée accessible depuis l'activité ou une fonctionnalité.
- **Catalogue Recipes** : liste et fiche.
- **Alertes** : vues actives et historique.
- **Configuration** : écran centralisé.

Les éléments d'en-tête communs affichent l'identité de la Factory, l'état de santé global et l'accès aux alertes et à la configuration.

### 6.2 Tableau de bord global — décision D01/D02/D03

La page d'accueil montre tous les projets. Chaque projet apparaît sous forme de carte ou de ligne détaillée contenant :
- nom et description courte ;
- état global calculé ;
- nombre total de fonctionnalités ;
- nombre de fonctionnalités dans chacune des douze positions E10 ;
- barre de distribution des neuf étapes opérationnelles ;
- compteurs séparés `blocked`, `completed`, `cancelled` ;
- fonctionnalité et étape actuellement exécutées, si connues ;
- alertes récentes et nombre d'alertes actives ;
- date de dernière activité métier ;
- indicateur de fraîcheur et de santé des sources.

La barre est une **distribution**, pas un pourcentage d'avancement. Elle ne prétend pas mesurer la complétion d'un projet. Les positions structurelles `blocked`, `completed`, `cancelled` sont exclues de la barre opérationnelle et présentées séparément.

Les compteurs sont calculés à partir des dossiers réellement présents. Une collision d'identité ou une lecture incomplète doit être signalée ; les données ambiguës ne sont pas comptées arbitrairement.

### 6.3 Vue détaillée d'un projet — décision D04

L'en-tête du projet reste visible sur les quatre onglets :

1. **Workflow** : graphe/positions, compteurs, distribution et fonctionnalité active.
2. **Fonctionnalités** : liste alphabétique, position, état, étape et accès à la fiche.
3. **Activité** : chronologie des événements, exécutions et transitions.
4. **Alertes** : alertes actives et résolues liées au projet.

Les onglets séparent les informations. Les listes peuvent avoir une pagination et des filtres locaux si la volumétrie le nécessite ; aucun moteur de recherche transversal n'est créé.

### 6.4 Actualisation — décisions D05/D06

- Actualisation automatique périodique et bouton d'actualisation immédiate.
- Un seul intervalle global pour toute l'application.
- L'intervalle de l'interface est indépendant de l'intervalle du scanner E10.
- La date de dernière actualisation réussie est affichée.
- La dernière détection du scanner et la dernière activité métier sont affichées séparément.
- Un échec de rafraîchissement conserve éventuellement le dernier instantané valide, clairement marqué périmé.
- Le bouton manuel ne déclenche ni Goose, ni un scan, ni une transition métier.

**À arbitrer en conception :** valeur initiale de l'intervalle. Une valeur de 10 secondes a été proposée pendant le cadrage mais n'a pas été confirmée. L'intervalle doit être configurable et borné.

## 7. Actions opérationnelles et alertes

### 7.1 Actions depuis l'interface — décision D07

Actions permises :
- approuver une porte humaine actuellement ouverte ;
- refuser une porte humaine actuellement ouverte ;
- reprendre une fonctionnalité réellement bloquée si les conditions E10 sont satisfaites ;
- annuler une fonctionnalité selon les règles E10 ;
- arrêter une exécution active avec terminaison effective du processus Goose.

L'interface n'est pas autoritaire : chaque action est revalidée côté serveur au moment du clic. Un état affiché peut être devenu obsolète. Dans ce cas, l'action est refusée proprement et l'écran est actualisé.

Les commandes humaines doivent conserver le protocole durable E10-D52/D58 : commande identifiée, trace durable, livraison au workflow et accusé. L'interface n'annonce pas une réussite avant confirmation de la livraison.

### 7.2 Confirmations — décision D08

Une fenêtre détaillée est utilisée pour les actions engageantes ou interruptives. Elle présente :
- l'action ;
- le projet et la fonctionnalité ;
- la position actuelle et l'étape/run concerné ;
- les conséquences ;
- les précautions ;
- un motif obligatoire pour un refus et recommandé pour une annulation ;
- les commandes confirmer/annuler.

Une simple fermeture ou annulation du dialogue n'a aucun effet métier.

### 7.3 Alertes — décisions D09/D10

Niveaux :
- **Critique** : incident pouvant compromettre l'intégrité, l'exécution ou la sécurité opérationnelle.
- **Avertissement** : blocage métier, échec de contrôle, durée anormale ou action requise.
- **Information** : événement notable sans action requise.

Les alertes sont affichées dans l'application uniquement. Aucun e-mail, push ou notification système.

Chaque alerte comprend au minimum : identifiant, projet/fonctionnalité/composant concernés, catégorie, gravité, description, date d'ouverture, état actif/résolu, date et motif de résolution, références vers les événements et preuves.

L'historique des alertes résolues reste consultable. Une alerte n'est résolue qu'après vérification de la disparition effective de la condition. Elle ne peut pas être supprimée pour masquer un problème. Filtres locaux par gravité, projet, catégorie et période.

**À préciser en conception :** taxonomie exhaustive des alertes, règles de déduplication et politique de regroupement d'événements identiques.

## 8. Suivi des exécutions

### 8.1 Fiche d'exécution — décision D11

Chaque exécution présente :
- projet, fonctionnalité, étape, `run_id` ;
- Recipe, version, référence exacte et hash ;
- contexte de validation épinglé ;
- paramètres effectifs au lancement ;
- version de Goose lorsque disponible ;
- dates début/fin et durée ;
- chronologie des événements ;
- résultat (succès, échec, interruption, blocage ou résultat indéterminé) ;
- contrôles qualité, preuves et validations humaines ;
- références aux livrables produits ;
- synthèse lisible des logs.

### 8.2 Journaux

Par défaut, l'interface montre une synthèse : début, fin, étapes significatives, transitions, avertissements, erreurs, contrôles et décisions humaines.

Un panneau complémentaire donne accès aux logs techniques complets disponibles, avec recherche textuelle locale et filtres de niveau si le format le permet. Ce mécanisme de recherche dans les logs n'est pas un moteur de recherche transversal.

Les logs sont consultables en lecture seule. Les contenus sensibles éventuels doivent être masqués selon les règles de sécurité définies en conception.

### 8.3 Conservation — décision D12

- Historiques métier, transitions, décisions, résultats de contrôles, références de Recipes et métadonnées des exécutions : conservation durable.
- Logs techniques détaillés : durée limitée configurable, puis archivage ou purge selon politique définie.
- Une fiche d'exécution reste consultable après purge de ses logs ; l'interface indique que le détail technique n'est plus disponible.
- La purge des logs ne supprime jamais l'historique métier ni les preuves durables requises.

**À arbitrer en conception :** durée exacte, taille maximale, politique d'archivage, fréquence de purge, sauvegardes et comportement si un journal métier manque ou est corrompu. Aucun chiffre n'a été validé pendant le cadrage.

## 9. Contrôle qualité strict

### 9.1 Référentiel à deux niveaux — décision D13/D15

Le référentiel est composé :
1. d'un **socle commun obligatoire**, défini au niveau Software Factory ;
2. de contrôles additionnels spécifiques à chaque projet.

Un projet ne peut ni supprimer, ni désactiver, ni affaiblir un contrôle du socle commun. Il peut seulement ajouter des contrôles spécifiques et leurs paramètres autorisés.

Le référentiel distingue les contrôles exécutables de façon déterministe (commande, présence/intégrité de fichier, test, analyse, vérification de hash, etc.) et les dimensions nécessitant un jugement humain. Goose ne peut pas s'auto-attribuer un verdict de conformité.

### 9.2 Classification et traitement des échecs — décision D14

Chaque contrôle est classé avant son exécution :
- **corrigeable par le cycle existant** : un échec peut déclencher le parcours E10 `correction → test` si le type d'étape et le graphe effectif le permettent ;
- **intervention humaine requise** : la fonctionnalité est bloquée et attend une décision humaine ;
- **non corrigeable automatiquement** : blocage ;
- **informatif** : consigné, sans effet bloquant.

La classification est une donnée du référentiel ; elle n'est jamais improvisée par Goose après un échec. Aucun compteur de tentatives métier n'est ajouté. Le cycle correction/test E10 reste potentiellement répétable selon ses règles existantes.

### 9.3 Résultats possibles

Chaque contrôle reçoit un état explicite :
- `passed` / réussi ;
- `failed` / échoué ;
- `not_run` / non exécuté ;
- `awaiting_human` / en attente de validation humaine ;
- `not_applicable` / non applicable, seulement si le référentiel l'autorise et que la justification est enregistrée.

Un contrôle obligatoire échoué ou non exécuté interdit la progression. Une validation humaine requise mais absente interdit également la progression. Une absence de preuve ne vaut jamais réussite.

### 9.4 Instantané de contrôle — décision D16

Au lancement de chaque étape, la Factory capture un instantané immuable comprenant :
- version/empreinte du socle commun ;
- contrôles spécifiques projet ;
- paramètres et commandes ;
- caractère obligatoire ;
- classification et traitement des échecs ;
- versions des outils de contrôle, si disponibles ;
- règle de validation humaine applicable.

Les résultats sont attachés à cet instantané. Une modification ultérieure du référentiel ne modifie pas une étape en cours ; les étapes suivantes utilisent leur propre instantané.

### 9.5 Porte de progression

La progression n'est permise que si :
1. tous les contrôles obligatoires déterministes sont réussis ;
2. toutes les preuves exigées sont présentes et valides ;
3. toutes les validations humaines requises sont approuvées ;
4. le routage E10 autorise l'étape suivante.

Tout autre cas suit le traitement défini au référentiel et au workflow E10. Aucune action d'interface ne peut forcer le passage outre ces conditions.

**À préciser avant développement :** le catalogue initial du socle commun, les commandes par langage/projet, les formats de preuve, la définition de `not_applicable`, les contrôles informatifs et les règles exactes de rattachement à chaque étape. Le cadrage fixe la politique, pas encore l'inventaire technique exhaustif.

## 10. Catalogue des Recipes

### 10.1 Consultation — décision D17

Le catalogue utilise le stock global partagé `storage.recipes_root` déjà introduit en E10-D46. Il propose :
- une vue liste avec filtres par bundle, étape, version, statut et date ;
- une fiche détaillée par version publiée ;
- description, objectif, étape(s) concernée(s), entrées, sorties attendues, version, hash, date et statut ;
- historique des versions et des utilisations connues ;
- liens internes vers les exécutions ayant utilisé la version.

La vue liste et la fiche détaillée sont deux présentations du même référentiel. Aucune donnée de Recipe n'est dupliquée dans un registre applicatif autoritaire.

### 10.2 Administration — décision D18

Depuis le catalogue :
- publier une nouvelle version candidate ;
- consulter les résultats des contrôles de publication ;
- valider ou refuser la publication ;
- déclarer une version indisponible pour les nouvelles utilisations ;
- consulter les historiques.

Aucun éditeur de Recipe n'est inclus. La création et la modification du contenu se font hors de l'application selon les procédures de dépôt existantes.

### 10.3 Disponibilité — décision D19

Une version déclarée indisponible est immédiatement exclue de toute nouvelle sélection. Les exécutions déjà lancées continuent avec la référence exacte épinglée. Les exécutions passées restent consultables. La version n'est pas supprimée physiquement. La remise à disposition exige une action explicite.

### 10.4 Publication — décision D20

Processus :
1. dépôt d'une candidate dans le mécanisme de publication ;
2. contrôles automatiques de structure, métadonnées, fichiers obligatoires, versionnement, oracles disponibles et intégrité ;
3. rapport détaillé ;
4. validation ou refus humain explicite ;
5. publication write-once, calcul/confirmation du hash et inscription dans le journal global.

Un contrôle automatique échoué interdit la publication. Un refus humain conserve la candidate non publiée. Une correction produit une nouvelle candidate/version ; aucune version publiée n'est écrasée.

**À préciser en conception :** définition précise des statuts (candidate, en validation, publiée, indisponible, refusée), chemin de dépôt navigateur ou hors navigateur, contrat de métadonnées des Recipes, contrôles applicables aux bundles/Subrecipes et gestion d'une version dont les fichiers ont été retirés ou corrompus.

## 11. Diagnostic technique et réconciliation

### 11.1 Santé technique — décision D21

Le tableau de bord global expose un indicateur de santé. L'onglet Alertes détaille les incidents. Les composants surveillés sont :
- Temporal : disponibilité/connexion et capacité de communication ;
- Goose : disponibilité du binaire et capacité à vérifier sa version ;
- scanner : dernier tick, résultat, erreurs et prochain tick connu ;
- exécutions : runs ouverts, processus associés et situations anormales ;
- filesystem : accès aux racines et cohérence des positions ;
- orchestration : écarts détectables entre état métier et informations Temporal.

Un composant injoignable ou une vérification impossible est `unknown`/indéterminé, jamais `healthy`. La santé technique et l'état métier sont deux dimensions distinctes.

### 11.2 Actions de diagnostic — décision D22

L'opérateur peut demander :
- un scan supplémentaire ;
- une nouvelle vérification de santé ;
- un diagnostic de réconciliation ;
- une vérification des processus et de leur identité.

Ces actions sont idempotentes ou protégées contre les doubles déclenchements. Elles ne déclenchent pas de Recipe.

### 11.3 Scan manuel — décision D23

Le scan manuel ajoute un passage immédiat et indépendant. Il ne modifie ni l'intervalle ni l'échéance du scanner périodique. Il utilise exactement le même pipeline, les mêmes validations et le même circuit d'intentions que le scan périodique. Le résultat est historisé.

### 11.4 Réconciliation contrôlée — décision D24

La réconciliation :
1. compare les sources ;
2. identifie et classe les incohérences ;
3. propose une ou plusieurs corrections avec conséquences et risques ;
4. demande une décision explicite pour chaque correction ;
5. revalide l'état juste avant application ;
6. applique uniquement les opérations encore sûres ;
7. effectue une vérification postérieure.

Aucune réparation automatique. Toute opération susceptible de déplacer un dossier utilisé par une exécution active est refusée ou différée. Si l'identité d'un processus ou l'état d'orchestration est incertain, la correction est bloquée. Les opérations existantes de sécurité E10 (réconciliation d'orphelins, verrouillage, TOCTOU, idempotence) restent obligatoires.

### 11.5 Historique — décision D25

Conserver intégralement :
- diagnostic initial et composants inspectés ;
- observations et incohérences ;
- propositions de correction ;
- décisions humaines, y compris les refus ;
- corrections appliquées ou différées ;
- résultat de vérification postérieure.

L'historique métier est durable. Les logs techniques détaillés suivent E11-D12.

## 12. Configuration centralisée

### 12.1 Écran unique — décision D26

Une page Configuration regroupe les paramètres E11, organisés en sections :
- actualisation de l'interface ;
- conservation et purge des logs techniques ;
- référentiel qualité commun ;
- paramètres de diagnostic ;
- préférences d'affichage.

Les paramètres existants E10 restent gérés selon leur schéma et leurs règles. E11 ne crée pas une seconde configuration contradictoire.

### 12.2 Application — décision D27

Chaque modification est validée, enregistrée et appliquée immédiatement après acceptation. Il n'y a pas de brouillon ni de publication groupée. Les paramètres épinglés au lancement d'une étape restent inchangés pour cette étape.

### 12.3 Historique — décision D28

Historique consultatif seulement : date, paramètre, ancienne valeur, nouvelle valeur, périmètre et résultat. Pas de restauration automatique. Pour revenir à une valeur antérieure, l'opérateur saisit une nouvelle modification qui crée une nouvelle entrée.

### 12.4 Paramètres sensibles — décision D29

Les paramètres ordinaires (actualisation, affichage) suivent le processus standard. Les paramètres sensibles (socle qualité, classification des échecs, règles de traitement, conservation et paramètres de diagnostic/réconciliation) affichent une confirmation détaillée : valeur actuelle, nouvelle valeur, conséquences et risques. La validation humaine ne remplace pas la validation stricte côté serveur.

## 13. Sécurité, recherche, export et ergonomie

### 13.1 Sécurité — décision D30

Conserver le modèle mono-utilisateur local d'E10 :
- aucun compte ni authentification ;
- pas de rôles ;
- écoute locale par défaut ;
- aucune exposition réseau implicite ;
- les routes mutantes restent protégées par les contrôles d'état et de validation côté serveur.

### 13.2 Recherche — décision D31

Aucun moteur de recherche transversal, aucune barre globale et aucun index global. Les filtres locaux d'une liste peuvent être présents pour faciliter la consultation, sans recherche inter-modules.

### 13.3 Export — décision D32

Aucun export de données ou de rapports. Aucune génération de CSV, JSON, PDF ou rapport téléchargeable. Les fichiers internes nécessaires au fonctionnement de la Factory ne sont pas concernés.

### 13.4 Ergonomie — décision D33

Interface moderne et sobre :
- hiérarchie visuelle claire ;
- cartes et indicateurs utiles ;
- tableaux lisibles ;
- couleurs sémantiques cohérentes ;
- navigation constante ;
- pas d'animations décoratives ;
- adaptation aux tailles d'écran prévues par les usages.

## 14. Exigences transverses

### 14.1 Exactitude et fraîcheur

Chaque vue doit exposer son horodatage de fraîcheur. Une lecture partielle est identifiée comme partielle. Aucun état par défaut ne doit masquer une erreur de source.

### 14.2 Idempotence et concurrence

Toute commande mutante est protégée contre double clic, relecture, retry réseau et concurrence avec une transition Temporal ou un déplacement filesystem. Le serveur vérifie l'état au moment de l'action.

### 14.3 Auditabilité

Toute action de l'opérateur, publication de Recipe, changement de configuration, décision qualité et correction de réconciliation produit une trace durable dans les journaux prévus. Les journaux sont append-only ; aucune identité d'acteur n'est ajoutée.

### 14.4 Sécurité filesystem

Les contrôles E10 sont maintenus : confinement aux racines autorisées, refus des liens symboliques, écritures atomiques, validation stricte des chemins, verrouillage, protection TOCTOU et aucune suppression automatique d'éléments inconnus.

### 14.5 Dégradation

Si une source n'est pas disponible, la vue doit distinguer :
- dernière donnée valide ;
- date de cette donnée ;
- source actuellement indisponible ;
- conséquence sur les actions possibles.

Aucune commande ne peut être exécutée sur la seule base d'un instantané périmé.

## 15. Lots fonctionnels proposés

| Lot | Fonctionnalité | Résultat principal |
|---|---|---|
| E11-F01 | Tableau de bord global | Vision consolidée et détaillée de tous les projets |
| E11-F02 | Détail projet et navigation | Quatre onglets et distribution des positions |
| E11-F03 | Actions opérationnelles et alertes | Commandes depuis l'interface et historique des alertes |
| E11-F04 | Observabilité des exécutions | Fiche de run, synthèse et logs détaillés |
| E11-F05 | Référentiel qualité strict | Contrôles communs/projet, instantanés et blocages |
| E11-F06 | Catalogue des Recipes | Liste, fiches, publication et indisponibilité |
| E11-F07 | Diagnostic et réconciliation | Santé technique, scan manuel et corrections approuvées |
| E11-F08 | Configuration centralisée | Paramètres, application immédiate et historique |

Les dépendances et l'ordre de réalisation sont décrits dans `05_integration/plan_developpement.md`. Les lots ne sont pas des tâches de développement atomiques ; ils devront être subdivisés en tâches plus petites après validation de la conception technique.

## 16. Critères d'acceptation globaux

E11 est fonctionnellement acceptable lorsque :

1. La page d'accueil présente tous les projets sans modifier leur état.
2. Chaque projet expose ses compteurs par position et sa barre de distribution.
3. `blocked`, `completed`, `cancelled` sont distincts et exclus de la barre opérationnelle.
4. La page projet présente les quatre onglets convenus.
5. Actualisation automatique globale et actualisation manuelle fonctionnent sans déclencher d'action métier.
6. Les données périmées ou partielles sont explicitement signalées.
7. Les actions métier sont revalidées côté serveur et journalisées.
8. Les dialogues sensibles présentent les conséquences et ne valident rien par défaut.
9. Les alertes actives et résolues sont consultables.
10. Une fiche de run expose le contexte épinglé et la référence exacte de Recipe.
11. La synthèse des logs et l'accès aux logs disponibles fonctionnent en lecture seule.
12. La purge des logs techniques ne supprime pas l'historique métier.
13. Un contrôle obligatoire échoué ou non exécuté bloque le passage.
14. Une validation humaine requise non obtenue bloque le passage.
15. Les instantanés de contrôle restent inchangés pendant l'étape.
16. Le projet ne peut pas désactiver le socle commun.
17. Le catalogue offre une liste et des fiches détaillées.
18. Une publication échoue si un contrôle automatique échoue ou si la validation humaine manque.
19. Une version publiée ne peut pas être écrasée.
20. Une Recipe indisponible n'est pas proposée pour les nouveaux lancements, mais reste traçable.
21. Les composants techniques en erreur ou injoignables sont signalés comme inconnus/indisponibles, jamais sains.
22. Le scan manuel ne décale pas la planification périodique.
23. La réconciliation ne modifie rien sans approbation et revalidation.
24. Une réconciliation ne déplace jamais une fonctionnalité engagée dans une exécution active.
25. L'historique de diagnostic conserve les propositions, décisions et résultats.
26. Les paramètres E11 sont centralisés, validés et appliqués immédiatement.
27. L'historique de configuration est consultatif et non restaurable.
28. Les paramètres sensibles demandent une confirmation détaillée.
29. Il n'existe ni authentification, ni recherche transversale, ni export.
30. Les tests de non-régression E10 restent verts.

## 17. Points à arbitrer avant le développement

Ces éléments ne sont pas encore des décisions validées :
- valeur initiale et bornes de l'intervalle d'actualisation UI (10 s proposé, non confirmé) ;
- durées, taille et mécanisme de conservation/archivage des logs techniques ;
- inventaire exact du socle qualité commun par étape ;
- format des preuves et règles d'applicabilité ;
- taxonomie, déduplication et résolution des alertes ;
- statuts et workflow exacts d'une candidate Recipe ;
- commandes et sources utilisées pour les contrôles de santé ;
- matrice exacte des incohérences et actions proposées par la réconciliation ;
- schéma des nouveaux événements et emplacements de stockage ;
- politique de pagination et de volume des vues ;
- stratégie d'actualisation et de cohérence des sources sans base de données ;
- critères d'accessibilité et navigateurs supportés.

Le modèle de développement ne doit pas trancher ces points silencieusement. Il doit les présenter comme questions d'arbitrage, avec options et conséquences, ou proposer une décision technique explicitement réversible si le propriétaire l'autorise.

## 18. Référence et statut

Ce document est un **cadrage fonctionnel E11 v0.1**, consolidé à partir des 33 choix de l'utilisateur et de l'archive E10 fournie. Il ne constitue pas encore une conception technique détaillée ni une autorisation d'implémenter des changements de code.

La prochaine étape recommandée est la validation du présent cadrage, puis la conception technique additive E11, puis la mission de développement par lots.


---

# 18. E11-F09 — Memory Models propres à chaque projet

## 18.1 Objectif

Chaque projet dispose de deux Memory Models indépendants, construits à partir de corpus distincts :
- **Conception Memory Model** : connaissances fonctionnelles et de conception faisant autorité pour ce qui est attendu et décidé.
- **Development Memory Model** : connaissances relatives à l'implémentation réelle, à sa qualité et à son historique technique.

Les Memory Models sont des composants de connaissance spécialisés associés au projet. Ils ne remplacent jamais les documents, le code, les tests ou les historiques qui constituent les sources de vérité.

## 18.2 Principes d'architecture décidés

1. Une paire de Memory Models est créée par projet ; aucune mémoire inter-projets ni mémoire globale partagée n'est incluse dans ce périmètre initial.
2. Les deux mémoires sont indépendantes, avec corpus, versions, empreintes et cycles de publication distincts.
3. Les modèles exécutifs d'un projet interrogent les mémoires de ce projet selon les droits et besoins de leur tâche.
4. Le service de réconciliation peut interroger les deux mémoires, mais ne modifie directement ni l'une ni l'autre.
5. Les documents originaux et l'état du code restent les sources de vérité ; la mémoire est une représentation dérivée et vérifiable.
6. Toute connaissance retournée doit, lorsque cela est possible, être traçable vers ses documents ou artefacts sources.
7. Une mémoire indisponible, invalide ou obsolète doit être signalée explicitement. Aucun recours silencieux à une version périmée n'est autorisé.
8. Les versions des deux mémoires utilisées par chaque exécution sont enregistrées et restent figées pendant cette exécution.

## 18.3 Corpus de conception

Le corpus de conception inclut, selon leur applicabilité :
- cahier des charges et expression des besoins ;
- spécifications fonctionnelles et exigences ;
- décisions, registre de décisions et ADR ;
- architecture et conception technique ;
- contrats API, schémas et modèles de données ;
- critères d'acceptation et référentiels qualité ;
- documentation de conception validée.

Les journaux d'exécution, fichiers temporaires, artefacts de build et anciennes versions documentaires ne font pas partie du corpus actif par défaut. Les anciennes versions restent consultables dans l'historique documentaire et peuvent être utilisées pour des analyses historiques explicitement demandées.

## 18.4 Corpus de développement

Le corpus de développement comprend :
- code source et organisation des modules ;
- dépendances et fichiers de configuration applicables ;
- documentation technique décrivant l'implémentation ;
- résultats de tests et contrôles qualité ;
- anomalies, diagnostics et corrections ;
- historique technique utile à la compréhension des évolutions.

Les connaissances doivent distinguer explicitement :
- l'état courant du code ;
- le dernier état qualité observé, avec commit/révision, configuration, environnement et date ;
- l'historique des anomalies et corrections.

Un résultat de test ancien ne constitue jamais une preuve de validation de l'état courant. Une anomalie corrigée doit être représentée comme historique/corrigée et non comme défaut actuellement ouvert. Les secrets, jetons, clés, données personnelles non nécessaires et fichiers temporaires sont exclus du corpus.

## 18.5 Reconstruction contrôlée et instantané immuable

Toute évolution du corpus déclenche une demande de reconstruction, sans modifier immédiatement la mémoire active.

Le cycle obligatoire est :
1. détection et qualification des changements ;
2. création d'un instantané immuable du corpus candidat ;
3. calcul des empreintes et enregistrement du manifeste des sources ;
4. préparation/construction du Memory Model candidat ;
5. évaluation automatisée sur un jeu de questions de référence et contrôles de cohérence ;
6. présentation des résultats à un opérateur ;
7. approbation ou refus humain explicite ;
8. publication atomique de la candidate approuvée ;
9. conservation de la version précédente et de la trace de décision.

Si le corpus change après la création de l'instantané, la candidate en cours reste strictement liée à son instantané initial. Les changements ultérieurs sont enregistrés pour une candidate suivante ; ils ne sont jamais injectés en cours de construction.

Un refus ou un échec d'évaluation ne modifie pas la mémoire active. La candidate et ses résultats restent consultables selon la politique de conservation.

## 18.6 Versions et exécutions

Chaque version publiée identifie au minimum :
- projet et type de mémoire ;
- identifiant de version ;
- modèle de base et paramètres pertinents ;
- manifeste et empreintes du corpus ;
- version du pipeline de préparation/entraînement ;
- résultats d'évaluation ;
- approbateur et horodatage de publication.

Au démarrage d'une exécution, les versions exactes des deux mémoires disponibles et applicables sont épinglées dans le contexte d'exécution. Une publication ultérieure ne modifie pas le contexte d'une exécution déjà démarrée.

## 18.7 Réconciliation conception / développement

Un service de réconciliation interroge séparément les deux Memory Models et produit un rapport d'écarts, par exemple :
- exigence ou fonctionnalité spécifiée mais non retrouvée dans l'implémentation ;
- comportement implémenté sans exigence ou décision correspondante ;
- divergence entre contrat API spécifié et contrat observé ;
- décision d'architecture non reflétée dans l'implémentation ;
- critère d'acceptation insuffisamment couvert par les tests.

Le rapport indique les sources, les versions de mémoire, le niveau de confiance et les éléments nécessitant une vérification humaine. La réconciliation ne modifie ni les documents de conception, ni le code, ni les Memory Models. Les écarts confirmés sont traités par les workflows normaux de la Factory.

## 18.8 Affectation aux tâches

| Type de tâche | Conception Memory Model | Development Memory Model |
|---|---:|---:|
| Analyse | Obligatoire | Selon besoin, si une base de code existe |
| Spécification | Obligatoire | Selon besoin pour analyser l'existant |
| Architecture | Obligatoire | Selon besoin pour l'état existant |
| Développement | Obligatoire | Obligatoire |
| Test | Obligatoire | Obligatoire |
| Correction | Obligatoire | Obligatoire |
| Livraison | Obligatoire | Obligatoire |

La Recipe déclare les types de mémoire requis. La Software Factory injecte les références exactes et immuables des versions sélectionnées. Une Recipe ne peut pas sélectionner librement une mémoire d'un autre projet.

## 18.9 Faisabilité de la technologie Memory as a Model

La notion « Memory as a Model » est retenue comme orientation d'architecture : une mémoire paramétrique spécialisée, entraînée ou adaptée sur le corpus du projet, et interrogée par le modèle exécutif.

Elle ne doit pas être assimilée automatiquement à une simple recherche vectorielle/RAG. La méthode exacte, le modèle de base, le pipeline d'entraînement, les formats, l'infrastructure GPU, les coûts, les limites de capacité, les métriques et les mécanismes de preuve restent à valider par un prototype technique avant de figer les contrats d'implémentation.

Le prototype devra comparer la mémoire spécialisée à une baseline documentaire/RAG sur un jeu de questions de référence, notamment fidélité, couverture, robustesse aux contradictions, traçabilité, latence, coût de construction et coût d'inférence. Aucun gain de performance n'est présumé avant mesure.

## 18.10 Critères d'acceptation fonctionnels

- Deux mémoires distinctes sont gérées par projet, avec isolation stricte entre projets.
- Les corpus conception et développement sont identifiés, inspectables et versionnés indépendamment.
- Une candidate est liée à un instantané immuable et à des empreintes de sources.
- Un changement postérieur à l'instantané ne modifie pas la candidate en cours.
- L'évaluation et la validation humaine sont obligatoires avant publication.
- Un refus ou un échec laisse la mémoire active inchangée.
- Une exécution conserve les versions de mémoire épinglées à son démarrage.
- Les résultats de tests sont contextualisés et ne sont pas présentés comme actuels sans correspondance avec l'état courant.
- La réconciliation produit un rapport traçable sans modifier les sources ni les mémoires.
- Les accès inter-projets sont refusés et testés.
- Les indisponibilités et obsolescences sont visibles et ne sont jamais converties en réponses vides ou en état sain.

## 18.11 Dépendances et points à arbitrer en conception technique

Avant implémentation, la conception technique doit définir : le format de corpus et de manifeste ; les règles d'inclusion/exclusion ; les identifiants de versions ; la stratégie de stockage des modèles ; les interfaces de consultation ; l'authentification interne des appels ; le mécanisme de publication atomique ; la politique de conservation ; la taxonomie des évaluations ; le traitement des secrets ; les limites de taille ; les ressources de calcul ; les seuils de qualité ; les procédures de rollback ; les exigences de reproductibilité et de sécurité.

Le lot E11-F09 ne doit pas introduire de base de données métier en contradiction avec les décisions E10. Le stockage des artefacts de modèles et des manifestes doit être conçu en cohérence avec la source de vérité filesystem et les besoins d'intégrité.

