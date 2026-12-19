# Cahier de cadrage fonctionnel
## Software Factory V2 — E10
**Version :** 0.3  
**Date :** 19 décembre 2026  
**Statut :** Cadrage fonctionnel — décisions consolidées

**Révisions :**

- **0.3** (2026-12-19) — §7.4 : suppression de l'état `done` — le déplacement vers `completed` constitue la livraison, aucun état persistant supplémentaire ; ordre inversé (déplacement puis clôture du workflow) ; §12 : entrée « Livraisons » ajoutée (décision D17, ADR-017).
- **0.2** (2026-12-19) — §3.5 : retrait du champ « auteur » du journal des modifications ; la Software Factory V2 ne comporte pas d'authentification et n'enregistre aucune identité d'acteur (décision D16, ADR-016).
- **0.1** (2026-12-19) — version initiale, décisions consolidées.

---

# 1. Objet du document

Ce document définit le fonctionnement cible de la Software Factory V2.

La Software Factory est un orchestrateur intelligent de développement logiciel permettant de gérer le cycle de vie de fonctionnalités à travers un workflow matérialisé par des dossiers dans le filesystem.

Elle s'appuie sur trois composants principaux :

- **Software Factory** : gestion des règles métier, des fonctionnalités, des configurations et des transitions.
- **Temporal** : orchestration durable des exécutions, des transitions et des reprises.
- **Goose AI** : exécution des tâches au moyen de Recipes et de Subrecipes.

Le filesystem constitue la source de vérité de la position des fonctionnalités dans le workflow.

# 2. Principes fondamentaux

Les principes suivants doivent être respectés :

1. Le filesystem est la source de vérité de la position d'une fonctionnalité.
2. Chaque fonctionnalité est représentée par un dossier unique.
3. Le nom du dossier constitue l'identifiant de la fonctionnalité.
4. Une fonctionnalité ne peut pas être renommée.
5. Les dossiers sont déplacés entre les étapes du workflow par la Software Factory.
6. Goose ne réalise jamais directement les déplacements de dossiers.
7. Temporal orchestre les exécutions et les transitions.
8. Une seule fonctionnalité est traitée à la fois par projet.
9. Il n'existe aucune dépendance entre fonctionnalités.
10. Les tâches Software Factory sont plates : les Subrecipes restent internes à Goose.
11. Les Recipes sont sélectionnées par la Software Factory et référencées par des versions explicites et immuables.
12. Les journaux d'exécution sont conservés sans suppression automatique.
13. Aucune base de données applicative n'est introduite. Le filesystem reste la source de vérité métier. Temporal conserve sa propre persistance technique.

# 3. Organisation du workflow

## 3.1. Les neuf étapes standard

Le workflow standard comporte neuf répertoires :

| Ordre | Répertoire | Description |
|---:|---|---|
| 1 | `backlog` | Fonctionnalités en préparation |
| 2 | `ready` | Fonctionnalités prêtes à être traitées |
| 3 | `analysis` | Analyse du besoin et de l'existant |
| 4 | `specifications` | Production des spécifications |
| 5 | `architecture` | Définition de l'architecture |
| 6 | `development` | Réalisation de la fonctionnalité |
| 7 | `test` | Vérification de la fonctionnalité |
| 8 | `correction` | Correction des anomalies |
| 9 | `delivery` | Préparation et validation de la livraison |

Un répertoire supplémentaire `completed` accueille les fonctionnalités dont la livraison a été approuvée.

## 3.2. Parcours nominal

Le parcours standard est :

`backlog → ready → analysis → specifications → architecture → development → test → delivery → completed`

L'entrée dans `ready` est une décision explicite de l'utilisateur.

Le passage dans `completed` nécessite obligatoirement une approbation humaine de la livraison.

## 3.3. Boucle de correction

L'étape `test` comporte une branche conditionnelle :

