# Cahier de cadrage --- Software Factory V1

## Gestion des projets uniquement

**Version :** 0.1\
**Date :** 18 décembre 2026\
**Statut :** Proposition de cadrage à valider\
**Langue :** Français\
**Usage prévu :** Document de référence à fournir à une IA locale pour
analyser, concevoir et implémenter la première version.

> **Note de lecture post-amendements (2026-12-20).** Ce document demeure la
> référence historique du cadrage V1, mais plusieurs de ses propositions ont
> depuis été actées, tranchées ou amendées par le registre des décisions
> ([`DECISIONS.md`](../DECISIONS.md)) et les ADR ([`docs/adr/`](../docs/adr/)) :
> **D3** (frontend HTMX/Jinja2, remplaçant le React/TypeScript envisagé aux §8,
> §11 et §15.2), **D1** (`archived` terminal, sans restauration — §4), **D2**
> (stockage plat `projects/<id>/`, recommandation adoptée du §6.1), **D4**
> (Temporal absent du code V1 — §9, §10), **D5** (aucune authentification —
> §12), **D6** (identifiant fourni par le client — §5.2), **D7** (entrées
> strictes `extra="forbid"`), **D8** (`/archive` façade de `/status`), **D9**
> (métadonnées contrôlées et bornées — §5.2). En cas de divergence, le registre
> et les ADR font foi. Le corps est laissé tel quel : le document est gelé en
> l'état où il a été reçu, conformément à sa vocation de référence fournie à
> l'implémentation.

------------------------------------------------------------------------

## 1. Objectif du document

Ce document décrit le périmètre fonctionnel et technique d'une première
version très simple de la Software Factory.

La V1 est limitée à la **gestion des projets**. Elle doit fournir un
socle propre, testable et extensible, sans implémenter dès maintenant
l'ensemble de l'usine logicielle.

Le document constitue une base de travail pour une IA locale. L'IA doit
respecter les décisions actées, signaler les ambiguïtés et ne pas
inventer de fonctionnalités ou de décisions non validées.

## 2. Vision et principes

La Software Factory sera développée progressivement. La première version
doit permettre de créer, consulter, modifier, activer, bloquer et
archiver des projets.

Principes structurants :

1.  **Simplicité :** ne développer que ce qui est nécessaire à la
    gestion des projets.
2.  **Filesystem comme source de vérité métier :** les données des
    projets sont stockées dans des fichiers et répertoires.
3.  **Pas de base de données métier :** aucune base relationnelle ou
    NoSQL applicative pour les données projet dans cette V1.
4.  **Python comme langage principal et unique côté backend V1.**
5.  **Architecture modulaire :** éviter le monolithe indifférencié, sans
    créer prématurément des microservices.
6.  **Évolutivité :** préserver la possibilité d'ajouter plus tard les
    tâches, les dépendances, Goose, les validations, les tests, le
    packaging et les releases.
7.  **Pas d'automatisation de développement dans cette V1 :** aucun
    agent Goose ni exécution de code de projet.
8.  **Pas de stockage objet :** stockage local sur filesystem
    uniquement.

## 3. Périmètre fonctionnel

### 3.1 Fonctionnalités incluses

-   Créer un projet.
-   Lister les projets.
-   Consulter le détail d'un projet.
-   Modifier les informations générales d'un projet.
-   Changer son statut.
-   Archiver un projet.
-   Valider les données et l'intégrité des répertoires.
-   Conserver un historique simple des opérations importantes.

### 3.2 Fonctionnalités exclues

Ne pas implémenter dans la V1 :

-   Gestion des tâches ou Work Items.
-   Gestion des dépendances entre tâches.
-   Exécution parallèle ou ordonnancement de tâches.
-   Agent IA Goose.
-   Exécution de code, build ou tests de projets.
-   Git automatisé (commit, push, merge, tag).
-   Analyse des risques.
-   Revue de code et audit qualité.
-   Packaging, livraison et déploiement.
-   Gestion avancée des utilisateurs et des rôles.
-   Notifications.
-   Stockage objet MinIO/S3.
-   Base de données métier.
-   Architecture microservices.

## 4. Cycle de vie d'un projet

Quatre statuts sont proposés :

  Valeur technique   Libellé     Signification
  ------------------ ----------- ------------------------------------------
  `draft`            Brouillon   Projet créé, pas encore démarré.
  `active`           Actif       Projet en cours.
  `blocked`          Bloqué      Projet temporairement empêché d'avancer.
  `archived`         Archivé     Projet clôturé ou abandonné, conservé.

Transitions proposées :

-   `draft` → `active`
-   `draft` → `archived`
-   `active` → `blocked`
-   `active` → `archived`
-   `blocked` → `active`
-   `blocked` → `archived`
-   `archived` → `draft` uniquement si une restauration est
    explicitement prise en charge.

