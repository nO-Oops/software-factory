# Mission E8 — Hardening et fiabilisation de Software Factory V1

## 1. Contexte

Tu interviens sur le projet **Software Factory V1 — Gestion des projets uniquement**.

Le projet dispose déjà d'une première implémentation Python. Celle-ci comprend notamment :

- Une API REST construite avec FastAPI.
- Des modèles de données Pydantic.
- Une couche de services portant les règles métier.
- Un repository filesystem utilisant des manifestes YAML.
- Une interface web basée sur Jinja2 et HTMX.
- Un historique des événements au format JSONL.
- Une suite de tests unitaires, d'intégration, API et UI.
- Des ADR documentant les décisions d'architecture.

La version actuelle dispose de 173 tests qui passent.

Ta mission consiste à renforcer cette implémentation, corriger les défauts identifiés et améliorer la couverture de tests, sans remettre en cause les choix architecturaux déjà établis et validés.

Tu dois travailler à partir du code réellement présent dans l'archive fournie. Ne suppose pas qu'un fichier, une fonction ou un comportement existe sans l'avoir vérifié.

## 2. Objectif de la mission

Réaliser le jalon E8 de fiabilisation de la V1.

Les objectifs prioritaires sont :

1. Sécuriser les accès au filesystem contre les liens symboliques et les sorties de la racine de stockage.
2. Garantir qu'un projet archivé est en lecture seule.
3. Fiabiliser le chargement de la configuration au démarrage.
4. Corriger le comportement de l'API d'historique pour les projets inexistants.
5. Clarifier et tester le comportement en cas d'échec de journalisation.
6. Renforcer les tests de sécurité, de cohérence et de non-régression.
7. Nettoyer les éléments parasites de l'archive et préparer une livraison reproductible.
8. Mettre à jour la documentation et les ADR lorsque les corrections modifient ou précisent une décision existante.

## 3. Périmètre strict

### Ce qui doit être conservé

- Python comme unique langage backend.
- FastAPI pour l'API.
- Pydantic pour la validation des données.
- YAML pour les manifestes des projets.
- Le filesystem comme seule source de vérité métier.
- Une architecture monolithique modulaire.
- La séparation API / services / repository filesystem.
- L'interface actuelle Jinja2 / HTMX.
- Le fonctionnement local de l'application.
- Le principe d'un répertoire par projet.

### Ce qui est explicitement hors périmètre

Ne pas introduire :

- Une base de données métier.
- Un stockage objet.
- Temporal.
- Goose ou un autre agent de développement.
- Une gestion de tâches ou de work items.
- Une exécution de code provenant des projets.
- Une orchestration de développement logiciel.
- Une gestion automatisée de Git.
- Une architecture microservices.
- Une authentification avancée.
- Des notifications.
- Des mécanismes de déploiement.
- De nouvelles fonctionnalités métier non demandées.

Ne pas réécrire l'application dans un autre framework.

Ne pas remplacer HTMX par React.

Ne pas modifier les contrats API sans justification explicite et documentation.

## 4. Travaux à réaliser

### E8.1 — Sécurisation du filesystem

**Problème identifié**

La vérification actuelle des liens symboliques n'est pas suffisante.

Le répertoire du projet est contrôlé, mais certains fichiers et sous-répertoires internes peuvent encore être des liens symboliques.

En particulier, les accès suivants doivent être examinés :

- `project.yaml`
- `.orchestrator/`
- `.orchestrator/history/`
- `events.jsonl`

Un lien symbolique pourrait conduire à lire ou écrire en dehors de la racine de stockage des projets.

**Travail demandé**

1. Examiner toutes les opérations de lecture et d'écriture du repository.
2. Identifier tous les chemins construits à partir d'un identifiant de projet.
3. Refuser les liens symboliques sur les fichiers et répertoires internes utilisés par l'application.
4. Vérifier que les chemins résolus restent confinés dans la racine de stockage autorisée.
5. Sécuriser la création des répertoires et fichiers internes.
6. Examiner les risques de remplacement d'un fichier entre sa vérification et son ouverture (TOCTOU).
7. Utiliser, lorsque cela est pertinent et compatible avec les plateformes ciblées, des mécanismes comme `O_NOFOLLOW` et des opérations relatives à des descripteurs de répertoire.
8. Conserver les mécanismes existants d'écriture atomique et de verrouillage.

Ne pas se contenter d'ajouter un contrôle superficiel au démarrage : les opérations normales de lecture et d'écriture doivent être protégées.

**Tests obligatoires**

- Un manifeste `project.yaml` remplacé par un lien symbolique doit être refusé.
- Un répertoire `.orchestrator` symbolique doit être refusé.
- Un répertoire `history` symbolique doit être refusé.
- Un fichier `events.jsonl` symbolique doit être refusé.
- Aucun accès ne doit permettre de lire ou d'écrire hors de la racine de stockage.
- Les chemins contenant des tentatives de traversal doivent rester refusés.
- Les opérations normales doivent continuer à fonctionner.