- Si aucune correction n'est nécessaire, la fonctionnalité passe à `delivery`.
- Si une correction est nécessaire, elle passe à `correction`.
- Après correction, elle retourne obligatoirement à `test`.
- Le cycle se répète jusqu'à ce qu'aucune correction ne soit nécessaire.

Une correction ne peut jamais conduire directement à `delivery`.

## 3.4. Workflow configurable

Le workflow est constitué d'un catalogue fixe de neuf étapes standard.

Aucune étape personnalisée ne peut être ajoutée par un projet.

Les paramètres configurables sont :

- Activation ou désactivation des étapes.
- Ordre des étapes.
- Recipe associée à chaque étape.
- Critères de validation.
- Mode de validation.
- Règles de reprise.

Une étape désactivée est automatiquement sautée.

La configuration globale constitue la référence par défaut. Chaque projet peut surcharger individuellement certaines propriétés.

Les surcharges sont dynamiques : une propriété non surchargée hérite automatiquement de la configuration globale.

## 3.5. Modifications du workflow

Les modifications de configuration s'appliquent immédiatement aux projets concernés.

Les règles sont les suivantes :

- Les fonctionnalités en attente sont concernées.
- Les fonctionnalités déjà engagées sont concernées.
- Une étape désactivée doit être abandonnée immédiatement.
- Une étape réactivée doit être réintégrée dans les parcours concernés, y compris si elle avait déjà été dépassée.
- Une modification d'ordre peut provoquer un retour vers une étape antérieure.
- Les livrables d'une nouvelle exécution remplacent les précédents.

Une Recipe Goose déjà en cours termine néanmoins son exécution normalement avant l'application opérationnelle de la nouvelle configuration.

En cas de plusieurs modifications successives pendant une exécution, seule la dernière configuration effective est appliquée à la fin de la Recipe.

La configuration actuelle est conservée. Les anciennes configurations ne sont pas maintenues comme versions restaurables.

Un journal des modifications doit conserver au minimum :

- La date.
- La nature de la modification.

Comme en V1, la Software Factory ne comporte pas d'authentification et n'enregistre aucune identité d'acteur. Les décisions humaines (approbations, refus, autorisations de reprise) restent tracées comme événements, sans identification de leur origine.

# 4. Gestion des fonctionnalités

## 4.1. Création

Une fonctionnalité est créée par dépôt manuel d'un dossier dans `backlog` ou par création depuis l'interface Software Factory.

La présence du dossier suffit pour identifier une fonctionnalité.

Aucun fichier descriptif n'est obligatoire dans `backlog`.

Le nom du dossier constitue son identifiant et doit être unique au sein du projet.

Le renommage est interdit.

## 4.2. Passage à ready

Le passage de `backlog` à `ready` est une décision manuelle de l'utilisateur.

Avant d'admettre une fonctionnalité dans `ready`, Software Factory vérifie la présence de :

- Une description.
- Des critères d'acceptation.

Ces informations sont conservées dans le dossier de la fonctionnalité.

Un dépôt direct dans `ready` est autorisé, mais doit respecter les mêmes contrôles.

Les informations restent modifiables tant que l'analyse n'a pas commencé.

## 4.3. Gel des exigences

Dès l'entrée dans `analysis` :

- La description est figée.
- Les critères d'acceptation sont figés.
- Les exigences deviennent la référence pour l'ensemble du workflow.
- Aucune modification de ces informations n'est autorisée pendant le traitement.

Si le besoin évolue après ce point, une nouvelle fonctionnalité doit être créée dans `backlog`.

## 4.4. Fonctionnalités terminées

Une fonctionnalité terminée ne peut pas être réouverte.

Toute évolution d'une fonctionnalité présente dans `completed` doit faire l'objet d'une nouvelle fonctionnalité dans `backlog`.

Le dossier précédent reste intact dans `completed`.

# 5. Exécution des fonctionnalités

## 5.1. Séquentialité

Une seule fonctionnalité peut être traitée simultanément dans un projet.

