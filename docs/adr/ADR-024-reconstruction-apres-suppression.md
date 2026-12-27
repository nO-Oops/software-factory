# ADR-024 — Suppression accidentelle : reconstruction du squelette depuis le journal

- **Date** : 2026-12-19
- **Statut** : accepté (décision D24, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Complété par** : ADR-061 (décision D61 — réparation différée d'un déplacement manuel tant
  qu'une exécution Goose est ouverte pour la fonctionnalité, état dérivé du journal) — corps
  inchangé.

## Contexte

Le §11.2 du cadrage V2 impose de tenter de reconstruire automatiquement un dossier supprimé accidentellement, mais le mécanisme de suivi technique indépendant nécessaire restait à définir (§14.6). La doctrine « le lieu est l'état » (D17, D21) fait du dossier la source de vérité unique : sa suppression détruit l'état lui-même. Les livrables vivent dans le dossier et se remplacent sans versionnage actif (§8.3) : aucune seconde copie n'existe par construction. Enfin, la frontière du §8.4 laissait ouverte la question du dossier supprimé ou introuvable au moment d'une reprise (D19).

## Décision

1. Le journal des déplacements de dossiers (§12) constitue la mémoire indépendante de l'état du workflow : les catégories « Transitions » et « Déplacements de dossiers » sont portées critiques — l'événement de journal précède tout mouvement de dossier, aucun mouvement n'existe sans trace.
2. Un dossier porté manquant fait l'objet d'une investigation préalable (§11.1) : recherche d'un déplacement manuel avant toute déclaration de perte ; aucune identité n'est fabriquée, seuls les dossiers dont l'identité est établie avec certitude sont reconstitués.
3. À l'échec de la recherche, reconstruction automatique du squelette : nom d'origine (identifiant, §4.1), position d'avant suppression, `feature.yaml` conforme au contrat clos (§9.4) — description et critères d'acceptation restaurés tels qu'au gel de l'analyse (§4.3), jamais réécrits.
4. Les livrables ne sont pas recopiés : ils sont régénérés par le jeu normal des Recipes (§8.3). La reconstruction rétablit un état antérieur : elle n'emprunte aucun arc du graphe des transitions (§3.6) et n'appelle aucune autorisation exceptionnelle — l'automaticité est celle déjà validée au §11.2.
5. Le balisage de la fonctionnalité reconstruite est consigné dans les journaux uniquement : aucun champ ajouté au contrat `feature.yaml` (liste close, D23/ADR-023 inchangé).
6. Détection au tick de scan suivant (§10, scanner idempotent) ; prise de connaissance par l'interface seule (D5, D16) ; latence de détection assumée, intervalle au §14.12 (toujours ouvert).
7. Limites maintenues : aucune garantie de récupération des fichiers sans autre copie (des copies fortuitement externes seraient restaurées si elles existent) ; la coordination avec les exécutions Temporal — la disparition se manifestant comme erreur technique (§8.1) — et les sauvegardes périodiques relèvent de la conception technique (§16).

## Conséquences

- Point 6 du §14 résolu ; §11.2 étoffé, §12 durci, frontière §8.4 refermée, critère compagnon ajouté au §15 ; spécification en révision 0.9.
- Doctrine honorée : un registre de détection calculé par rejeu du journal est un cache jetable, jamais une vérité concurrente — pas de double représentation (esprit D17/D21 ; patron E8.2 « se recalcule, ne se stocke pas »).
- Temporal reste simple lanceur (décision D12) : il ne devient pas la mémoire d'inventaire ; §9.2 inchangé.
- Contract `feature.yaml` inchangé (liste close, D23/ADR-023) : le balisage de reconstruction passe par les journaux seuls.
- Nouveau risque d'intégrité : corruption ou perte du journal = angle mort de détection — niveau de durabilité à fixer en conception technique.
- Preuves prévues : sonde suppression-reconstruction, sonde d'investigation préalable (le déplacement manuel prime sur la déclaration de perte), sonde de non-réécriture des exigences figées (méthodologie E8.7).
