# Software Factory — V1 « Gestion des projets »

Première version très simple d'une Software Factory : créer, consulter, modifier,
activer, bloquer et archiver des projets. Le **filesystem est la source de vérité
métier** (pas de base de données), backend **Python/FastAPI** en monolithe modulaire.

Périmètre, technologies et garde-fous : voir le cahier des charges V1,
[`DECISIONS.md`](DECISIONS.md) (registre des décisions), les
[ADR détaillés](docs/adr/) et la
[matrice d'acceptation](docs/acceptation-v1.md) (14 scénarios du §14, tous
couverts).

## Architecture

```text
src/orchestrator/
├── api/          Routes FastAPI + gestion centralisée des erreurs (E4 ✅)
├── services/     Règles métier : transitions, validations, événements (E3 ✅)
├── models/       Modèles Pydantic et énumérations (E1 ✅)
├── filesystem/   Repository YAML : atomique, verrouillé, confiné (E2 ✅)
└── web/          UI HTMX (templates Jinja2 + htmx vendorisé) (E6 ✅)

projects/<project_id>/
├── project.yaml                       Seule source de vérité
├── README.md
└── .orchestrator/history/events.jsonl Audit minimal (append-only)
```

## Démarrage rapide

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

pytest -q                      # tests
ruff check src tests           # lint
mypy src                       # typage statique

uvicorn orchestrator.api.main:app --reload   # API + OpenAPI sur /docs, UI Web sur /
```

La configuration se trouve dans [`configuration/application.yaml`](configuration/application.yaml)
(hôte, port, racine de stockage, niveau de journalisation). La variable
d'environnement `SOFTWARE_FACTORY_CONFIG` permet de pointer un autre fichier
(de démonstrations isolées, cf. `scripts/e2e_demo.sh`).

## Interface Web (E6)

En plus de l'API JSON, l'application sert trois écrans HTML (§8 du cahier des
charges), utilisables sans JavaScript obligatoire :

| Écran | Chemin | Contenu |
|-------|--------|---------|
| Liste | `/` | Nom, identifiant, statut, mise à jour, lien de consultation |
| Détail | `/projets/<id>` | Fiche complète, métadonnées, historique, actions de statut |
| Création / modification | `/projets/nouveau`, `/projets/<id>/modifier` | Formulaires natifs |

- Les changements de statut passent par **HTMX** : le POST renvoie le fragment
  de carte (`outerHTML`) échangé sans rechargement de page.
- Les formulaires soumettent nativement (POST → redirection 303 vers le détail).
- Assets vendorisés dans `src/orchestrator/web/static/` (htmx 2.0.4 + CSS
  maison) : aucun CDN requis à l'exécution.
- Aucune règle métier n'est dupliquée côté interface : le rendu reflète les
  décisions du `ProjectService` (transitions autorisées, erreurs, historique).

Démo bout-en-bout de l'API (jalon E5) : [`scripts/e2e_demo.sh`](scripts/e2e_demo.sh)
— 12 vérifications curl contre un serveur isolé (`SOFTWARE_FACTORY_CONFIG`).

## Exemples d'utilisation de l'API

```bash
BASE=http://127.0.0.1:8000/api/v1

# Créer un projet (201 Created)
curl -s -X POST $BASE/projects -H 'content-type: application/json' \
  -d '{"id":"project-alpha","name":"Project Alpha",
       "metadata":{"owner":"admin","tags":["demonstration"]}}'

# Lister (tri : plus récemment modifié d'abord ; pagination limit/offset)
curl -s "$BASE/projects?limit=50&offset=0"

# Modification partielle (PATCH : champ absent = inchangé)
curl -s -X PATCH $BASE/projects/project-alpha -H 'content-type: application/json' \
  -d '{"description":"Premier projet de démonstration"}'

# Transition de statut (409 si la transition est interdite)
curl -s -X POST $BASE/projects/project-alpha/status \
  -H 'content-type: application/json' -d '{"target":"active"}'

# Archiver (façade de la même règle) puis consulter l'historique d'audit
curl -s -X POST $BASE/projects/project-alpha/archive
curl -s $BASE/projects/project-alpha/history

# Rapport d'intégrité du stockage (anomalies YAML, liens symboliques…)
curl -s $BASE/integrity
```

Enveloppe d'erreur uniforme — aucun chemin interne ni traceback n'est divulgué :

```json
{"error": {"code": "invalid_transition",
           "message": "Transition de statut interdite : 'archived' → 'draft'.",
           "details": {"source": "archived", "target": "draft"}}}
```

Documentation interactive générée automatiquement : `/docs` (Swagger UI) et
`/openapi.json`.

## Avancement des jalons

| Jalon | Contenu | État |
|-------|---------|------|
| E0 | Socle dépôt, outillage qualité, healthcheck | ✅ terminé |
| E1 | Modèles Pydantic + machine à états + tests unitaires | ✅ terminé |
| E2 | Repository filesystem (atomique, verrous, confinement) | ✅ terminé |
| E3 | `ProjectService` (transitions, historique) | ✅ terminé |
| E4 | API REST `/api/v1/projects` + erreurs HTTP | ✅ terminé |
| E5 | Robustesse bout-en-bout (14 scénarios d'acceptation) | ✅ terminé |
| E6 | UI HTMX (liste, détail, formulaire) | ✅ terminé |
| E7 | Documentation finale | ✅ terminé |

## Hors périmètre V1 (rappel)

Pas de tâches/Work Items, pas d'orchestration Temporal, pas de Goose, pas
d'exécution de code de projet, pas de Git automatisé, pas de base de données
métier, pas de stockage objet, pas d'authentification (prototype local).