Plusieurs fonctionnalités peuvent être présentes dans `backlog` et `ready`.

Lorsqu'une fonctionnalité termine son parcours et rejoint `completed`, la suivante peut démarrer.

## 5.2. Ordonnancement

Les fonctionnalités prêtes sont sélectionnées selon l'ordre alphabétique du nom de leur dossier.

Aucune priorité numérique ni dépendance entre fonctionnalités n'est prévue.

## 5.3. Blocage global du projet

Lorsqu'une fonctionnalité passe à `blocked` :

- Son exécution est suspendue.
- Le projet entier cesse de traiter de nouvelles fonctionnalités.
- Les autres fonctionnalités restent en attente.
- L'utilisateur doit intervenir depuis l'interface.
- La reprise de la fonctionnalité bloquée est explicitement autorisée par l'utilisateur.

Une fois la fonctionnalité débloquée et son parcours terminé, le traitement des fonctionnalités suivantes peut reprendre.

# 6. Gestion des Recipes Goose

## 6.1. Sélection

La Software Factory sélectionne la Recipe adaptée à l'étape et au type de travail.

Goose exécute la référence exacte fournie.

La sélection des Recipes n'est pas laissée à la décision autonome de Goose.

## 6.2. Versionnement

Les Recipes sont versionnées explicitement et immuables.

Une tâche conserve la référence exacte de la Recipe utilisée.

Une nouvelle version ne modifie pas rétroactivement les références déjà établies.

Les Subrecipes sont gérées en interne par Goose et ne constituent pas des tâches Software Factory.

Le versionnement du graphe complet des Subrecipes reste à préciser.

# 7. Validation des résultats

## 7.1. Critères

Les critères de validation sont définis par Software Factory pour chacun des types de tâches.

Le catalogue initial comporte :

- `analysis`
- `specification`
- `architecture`
- `development`
- `test`
- `correction`
- `delivery`

Les Recipes exécutent le travail, mais ne peuvent pas modifier les critères de validation métier.

## 7.2. Modes de validation

La validation est hybride :

- Automatique lorsque les critères sont vérifiables par des contrôles déterministes.
- Humaine lorsque le résultat nécessite une appréciation ou une décision.
- Mixte lorsque les contrôles automatiques précèdent l'approbation humaine.

## 7.3. Approbation humaine

Lorsqu'une approbation humaine est requise, elle porte sur le résultat global de la tâche.

L'utilisateur peut approuver ou refuser.

En cas d'approbation, le workflow poursuit son parcours.

En cas de refus :

- La fonctionnalité passe à `blocked`.
- Le motif du refus est enregistré.
- Les observations de l'utilisateur sont conservées.
- Aucune reprise automatique n'est autorisée.

La reprise nécessite une autorisation explicite depuis l'interface Software Factory.

## 7.4. Livraison

La validation finale de `delivery` est obligatoirement humaine.

Après approbation :

1. Le dossier est déplacé vers `completed`. Ce déplacement constitue la livraison : la position du dossier est l'état métier de la fonctionnalité (§9.2). Aucun état persistant supplémentaire n'est créé.
2. Le workflow Temporal associé est clôturé, après que le déplacement a réussi.
3. La fonctionnalité suivante peut être sélectionnée.

L'approbation humaine, le déplacement et la clôture sont tracés dans les journaux (§12).

# 8. Gestion des erreurs et des reprises

## 8.1. Distinction des erreurs

Deux catégories d'erreurs sont distinguées.

**Échecs fonctionnels :**

- Résultat Goose non conforme.
- Critères d'acceptation non satisfaits.
- Validation métier échouée.

Ils sont traités selon les règles de reprise du workflow.

**Erreurs techniques :**

- Indisponibilité réseau.
- Interruption de processus.
- Indisponibilité temporaire de service.
- Incident d'infrastructure.

Elles sont gérées par Temporal et ses mécanismes techniques de retry.

## 8.2. Reprise fonctionnelle

