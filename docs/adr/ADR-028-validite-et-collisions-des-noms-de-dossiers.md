# ADR-028 — Validité et collisions des noms de dossiers de fonctionnalités

- **Date** : 2026-12-19
- **Statut** : accepté (décision D28, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Complété par** : ADR-060 (décision D60 — collision d'identité entre positions : index global
  nom → positions, constat `collision-identite:<nom>`, aucune intention, disposition humaine
  explicite par `localiser_unique`/`FonctionnaliteAmbigueError`) — corps inchangé.

## Contexte

Le point 14 du §14 du cadrage V2 laissait ouverts le traitement des collisions de noms et des noms de dossiers invalides. Le nom du dossier constitue l'identifiant unique de la fonctionnalité (§2, principe 3 ; §4.1 ; exclusion motivée du §9.4) : il sert de clé aux journaux, d'identifiant aux workflows Temporal (D12), de nom d'origine à la reconstruction (D24) et de base au tri alphabétique de l'élection (§5.2). La V2 a fondu en un seul champ ce que la V1 séparait : un slug machine strict (`^[a-z0-9]+(?:-[a-z0-9]+)*$`, 64 caractères au plus, immuable, décision D6) et un libellé libre (simple suppression des espaces, 200 caractères au plus), sans aucune normalisation Unicode ni repli de casse dans le code V1. Les collisions naissent d'équivalences : jumelles NFC/NFD coexistant sur APFS (normalisation préservée), casse (APFS par défaut insensible à la casse, Linux sensible), caractères invisibles. La portée « au sein du projet » de l'unicité (§4.1) tend à heurter la lecture de D12 (workflow identifié par l'identifiant de la fonctionnalité). Le renommage étant interdit (§4.1), une faute de nommage est éternelle. Enfin, l'ordre alphabétique du §5.2 était privé de règle de collation (réserve héritée de l'analyse critique, défi C3).

## Décision

1. Un nom de dossier de fonctionnalité est valide s'il se compose exclusivement de lettres latines (accents compris), de chiffres, d'espaces, de tirets et de soulignés (§4.1). Sont interdits : caractères de contrôle, barre oblique, point en toute position, espaces et tirets en bordure, vide après suppression des espaces, dépassement de 100 points de code, noms réservés minimaux d'exploitation (CON, PRN, AUX, NUL, COM1 à COM9, LPT1 à LPT9). La borne s'exprime en caractères ; sa traduction en octets relève de la conception technique.
2. Toute comparaison d'égalité ou d'unicité s'effectue sur la forme canonique NFC avec repli déterministe de la casse ; les octets physiques ne sont jamais réécrits — on canonlise pour comparer, pas pour muter (§4.1).
3. L'unicité est insensible à la casse ; l'ordre d'élection demeure fondé sur les points de code (§4.1, §5.2).
4. L'unicité reste définie au sein du projet (§4.1) ; l'identification des workflows Temporal combine le contexte du projet et l'identifiant de la fonctionnalité, composition diffrée en conception technique — clarification de la lecture de D12, corps de la décision inchangé.
5. La validité du nom est une condition d'admission supplémentaire (§4.2) : création depuis l'interface gardée en amont ; dépôt manuel constaté après coup par le scanner ; nom invalide dans `ready` : défaut d'admission, motif tracé sous « Refus et motifs » (§12), visible (§13) ; dans `backlog`, toléré mais exposé, consigné une fois, suivi jusqu'à résolution, sans répétition aux ticks (mécanisme diffré).
6. Le renommage reste interdit (protection des journaux critiques D24, des identifiants Temporal D12 et du nom d'origine de la reconstruction D24) : un nom erroné se surmonte par annulation et recréation (§4.5) ou par suppression et recréation ; une tombe `completed` conserve durablement un nom fautif (assumé, cosmétique).
7. Un couple de jumeaux équivalents est exposé à l'interface ; les deux dossiers ne sont pas admis tant que la disposition humaine n'est pas intervenue (annulation ou suppression de l'un des deux) ; aucun départage automatique n'est prévu (esprit D16).
8. L'ordre d'élection du §5.2 est l'ordre déterministe des points de code (réserve de collation soldée) ; les artefacts internes aux dossiers (tels que `.DS_Store`) sont ignorés par politique ; l'extension aux autres écritures est écartée pour l'instant, réversible par amendement.

## Conséquences

- Point 14 du §14 résolu ; §4.1 complété de cinq paragraphes, troisième contrôle d'admission ajouté au §4.2, tri du §5.2 qualifié, critère compagnon ajouté au §15 ; spécification en révision 0.13.
- Identité protégée de bout en bout : journaux, identifiants Temporal, reconstruction D24, ordre d'élection reproductible.
- Réparations et propositions assumées au-delà du littéral : accusation de la composition Temporal (lecture de D12, corps inchangé), qualification du tri §5.2 (solde du défi C3), liste minimale des noms réservés d'OS, borne de 100 points de code (chiffre proposé, ajustable) — réversibles.
- Faille adjacente signalée mais non réparée ici : la trace de non-admission de D27 pourrait se répéter aux ticks ; le principe « consigné une fois, suivi jusqu'à résolution » posé pour les noms invalides en `backlog` invite à un analogue pour les états D27 — micro-amendement futur ou instruction utilisateur.
- Inchangés : graphe du §3.6 et ses sept interdictions, arborescence du §9.1, contrat `feature.yaml` (D23), §11.1, catégories critiques du §12.
- Alternatives écartées : slug strict à la V1 (interdirait l'accentuation française), liste noire pure (laisserait passés invisibles et homoglyphes), unicité globale (interdirait la réutilisation légitime inter-projets), renommage autorisé (orphanerait l'historique), départage automatique des jumeaux (arbitrage opaque), collation locale pour l'élection (ordre non reproductible), différé total en conception technique.
- Preuves prévues : sonde de nom invalide (défaut d'admission, trace, visibilité), sonde de jumeaux NFC/NFD (exposition, double attente, disposition humaine), sonde d'ordre des points de code (file stable et reproductible) — méthodologie E8.7.