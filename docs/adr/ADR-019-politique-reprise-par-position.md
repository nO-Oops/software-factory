# ADR-019 — Politique de reprise par position (§8.4)

- **Date** : 2026-12-19
- **Statut** : accepté (décision D19, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Note de clôture** (2026-12-20) : les frontières citées comme ouvertes ont été résolues depuis — §14.2 (D21), §14.4 (D22), §14.6 (D24), §14.9 (D20), §14.12 (D26, latence de reprise bornée par l'intervalle fixé au §10) ; la mention « (§14.12, ouvert) » du corps est caduque ; corps inchangé, la spécification fait foi.

## Contexte

Le point 3 du §14 du cadrage V2 demandait la politique de reprise exacte pour chaque position du workflow. Le mécanisme était déjà verrouillé par les textes et décisions antérieurs : §8.1 distingue échecs fonctionnels et erreurs techniques ; §8.2 subordonne la reprise à une intervention humaine et fixe « le dossier reste à sa position dans le workflow jusqu'à ce que la reprise soit autorisée » ; §7.3 exclut toute reprise automatique ; §5.3 organise le blocage global ; §8.3 remplace les livrables ; D11 fait de `blocked` une surcouche de suspension ; D12 fait de Temporal le seul lanceur (identifiant de workflow = identifiant de fonctionnalité) ; D18 établit que la reprise ne consomme aucun arc (§3.6). Restait à produire la table position × situation que réclame le §14.3.

## Décision

Arbitrages utilisateur du 2026-12-19, appliqués intégralement :

- **Échec fonctionnel hors `test` → `blocked`, systématiquement** (arbitrage A1) : aucune relance automatique d'une étape en échec fonctionnel n'est prévue. Seule exception, le chemin désigné du §3.3 : en `test`, un résultat non concluant passe par `correction`, puis retour obligatoire en `test` — boucle normale, non reprise.
- **Scanner comme canal de détection unique de la reprise** (arbitrage A2) : l'autorisation humaine est donnée depuis l'interface et lève le drapeau (D11) ; le scanner en détecte l'effet au tick suivant et émet l'intention de relance (D12) ; l'interface n'émet aucune intention directement. Latence de reprise bornée par l'intervalle de scan (§14.12, ouvert).
- **Granularité étape entière** (arbitrage A3) : la reprise rejoue l'étape courante (Recipe rejouée), les nouveaux livrables remplacent les précédents (§8.3) ; aucune reprise à mi-étape.
- **Table complète position par position** : `backlog` et `ready` (rien à relancer, la fonctionnalité reste en file et redevient électible au prochain tick du scanner) ; étapes `analysis` à `development` (relance de l'étape courante) ; `test` (chemin désigné `correction`) ; `correction` (rejeu puis retour obligatoire en `test`) ; `delivery` (reprise du circuit d'approbation, puis `completed` selon D17) ; `completed` (terminal, aucune reprise).
- **Nuance du blocage global intégrée** : lever le drapeau ne relance pas la file du projet — le traitement des fonctionnalités suivantes ne reprend qu'une fois la fonctionnalité jadis bloquée et son parcours terminé (§5.3, littéral).
- **Absence de compteur** maintenue (§8.2, littéral) : aucun cycle échec → bloqué → reprise n'est borné.
- **Placement** : nouvelle section §8.4 « Politique de reprise par position », avec renvoi depuis §8.2 ; point 3 du §14 annoté comme spécifié.

## Conséquences

- La spécification 03 passe de la révision 0.4 à la révision 0.5 : §8.4 créé, point 3 du §14 annoté, renvoi ajouté en §8.2.
- Le point 3 du §14 est résolu ; il s'appuie sur les points 1 (D18) et 7 (D12) déjà tranchés.
- Frontières assumées, laissées ouvertes : §14.2 (étape désactivée pendant blocage ou exécution), §14.6 (dossier supprimé ou introuvable au moment de la reprise), §14.4/G9 (annulation), §14.9 (configuration pendant exécution ou reprise), §14.12 (intervalle de scan — la latence de reprise en découle).
- Traçabilité : chaque reprise journalisée (§12 « Reprises ») avec date et nature, sans identité d'acteur (D16).
- Implémentation prévue : matrice position × nature d'interruption testée ; sonde d'idempotence (double tick ⇒ un seul lancement) ; sonde à deux processus sur deux reprises concurrentes (méthodologie E8.7) ; vérification de la cohérence drapeau/marqueur latéral (D11).