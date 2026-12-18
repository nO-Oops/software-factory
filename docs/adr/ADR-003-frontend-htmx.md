# ADR-003 — Frontend HTMX/Jinja2 plutôt que React/TypeScript

- **Date** : 2026-12-18
- **Statut** : accepté (décision D3, révision explicite de l'utilisateur)

## Contexte

La proposition initiale prévoyait une SPA React/TypeScript consommant l'API
JSON. L'utilisateur a imposé HTMX comme technologie d'interface.

## Décision

Interface **côté serveur** : templates Jinja2 + bibliothèque `htmx` (2.0.4)
servie en statique depuis le paquet (**vendorisée**, aucun CDN à l'exécution,
aucune chaîne Node).

- Formulaires **natifs** pour la création et la modification
  (POST → redirection 303, progressive enhancement).
- Échanges de **fragments HTML** (`hx-post` / `hx-target` / `outerHTML`) pour
  les mutations de statut, sans rechargement de page.
- L'**API JSON reste le contrat principal** ; les routes HTML sont exclues du
  schéma OpenAPI.

## Conséquences

- Trois écrans conformes au §8 : liste (`/`), détail (`/projets/<id>`),
  formulaire (`/projets/nouveau`, `/projets/<id>/modifier`).
- Aucune règle métier dupliquée côté interface : le rendu reflète les
  décisions du `ProjectService` (transitions autorisées, erreurs, historique).
- Dépendance ajoutée : `python-multipart` (nécessaire aux `Form(...)`).
