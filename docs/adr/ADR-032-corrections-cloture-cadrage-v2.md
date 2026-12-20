# ADR-032 — Corrections de clôture du cadrage V2 : lexique graphe, Git qualifié, statut du point 7 du §14

- **Date** : 2026-12-20
- **Statut** : accepté (décision D32, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

La relecture croisée du corpus documentaire (cahiers 01/02/03, DECISIONS.md, ADR, matrice d'acceptation, rapport E8) a révélé des incohérences résiduelles, toutes situées entre documents — aucune dans le code V1 livré :

1. La révision 0.15 de la spécification (reprise par D30 et par les Conséquences de l'ADR-030) affiche « §14 intégralement résolu », alors que le point 7 du §14 (stratégie de synchronisation scanner↔Temporal) ne portait aucune annotation et que D12 ne résout « qu'une partie » des §14.7 et §14.8.
2. Le §3.4 listait toujours « Ordre des étapes » parmi les paramètres configurables et le critère du §15 exigeait « leur ordre configuré » — vocabulaire de la liste ordonnée en contradiction avec la décision D13 (configuration = graphe de nœuds et d'arcs, §3.6), doctrine pourtant rappelée par l'interdiction 2 elle-même.
3. Le §13 affirmait que « les opérations Git restent exclusivement réalisées par des activités Temporal prédéfinies » — seule mention de Git de tout le cadrage : aucune étape, aucune Recipe, aucun principe n'assigne d'opérations Git, et la V1 excluait explicitement le Git automatisé. Exigence orpheline.
4. Le §10 disait que le scanner « déclenche les traitements nécessaires », contrairement à la formulation de D12 (détecteur pur émettant des intentions, Temporal seul lanceur), rappelée au §3.5.
5. Hygiène documentaire : en-tête de la spécification 03 resté à la date du 19 décembre malgré les révisions 0.15/0.16 du 20 décembre ; ligne D11 du registre encore « ACTÉ » alors que l'ADR-011 et l'index portaient « Remplacé (ADR-021) » ; lignes D15 (« auteur ») et D19 (« §14.12 ouvert ») périmées ; conséquence « `blocked` n'est pas un nœud du graphe » de l'ADR-013 caduque depuis D21 sans annotation ; renvoi de citation erroné dans le Contexte de l'ADR-013 (« décision D2 » pour la machine à états V1, qui relève de D1 / §4 du cahier V1) ; convention « un ADR n'est jamais modifié » en tension avec la pratique des annotations d'en-tête ; cahier V1 (01) jamais annoté de ses amendments, bien que sa propre règle n° 10 (§16) impose de le maintenir à jour.

## Décision

1. §3.4 : le paramètre « Ordre des étapes » est remplacé par « Transitions autorisées entre les étapes activées (graphe : nœuds et arcs, §3.6) » ; un paragraphe rappelle la doctrine D13 — pas de paramètre « ordre » indépendant, le parcours nominal résulte des arcs.
2. §3.5 : « Une modification d'ordre » devient « Une modification du graphe (ajout ou retrait d'arcs) » ; interdiction 2 : « modification d'ordre de configuration » devient « modification de configuration ».
3. §15 : le critère « respecte les étapes activées et leur ordre configuré » devient « respecte les étapes activées et les transitions autorisées (§3.6) ».
4. §10 : le scanner « émet les intentions des traitements nécessaires (détecteur pur : il ne lance jamais un traitement lui-même, décision D12) » — alignement lexical sur D12, aucune règle nouvelle.
5. §13 : la phrase Git est qualifiée en conditionnel prospectif — aucune étape du cadrage courant n'assigne d'opérations Git ; si de telles opérations étaient confiées ultérieurement, elles seraient exclusivement réalisées par des activités Temporal prédéfinies, jamais pilotées directement par Goose. La garde-fou est conservée, l'obligation orpheline levée.
6. §14 : point 7 annoté « partiellement spécifié (D12) », solde (sérialisation des ticks, validation de l'intention au lancement) diffré en conception technique ; préambule ajusté ; la formule « §14 intégralement résolu » de la révision 0.15 est rectifiée — le journal des révisions historique n'est pas réécrit, la rectification porte la révision 0.17.
7. En-tête de la spécification 03 : version 0.17, date du 20 décembre 2026.
8. Mouvements d'accompagnement des registres (sans décision nouvelle) : statut D11 porté « REMPLACÉE par D21 » dans DECISIONS.md ; rafraîchissements entre parenthèses des lignes D15, D19 et D30 ; annotation « Amendement + Note de lecture » de l'ADR-013 (corps inchangé) ; note de rectification à l'en-tête de l'ADR-030 ; convention de l'index ADR reformulée (le corps est intact, les renvois vivent dans les métadonnées d'en-tête) ; libellé de l'ADR-018 dans l'index privé du compte d'interdictions ; note de lecture post-amendements ajoutée en tête du cahier V1 (01), corps gelé.

## Conséquences

- Spécification en révision 0.17 ; le point 7 du §14 est désormais honnêtement marqué « partiellement spécifié » — le cadrage fonctionnel reste clos sur le fonctionnel, le solde étant d'ordre technique.
- Lot des plus sobres : aucun arc ajouté ou retiré, aucune topologie changée (§9.1 intacte), contrat `feature.yaml` (§9.4) intact, catégories de journaux (§12) intactes, aucune valeur chiffrée nouvelle, aucune interdiction neuve.
- Choix assumé : la phrase Git est conservée en version conditionnelle plutôt que supprimée — la garde-fou (Goose ne pilote pas Git) subsiste pour les lots futurs sans promettre une fonctionnalité non cadrée.
- Alternatives écartées : réécriture du journal des révisions 0.15 (verrait la traçabilité historique) ; suppression pure de la phrase Git (perdrait la garde-fou) ; attendre un lot « migration V1→V2 » pour tout regrouper (ces corrections sont indépendantes et utiles à la conception technique).
- Sujets relevés par la relecture mais laissés expressément à l'arbitrage du propriétaire, hors de ce lot : numérotation du jalon E9 (invisible du corpus E0→E8→E10) ; section de coexistence/migration V1→V2 (racine `projects/` et nom `project.yaml` partagés avec des sémantiques différentes, collision terminologique `blocked`) ; source des description/critères avant gel pour la reconstruction du §11.2 ; clé YAML inconnue silencieusement acceptée par la configuration V1 (écart README/code, correctif technique proposé séparément).
- Preuves prévues : relecture croisée ciblée — plus aucune occurrence de « Ordre des étapes » comme paramètre configurable, plus de « Déclenche les traitements », statuts D11/D15/D19/D30 cohérents entre DECISIONS.md, index ADR et corps des ADR — méthodologie E8.7.