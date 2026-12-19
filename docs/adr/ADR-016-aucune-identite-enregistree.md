# ADR-016 — Ni authentification ni enregistrement d'identité en V2

- **Date** : 2026-12-19
- **Statut** : accepté (décision D16, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

Le cadrage fonctionnel V2 (`specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md`, version 0.1) imposait au journal des modifications de configuration de conserver au minimum « l'auteur » (§3.5) — présupposé d'une identité d'acteur. Or la V1 avait acté l'absence d'authentification (décision D5, ADR-005 : bind par défaut sur `127.0.0.1`, acteur des événements = `system`, « à traiter avant toute exposition réseau »), et le cadrage V2 ne revisitait pas cette posture. La tension T6 identifiée lors de l'analyse critique en découlait ; la décision D15 (ADR-015) avait explicitement renvoyé la question, laissant la source de la valeur « auteur » ouverte.

## Décision

Arbitrage utilisateur : **« il n'y a pas d'authentification et pas d'enregistrement d'identité »** ; les spécifications sont modifiées en ce sens.

- La Software Factory V2 ne comporte aucun mécanisme d'authentification ;
- aucune identité d'acteur n'est enregistrée, ni dans le journal de configuration ni ailleurs ;
- le §3.5 est amendé : le journal des modifications conserve au minimum la date et la nature de la modification (le champ « auteur » est retiré) ;
- la posture V1 (D5/ADR-005) est ainsi prolongée à la V2.

Les décisions humaines (approbations, refus, autorisations de reprise) continuent d'être tracées comme événements, sans attribution à une origine identifiée.

## Conséquences

- La spécification 03 passe en révision 0.2 : retrait du champ « auteur » au §3.5, énoncé explicite de la posture sans authentification ni identité, note de révision en tête du document.
- ADR-015 (D15) est amendé en partie : le journal de configuration comprend désormais date, nature de la modification et diff avant/après ; l'élément « auteur » disparaît. La décision de fond de D15 (traçabilité sans réversibilité) reste entière.
- La compatibilité avec le §12 (conservation des journaux) est préservée : « décisions humaines », « refus et motifs », « reprises » sont consignés comme événements anonymes.
- La notion d'« utilisateur » survit comme acteur fonctionnel (décisions et approbations depuis l'interface — §§ 3.2, 4.2, 5.3, 7.3, 8.2) sans jamais être identifiée ni stockée.
- Risque résiduel, en écho à D5 : sans identité, la non-répudiation des actions est hors périmètre ; tout projet envisageant une exposition réseau devra reprendre cette décision au préalable (nouvel ADR supersédant le présent).