La restauration d'un projet archivé n'est pas obligatoire dans la
première implémentation. Si elle n'est pas développée, un projet archivé
est en lecture seule et ne peut pas être réactivé par l'API.

Les transitions doivent être validées par le service métier, pas
uniquement par l'interface.

## 5. Données d'un projet

Chaque projet possède un identifiant stable et unique. L'identifiant
sert de nom de répertoire et de référence technique. Il ne doit pas être
recalculé lorsque le nom du projet change.

### 5.1 Modèle logique proposé

``` yaml
id: project-alpha
name: Project Alpha
description: Premier projet de démonstration
status: draft
created_at: "2026-12-18T10:00:00Z"
updated_at: "2026-12-18T10:00:00Z"
metadata:
  owner: admin
  tags:
    - demonstration
```

### 5.2 Règles de données

-   `id` : obligatoire, unique, stable, format slug recommandé (`a-z`,
    `0-9`, tirets).
-   `name` : obligatoire.
-   `description` : facultative.
-   `status` : valeur de l'énumération définie plus haut.
-   `created_at` : date UTC de création, immuable.
-   `updated_at` : date UTC de dernière modification.
-   `metadata` : facultative, structurée et validée ; ne pas y stocker
    de secrets.

Les modèles d'entrée et de sortie doivent être définis avec Pydantic. Le
contenu YAML doit être validé avant toute écriture et après toute
lecture.

### 5.3 Exemple de validation

L'IA d'implémentation doit prévoir au minimum :

-   rejet d'un identifiant invalide ;
-   rejet d'un identifiant déjà utilisé ;
-   rejet d'un nom vide ;
-   rejet d'un statut inconnu ;
-   rejet d'une transition de statut interdite ;
-   gestion explicite d'un fichier YAML absent, illisible ou invalide.

## 6. Stockage filesystem

### 6.1 Arborescence proposée

``` text
software-factory/
├── src/
│   └── orchestrator/
│       ├── api/
│       │   ├── routes/
│       │   │   └── projects.py
│       │   └── main.py
│       ├── services/
│       │   └── project_service.py
│       ├── models/
│       │   └── project.py
│       ├── filesystem/
│       │   └── project_repository.py
│       ├── workflows/
│       │   └── project_workflow.py
│       ├── activities/
│       │   └── project_activities.py
│       └── workers/
│           └── main.py
├── projects/
│   ├── active/
│   │   └── project-alpha/
│   │       ├── project.yaml
│   │       ├── README.md
│   │       └── .orchestrator/
│   │           └── history/
│   └── archived/
├── configuration/
│   └── application.yaml
├── logs/
├── tests/
├── pyproject.toml
└── README.md
```

Cette arborescence est une proposition de départ. Une alternative
consiste à conserver tous les projets directement sous `projects/` et à
utiliser uniquement le champ `status`. Ne pas implémenter simultanément
deux sources de vérité contradictoires.

**Recommandation pour la V1 :** conserver les projets dans
`projects/<project_id>/` quel que soit leur statut. Le statut est
enregistré dans `project.yaml`. L'archivage ne déplace donc pas le
répertoire. Cela évite de changer le chemin physique lors d'une simple
transition de statut et simplifie les références.

Arborescence recommandée en conséquence :

``` text
projects/
└── project-alpha/
    ├── project.yaml
    ├── README.md
    └── .orchestrator/
        └── history/
```

### 6.2 Règles d'écriture

-   Écrire les fichiers de manière atomique : fichier temporaire, flush
    si nécessaire, puis remplacement.
-   Ne jamais écraser silencieusement un projet existant lors de sa
    création.
-   Vérifier que les chemins résolus restent à l'intérieur du répertoire
    racine `projects/`.
-   Ne pas accepter de chemin de fichier arbitraire fourni par
    l'utilisateur comme identifiant.
-   Gérer les erreurs filesystem avec des erreurs métier
    compréhensibles.
-   Prévoir une stratégie de verrouillage simple pour éviter les
    écritures concurrentes sur le même projet.
-   Ne pas ajouter de watcher filesystem dans la V1 sauf besoin
    démontré.

## 7. API HTTP proposée

Préfixe : `/api/v1`

  ----------------------------------------------------------------------------------
  Méthode                 Route                              Fonction
  ----------------------- ---------------------------------- -----------------------
  `POST`                  `/projects`                        Créer un projet

  `GET`                   `/projects`                        Lister les projets

  `GET`                   `/projects/{project_id}`           Consulter un projet

  `PATCH`                 `/projects/{project_id}`           Modifier nom,
                                                             description ou
                                                             métadonnées

  `POST`                  `/projects/{project_id}/status`    Changer le statut

  `POST`                  `/projects/{project_id}/archive`   Archiver un projet
  ----------------------------------------------------------------------------------

