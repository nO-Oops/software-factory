# ADR-033 — Périmètre V2 limité à la racine du projet ; suppression avant gel détaillée

- **Date** : 2026-12-20
- **Statut** : accepté (décision D33, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

La relecture croisée du corpus documentaire (lot D32) avait laissé trois points à l'arbitrage du propriétaire :

1. Coexistence V1/V2 : les deux versions étaient évoquées autour de la racine `projects/` et du nom de fichier `project.yaml`, avec des sémantiques différentes ; la collision terminologique sur `blocked` n'était traitée nulle part. L'arbre du §9.1 de la spécification démarrait précisément de `projects/`, laissant croire que l'usine V2 opererait au niveau du conteneur.
2. Le §11.2 promettait de restaurer « la description et les critères d'acceptation […] tels qu'au gel de l'analyse (§4.3) », ce qui présuppose une entrée en `analysis` ; pour un dossier supprimé alors qu'il était en `backlog` ou en `ready` (jamais gelé), aucune catégorie de journal (§12) ne portait ce contenu — la source de la reconstruction restait indéterminable.
3. La numérotation des jalons allait de E0→E8 à E10 sans trace de E9.

Arbitrages du propriétaire (2026-12-20) : E9 est un créneau **réservé** ; l'usine opère à la **racine du projet**, `projects/` n'étant que le dossier parent qui **ne doit pas être parcouru** ; le §11.2 peut être détaillé dans le sens proposé (identité + position + `feature.yaml` vide, compléments humains).

## Décision

1. Périmètre opérationnel : l'arbre du §9.1 est redessiné depuis la racine du projet (`mon-projet/`) ; la mention `projects/` est ôtée de l'exemple. Un paragraphe « Racine du projet » établit que la racine du projet constitue le périmètre opérationnel exclusif et que le dossier parent hébergeant les racines est hors périmètre : jamais parcouru par le scanner, Temporal, l'interface ni aucun traitement. La coexistence et la migration avec des arborescences préexistantes en sont dissoutes — l'usine n'a pas à connaître le dossier parent.
2. §10 : la première responsabilité du scanner est confinée — « parcourt les répertoires du workflow, strictement confinés à la racine du projet ».
3. §11.2 : le paragraphe « Reconstruction » est qualifié (« pour un dossier ayant atteint `analysis`… ») et un paragraphe « Suppression avant gel » est ajouté : identité et position rétablies depuis le journal des déplacements, `feature.yaml` vide conforme au contrat minimal (§9.4), régime des dossiers non admis (§4.2 — visible, non électible, complétion par la voie établie, disposition humaine explicite), aucune réécriture automatique, aucune invention de contenu.
4. §15 : deux critères compagnons (périmètre de parcours ; non-électibilité après reconstruction avant gel).
5. Jalon E9 : réservation consignée dans les notes techniques annexes de DECISIONS.md — fait de roadmap, sans décision propre.

## Conséquences

- Spécification en révision 0.18 ; la liste des sujets laissés ouverts par l'ADR-032 est intégralement soldée (E9 ✓ réservé, périmètre ✓, §11.2 ✓, clés YAML inconnues ✓ corrigées au commit `85c3a10`).
- Lot des plus sobres : aucune topologie changée, aucun arc, aucun contrat (§9.4) modifié, aucune catégorie de journaux (§12) neuve, aucune valeur chiffrée ajoutée.
- Alternatives écartées : maintenir un scanner V2 au niveau du conteneur `projects/` (réintroduirait un couplage au conteneur et relancerait la question V1/V2) ; inventer un contenu de reconstruction avant gel (verrait le principe « aucune identité fabriquée » du §11.1 et la doctrine D27 des dispositions humaines) ; donner au E9 une décision propre (simple fait de numérotation).
- Preuves prévues : relecture croisée ciblée — plus aucune mention `projects/` dans l'arbre du §9.1, confinement présent au §10, cas avant-gel couvert au §11.2, compagnons présents au §15, cohérence de la ligne D33 entre DECISIONS.md, index ADR et corps de l'ADR — méthodologie E8.7.