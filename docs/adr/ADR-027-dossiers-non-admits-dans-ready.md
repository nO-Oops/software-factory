# ADR-027 — Dossiers partiellement déposés dans ready : admission, éligibilité et retour en backlog

- **Date** : 2026-12-19
- **Statut** : accepté (décision D27, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

Le point 13 du §14 du cadrage V2 laissait ouverte la gestion des dossiers partiellement déposés dans `ready`. Le §4.2 établit l'exigence (description et critères d'acceptation vérifiés avant admission ; dépôt direct soumis aux mêmes contrôles), confirmée par le critère du §15, mais ne dit pas ce qui se passe quand le contrôle échoue. Les cas possibles : dossier sans `feature.yaml`, fiche incomplète, clé inconnue (lecture rejetée, décision D7), fichier illisible, copie en cours au moment du tick. La doctrine entre alors en tension : la position physique est la source de vérité (§9.2), or un dossier incomplet gît physiquement dans `ready` sans être électible. Trois ancres textuelles résolvent la tension : l'interdiction 2 du §3.6 ne vise le retour arrière qu'« en cours de parcours » ; « l'arrivée dans le workflow n'est pas un arc » (§3.6) ; en `backlog`, aucun fichier descriptif n'est obligatoire (§4.1). Le §9.3 fournit le moule d'exécution : déplacements réalisés exclusivement par Software Factory, contrôlés, atomiques, traçables, et « un déplacement manuel ne constitue jamais une autorisation ». Domaine vierge côté code : aucune logique d'admission en V1.

## Décision

1. L'admission est un verdict d'éligibilité recalculé à chaque tick du scanner (§10), jamais un état stocké : aucun champ ajouté au contrat clos du §9.4 (D23), aucun répertoire ajouté à l'arborescence du §9.1, doctrine du calculé-non-stocké (E8.2). Un dossier non conforme reste physiquement dans `ready` ; il n'est pas électible (§5.2).
2. Le dossier non admis est écarté de l'élection avec trace : motif consigné aux journaux sous la catégorie existante « Refus et motifs » (§12 — élargissement sémantique signalé) et rendu visible dans l'interface (§13). L'ordre alphabétique du §5.2 demeure parmi les admis ; aucun blocage tête de file. La revalidation au tick suivant restaure l'éligibilité dès complétion (cadencement 60 s, D26).
3. Quatre voies de remède : compléter sur place (fenêtre de mutation ouverte jusqu'à `analysis`, §4.2/§9.4) ; retour en `backlog` ; annulation depuis l'interface (§4.5, D22) ; suppression manuelle. La suppression d'un dossier jamais admis ne déclenche aucune reconstruction (§11.2) : les traces de non-admission ne sont pas des événements de mouvement et n'alimentent pas la reconstruction.
4. Le retour en `backlog` est une décision humaine explicite depuis l'interface (§13), exécutée par Software Factory de manière contrôlée, atomique et tracée (§9.3), consignée sous « Déplacements de dossiers » (§12, critique depuis D24 : l'événement précède le mouvement). Ce n'est pas une transition : correction d'une arrivée prématurée, famille des arrivées (§3.6) ; aucun arc, répertoire ou interdiction ajouté au graphe ; l'interdiction 2 reste inchangée.
5. Le retour est réservé aux dossiers jamais admis. Un dossier admis mais non démarré n'est pas retournable : son évolution passe par une nouvelle fonctionnalité dans `backlog` (§4.3), son abandon par l'annulation (§4.5). Extension écartée au périmètre étroit du point 13 — règle nette, doctrine « évolution = nouvelle fonctionnalité » ; révision possible par nouvel ADR.
6. Un glisser-déposer manuel vers `backlog` ne constitue jamais une autorisation (§9.3) : le déplacement manuel reste une anomalie avec remise en place (§3.6, §11.1). Le §11.1 est ainsi préservé intact.
7. Canaux de contrôle : pour le passage décidé depuis `backlog`, contrôle en amont (la décision d'admission est refusée tant que les données manquent, le dossier reste en `backlog`) ; pour le dépôt direct, constat après coup par le scanner. Même traitement aval.
8. L'incomplétude transitoire (copie en cours, YAML tronqué) est tolérée par le cadencement et l'idempotence (§10) ; mécanismes de stabilisation et attestation « jamais admis » au moment du renvoi relèvent de la conception technique.

## Conséquences

- Point 13 du §14 résolu ; §4.2 complété de cinq paragraphes, §5.2 qualifié (éligibles), puce d'admission du §10 renvoyée au §4.2, ligne « Interface utilisateur » du §13 enrichie (retours en `backlog`), critère compagnon ajouté au §15 ; spécification en révision 0.12.
- Un dossier jamais admis n'est ni élu ni perdu : auto-guérison par complétion, pause constructive par le retour, sortie définitive par l'annulation ; le ping-pong dépôt/retour est bénin, sans compteur (§8.2).
- Réparations de cohérence assumées au-delà du littéral : qualification du §5.2, complément de la ligne §13, renvoi du §10, élargissement sémantique de « Refus et motifs » — réversibles.
- Inchangés : graphe du §3.6 et ses sept interdictions, arborescence du §9.1, contrat `feature.yaml` (D23), §11.1, catégories critiques du §12.
- Domaine vierge côté code : aucune logique d'admission en V1, rien à hériter.
- Alternatives écartées : glisser manuel toléré (casserait le §11.1), retour automatique (heurterait la doctrine des mouvements sous autorisation humaine), répertoire d'attente tiers, champ « admis » stocké, qualification anomalie d'intégrité, écartement silencieux, blocage tête de file, annulation/suppression comme seules voies de sortie, différé total en conception technique.
- Preuves prévues : sonde de dépôt non admis (écartement tracé, visibilité), sonde de retour via interface (mouvement contrôlé, journal complet, redéploiement revalidé), sonde d'auto-guérison (complétion puis revalidation au tick suivant) — méthodologie E8.7.
