"""Câblage Temporal — jalon E10.5 (Phase 3 ; D39, conception §6.3/§7).

Sous-paquets et modules :

- ``identification`` — identifiant de workflow (D39 pt 2 ; point ouvert O1 soldé) ;
- ``taches`` — structure de la tâche d'exécution (D39 pt 5/§7.4) et contrat d'entrée
  du workflow ;
- ``integrite`` — remises en place (§10.1/§11.1) et reconstruction depuis le journal
  (§10.2/§11.2, D24) ;
- ``activites`` — catalogue prédéfini clos (D39 pt 4/§7.3) : ``JournalWrite``,
  ``MoveFolder``, ``RunRecipe``, ``ValidateStep``, ``RestoreMisplacedFolder``,
  ``ReconstructFeature`` — aucune activité Git (§13/D32) ;
- ``feature`` — ``FeatureWorkflow``, un workflow par fonctionnalité (D39 pt 1) ;
- ``lancement`` — lanceur unique côté worker (D12) : consommation des intentions
  pending sous verrou projet, validation TOCTOU a–e (§6.3), rename atomique ;
- ``worker`` — client, worker et service fabrique (C1/D39 pt 8).

La V1 reste inchangée : extension additive (décision B1 du plan ADR-036).
"""