Documenter les limites éventuelles de protection contre les attaques concurrentes et les différences entre plateformes.

### E8.2 — Immutabilité des projets archivés

**Problème identifié**

Le service permet actuellement de modifier certaines propriétés d'un projet dont le statut est `archived`.

Or, le choix fonctionnel de la V1 est qu'un projet archivé est en lecture seule. La restauration d'un projet archivé est hors périmètre.

**Travail demandé**

1. Identifier toutes les opérations permettant de modifier un projet.
2. Interdire les modifications d'un projet archivé.
3. Introduire une exception métier explicite si nécessaire, par exemple `ProjectArchivedError`.
4. Faire traduire cette exception en réponse HTTP cohérente par la couche API.
5. Vérifier que l'interface web ne propose pas d'action d'édition sur un projet archivé.
6. Vérifier qu'aucune route alternative ne permet de contourner cette règle.

La consultation et la lecture de l'historique d'un projet archivé restent possibles.

Ne pas implémenter de restauration.

**Tests obligatoires**

- La modification d'un projet actif fonctionne.
- La modification d'un projet bloqué fonctionne si elle est autorisée par les règles métier existantes.
- La modification d'un projet archivé est refusée.
- Le refus ne modifie pas le manifeste.
- Le refus ne crée pas de faux événement de modification.
- L'API retourne le statut HTTP prévu et une erreur métier compréhensible.
- L'interface ne propose pas de modification pour un projet archivé.

### E8.3 — Fiabilisation du chargement de configuration

**Problème identifié**

Le démarrage de l'application utilise actuellement un mécanisme de fallback qui intercepte une exception lors du chargement de la configuration et tente ensuite de démarrer avec des paramètres par défaut.

Ce comportement peut masquer une configuration invalide et entraîner l'utilisation d'un répertoire de stockage différent de celui attendu.

**Travail demandé**

1. Examiner le chargement de configuration dans `api/main.py` et `config.py`.
2. Supprimer le fallback silencieux qui masque une erreur de configuration.
3. Faire échouer explicitement le démarrage lorsqu'une configuration nécessaire est invalide ou inaccessible.
4. Éviter qu'un chemin relatif soit interprété implicitement depuis un répertoire courant imprévisible.
5. Conserver la possibilité d'injecter explicitement des paramètres dans `create_app()` pour les tests.
6. Définir clairement le comportement lorsque le fichier de configuration est absent.
7. Documenter les paramètres nécessaires au lancement de l'application.

Le démarrage doit être prévisible : l'application ne doit jamais basculer silencieusement vers un autre répertoire de stockage.

**Tests obligatoires**

- Configuration valide : démarrage normal.
- Configuration invalide : erreur explicite.
- Répertoire de stockage inaccessible : erreur explicite.
- Fichier de configuration absent : comportement documenté et testé.
- Création d'une application avec paramètres injectés : fonctionnement normal.
- Aucun fallback silencieux vers un répertoire inattendu.

### E8.4 — Cohérence de l'API d'historique

**Problème identifié**

La consultation de l'historique d'un projet inexistant peut actuellement retourner une liste vide.

Cela confond deux situations différentes :

- Le projet existe, mais ne possède aucun événement.
- Le projet n'existe pas.

**Travail demandé**

Modifier le service d'historique afin de vérifier l'existence du projet avant de consulter ses événements.

Comportement attendu :

| Situation                              | Résultat                                    |
| -------------------------------------- | ------------------------------------------- |
| Projet existant avec événements        | HTTP 200 avec les événements                |
| Projet existant sans événement         | HTTP 200 avec une liste vide                |
| Projet inexistant                      | HTTP 404                                    |
| Projet invalide ou stockage incohérent | Erreur cohérente avec les règles existantes |

La vérification doit être réalisée dans la couche métier ou service, et non uniquement dans la route HTTP.

**Tests obligatoires**

Couvrir chacune des situations du tableau.

### E8.5 — Fiabilité de l'historique et des écritures

**Situation actuelle**

Le manifeste du projet est écrit avant l'ajout de l'événement dans le journal JSONL.

Une panne de journalisation peut donc laisser une modification métier enregistrée sans événement correspondant.

Le comportement actuel semble privilégier la disponibilité de l'opération métier, avec une journalisation best effort.

**Travail demandé**

1. Examiner précisément le fonctionnement des écritures et de l'historique.
2. Documenter le comportement réel en cas d'échec de journalisation.
3. Déterminer si la journalisation best effort est conservée comme décision V1.
4. Ajouter des tests simulant un échec d'écriture du journal.
5. Vérifier que l'application ne présente pas un événement comme enregistré lorsqu'il ne l'est pas.
6. Vérifier que les erreurs sont suffisamment visibles dans les logs techniques, sans exposer de secrets.
7. Préserver la cohérence du manifeste et les garanties d'écriture atomique.

