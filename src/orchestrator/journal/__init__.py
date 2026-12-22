"""Software Factory V2 — journaux de conservation par projet (§12, jalon E10.3).

Mémoire indépendante du workflow : journal JSONL append-only par projet
(``journal/`` — événements et catégories §12, écriture synchrone des catégories
critiques D24/D25, constats persistants consignés une fois jusqu'à résolution
D31). Aucune suppression automatique n'est exposée (§12) : la conservation est
indépendante du remplacement des livrables.

Le journal V1 (``projects/<id>/.orchestrator/history/events.jsonl``) reste le
sien : aucun partage de fichier entre V1 et V2 (conception technique §3.1).

Sous-modules :
- :mod:`~orchestrator.journal.evenements` — les onze catégories §12 (ensemble
  clos, D31), criticité D24/D25, sérialisation JSONL canonique ;
- :mod:`~orchestrator.journal.ecrivain` — écrivain append-only, constats D31,
  événements de démarrage/fin d'exécution D25, base du curseur incrémental (D40).
"""
