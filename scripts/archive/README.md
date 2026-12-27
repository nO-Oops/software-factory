# Scripts archivés — ère des jalons E10

Archivés le **27 décembre 2026** (point B2 de l'analyse pré-release), à la suite de
deux évolutions constitutionnelles qui ont invalidé leurs fixtures et assertions :

- **ADR-045 / D45** — positions regroupées sous `states/` : les racines plates n'existent plus ;
- **ADR-046 / D46** — Recipes déplacées vers un stock atelier unique au niveau de
  l'application (`storage.recipes_root`) : la racine projet ne contient plus `recipes/`.

Ces scripts sont conservés **tels quels** (historique préservé par détection de
renommage git) comme témoignage du parcours E10. Ils ne sont plus maintenus : leur
exécution en l'état échouerait. Toutes les propriétés qu'ils vérifiaient sont désormais
couvertes par la suite pytest, systématiquement et à chaque commit.

| Script | Raison de l'archivage | Reprise en couverture pytest |
|---|---|---|
| `audit_confinement_e10_11.py` | Le fixture construit `recipes/` dans le projet (avant-D46) ; les sondes S5 appellent `publier_recipe` sans `repertoire_logs` (requis — `TypeError` garanti) ; assertions sur `projet/recipes/…` | `tests/test_security_paths.py` (confinement §11.3) · `tests/test_web_administration.py` (write-once, traversée, chemins absolus, empreintes) |
| `parcours_fonctionnel_e10.py` | Asserte les positions plates `racine/<position>` (faux depuis ADR-045) et `racine/recipes/` (faux depuis D46) ; format de référence `{bundle}@{etape}` jamais conforme D42 | `tests/test_temporal_integration.py` · `tests/test_reprises_integration.py` (Temporal réel, files de tâches isolées) |
| `probe_concurrence_multi_projet.py` | Dépend de la forme ancienne du squelette et du bundle `recette-demo@v1` (absent du stock nettoyé) | `tests/test_concurrency.py` · scénarios d'intégration à files isolées |
| `spike_g2_contrat_invoquer.py` | Spike clôturé — conclusions dans `docs/rapport-spike-g2.md` | Contrat d'invocation : `tests/test_executeur_goose.py` |
| `spike_g6_limites_projets.py` | Spike clôturé — conclusions dans `docs/rapport-spike-g6.md` | Bornes et concurrence : `tests/test_workflows_lancement.py` |

## Scripts volontairement conservés dans `scripts/`

- `concurrency_probe.py` — sonde V1 saine (ProjectService + `fcntl.flock`), référencée
  par `tests/test_concurrency.py` ;
- `livrer_e10_11.py` — outil de livraison autonome (archive + empreinte SHA-256 hors
  archive + preuve en venv frais), réutilisable pour toute release ;
- `e2e_demo.sh` — démo API V1 (jalon E5).

Les documents historiques référençant les scripts archivés
(`docs/matrice-couverture-e10.md`, `docs/plan-jalons-e10.md`, rapports de recette et
d'acceptation) restent intacts : ils racontent fidèlement l'état des choses à l'époque
de chaque jalon.