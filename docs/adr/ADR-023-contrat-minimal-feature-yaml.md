# ADR-023 — Contrat minimal du fichier `feature.yaml`

- **Date** : 2026-12-19
- **Statut** : accepté (décision D23, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Note de clôture** (2026-12-20) : le versionnement des Subrecipes et la reproductibilité ont été spécifiés depuis au §6.2 (décision D29) ; corps inchangé, la spécification fait foi.

## Contexte

Le point 5 du §14 du cadrage V2 demandait la structure complète de `feature.yaml`. Plusieurs décisions imposaient le cadre : D21 exige l'enregistrement de la position pré-blocage dans `feature.yaml` avant tout mouvement vers `blocked` ; le §4.1 fait du nom du dossier l'identifiant (renommage interdit) ; le §4.2 soumet description et critères d'acceptation à des contrôles d'admission, modifiables tant que l'analyse n'a pas commencé ; le §4.3 les gèle dès `analysis` ; D7/ADR-007 impose une liste close de champs ; la leçon E8.2 veut qu'une valeur calculée ne se stocke jamais ; D16 et D17 excluent identités et états persistants supplémentaires. Le risque dominant était de faire de `feature.yaml` un dépôt parallèle de la vérité métier.

## Décision

1. `feature.yaml` siège à la racine du dossier de chaque fonctionnalité ; son contrat prend effet dès l'admission dans `ready` (§4.2, §9.4). Dans `backlog`, aucun fichier descriptif n'est obligatoire (§4.1).
2. La liste des champs est close (D7/ADR-007) : `description`, `criteres_acceptation`, `position_pre_blocage` (nullable), `raison_blocage` (facultative). Toute clé inconnue rejette la lecture.
3. Les fenêtres de mutation encodent le gel des exigences : description et critères d'acceptation mutables jusqu'à l'entrée dans `analysis`, figés ensuite (§4.2, §4.3). Le contrôle d'exécution du gel relève de la conception technique.
4. Cycle de vie des champs de blocage : `position_pre_blocage` est écrite avant tout mouvement vers `blocked` (invariant D21) et remise à nul lors du retour autorisé ; `raison_blocage` est écrite à l'entrée en `blocked`, remise à nul au retour. Hors `blocked`, les deux champs sont nuls : les métadonnées ne contredisent jamais la position (§9.2).
5. Exclusions motivées : identifiant (porté par le nom du dossier, principe 3 du §2), identités d'acteur (D16), états persistants supplémentaires (D17), compteurs de tentatives (§8.2), valeurs calculées (E8.2), références de Recipes (domaine des tâches d'exécution, §6.2 ; épinglage des versions différé au §14.10, ouvert), informations d'orchestration et sérialisation exacte (conception technique).
6. Métadonnées de suivi : aucune n'est obligatoire à ce stade ; un bornage éventuel sera fixé en conception technique, dans l'esprit des métadonnées contrôlées de D9.

## Conséquences

- Fermeture du point 5 du §14 au niveau contrat ; la sérialisation exacte et les métadonnées de suivi restent différées à la conception technique.
- L'invariant D21 est matérialisé : la position pré-blocage dispose d'un champ, d'une nullabilité et d'un cycle de vie définis.
- Réparations de cohérence plieuses dans la révision 0.8 : §9.2 qualifié pour l'état suspendu `blocked` (résidu de D21) ; renvois internes au §14.5 mis à jour vers §9.4 (§3.6, §5.3, §7.3) ; renvoi du schéma du graphe (§3.6) ramené à la conception technique.
- Réutilisation prévue du chargeur strict (actif E8.3) et vérification de conformité par le scanner (§10).
- Preuves prévues en conception technique : sonde de rejet d'une clé inconnue, sonde de gel après `analysis`, sonde de nullité hors `blocked` (méthodologie E8.7).
- Difficultés résiduelles : §14.10 (versionnement des Subrecipes, reproductibilité) ; bornage des métadonnées de suivi.
