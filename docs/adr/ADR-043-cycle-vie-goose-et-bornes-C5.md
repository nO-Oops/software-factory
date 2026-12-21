# ADR-043 — Cycle de vie des processus Goose : suivi, escalade et bornes chiffrées (C5 provisoires)

- **Date** : 2026-12-21
- **Statut** : accepté (décision D43, conception technique E10 — P0.a ; validé par le propriétaire le 2026-12-21)

## Contexte

Le §8.5 de la spécification 03 (D25) fixe la doctrine — exécution sans terme classée erreur technique, borne de durée par lancement, arrêt depuis l'interface avec échelle gracieuse puis forcée, terminaison en unité d'arbre de processus Subrecipes comprises, réconciliation au redémarrage sur le journal-mémoire — mais declare hors périmètre du cadrage : les valeurs numériques (borne de durée, délai gracieux), le choix des signaux, le suivi technique des processus (fichier d'identification éventuel dans `.orchestrator/`) et les limites de ressources entre projets. La règle 7 de l'ADR-036 (C5) impose que les bornes soient proposées en conception technique, calées sur les observations du spike G2 et consignées dans l'ADR correspondant — jamais enterrées dans le code. La décision D38 fixe le plancher Goose 1.57.0, la consignation de `goose --version` à chaque lancement et le faux-exécuteur déterministe derrière le contrat G2 pour la CI Tier 1.

## Décision

1. **Contrat d'exécuteur** : interface minimale `lancer(référence-épinglée, dossier-de-fonctionnalité, paramètres)` → handle ; `surveiller(handle)` → événements de début/fin ; `arrêter(handle, escalade)`. Deux implémentations : exécuteur réel (Goose — `goose run --recipe <chemin-absolu>`, mode vérifié sur le CLI 1.57.0, D37 point 5) et faux-exécuteur déterministe (fixtures dorées in-tree, CI Tier 1 — D38 point 4). Le spike G2 validera sur le CLI réel : fidélité du rendu, codes de sortie, signaling et arbre de processus ; toute surprise → arrêt et arbitrage du propriétaire avant E10.7 (porte D1).
2. **Suivi technique des processus** : lancement en **groupe de processus** (`start_new_session` sur POSIX) — la terminaison porte sur l'arbre complet, Subrecipes comprises (§6.2/D25). Métadonnées dans `.orchestrator/runs/<run-id>.json` : pid, pgid, horodatage de démarrage (garde anti-réutilisation de PID), référence épinglée. La mémoire indépendante demeure le **journal** (événements critiques « Démarrage et fin des exécutions », D25) ; `runs/` n'est qu'un suivi technique jetable, recalable depuis le journal.
3. **Bornes chiffrées C5 — valeurs provisoires** (règle D36 point 7 ; révisables par ADR technique après observations de G2) :
   - `execution.max_duration_s` = **7200** (borne de durée par lancement, 2 heures) ;
   - `execution.grace_period_s` = **60** (délai entre le signal gracieux et la terminaison forcée) ;
   - les deux valeurs sont configurables globalement (section `factory.execution`) et surchargeables par projet (§3.4) ; aucune borne haute n'est imposée (esprit D26).
4. **Exécution sans terme** : processus vivant au-delà de la borne, sans achèvement → erreur technique (§8.1/D25) : escalade d'arrêt complète, rejeu de l'étape entière (§8.4), aucune reprise à mi-parcours, aucun état partiel sauvé (protections §11.3 applicables). La borne n'est pas un compteur de tentatives (§8.2 inchangé) ; les retries techniques se font dans l'étape sans mouvement (interdiction 5 du §3.6).
5. **Arrêt depuis l'interface** : l'arrêt est un **signal Temporal** vers le workflow concerné — le cycle de vie reste propriété des activités Temporal (§8.5/D12 : la Software Factory ne met fin à aucun processus hors de ces activités). L'activité `RunRecipe` applique l'échelle : signal gracieux (SIGTERM au groupe) → délai borné (`grace_period_s`) → terminaison forcée (SIGKILL au groupe). **Chaque cran est consigné aux journaux**, sans identité d'acteur (D16). Ces mécanismes donnent fin assurée aux attentes « après terminaison normale d'une Recipe Goose en cours » (§3.5, §3.6, §4.5).
6. **Réconciliation au redémarrage** (mécanisme diffré par le §8.5) : au démarrage de l'application fabrique ou d'un worker, pour chaque `runs/<run-id>.json` sans événement de fin au journal — processus encore vivant (pid + garde horodatage) → neutralisation par l'escalade complète, tracée ; processus mort → clôture technique de la run. Temporal reprend ensuite ses workflows d'après son historique durable (reprise native). Aucune exécution n'est relancée avant neutralisation des orphelins.
7. **Détection de progression** : limitée à la borne de durée en l'état (point ouvert O3) — si G2 révèle un flux d'événements exploitable de Goose, une détection de silence (progression = événement reçu) pourra être ajoutée par ADR technique, sans changer la classification §8.1 ni les valeurs C5.
8. **Traçabilité de version** : `goose --version` consigné aux journaux à chaque lancement (D38 point 1) ; doctrine anti-dérive inchangée (`goose update` interdit en recette).

## Conséquences

- Soldes clos : valeurs et configurabilité de la borne de durée (C5, provisoires — point ouvert O4), choix des signaux et suivi technique des processus dans `.orchestrator/` (§8.5), mécanisme de réconciliation au redémarrage (§8.5).
- Le jalon E10.7 s'appuie sur ce cadre derrière la porte G2 ; le faux-exécuteur permet dès E10.5 des scénarios d'exécution déterministes et hermétiques en CI (Tier 1, D38).
- Les valeurs C5 sont des propositions calées sur les observations de G2 (règle D36 point 7) : toute révision passera par un ADR technique — jamais par une modification silencieuse de code.
- Les limites de ressources entre projets ne relèvent pas du présent ADR : politique provisoire à l'ADR-044, avis G6 en attente.