La stratégie de reprise dépend de la position de la fonctionnalité dans le workflow.

Il n'existe pas de compteur métier de tentatives.

Lorsqu'une intervention humaine est nécessaire, la fonctionnalité passe à `blocked`.

La reprise est uniquement autorisée depuis l'interface.

Le dossier reste à sa position dans le workflow jusqu'à ce que la reprise soit autorisée.

## 8.3. Livrables

Lors d'une reprise :

- Les nouveaux livrables remplacent les précédents.
- Les livrables précédents ne sont pas conservés comme versions actives.
- Les journaux d'exécution restent conservés.

# 9. Architecture filesystem

## 9.1. Structure proposée

```text
projects/
└── mon-projet/
    ├── backlog/
    ├── ready/
    ├── analysis/
    ├── specifications/
    ├── architecture/
    ├── development/
    ├── test/
    ├── correction/
    ├── delivery/
    ├── completed/
    ├── project.yaml
    └── .orchestrator/
```

Chaque fonctionnalité est représentée par un dossier unique.

Exemple :

```text
development/
└── authentication-system/
    ├── feature.yaml
    ├── README.md
    ├── requirements/
    ├── specifications/
    ├── architecture/
    ├── src/
    ├── tests/
    └── logs/
```

Le fichier `feature.yaml` contient les informations structurées de la fonctionnalité, notamment :

- Identifiant, correspondant au nom du dossier.
- Description.
- Critères d'acceptation.
- Métadonnées de suivi.
- Références des Recipes.
- Informations nécessaires à l'orchestration.

La structure exacte et les champs obligatoires restent à spécifier.

## 9.2. Source de vérité

La position physique du dossier détermine la position métier de la fonctionnalité.

Les métadonnées ne peuvent pas contredire cette position.

Temporal conserve l'état d'orchestration, mais ne constitue pas la source de vérité de la position physique.

La Software Factory doit garantir la cohérence entre les dossiers, les métadonnées et les exécutions Temporal.

## 9.3. Déplacements

Les déplacements sont exclusivement réalisés par Software Factory.

Ils doivent être contrôlés, atomiques autant que possible et traçables.

Goose ne peut pas déplacer les dossiers.

Un déplacement manuel ne constitue jamais une autorisation de transition ou de reprise.

# 10. Scanner périodique

Software Factory dispose d'un scanner périodique.

Le scanner :

- Parcourt les répertoires du workflow.
- Détecte les nouveaux dossiers.
- Détecte les changements de position.
- Identifie les dossiers manquants ou incohérents.
- Vérifie les conditions d'admission.
- Déclenche les traitements nécessaires.

Aucun filesystem watcher n'est prévu.

L'intervalle de scan est configurable. Sa valeur initiale reste à définir.

Le scanner doit être idempotent et empêcher le lancement multiple d'une même fonctionnalité.

# 11. Intégrité du filesystem

## 11.1. Déplacements accidentels

Lorsqu'un dossier connu est déplacé manuellement, Software Factory doit identifier son emplacement attendu et le remettre automatiquement en place.

Cette correction doit être tracée.

Un dossier inconnu ou dont l'identité ne peut pas être établie ne doit pas être déplacé arbitrairement.

## 11.2. Suppression accidentelle

Lorsqu'un dossier est supprimé accidentellement, Software Factory doit tenter de le reconstruire automatiquement.

Elle restaure les informations et livrables encore disponibles.

La reconstruction ne peut pas garantir la récupération des fichiers qui ne disposent d'aucune autre copie.

Le mécanisme de suivi technique indépendant nécessaire à cette reconstruction reste à définir.

## 11.3. Sécurité

Les protections déjà établies pour la V1 restent applicables :

- Confinement des chemins.
- Protection contre les traversées de répertoires.
- Contrôle des liens symboliques.
- Écritures sécurisées.
- Gestion des accès concurrents.
- Protection contre les états partiellement écrits.

# 12. Conservation des journaux

