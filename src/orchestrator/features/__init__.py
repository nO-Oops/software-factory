"""Sous-package du modèle de domaine V2 (jalon E10.1) — fondations filesystem.

Aucun import Temporal ni Goose ici : les Phases 1–2 restent testables sans eux
(contrainte C1 du plan, décision D36). Modules :

- :mod:`~orchestrator.features.positions` — les douze positions du workflow (§3.1) ;
- :mod:`~orchestrator.features.names` — validité, forme canonique NFC et jumeaux (§4.1, D28) ;
- :mod:`~orchestrator.features.contract` — contrat ``feature.yaml`` (§9.4, D23/D41) ;
- :mod:`~orchestrator.features.admission` — verdicts d'admission recalculés (§4.2, D27) ;
- :mod:`~orchestrator.features.graph` — graphe des transitions (§3.6, D13/D44) ;
- :mod:`~orchestrator.features.feature` — entité fonctionnalité (§9.2) ;
- :mod:`~orchestrator.features.projet` — lecteur ``project.yaml`` racine (D34) ;
- :mod:`~orchestrator.features.recipes` — reconnaissance du stock atelier de Recipes (D42/D46) ;
- :mod:`~orchestrator.features.mouvements` — moteur de déplacements contrôlés (§9.3/§11, E10.2).
"""
