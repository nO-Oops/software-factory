"""Exécuteurs de Recipes — contrat minimal (conception §8.1/D43) et implémentations.

E10.5 livre le contrat ``ExecuteurRecipe`` et l'exécuteur factice déterministe
(D38 Tier 1 — CI) qui rend les scénarios d'orchestration testables sans Goose.
L'exécuteur réel (cycle de vie complet, groupe de processus, escalade §8.5,
empreintes D42 revérifiées au lancement) arrive en E10.7, après le spike G2 —
porte D1 : toute surprise sur le CLI réel arrête et arbitre.
"""

from orchestrator.executors.contrat import ExecuteurRecipe, ResultatExecution
from orchestrator.executors.factice import ExecuteurFactice

__all__ = ["ExecuteurRecipe", "ExecuteurFactice", "ResultatExecution"]