Les journaux Goose et Temporal sont conservés sans suppression automatique.

Ils comprennent notamment :

- Démarrage et fin des exécutions.
- Résultats des Recipes.
- Erreurs techniques et fonctionnelles.
- Résultats des validations.
- Livraisons.
- Décisions humaines.
- Refus et motifs.
- Reprises.
- Transitions.
- Déplacements de dossiers.
- Modifications de configuration.

La conservation des journaux doit rester indépendante du remplacement des livrables.

# 13. Répartition des responsabilités

| Composant | Responsabilités |
|---|---|
| Software Factory | Règles métier, configuration, scanner, sélection des Recipes, contrôles et déplacements |
| Temporal | Orchestration durable, activités, reprises, gestion technique des erreurs |
| Goose AI | Exécution des Recipes et Subrecipes |
| Filesystem | Source de vérité de la position et stockage des données métier |
| Interface utilisateur | Gestion des fonctionnalités, approbations et autorisations de reprise |

Les opérations Git restent exclusivement réalisées par des activités Temporal prédéfinies. Goose ne reçoit pas la responsabilité de piloter directement les opérations Git.

# 14. Points restant à spécifier

Les décisions fonctionnelles principales sont consolidées, mais les sujets suivants nécessitent encore une spécification détaillée avant le développement.

1. Définition précise des transitions autorisées entre les neuf étapes.
2. Représentation du cas où une étape est désactivée alors que le dossier se trouve déjà dans cette étape.
3. Politique de reprise exacte pour chaque position du workflow.
4. Gestion de l'annulation d'une fonctionnalité.
5. Structure complète de `feature.yaml`.
6. Définition du mécanisme indépendant de reconstruction des dossiers supprimés.
7. Stratégie de synchronisation entre le scanner et Temporal.
8. Gestion des interruptions et de la terminaison des processus Goose.
9. Gestion des modifications de configuration pendant une exécution et prévention des courses concurrentes.
10. Versionnement des Subrecipes et reproductibilité des exécutions.
11. Définition précise des critères de validation par type de tâche.
12. Valeur initiale et contraintes de l'intervalle de scan.
13. Gestion des dossiers partiellement déposés dans `ready`.
14. Traitement des collisions de noms et des noms de dossiers invalides.

# 15. Critères généraux d'acceptation

La V2 devra notamment démontrer que :

- Une fonctionnalité peut être créée dans `backlog` par dépôt de dossier.
- L'admission dans `ready` exige description et critères d'acceptation.
- Une seule fonctionnalité est exécutée simultanément par projet.
- L'ordre de sélection est alphabétique.
- Le workflow respecte les étapes activées et leur ordre configuré.
- Une étape désactivée est sautée.
- Une modification de configuration est prise en compte après la fin de la Recipe en cours.
- Les corrections entraînent un retour obligatoire dans `test`.
- Une fonctionnalité ne rejoint `completed` qu'après approbation humaine de la livraison.
- Un refus humain provoque un blocage.
- Un blocage suspend le traitement des autres fonctionnalités du projet.
- Une reprise exige une autorisation depuis l'interface.
- Les déplacements physiques sont contrôlés par Software Factory.
- La position physique reste la référence métier.
- Les erreurs techniques et fonctionnelles sont traitées séparément.
- Les journaux sont conservés sans suppression automatique.
- Les versions exactes des Recipes sont respectées.

# 16. Conclusion

La Software Factory V2 repose sur un workflow piloté par le filesystem, orchestré par Temporal et exécuté par Goose.

Le dossier d'une fonctionnalité progresse physiquement à travers les étapes du workflow. La configuration globale et ses surcharges par projet permettent d'adapter le parcours sans introduire d'étapes personnalisées.

L'exécution reste séquentielle par projet, les validations humaines sont intégrées au cycle de vie et les incidents sont gérés selon leur nature.

Ce document constitue la base fonctionnelle de référence pour la prochaine phase : la conception technique détaillée de la Software Factory V2.
