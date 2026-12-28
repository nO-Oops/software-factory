"""E11 — Pilotage opérationnel de la Software Factory (couche additive).

Paquet créé par la conception technique E11 (`docs/conception-technique-e11.md`,
validée le 2026-12-28 — ADR-065 à ADR-076). Il compose les services du domaine
E10 existant (`features/`, `journal/`, `workflows/`, `scanner/`) sans jamais les
dupliquer ni introduire de seconde source de vérité métier : pas de base de
données, écoute locale, filesystem autoritaire (invariants E10 §4 du cadrage E11).

Lots présents : E11-F08 (console de configuration centralisée).
Lots à venir : F05 (qualité), F04 (observabilité), F06 (catalogue), F07
(diagnostic), F03 (actions/alertes), F02 (détail projet), F01 (tableau de bord).
"""