Ne pas introduire de base de données ni de mécanisme transactionnel externe.

Si une modification du comportement métier est nécessaire, la justifier et documenter la décision avant de l'appliquer.

### E8.6 — Vérification de l'intégrité

Examiner la méthode `integrity_check`.

Vérifier notamment :

- Le traitement des erreurs d'accès au filesystem.
- Le traitement des manifestes absents ou invalides.
- Le traitement des répertoires inattendus.
- La détection des liens symboliques.
- La cohérence entre le répertoire du projet et son identifiant.
- Le comportement en présence de fichiers internes manquants.

Une erreur d'accès au filesystem ne doit pas faire planter silencieusement l'ensemble de la vérification.

Les anomalies doivent être signalées de manière exploitable.

Ne pas supprimer automatiquement les fichiers ou projets considérés comme invalides.

### E8.7 — Qualité et reproductibilité des tests

La suite actuelle contient 173 tests qui passent. Elle doit être conservée et enrichie.

Travail demandé :

1. Exécuter l'ensemble des tests existants avant modification.
2. Ajouter les tests correspondant à chaque correction.
3. Ajouter des tests de non-régression.
4. Examiner les tests de concurrence multiprocessus.
5. Vérifier que les éventuelles affirmations de documentation relatives à des tests de concurrence sont reproductibles à partir des fichiers présents dans le dépôt.
6. Si un test de concurrence est revendiqué, fournir le script ou le test automatisé permettant de le reproduire.
7. Exécuter tous les tests après modification.
8. Exécuter Ruff et mypy si disponibles dans l'environnement du projet.
9. Corriger les avertissements de dépréciation identifiés, notamment ceux liés à l'utilisation de constantes de statut HTTP dépréciées par Starlette/FastAPI.

Ne jamais déclarer un outil exécuté si son exécution n'a pas réellement eu lieu.

Si Ruff ou mypy ne sont pas disponibles, le signaler explicitement.

### E8.8 — Nettoyage de l'archive et préparation de livraison

L'archive actuelle contient des éléments qui ne doivent pas faire partie d'une livraison propre :

- `__pycache__`
- `.DS_Store`
- `__MACOSX`
- `software_factory.egg-info` généré

Travail demandé :

1. Nettoyer ces éléments de l'archive de livraison.
2. Vérifier les règles `.gitignore`.
3. Ne pas inclure les données runtime des projets.
4. Ne pas inclure de journaux locaux ou de fichiers temporaires.
5. Conserver les fichiers nécessaires à la structure du dépôt.
6. Vérifier que l'installation et les tests peuvent être reproduits à partir du dépôt nettoyé.

Examiner également les chemins absolus spécifiques à une machine, notamment toute référence à `/Users/...`.

Un chemin personnel ne doit pas être imposé dans la documentation générale ou dans la configuration par défaut. Utiliser une configuration portable et documentée.

## 5. Gouvernance des ADR et décisions d'architecture

Le projet contient des ADR et un fichier `DECISIONS.md`.

Avant de modifier une décision :

1. Lire les ADR concernés.
2. Identifier la décision existante.
3. Vérifier si elle est cohérente avec le cahier de cadrage V1.
4. Ne pas considérer automatiquement une décision comme validée simplement parce qu'elle est inscrite dans un ADR.
5. Distinguer les décisions explicitement confirmées par le propriétaire du projet des choix proposés par une implémentation précédente.

En particulier, vérifier les décisions relatives à :

- La restauration des projets archivés.
- L'utilisation de HTMX.
- La génération des identifiants côté client.
- Le rejet des champs YAML inconnus.
- La structure et les limites des métadonnées.
- L'absence d'authentification.
- Le chemin du répertoire de stockage.

Ne pas modifier arbitrairement ces décisions.

Si une décision reste ambiguë, conserver le comportement existant lorsqu'il est sûr et compatible avec le cahier de cadrage, documenter l'ambiguïté et la présenter dans le rapport final.

Toute modification d'ADR doit être justifiée par une correction réellement effectuée.

## 6. Contraintes techniques

- Conserver Python comme langage backend.
- Respecter les dépendances et versions définies dans `pyproject.toml`, sauf nécessité justifiée.
- Respecter les conventions de code existantes.
- Conserver la séparation des responsabilités.
- Ne pas introduire de dépendance lourde sans justification.
- Ne pas introduire de stockage supplémentaire.
- Ne pas contourner les validations Pydantic.
- Ne pas déplacer les règles métier dans les routes FastAPI.
- Ne pas exposer les chemins internes du filesystem dans les réponses API.
- Ne pas exposer de secrets dans les logs ou l'historique.
- Préserver les tests existants, sauf correction justifiée d'un test erroné.

