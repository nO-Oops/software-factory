# ADR-015 — Les modifications de configuration sont tracées, jamais restaurables

- **Date** : 2026-12-19
- **Statut** : accepté (décision D15, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Amendement** : ADR-016 (décision D16) — le champ « auteur » hérité du §3.5 est retiré de la spécification (révision 0.2) ; la décision D15 reste entière pour le reste.

## Contexte

Deux dispositions du cadrage fonctionnel V2 (`specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md`) se tiraillent en apparence :

- le §3.5 dispose que « la configuration actuelle est conservée » et que « les anciennes configurations ne sont pas maintenues comme versions restaurables » ;
- le §12 impose la conservation sans suppression automatique des journaux d'exécution, dont font partie les « modifications de configuration ».

Lu littéralement, la journalisation intégrale des changements accumulerait des configurations passées que le §3.5 refuse précisément de traiter comme versions. La tension T5 identifiée lors de l'analyse critique tenait là : confusion possible entre traçabilité (prouver ce qui a changé) et réversibilité (pouvoir revenir en arrière).

## Décision

Appliquer la recommandation : **distinguer tracer de restaurer.**

- Le journal des modifications de configuration est **append-only** et conserve, pour chaque modification, au minimum les éléments imposés par le §3.5 — date, auteur, nature de la modification — complétés par le **diff avant/après** des propriétés concernées.
- Ce journal est une **preuve, pas un magasin de versions** : aucune ancienne configuration n'est restaurable, aucun mécanisme de retour arrière n'est prévu ; la configuration vivante reste unique (configuration globale et surcharges par projet, §3.4).
- Les §§ 3.5 et 12 cessent dès lors de s'opposer : le §12 gouverne la conservation de la trace, le §3.5 gouverne l'absence de réversibilité.

## Conséquences

- La mise en œuvre hérite du patron éprouvé en V1+E8 : historique JSONL append-only écrit en best-effort, l'audit ne devant jamais bloquer le geste métier ni corrompre l'état courant (même famille que `events.jsonl`).
- Chaque modification reçue est journalisée, y compris celles remplacées avant leur application opérationnelle (§3.5 : seule la dernière configuration effective est appliquée en fin de Recipe en cours) ; la conservation du journal reste indépendante du remplacement des configurations et des livrables (§12).
- Le champ « auteur » exigé par le §3.5 suppose une identité d'acteur, en tension avec la décision D5/ADR-005 (« aucune authentification », acteur = `system`) : cet arbitrage ne la tranche pas ; la source de la valeur « auteur » reste ouverte (tension T6).
- Le schéma exact d'une entrée du journal de configuration reste à spécifier lors de la conception technique détaillée.