Règles API :

-   Utiliser des codes HTTP cohérents (`201`, `200`, `404`, `409`,
    `422`, `500`).
-   Retourner des schémas Pydantic, jamais des chemins filesystem
    internes.
-   Ne pas exposer les détails sensibles des exceptions.
-   Documenter l'API avec OpenAPI généré par FastAPI.
-   La pagination de la liste peut être simple ; elle peut être omise si
    le nombre de projets est faible, mais l'API doit rester extensible.

## 8. Interface utilisateur

Une interface Web React/TypeScript est envisagée, mais reste à confirmer
comme choix définitif de la V1.

Si elle est retenue, limiter l'interface à trois écrans :

1.  **Liste des projets** : nom, identifiant, statut, date de mise à
    jour et action de consultation.
2.  **Détail du projet** : informations générales, statut et actions
    disponibles.
3.  **Création / modification** : formulaire de saisie et validation.

L'interface ne doit pas contenir de logique métier faisant autorité. Les
règles sont appliquées par le backend.

Si l'interface Web n'est pas retenue, commencer par l'API et différer le
frontend.

## 9. Place de Temporal dans la V1

Le rôle exact de Temporal doit être limité afin de ne pas complexifier
inutilement cette première version.

**Recommandation :** - Les opérations CRUD courtes (création simple,
lecture, modification des métadonnées) sont gérées directement par
FastAPI et le service métier. - Temporal est réservé aux opérations qui
nécessitent réellement une orchestration durable, par exemple une
initialisation multi-étapes ou un archivage avec plusieurs contrôles. -
Ne pas créer un workflow Temporal pour chaque lecture ou modification
triviale. - Si aucune opération longue n'est nécessaire dans la première
livraison, Temporal peut être préparé dans l'architecture mais son
utilisation fonctionnelle peut être différée.

Temporal conserve sa propre persistance technique. Cette persistance
n'est pas une base de données métier des projets.

## 10. Architecture logicielle

Architecture recommandée : monolithe modulaire Python.

Responsabilités :

-   `api` : routes HTTP, validation des requêtes et réponses.
-   `services` : règles métier et orchestration applicative.
-   `models` : modèles Pydantic et énumérations.
-   `filesystem` : lecture, écriture, recherche et archivage des
    fichiers projet.
-   `workflows` : workflows Temporal éventuels.
-   `activities` : opérations externes appelées par les workflows.
-   `workers` : démarrage des Workers Temporal.

Les workflows Temporal doivent rester déterministes. Toute opération
filesystem, réseau, horloge système ou processus externe doit être
exécutée dans une Activity, jamais directement dans le code du workflow.

## 11. Technologies retenues ou envisagées

  -----------------------------------------------------------------------
  Domaine                             Technologie
  ----------------------------------- -----------------------------------
  Langage backend                     Python

  API                                 FastAPI

  Validation                          Pydantic

  Format de configuration et          YAML
  métadonnées                         

  Orchestration durable               Temporal Python SDK, si nécessaire
                                      dans la V1

  Tests                               pytest

  Qualité                             Ruff

  Typage                              mypy

  Frontend envisagé                   React / TypeScript

  Stockage                            Filesystem local

  Conteneurisation future             Docker et Podman via abstraction
                                      commune
  -----------------------------------------------------------------------

Ne pas introduire une technologie supplémentaire sans expliquer le
besoin et obtenir une décision.

## 12. Sécurité minimale

Même si la V1 ne comporte pas encore Goose, appliquer les règles
suivantes :

-   Ne pas exposer les chemins filesystem internes dans l'API.
-   Valider et normaliser tous les identifiants.
-   Empêcher les attaques par traversée de répertoires (`../`, liens
    symboliques non maîtrisés).
-   Ne pas stocker de secrets dans `project.yaml`.
-   Ne pas accepter de contenu YAML arbitraire sans validation.
-   Journaliser les opérations importantes sans enregistrer de secrets.
-   Limiter l'accès en écriture au répertoire de stockage de la Software
    Factory.
-   Prévoir une confirmation explicite avant toute suppression physique.

**Suppression :** recommandation V1 = archivage uniquement, sans
suppression physique via l'API. Une suppression administrative pourra
être ajoutée ultérieurement.

## 13. Historique et audit minimal

Conserver un historique simple des événements importants :

-   projet créé ;
-   informations modifiées ;
-   statut modifié ;
-   projet archivé.

Chaque événement devrait contenir :

-   identifiant d'événement ;
-   identifiant du projet ;
-   type d'événement ;
-   date UTC ;
-   acteur (initialement `system` si aucune authentification n'est
    implémentée) ;
-   résumé des changements, sans secrets.

L'historique ne doit pas devenir une seconde source de vérité pour les
données courantes du projet.

## 14. Tests et critères d'acceptation

