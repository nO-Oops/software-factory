# ADR-037 — Recipes par projet : `recipes/` à la racine du projet

- **Date** : 2026-12-21
- **Statut** : accepté (décision D37, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

Le §6.2 du cadrage renvoie explicitement « l'hébergement et la distribution des Recipes, la résolution des références, la vérification d'empreinte et la politique de sélection fine » à la conception technique et au spike G2. L'arbitrage du propriétaire (question C2 du plan D36) a comblé ce blanc : les Recipes doivent « faire partie intégrante du projet » et « ne pas être partagées entre projets ». Deux emplacements ont été débattus : `recipes/` visible à la racine du projet, ou niché sous `.orchestrator/` — espace établi du corpus comme machine (audit V1, suivi de processus §8.5, intentions du scanner D36). Le choix a porté sur la racine visible : classe de durabilité opposée (actif éditorialisé irremplaçable versus état machine jetable), habitudes de sauvegarde/migration, lisibilité forensique des références consignées, précédent D34 (`project.yaml` racine). Le propriétaire a en outre exprimé la vision à terme d'une intégration des Recipes via l'interface d'administration, à la création du projet.

## Décision

1. Chaque projet géré héberge ses Recipes dans un dossier **`recipes/` siégeant à la racine du projet** (spécification 03, §9.1, révision 0.21). Les Recipes **ne sont pas partagées entre projets** : chaque projet constitue sa propre bibliothèque.
2. **Immuabilité write-once** : une version publiée n'est jamais réécrite ; une correction produit une nouvelle version. La doctrine D29 (« un seul état de contenu, à jamais ») est ainsi appliquée à un magasin d'exécution non versionné par git.
3. **Empreintes et référence** : la Software Factory calcule une empreinte SHA-256 à la publication et la revérifie à chaque lancement ; la référence `<chemin-relatif-au-projet>@<libellé-de-version>#<sha256>` est consignée telle quelle aux journaux d'exécution (§6.2, D29 — sans catégorie neuve). Tout lancement dont l'empreinte ne correspond pas est refusé.
4. **Subrecipes** accompagnant un bundle : ils siègent dans le même dossier ; le graphe transitoire est couvert par les mêmes empreintes (« embarquements compris », D29 satisfait structurellement).
5. **Invocation** par chemin local (`goose run --recipe <chemin-absolu>` — mode vérifié sur le CLI 1.57.0) ; `GOOSE_RECIPE_GITHUB_REPO` n'est pas mobilisé.
6. **Effets de périmètre** : le scanner exclut `recipes/` de la détection des fonctionnalités (§10) ; le contrôle d'intégrité le reconnaît comme élément attendu de la racine (§11) ; le confinement V1 (traversées, liens symboliques, écritures sécurisées — §11.3, leçon E8.1) s'applique aux fichiers de recipes.
7. **Agencement interne du dossier** (organisation, libellés de version, registre éventuel) : diffré à la conception technique (P0.a) — le cadrage fixe l'emplacement, le non-partage et la doctrine d'immuabilité.
8. **Vision à terme** : les Recipes seront intégrées via l'**interface d'administration** à la création du projet — validation à l'upload (`goose recipe validate`, prévisualisation `--render-recipe`), emprientement, écriture write-once, traçage initial au journal. Le filesystem reste la source de vérité (principe 2) ; portée notée au jalon E10.10 du plan.

## Conséquences

- Spécification 03 révisée en 0.21 : arbre et paragraphe §9.1, sourcing §6.1, exclusion §10, reconnaissance §11, rappel confinement §11.3.
- La duplication inter-projets et la dérive de versions entre projets sont acceptées comme coûts conscients du non-partage.
- Le spike G2 conserve la validation du contrat d'invocation (fidélité du rendu, codes de sortie, signaling, arbre de processus) — la question d'hébergement, elle, est tranchée.
- Jalons E10.1 (reconnaissance de `recipes/`) et E10.10 (portée interface d'administration) enrichis en conséquence dans le plan.
- Protection structurelle : aucune opération de « reset » de l'état machine (`.orchestrator/`) ne peut compromettre le playbook du projet.
