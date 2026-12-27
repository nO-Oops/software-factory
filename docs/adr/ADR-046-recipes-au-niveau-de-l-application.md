# ADR-046 — Recipes au niveau de l'application : stock atelier unique

- **Date** : 2026-12-27
- **Statut** : accepté (décision D46 ; demande du propriétaire du 2026-12-26 — amendement de D37 (hébergement par projet) et de D42 (résolution relative au projet))
- **Amendement** : ADR-047 (décision D47, 2026-12-27) — points 3 et 4 : formulaires d'administration refondus (création/modification miroir avec sélection des Recipes par étape), section « Déposer une Recipe » retirée, dépôt par la route dédiée `POST /usine/publication` sans formulaire navigateur ; corps inchangé.

## Contexte

La décision D37 fait siéger les Recipes dans un dossier `recipes/` à la racine de chaque projet géré : chaque projet constitue sa propre bibliothèque, non partagée (agencement interne D42 : `<bundle>/<libellé>/`, publication write-once, empreintes SHA-256). Cet isolement s'est révélé lourd en exploitation : le propriétaire a interrogé la multiplication des exemplaires (« chaque fonctionnalité est composée d'une recipe et de subrecipes […] si je change le fichier application.yaml il faudra que je le change à chaque fois »), et la fragmentation des configurations a produit un incident concret — un lancement Temporal en échec sur « référence de Recipe absente pour l'étape "analysis" (§6.2) — configuration incomplète », faute de mapping `factory.workflow.recipes`, chaque projet devant porter ses propres références.

Le propriétaire a formulé le souhait le 2026-12-26 : « intégrer les Recipes au niveau de l'application software factory et non au niveau du projet à créer. Il y aura une seule version disponible de Recipes », puis confirmé quatre décisions :

1. stockage dans `software-factory/recipes/`, exposé par `storage.recipes_root` ;
2. retrait définitif de `recipes/` de l'arbre projet ;
3. formulaire de publication non touché pour le moment ;
4. journal global `logs/config-changes.jsonl`.

## Décision

1. **Stock atelier unique** : les Recipes vivent dans un stock unique au niveau de l'application — `storage.recipes_root` (défaut `recipes/` à la racine du dépôt, chemin relatif ancré sur le dépôt comme `projects_root`). Partagé par tous les projets gérés : **une seule version disponible par étape**, désignée par le mapping explicite `factory.workflow.recipes` (étape → `<bundle>@<libellé>`), surcharge par projet possible (§3.4/D44 — mécanisme inchangé).
2. **Arbre projet allégé** : le dossier `recipes/` est retiré définitivement de l'arbre projet. La racine close (§5.1/§9.1) ne conserve plus que `states/` (ADR-045), `project.yaml` et `.orchestrator/`. Le squelette ne le crée plus ; liste blanche du scanner et contrôle d'intégrité alignés (§10/§11) : tout autre élément à la racine est signalé, jamais supprimé.
3. **Référence révisée (D42 amendé)** : `<bundle>@<libellé>[#<sha256>]`, résolue depuis le stock — la résolution prend la racine du stock en argument ; l'exécuteur reçoit le paramètre `racine_recettes` épinglé au lancement. Le régime d'épinglage (D29) est inchangé : chaque exécution établit sa référence à son lancement, consignée telle quelle aux journaux.
4. **Publication write-once inchangée (§9.2)** : création exclusive, écritures atomiques, manifeste canonique et empreinte SHA-256, oracles best-effort avant toute écriture (D38 pt 4). Le dépôt passe par l'interface d'administration — **formulaire non touché pour le moment** (décision 3 du propriétaire) ; le champ `projet` est conservé comme contexte honnête, le dépôt visant le stock.
5. **Traçage global (complément de D44)** : chaque publication est consignée au journal JSONL append-only `logs/config-changes.jsonl` (horodatage, nature, bundle, libellé, empreinte, fichiers, validation) — cohérent avec la doctrine D44 (« changements globaux → `logs/config-changes.jsonl`, surcharges → journal du projet ») : depuis D46, une publication est un changement global. Racine configurable par `logging.root` (relatif ancré sur le dépôt) ; le paramètre `repertoire_logs` de `publier_recipe` est **obligatoire** — aucun repli silencieux vers le dépôt (herméticité des tests).
6. **Aucune migration** : aucune Recipe n'était publiée dans un arbre projet au moment de la décision ; les dossiers orphelins vides sont ignorés (rien à migrer ; principe §11 : jamais de suppression automatique).

## Conséquences

- **Positif** : source unique des Recipes — publier une fois suffit à tous les projets ; configuration simplifiée (mapping global, surcharges rares) ; racine projet allégée à trois éléments ; traçage cohérent (toutes les publications au même journal global) ; disparition de la classe d'incidents « configuration incomplète par projet ».
- **Négatif / risques** : perte de l'isolement par projet — le stock partagé est un sort commun (assume par la décision du propriétaire : une seule version disponible) ; une publication fautive concerne tous les projets — atténué par le write-once (jamais d'écrasement) et les oracles avant écriture ; le stock devient une donnée irremplaçable au même titre que les journaux (consigne de sauvegarde — cf. D44).
- **Neutre** : contrat `feature.yaml` (§9.4), transitions (§3.6), catégories de journaux (§12), registre de projets (D44), `states/` (ADR-045), dérivation position ← chemin physique (§9.2/D17) intouchés. L'agencement interne D42 (`<stock>/<bundle>/<libellé>/recipe.yaml` + Subrecipes) survit intact — seule l'ancrage change : la racine du stock remplace la racine projet.
- **Mesures d'accompagnement** (relevées à l'intégration) : `factory.temporal.task_queue` rendu effectif — lanceur et worker lisent la configuration plutôt qu'une constante codée en dur (défaut inchangé `software-factory`, D39 pt 3 préservé en production) ; les scénarios d'intégration isolent ainsi leur simulation d'un worker de développement réel branché sur le même serveur de dev partagé. Tests hermétiques : stock et journal temporaires injectés par la configuration.