# ADR-018 — Graphe des transitions autorisées entre les étapes (§3.6)

- **Date** : 2026-12-19
- **Statut** : accepté (décision D18, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Note de clôture** (2026-12-20) : les frontières citées comme ouvertes ont été résolues depuis — §14.2 (D21), §14.4 (D22), §14.9 (D20), §14.13 (D27), §14.14 (D28) ; le contrat `feature.yaml` est fixé au §9.4 (D23) ; le schéma de représentation du graphe dans la configuration reste diffré en conception technique ; corps inchangé, la spécification fait foi.
- **Amendement** : ADR-021 (décision D21) — le paragraphe « Surcouches » et l'interdiction 6 du §3.6 sont modifiés : `blocked` est un nœud du graphe doté d'un arc de sortie unique sous autorisation humaine ; la décision D18 reste entière pour le reste.
- **Complément** : ADR-022 (décision D22) — le graphe gagne le nœud terminal `cancelled` (arcs entrants sous décision humaine explicite depuis l'interface, aucun arc sortant) et une septième interdiction ; la décision D18 reste entière pour le reste.

## Contexte

Le point 1 du §14 du cadrage V2 demandait la définition précise des transitions autorisées entre les neuf étapes. La décision D13 (ADR-013) avait fixé le modèle — la configuration porte un graphe (nœuds = étapes activées, arcs = transitions permises) et non une liste ordonnée — mais le contenu du graphe restait à produire.

Plusieurs passages du cadrage le contraignaient : parcours nominal (§3.2), boucle de correction avec retour obligatoire et interdiction de tout passage direct `correction → delivery` (§3.3), workflow configurable par activation/désactivation d'étapes (§3.4), mutations de configuration pouvant provoquer un retour vers une étape antérieure (§3.5), entrée dans `ready` exclusivement manuelle (§4.2, décision D14), gel des exigences dès `analysis` (§4.3), séquentialité et tri alphabétique (§5.1, §5.2), blocage global du projet (§5.3), validations hybrides (§7.2), erreurs techniques gérées par Temporal et ses mécanismes de retry sans mouvement de dossier (§8.1), reprise à position conservée (§8.2).

Les formules « la fonctionnalité passe à `blocked` » (§5.3, §7.3, §8.2) pouvaient en outre se lire comme des déplacements vers une armoire `blocked` inexistante au catalogue — lecture écartée par la décision D11 (drapeau, position conservée), que le §8.2 confirme littéralement (« Le dossier reste à sa position dans le workflow jusqu'à ce que la reprise soit autorisée »).

## Décision

Arbitrages utilisateur du 2026-12-19, appliqués intégralement :

- **Table des arcs validée** : entrées (`backlog` par création ou dépôt manuel, `ready` par décision explicite depuis `backlog` ou dépôt direct contrôlé) ; arcs d'exécution automates (`ready → analysis → specifications → architecture → development → test`, embranchements `test → delivery` si test concluant et `test → correction` sinon, retour obligatoire `correction → test`) ; arc à verrou humain `delivery → completed` (approbation préalable, déplacement atomique puis clôture du workflow — D17) ; arc de décision manuelle `backlog → ready` (jamais automatisé — D14).
- **Six interdictions explicites** : jamais `correction → delivery` ; aucun retour arrière en cours de parcours (l'évolution d'un besoin passe par une nouvelle fonctionnalité dans `backlog`) ; `completed` terminal, sans arc sortant ni réouverture ; aucun contournement d'étape à l'exécution (le saut n'existe que par désactivation) ; retries d'erreurs techniques dans l'étape, sans mouvement ; aucun arc vers ou depuis `blocked` (surcouche de suspension, D11 — la reprise ne consomme aucun arc).
- **Graphe effectif** : sous-graphe induit par les étapes activées ; les voisines d'une étape désactivée sont reliées directement ; des désactivations consécutives compriment la chaîne.
- **Placement** : nouvelle section §3.6 « Graphe des transitions » de la spécification (révision 0.4), avec renvois croisés depuis §3.2, §3.3, §5.3, §7.3 et §8.2 ; point 1 du §14 annoté comme spécifié.
- **Boucle `test ↔ correction` laissée volontairement sans borne pour le moment** : aucun compteur métier (littéral du §8.2), aucune limite introduite ; position provisoire explicitement reconsidérable, la remise en cause C1 (indicateur consultatif non bloquant) restant en attente d'un arbitrage distinct.

## Conséquences

- La spécification 03 passe de la révision 0.3 à la révision 0.4 : §3.6 créé, point 1 du §14 annoté, renvois croisés ajoutés.
- Le point 1 du §14 est résolu ; le point 3 (politique de reprise par position) fait un bond : la reprise lève le drapeau et revient à la position même, sans consommer d'arc.
- Frontières assumées, laissées ouvertes : §14.2 (étape désactivée alors que le dossier s'y trouve), §14.4/G9 (annulation), §14.9 (courses de configuration pendant une exécution), §14.13 (dépôts partiels dans `ready`), §14.14 (nommage).
- Le schéma de représentation du graphe dans la configuration est déféré au §14.5 et à la conception technique.
- Tout déplacement manuel hors des arcs définis est détecté (§10) et traité comme anomalie d'intégrité à enquêter (§11), jamais accepté silencieusement.
- Implémentation prévue : vérificateur unique en couche service (généralisation du patron V1 `ALLOWED_TRANSITIONS`), journalisation de chaque transition (§12), matrice paramétrée de transitions interdites et sonde à deux processus comme preuves (méthodologie E8.7).