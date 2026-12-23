# Tailwind CSS de l'interface usine — compilation vendorisée

Doctrine **D3 : zéro CDN, tout est vendorisé**. L'usine doit fonctionner hors-ligne
sur machine dédiée (Tier 3 / jalon E10.11) : aucune ressource n'est chargée depuis
Internet à l'exécution. Tailwind est donc **compilé localement** et sa sortie est
versionnée dans [`../static/tailwind.css`](../static/tailwind.css), servie par
FastAPI sur `/static/tailwind.css` (comme `htmx.min.js`).

## Reconstruction de la feuille compilée

Node ≥ 20 est requis **uniquement pour compiler** — jamais à l'exécution de
l'usine (le worker et uvicorn n'en ont rien à voir).

```bash
cd src/orchestrator/web/tailwind
npm ci            # versions épinglées par package-lock.json (reproductibilité E10.11)
npm run build     # → ../static/tailwind.css (minifié)
```

Puis **versionner la sortie compilée** dans le même commit que les gabarits :

```bash
git add src/orchestrator/web/static/tailwind.css <gabarits modifiés>
```

## Règles du jeu

- `input.css` est le point d'entrée : jetons de palette (`@theme`, mêmes valeurs
  que les variables CSS de `../static/app.css`) et sources bornées aux gabarits
  Jinja (`source(none)` + `@source` explicite — détection automatique désactivée
  pour un build reproductible).
- Les classes conditionnelles (états sémantiques des lignes, teintes de chips)
  doivent être **écrites en littéraux** dans les gabarits : le scanner Tailwind
  lit le texte brut et n'interprète pas Jinja.
- `../static/app.css` ne conserve que la palette en variables et le crochet
  `.motifs` (classe verrouillée par `tests/test_web_usine.py`) : toute nouvelle
  règle de mise en forme appartient aux utilitaires Tailwind, pas à ce fichier.
- Le test `tests/test_web_ui.py::test_tailwind_vendorise_ne_charge_rien_de_externe`
  vérifie qu'aucune ressource distante n'est référencée (ni `@import`, ni
  `url(http…)`) — la doctrine D3 est vérifiée automatiquement.

## Outils hors périmètre d'exécution

`node_modules/` est ignoré par git (`.gitignore`) ; `package-lock.json` est
versionné pour garantir des compilations identiques d'un poste à l'autre.