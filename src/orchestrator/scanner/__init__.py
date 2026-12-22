"""Software Factory V2 — scanner périodique (§10, jalon E10.4).

Détecteur pur (décision D12) : il ne mute jamais le filesystem des fonctionnalités
et ne lance aucun traitement lui-même — il parcourt, détecte, consign­e les constats
persistants (§12/D31) et émet des intentions (contrat C4, D40) que le lanceur côté
Temporal worker consomme sous verrou projet (E10.5). Aucun filesystem watcher :
polling périodique seul, valeur globale unique (défaut 60 s, plancher 5 s — D26/D44),
relu à chaque cycle (§15/D20 : toute modification s'applique au tick suivant).

Sous-modules :
- :mod:`~orchestrator.scanner.intentions` — contrat C4 clos (conception §6.3) et
  émission à création exclusive avec déduplication par couple (D40) ;
- :mod:`~orchestrator.scanner.balayage` — les sept passes déterministes (D40,
  conception §6.2), verrou single-flight non bloquant, constats D31, curseur de
  journal (cache recalculable) ;
- :mod:`~orchestrator.scanner.boucle` — boucle ``asyncio`` unique de l'usine :
  relecture de la configuration à chaque cycle, arrêt gracieux (§8.5).
"""
