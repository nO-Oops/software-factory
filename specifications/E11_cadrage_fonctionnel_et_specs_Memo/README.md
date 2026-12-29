# Dossier de préparation au développement — Software Factory E11

## Contenu

- `00_cadrage/cahier_cadrage_fonctionnel_E11_v0.1.md` : document maître.
- `01_decisions/registre_decisions_E11_D01-D33.md` : registre des 33 décisions.
- `02_fonctionnalites/` : une spécification fonctionnelle par lot E11-F01 à E11-F09.
- `03_referentiels/` : matrice de recette, modèle de contrôle qualité et glossaire.
- `04_modeles/` : modèle de feature et modèle de spécification.
- `06_dossiers_fonctionnalites_a_creer/` : neuf gabarits de dossiers E10 avec `feature.yaml` pour préparer les lots E11 dans le backlog du projet.
- `05_integration/` : plan de développement, intégration et contraintes E10.

## Comment utiliser le dossier

1. Valider le cahier de cadrage et le registre D01-D33.
2. Arbitrer les points listés dans la section 17 du cahier de cadrage.
3. Réaliser la conception technique additive E11.
4. Développer les lots dans l'ordre proposé, en respectant les dépendances.
5. Pour chaque lot, compléter les critères d'acceptation avec les preuves de recette.
6. Ne pas copier les modèles de fonctionnalités dans un projet actif avant de les avoir transformés en véritables fonctionnalités E10 avec description et critères d'acceptation validés.

## Référence E10 examinée

Archive fournie `software-factory(2).zip`. La spécification fonctionnelle incluse indique E10 v0.39 (28/12/2026) et contient les décisions jusqu'à D62. L'architecture de référence est le monolithe FastAPI/Pydantic, templates Jinja2/HTMX, filesystem source de vérité, Temporal et Goose.

## Important : ce dossier n'est pas du code applicatif

Les fichiers fournis sont le cahier de cadrage, les spécifications fonctionnelles des lots, les matrices et les modèles nécessaires au futur développement. Ils ne constituent pas une implémentation Python/HTML prête à exécuter. La conception technique et la mission de développement restent à produire après validation du cadrage.

## Points non arbitré à ne pas inventer

- Valeur initiale et bornes de l'intervalle UI (10 secondes seulement proposé).
- Durées et stratégie d'archivage/purge des logs techniques.
- Inventaire initial des contrôles qualité communs.
- Taxonomie et règles de déduplication des alertes.
- Statuts et contrats précis du cycle de publication Recipe.
- Contrats de santé des composants et opérations de réconciliation.
- Schémas d'événements et de stockage complémentaires.

- `02_fonctionnalites/E11-F09_memory-models-par-projet.md` : architecture fonctionnelle des deux Memory Models par projet et cycle de publication contrôlée.

## Évolution v0.2 — Memory Models

Le lot E11-F09 a été ajouté à la suite des décisions D34-D45. Il formalise deux mémoires indépendantes par projet (conception et développement), un corpus figé par candidate, une validation humaine avant publication et une réconciliation en lecture seule. La faisabilité de l'approche Memory as a Model reste soumise à un prototype comparatif ; aucune performance n'est présumée.
