# ADR-013 — Le workflow configurable est un graphe de transitions, pas une liste ordonnée

- **Date** : 2026-12-19
- **Statut** : accepté (décision D13, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Amendement** : ADR-021 (décision D21) — la conséquence « `blocked` n'est pas un nœud du graphe : c'est un signal posé sur la position courante (ADR-011) » est caduque : `blocked` est devenu nœud du graphe et position du workflow (répertoire `blocked/`, arc de sortie unique sous autorisation humaine explicite). La décision D13 reste entière pour le reste (graphe plutôt que liste ordonnée). Corps inchangé, conformément à la convention du dépôt.
- **Note de lecture** (2026-12-20, décision D32) : la référence « décision D2 » du Contexte (machine à états V1, table `ALLOWED_TRANSITIONS`) se lit « décision D1 / cahier V1 §4 » ; D2 porte sur le stockage plat `projects/<project_id>/`.

## Contexte

Le §3.4 rend le workflow configurable (activation/désactivation d'étapes, ordre, Recipes associées, critères et modes de validation, règles de reprise) sur un catalogue fixe de neuf étapes. Le §3.2 présente un parcours linéaire, mais le §3.3 institue une boucle de correction (retour obligatoire vers `test` après `correction`, interdiction d'aller directement de `correction` à `delivery`) : un ordre linéaire ne peut pas exprimer de tels arcs retour ni les branchements conditionnels. Trois points du §14 dépendaient de ce choix de fond : le n° 1 (transitions autorisées entre les neuf étapes), le n° 2 (représentation d'une étape désactivée alors que le dossier s'y trouve déjà) et le n° 3 (politique de reprise pour chaque position).

Antécédent V1 : la machine à états des projets (table `ALLOWED_TRANSITIONS`, décision D2) montre qu'une table de transitions explicites fonctionne ; la V2 en reprend le principe et le rend configurable.

## Décision

Le schéma de configuration V2 porte un **graphe de transitions**, et non une liste ordonnée :

- les **nœuds** sont les étapes activées de la configuration considérée ;
- les **arcs** sont les transitions permises entre ces étapes.

Les points §14.1, §14.2 et §14.3 fusionnent dès lors en une seule décision de modélisation : ils cessent d'être trois problèmes indépendants et deviennent trois propriétés d'un même objet.

- §14.1 : les transitions autorisées se lisent directement dans les arcs ;
- §14.2 : une étape désactivée est simplement absente du graphe (pas de nœud) ; le traitement opérationnel du cas « dossier déjà présent dans une étape désactivée » relève des règles du §3.5, que le graphe borne sans trancher ici ;
- §14.3 : la reprise se rattache à la position — le nœud où se trouve le dossier — et aux arcs sortants de ce nœud ; la politique fine par position reste à spécifier, dans ce cadre unique.

## Conséquences

- La boucle de correction (§3.3) s'exprime nativement : arcs `test → correction` et `correction → test`, absence d'arc `correction → delivery`.
- Le saut automatique des étapes désactivées (§3.4) se résout au niveau de la configuration : le graphe effectif relie directement les nœuds activés voisins.
- La validation de configuration devra vérifier la cohérence structurelle du graphe (arcs uniquement entre nœuds actifs) et l'atteignabilité de `completed` depuis `backlog` pour le parcours nominal.
- `blocked` n'est pas un nœud du graphe : c'est un signal posé sur la position courante (ADR-011).
- Socle disponible : le chargement strict de configuration (E8.3) et la validation de transitions éprouvée en V1 fourniront le canevas de mise en œuvre du graphe.