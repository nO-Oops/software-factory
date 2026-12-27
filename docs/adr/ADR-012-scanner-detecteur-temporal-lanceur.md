# ADR-012 — Le scanner est un détecteur pur, Temporal est le seul lanceur

- **Date** : 2026-12-19
- **Statut** : accepté (décision D12, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Complété par** : ADR-057 (décision D57 — protocole durable de démarrage : l'intention d'élection pending est le journal de bord du lancement, reprise de lancement idempotente, exactement-fois natif conservé) — corps inchangé.

## Contexte

Le cadrage V2 confie au scanner périodique l'observation de l'armoire filesystem (§10 : détection des nouveaux dossiers, des changements de position, des dossiers manquants ou incohérents, vérification des conditions d'admission, « déclenche les traitements nécessaires ») et fait de Temporal l'orchestrateur durable des exécutions et des transitions (principe 7, §8.1, §13). La répartition exacte entre « détecter » et « déclencher » n'était pas spécifiée : laissée floue, elle exposait à un double lancement — scanner et Temporal pouvant agir tour à tour sur la même fonctionnalité — et à une politique de reprises éclatée entre les deux composants. C'est le cœur du point §14.7 (stratégie de synchronisation entre le scanner et Temporal).

Note de continuité : la décision D4 (ADR-004) avait exclu Temporal du code V1 ; cette exclusion portait sur le périmètre V1. La V2 réintroduit Temporal comme orchestrateur, sans altérer les décisions V1.

## Décision

- Le **scanner est un détecteur pur** : il parcourt l'armoire, constate l'état réel et émet des **intentions** de traitement (par exemple « lancer la fonctionnalité X, actuellement à l'étape Y »). Il n'exécute rien, ne déplace rien, ne lance aucun processus. Au sens du §10, « déclenche les traitements nécessaires » se lit donc « émet les intentions de traitement ».
- **Temporal est le seul lanceur** : chaque intention est remise à Temporal, qui ouvre **un workflow par fonctionnalité**, dont l'**identifiant de workflow est l'identifiant de la fonctionnalité**.
- L'identité unique du workflow donne la **sémantique exactement-fois native** : une intention émise plusieurs fois pour une même fonctionnalité ne peut pas produire deux exécutions concurrentes.

Cette décision résout une partie des points §14.7 (synchronisation scanner ↔ Temporal) et §14.8 (interruptions et terminaison des processus Goose : le cycle de vie d'une exécution appartient au workflow Temporal qui l'a lancée).

## Conséquences

- L'idempotence exigée du scanner (§10) devient une propriété simple : émettre deux fois la même intention est sans effet, grâce à l'identité de workflow.
- La sérialisation des exécutions d'une même fonctionnalité est garantie par construction ; le scanner n'a plus besoin de verrouiller quoi que ce soit pour elles.
- Le scanner travaille en lecture seule sur les dossiers métier ; sa seule sortie est un flux d'intentions.
- Les reprises techniques (§8.1) sont entièrement portées par Temporal ; le scanner ne rejoue jamais.
- Avant tout lancement, le workflow vérifie l'absence de drapeau de blocage (ADR-011) ; symétriquement, le scanner n'émet pas d'intention pour une fonctionnalité drappée.
- Reste à spécifier : le canal et le format de transmission des intentions du scanner vers Temporal, ainsi que la granularité des ticks (liée au §14.12, valeur initiale de l'intervalle de scan).