La V1 est considérée comme fonctionnelle lorsque les scénarios suivants
passent :

1.  Créer un projet valide.
2.  Refuser un identifiant déjà existant.
3.  Lister les projets existants.
4.  Consulter un projet par son identifiant.
5.  Modifier sa description.
6.  Modifier ses métadonnées.
7.  Changer son statut selon les transitions autorisées.
8.  Refuser une transition interdite.
9.  Archiver un projet sans perdre ses données.
10. Redémarrer l'application et retrouver les projets.
11. Gérer proprement un fichier `project.yaml` invalide.
12. Empêcher un identifiant ou un chemin malveillant de sortir du
    répertoire de stockage.
13. Vérifier qu'une erreur d'écriture ne laisse pas un fichier
    partiellement écrit.
14. Vérifier que l'API ne révèle pas de chemins locaux ou de traces
    d'exception internes.

Prévoir des tests unitaires pour les modèles et services, des tests
d'intégration pour le repository filesystem et des tests API.

## 15. Décisions actées et points encore ouverts

### 15.1 Décisions déjà établies pour la Software Factory

-   Python est le langage principal et unique du backend V1.
-   Le filesystem est la source de vérité métier.
-   Pas de base de données métier.
-   Pas de stockage objet en V1.
-   Architecture monolithe modulaire recommandée.
-   Temporal est le moteur d'orchestration lorsqu'une orchestration
    durable est nécessaire.
-   Docker et Podman devront être supportés à terme via une abstraction
    interchangeable.
-   Goose n'est pas inclus dans cette première version limitée à la
    gestion des projets.

### 15.2 Choix de conception proposés, à confirmer

-   Les quatre statuts projet : `draft`, `active`, `blocked`,
    `archived`.
-   La restauration d'un projet archivé.
-   L'archivage sans déplacement du répertoire.
-   L'historique minimal des événements.
-   L'API REST FastAPI.
-   L'interface React/TypeScript.
-   Le périmètre exact d'utilisation de Temporal.
-   L'authentification et les rôles, qui peuvent être différés pour un
    prototype local mais devront être traités avant une exposition
    réseau ou multi-utilisateur.

## 16. Consignes destinées à l'IA locale

L'IA chargée d'exploiter ce document doit suivre les consignes suivantes
:

1.  Lire intégralement ce document avant de proposer ou modifier
    l'architecture.
2.  Respecter les décisions explicitement actées.
3.  Distinguer les décisions actées des propositions à confirmer.
4.  Ne pas ajouter de fonctionnalités hors périmètre.
5.  Ne pas introduire de base de données métier ou de stockage objet.
6.  Ne pas intégrer Goose, les tâches, les dépendances ou les pipelines
    dans cette V1.
7.  Proposer une implémentation incrémentale, avec tests à chaque étape.
8.  Avant toute décision non spécifiée, présenter les options, les
    avantages, les inconvénients et une recommandation.
9.  Ne pas effectuer de suppression ou de modification destructive sans
    confirmation.
10. Maintenir ce document à jour si une décision d'architecture est
    explicitement modifiée.

### Ordre d'implémentation recommandé

**Étape 1 --- Socle** - Initialiser le dépôt Python. - Configurer
`pyproject.toml`, Ruff, mypy et pytest. - Créer les modèles Pydantic. -
Créer le repository filesystem. - Ajouter les tests du repository.

**Étape 2 --- Logique métier** - Implémenter `ProjectService`. -
Implémenter les règles de statut. - Implémenter l'historique minimal. -
Ajouter les tests unitaires.

**Étape 3 --- API** - Créer l'application FastAPI. - Ajouter les routes
projet. - Ajouter la gestion centralisée des erreurs. - Ajouter les
tests API.

**Étape 4 --- Interface éventuelle** - Confirmer le choix
React/TypeScript. - Créer la liste des projets. - Créer les vues détail
et formulaire. - Connecter l'interface à l'API.

**Étape 5 --- Orchestration éventuelle** - Identifier une opération
réellement longue. - Ajouter Temporal uniquement si le besoin le
justifie. - Tester les reprises et l'idempotence des Activities.

------------------------------------------------------------------------

## 17. Première demande recommandée à adresser à l'IA locale

Après lui avoir fourni ce document, utiliser cette instruction :

> Analyse le cahier de cadrage de la Software Factory V1. Ne commence
> pas encore à coder. Présente : 1. les exigences fonctionnelles ; 2.
> l'architecture technique proposée ; 3. les ambiguïtés et décisions
> manquantes ; 4. les risques techniques ; 5. un plan d'implémentation
> découpé en petites étapes vérifiables.
>
> Respecte strictement le périmètre de gestion des projets uniquement.
> Ne rajoute ni gestion des tâches, ni agent Goose, ni base de données
> métier. Attends ma validation avant de commencer l'implémentation.