## 7. Méthode de réalisation obligatoire

Procède par étapes.

### Étape 1 — Diagnostic

- Examiner l'intégralité du projet.
- Identifier les fichiers concernés.
- Exécuter les tests existants.
- Vérifier les défauts décrits dans cette mission.
- Produire un diagnostic synthétique avant de modifier le code.

### Étape 2 — Plan de correction

Présenter un plan indiquant :

- Les fichiers à modifier.
- Les modifications prévues.
- Les tests à ajouter.
- Les éventuels risques de régression.
- Les décisions nécessitant une clarification.

Ne pas étendre le périmètre.

### Étape 3 — Implémentation

Effectuer les corrections progressivement.

Pour chaque sujet :

- Modifier le code.
- Ajouter les tests correspondants.
- Exécuter les tests concernés.
- Vérifier que les autres fonctionnalités ne sont pas affectées.

Ne pas effectuer une réécriture globale.

### Étape 4 — Validation complète

Exécuter la suite complète de tests et les outils de qualité disponibles.

Vérifier également le démarrage réel de l'application et le parcours fonctionnel principal :

1. Créer un projet.
2. Lister les projets.
3. Consulter un projet.
4. Modifier un projet actif.
5. Changer son statut.
6. Bloquer un projet.
7. Archiver un projet.
8. Vérifier qu'un projet archivé est en lecture seule.
9. Consulter son historique.
10. Redémarrer l'application et vérifier la persistance des données.

### Étape 5 — Livraison

Fournir :

- Le code source corrigé.
- Les tests ajoutés ou modifiés.
- Les ADR mis à jour si nécessaire.
- La documentation mise à jour.
- Un rapport de validation.
- Une archive propre du projet.

Ne pas écraser l'archive source : produire une nouvelle version.

## 8. Critères d'acceptation

La mission sera considérée comme terminée si :

- [ ] Les tests existants passent.
- [ ] Les nouveaux tests de sécurité passent.
- [ ] Les liens symboliques dangereux sont refusés.
- [ ] Aucun accès ne sort de la racine de stockage.
- [ ] Un projet archivé ne peut plus être modifié.
- [ ] Le chargement de configuration ne masque plus les erreurs.
- [ ] Un historique demandé pour un projet inexistant retourne HTTP 404.
- [ ] Un projet existant sans événement retourne HTTP 200 avec une liste vide.
- [ ] Les erreurs de journalisation sont documentées et testées.
- [ ] La vérification d'intégrité gère les erreurs filesystem.
- [ ] Les tests de concurrence revendiqués sont reproductibles.
- [ ] Ruff et mypy ont été exécutés, ou leur indisponibilité est signalée.
- [ ] Les avertissements de dépréciation identifiés sont traités ou documentés.
- [ ] L'archive ne contient plus de fichiers parasites.
- [ ] Les chemins spécifiques à une machine ont été supprimés ou rendus configurables.
- [ ] Aucune fonctionnalité hors périmètre n'a été ajoutée.
- [ ] La documentation reflète le comportement réellement implémenté.

## 9. Rapport final obligatoire

À la fin de la mission, produire un rapport structuré selon les rubriques suivantes :

### A. Résumé

État général de la V1 après les corrections.

### B. Corrections réalisées

Pour chaque correction :

- Problème initial.
- Fichiers modifiés.
- Solution mise en place.
- Tests associés.

### C. Tests et validations

Indiquer précisément :

- Nombre de tests exécutés.
- Nombre de tests réussis.
- Nombre de tests échoués.
- Outils de qualité exécutés.
- Avertissements restants.
- Tests non exécutés et raisons.

### D. Décisions d'architecture

Lister :

- Les ADR conservés.
- Les ADR modifiés.
- Les décisions encore ambiguës.
- Les éventuelles propositions soumises à validation.

### E. Risques résiduels

Identifier les problèmes non corrigés et les limites connues.

### F. Livraison

Indiquer :

- Le chemin de la version corrigée.
- Le contenu de l'archive.
- La procédure d'installation.
- La commande permettant de lancer les tests.
- La commande permettant de démarrer l'application.

## 10. Consigne fondamentale

Tu es chargé de fiabiliser une implémentation existante, pas de concevoir une nouvelle Software Factory.

La priorité est la sécurité, la cohérence métier, la stabilité et la reproductibilité.

En cas de doute :

- Ne pas inventer une règle métier.
- Ne pas étendre le périmètre.
- Ne pas masquer une erreur.
- Ne pas déclarer une validation qui n'a pas été effectuée.
- Documenter l'incertitude et demander une décision lorsque celle-ci est nécessaire.

**Le résultat attendu est une V1 corrigée, testée, documentée et livrable, sans ajout de fonctionnalités hors périmètre.**
