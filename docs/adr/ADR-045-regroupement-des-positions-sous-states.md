# ADR-045 — Regroupement des positions du workflow sous `states/` à la racine du projet

- **Date** : 2026-12-26
- **Statut** : accepté (décision D45 ; demande du propriétaire le 2026-12-26 — amendement du dessin de l'arbre §9.1 porté par D33)

## Contexte

L'arbre du §9.1 (dessin fixé par D33) dispose les douze répertoires de positions directement à la racine d'un projet géré, aux côtés de `project.yaml`, `recipes/` et `.orchestrator/`. Cette racine chargée a été le théâtre d'un incident terrain le 2026-12-26 : une création via l'interface d'administration, avec un champ « Dossier » mal renseigné, a éparpillé le squelette au niveau du dossier parent — les douze dossiers d'états s'y trouvaient mêlés à des projets sans lien. Le propriétaire demande d'alléger la racine en regroupant les douze positions sous un unique dossier `states/`.

L'invariant cœur n'est pas remis en cause : la position métier d'une fonctionnalité reste dérivée de son chemin physique (§9.2/D17) — le nom du répertoire porteur d'un dossier de fonctionnalité est toujours l'un des douze noms du catalogue (§3.1). Le nesting ne change pas cette dérivation (`parent.name`) ; seuls les chemins d'assemblage `<racine>/<position>` évoluent en `<racine>/states/<position>`.

## Décision

1. **Arbre §9.1 amendé** : les douze positions vivent sous `<racine>/states/<position>`. La racine ne conserve que `states/`, `recipes/`, `project.yaml` et `.orchestrator/`. L'arbre reste **clos** (§5.1) : tout autre élément à la racine est signalé par le contrôle d'intégrité (§11), jamais supprimé.
2. **Point d'assemblage centralisé** : `DOSSIER_ETATS = "states"`, `repertoire_etats(racine)` et `chemin_position(racine, position)` dans `features/positions.py` — seule source des chemins de positions pour le scanner, les mouvements, les activités, le lancement, l'intégrité, l'interface web et le squelette. Toute évolution ultérieure du dessin tient en une constante.
3. **Aucune migration** : les racines plates antérieures à cet ADR sont réputées non gérées — l'usine n'y détecte aucune position (inventaire vide, signalement honnête). La garde de suppression physique (`_suppression_physique_admise`) ne reconnaît plus que l'arbre amendé : une entrée de registre plate ne permet donc **jamais** la destruction de données par la corbeille (retrait du registre seul). Le propriétaire a confirmé le 2026-12-26 l'absence de projet existant à migrer.
4. **Squelette** (`creer_squelette`) : crée `states/` puis les douze sous-dossiers ; le contrôle write-once cible désormais `states/` (et `project.yaml`).

## Conséquences

- **Positif** : racine lisible et sans ambiguïté (un projet n'a plus qu'un seul dossier de workflow) ; risque réduit de confusion entre états et projets voisins ; point d'assemblage unique des chemins de positions.
- **Négatif / risques** : incompatibilité assumée avec les arbres plats antérieurs (tous les fixtures de tests adaptés — ~150 sites) ; le §9.1 du cadrage est amendé (révision 0.22 de la spécification 03).
- **Neutre** : contrat `feature.yaml` (§9.4), catégories de journaux (§12), graphe des transitions (§3.6), registre de projets (D44), Recipes (D37/D42) inchangés. La dérivation position ← chemin physique (§9.2/D17) survit intacte.