# ADR-061 — Réparation d'un déplacement manuel différée pendant une exécution Goose

- **Date** : 2026-12-28
- **Statut** : accepté (décision D61 ; issu de l'audit correctif E10 — point P1-08 ; précise
  §11.1/§8.5 et complète ADR-024 et ADR-025)
- **Complète** : ADR-024 (intégrité — remise en place et reconstruction depuis le journal)
  et ADR-025 (événements critiques de démarrage et de fin des exécutions, D25) — corps
  inchangés, conformément à la convention du dépôt

## Contexte

La remise en place d'un dossier déplacé manuellement (§11.1) était exécutée directement par
le lanceur sous le verrou projet (`projet.lock`). Ce verrou sérialise les mouvements de la
Software Factory, mais **Goose ne le détient pas** pendant toute la durée de sa Recipe : un
dossier déplacé manuellement pendant qu'un processus Goose travaille encore dans son
répertoire pouvait être remis en place alors que le processus conservait son `cwd` ou des
chemins ouverts — écriture dans un emplacement inattendu ou après réparation. Le scanner
émettait l'intention `remise_en_place` et le lanceur l'exécutait sans vérifier qu'une
exécution était ouverte pour la fonctionnalité.

## Décision

1. **État durable dérivé du journal** : `fonctionnalites_en_execution` (module
   `journal/ecrivain.py`, fonction + méthode `EcrivainJournal.fonctionnalites_en_execution`)
   retourne les fonctionnalités dont au moins une exécution est ouverte — événement
   « Démarrage et fin des exécutions » de démarrage sans événement de fin (D25/D24). Aucune
   lecture d'état Temporal (D12), aucun fichier d'état nouveau.
2. **Scanner** (passe 4, §11.1) : lorsqu'un déplacement manuel est constaté pour une
   fonctionnalité en cours d'exécution, le constat `deplacement-manuel:<nom>` persiste avec
   la mention « réparation différée : exécution Goose en cours (§8.5) » et **aucune
   intention `remise_en_place` n'est émise** ; l'intention est émise au tick suivant après
   la fin d'exécution (ou le constat se résout si la position est redevenue cohérente).
3. **Lanceur** : `_valider_toctou` répond `differe` (P1-06/D57) pour une intention
   `remise_en_place` dont la fonctionnalité a une exécution ouverte — l'intention reste
   `pending`, réessayée au cycle suivant ; `_dispatch` intercepte en outre
   `ExecutionEnCoursError` et répond `differe`.
4. **Défense en profondeur** : `remise_en_place` (`workflows/integrite.py`) refuse **avant
   toute trace** par `ExecutionEnCoursError` si une exécution est ouverte pour la
   fonctionnalité ; l'activité `restore_misplaced_folder` traduit ce refus en
   `ApplicationError` **rejouable** (attente d'une borne sûre), contrairement aux refus
   légitimes non rejouables.
5. **Spécification** : révision 0.38 — §11.1 (réparation différée tant qu'une Recipe peut
   écrire dans le dossier) et §10 (constat, aucune intention pendant l'exécution).

## Conséquences

- **Positif** : aucun déplacement d'un dossier pendant qu'une Recipe Goose peut encore y
  écrire ; la réparation n'est ni perdue ni rejetée (intention `pending` ou constat
  persistant) et s'applique automatiquement après la fin de l'exécution ; état durable
  fondé sur le journal (D24/D25), cohérent avec D12/D39 ; aucune catégorie ni activité
  nouvelle.
- **Négatif / ruptures** : une réparation légitime attend la fin de la Recipe (ou son arrêt
  effectif §8.5/D53) ; le message du constat précise le report.
- **Neutre** : le graphe, le contrat `feature.yaml` (§9.4), le verrou projet et les autres
  mouvements inchangés ; la reconstruction (§11.2) hors périmètre.
- **Hors périmètre** : P1-07 (double dans ADR-060), DOC-02.
- **Traces** : `DECISIONS.md` (D61), spécification 03 rév. 0.38, `CHANGELOG.md` 0.2.0,
  `docs/conception-technique-e10.md` (§6.2, §6.3, §8.5, §13, §14, §16), tests
  `tests/test_scanner_balayage.py`, `tests/test_workflows_lancement.py`.
