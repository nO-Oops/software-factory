# Cahier de cadrage fonctionnel
## Software Factory V2 — E10
**Version :** 0.39
**Date :** 28 décembre 2026
**Statut :** Cadrage fonctionnel — décisions consolidées

**Révisions :**

- **0.39** (2026-12-28) — Création d'une fonctionnalité depuis l'interface (décision D62, ADR-062 — précise §4.1/§12/§13, complète D28 et D60) : la seconde voie d'arrivée annoncée par le §4.1 est **implémentée** — formulaire explicite de l'écran projet (nom obligatoire, description facultative), dossier `backlog` créé par Software Factory sous verrou projet sans écrasement possible ni lien symbolique suivi ; garde-fous **en amont** (nom valide, unicité du nom dans **tout** le projet en forme canonique NFC avec repli de casse — aucune création n'aggrave une collision d'identité, description conforme au contrat) ; la description renseignée est écrite dans `feature.yaml` (critères d'acceptation nuls), vide le dossier est nu ; la création est **tracée** dans la catégorie « Déplacements de dossiers » avec une source nulle et la cible `backlog` (l'identité devient connue du journal — une suppression ultérieure relève du §11.2) ; ni signal ni intention, le passage à `ready` reste une décision explicite distincte. Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.38** (2026-12-28) — Réparation d'un déplacement manuel différée pendant une exécution Goose (décision D61, ADR-061 — précise §11.1/§8.5/D25, complète D24 et D25) : un dossier déplacé manuellement alors qu'une exécution Goose est ouverte pour la fonctionnalité n'est **pas remis en place tant que l'exécution n'est pas terminée** — le verrou des mouvements ne borne pas le processus Goose, qui peut encore écrire dans son répertoire. L'état « exécution ouverte » est **dérivé du journal** (démarrage sans événement de fin, D24/D25 — aucune lecture d'état Temporal) ; le constat persistant de déplacement manuel mentionne le report et **aucune intention `remise_en_place` n'est émise** pendant l'exécution ; l'intention est émise au tick suivant après la fin de l'exécution (ou le constat se résout si la position est redevenue cohérente). Une intention déjà `pending` est **différée** (statut `differe`, D57 — conservée, réessayée au cycle suivant) et la primitive de remise en place refuse avant toute trace. La reconstruction (§11.2) n'est pas touchée. Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.37** (2026-12-28) — Collision d'identité entre positions (décision D60, ADR-060 — précise §4.1/§9.2, complète D28) : un même nom présent dans **plusieurs positions** du workflow constitue une **collision d'identité** — constat persistant global `collision-identite:<nom>` (catégorie « Refus et motifs »), **aucune intention ni mouvement automatique** pour ce nom (élection comprise), disposition humaine explicite requise (retrait ou renommage manuel de l'une des copies). Tant que la collision n'est pas résolue, toute action automatique ou humaine visant ce nom est refusée avec un motif explicite — aucune copie n'est jamais choisie arbitrairement. Le constat est résolu au tick suivant lorsque l'unicité est rétablie. Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.36** (2026-12-28) — Annulation traitée dès la fin normale de la Recipe (décision D59, ADR-059 — précise §4.5/§3.6/D22, complète D22) : l'annulation reçue pendant une Recipe est traitée **immédiatement après la terminaison normale de celle-ci** — avant la prise en compte de la désactivation, la validation, le routage, l'ouverture d'une porte humaine et tout mouvement intermédiaire vers l'étape suivante — comme après une validation, avant tout routage ou porte. La Recipe en cours va toujours à son terme ; le mouvement vers `cancelled` est direct, sans étape intermédiaire, et lève l'arrêt global si la fonctionnalité était en `blocked`. Une annulation demandée interrompt une reprise depuis `blocked` (départ direct en `cancelled`). Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.35** (2026-12-28) — Commandes humaines durables (décision D58, ADR-058 — précise §7.3/§12/D24, complète D52) : une approbation ou un refus est une **commande durable** consignée **d'abord** au journal (D24) sous un identifiant `decision_id` avec l'état de livraison `en_attente` ; le signal Temporal porte le `gate_id` (D52) **et** le `decision_id` ; l'issue est consignée en accusé (même catégorie, même `decision_id`) : `livree`, `non_livree` (aucun workflow ouvert — définitif) ou `en_attente` (Temporal injoignable ou accusé non consigné — réessayé au cycle suivant par la réconciliation du lanceur, y compris après redémarrage). Le workflow ignore silencieusement un signal rejoué avec un `decision_id` déjà reçu (idempotence) ; l'interface n'annonce un succès que lorsque la trace durable et la livraison sont acquises. Aucune catégorie de journaux nouvelle, D16 inchangé, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.34** (2026-12-28) — Protocole durable de démarrage (décision D57, ADR-057 — précise §3.6/§5.1/D12/D39, complète D40) : l'intention d'élection `pending` est le **journal de bord du lancement** ; une défaillance technique du démarrage Temporal (serveur indisponible, timeout, erreur réseau) n'est **pas** une intention périmée — elle diffère la consommation (l'intention reste `pending`, réessayée au cycle suivant), le mouvement déjà effectué n'est pas rejoué. Un dossier déjà déplacé dans une étape d'exécution par une tentative antérieure (échec de démarrage, crash avant clôture de l'intention) est repris de manière **idempotente** : mouvement non rejoué, seul le démarrage du workflow est retenté, workflow jamais dupliqué (exactement-fois natif ; un workflow déjà ouvert solde l'intention), étape désactivée entre-temps → lancement périmé rejeté, autre occupant apparu → attente silencieuse. La reprise de lancement ne consomme ni la séquentialité (§5.1) ni le plafond global. Les signaux `reprise`/`desactivation` sont différés de la même façon si Temporal est injoignable. Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.33** (2026-12-27) — Intention de désactivation relue à la fin de la Recipe (décision D56, ADR-056 — précise §3.5/§3.6/D20, complète D21) : le signal de désactivation est une **notification de changement**, pas une décision irréversible ; à la fin normale de la Recipe, la configuration effective est **relue** (§3.5 — seule la dernière configuration effective s'applique) et l'étape occupée y est vérifiée : si elle a été **réactivée** pendant la Recipe, l'intention périmée est ignorée (trace technique « intention périmée », catégorie existante) et la fonctionnalité poursuit selon le graphe courant ; si elle est **toujours désactivée**, le traitement D21 s'applique (mouvement vers `blocked` après terminaison normale de la Recipe, `position_pre_blocage` consignée, attente durable). Plusieurs modifications successives pendant une Recipe (désactivation, réactivation, réorganisation) sont réduites à la dernière configuration effective. Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.

- **0.32** (2026-12-27) — Reprise d'une étape désactivée (décision D55, ADR-055 — précise §3.6/§8.4, complète D21) : la garde du §3.6 (la position pré-blocage doit figurer dans le graphe effectif du projet) est vérifiée **à la consommation de l'autorisation de reprise** par le lanceur — l'intention `REPRISE_BLOQUEE` est rejetée avec un motif clair si l'étape est désactivée (aucun signal, aucun démarrage de workflow, aucun événement « Reprises » ; l'autorisation reste non soldée et la reprise redevient possible à la réactivation de l'étape, sans sortie automatique) — puis **revérifiée juste avant le mouvement** `blocked → position pré-blocage` (primitive de mouvement sous verrou, activité, workflow). En cas de refus, le dossier demeure en `blocked`, le motif est consigné (« Refus et motifs ») et affiché (constat persistant `reprise-etape-desactivee:<nom>`, carte de la fonctionnalité bloquée, route de reprise refusée sans autorisation consignée) ; les deux chemins sont couverts — workflow Temporal encore ouvert et redémarrage d'un workflow fermé. Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.31** (2026-12-27) — Réconciliation des processus orphelins au démarrage (décision D54, ADR-054 — précise §8.5/D25, amende D43) : au démarrage du service, avant le scanner et le lanceur, et avant toute nouvelle exécution (garde mémoïsée par racine dans l'activité d'exécution), chaque exécution démarrée sans événement de fin est rapprochée de la réalité — lecture stricte du journal, suivi `runs/<run-id>.json` validé (lien symbolique refusé), inspection du groupe de processus, garde anti-réutilisation d'identifiant (identité établie seulement si pid/pgid cohérents **et** démarrage dans une fenêtre horodatée bornée). Groupe absent → clôture technique sans signal ; leader vérifié ou descendants orphelins du groupe → escalade complète (SIGTERM, délai borné, SIGKILL), groupe confirmé vide, fin forcée tracée avec les crans ; identifiant réutilisé par un processus sans rapport → aucun signal, clôture et signalement ; identité non établie → **blocage sûr** (constat persistant `reconciliation:<run-id>` dans une catégorie existante, exécution laissée ouverte, aucune nouvelle exécution autorisée et service non démarré tant que la condition n'est pas levée). Aucun signal n'est jamais émis sur la seule foi d'un identifiant potentiellement réutilisé ; la fenêtre entre création du processus et persistance de ses métadonnées est réduite (persistance immédiate). Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.30** (2026-12-27) — Arrêt effectif d'une exécution Goose (décision D53, ADR-053 — précise §8.5/D25, amende D43) : l'arrêt depuis l'interface passe par l'annulation de l'activité d'exécution (heartbeat) ; la demande déclenche l'escalade réelle sur le groupe de processus (SIGTERM, délai borné, SIGKILL), la terminaison de l'arbre est **confirmée** (processus terminé, crans d'escalade et fin forcée consignés au journal) avant tout rejeu ou mouvement ; l'étape interrompue est ensuite rejouée exactement une fois — un signal d'arrêt déjà consommé n'entraîne jamais de relance en boucle. Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.29** (2026-12-27) — Portes humaines identifiées par étape et par run (décision D52, ADR-052 — précise §7.3/§7.4/D30, complète D39 et D47) : une porte humaine est un objet identifié `id = <étape>#<run_id>` (run de la Recipe validée), ouvert après verdict déterministe valide en modes `humain`/`mixte`, fermé à la décision consommée ou au blocage, interrogeable par l'interface (query Temporal `porte_humaine`) ; les signaux `approbation`/`refus` portent le `gate_id` de la porte et ne sont consommés que par elle — toute décision orpheline (sans `gate_id`, d'une porte close/ancienne, reçue pendant une Recipe, un blocage ou une étape automatique) est sans effet et consignée rejetée dans la catégorie « Décisions humaines » (§12) ; les boutons approbation/refus ne sont affichés que si la porte est ouverte pour l'étape courante, et les routes les refusent sans signal ni consignation sinon ; les décisions consignées portent la référence de porte (`gate_id`, `etape`, `run_id`) ; les ordres globaux (annulation, arrêt, désactivation) restent non liés à une porte. Aucune catégorie de journaux nouvelle, aucun compteur métier, aucun contrat §9.4 ou graphe modifié.
- **0.28** (2026-12-27) — Critères de validation structurés et évalués critère par critère (décision D51, ADR-051 — précise §7.1/D30, complète D50) : deux natures formalisées (contrôles déterministes exécutables du **catalogue fermé** `livrable_present` / `exigences_gelees_lisibles`, évalués sur des faits observables avec preuve ; dimensions d'appréciation au verdict toujours `requires_human`), verdict par critère (`passed` / `failed` / `not_applicable` / `requires_human`, preuve ou motif), plancher §3.1 (Recipe conclue + marqueur livrable) distinct des critères, configuration `controles` + `appreciations` en remplacement de `criteres` (bloc configuré pris en entier ; appréciations en mode automatique refusées au chargement ; dimensions du squelette « le cas échéant » — modes humain/mixte seulement), événement « Résultats des validations » structuré (§12, catégorie inchangée) et affichage des verdicts à la porte humaine. Aucun critère métier nouveau n'est inventé ; aucun changement de graphe, de contrat §9.4 ou de catégorie §12.
- **0.27** (2026-12-27) — Contexte de validation épinglé au début de l'étape (décision D50, ADR-050 — précise §7.1) : au lancement de chaque étape, la Software Factory résout un **instantané immuable** — référence de Recipe, empreinte du manifeste (meilleur effort), mode, checklist effective (contenu configuré ou squelette, avec sa source), livrable attendu et drapeau des exigences gelées — transporté par le workflow et consommé tel quel par la validation ; une modification de configuration intervenue pendant la Recipe ne change ni le mode ni les critères appliqués au verdict de l'étape, la nouvelle configuration s'appliquant à l'étape suivante (D20) ; seul le graphe de routage est relu à la borne ; le contexte est persisté dans le suivi technique du run et les critères réellement utilisés sont tracés à l'événement de validation (§12, catégories existantes). Aucune topologie, aucun arc, aucun contrat §9.4, aucune catégorie de journaux (§12) touché.
- **0.26** (2026-12-27) — Règle de routage de l'étape `test` (décision D49, ADR-049 — précise §3.3 et §3.6) : « test concluant » et « correction nécessaire » sont définis par le **verdict déterministe** de `validate_step` (§7.1, D30 — Recipe conclue, livrable présent, exigences gelées disponibles, puis critères structurés) ; le test concluant suit l'**unique successeur effectif hors `correction`** du graphe (`test → delivery` dans le graphe par défaut — plus de destination codée en dur) ; le test non concluant suit `correction` lorsque l'arc effectif existe (§3.3), sinon l'échec fonctionnel suit le §8.4 (`blocked` + reprise) ; les portes humaines (mode humain/mixte) s'appliquent après le contrôle automatique et ne changent pas la cible. Aucune topologie, aucun arc, aucun contrat §9.4, aucune catégorie de journaux (§12) touché.
- **0.25** (2026-12-27) — Invariants d'un graphe exécutable (décision D48, ADR-048 — amende le §3.5 et précise §3.4/§3.6) : le graphe effectif d'un projet est validé **au chargement de la configuration** (doctrine D7) — `delivery` reste obligatoirement activée (ancre §7.4/D30 ; couvre « toutes les étapes désactivées ») ; `ready` et toute étape activée hors `test` ont un successeur effectif unique ; la branche `test` exige le succès vers `delivery` et, si `correction` est activée, la boucle `test ↔ correction` complète ; toute étape activée est atteignable depuis `ready` ; aucun arc sortant de `delivery` ; tout arc arrière formant un cycle autre que `correction → test` est refusé. §3.5 amendé : un retour vers une étape antérieure passe par la porte humaine (refus/échec → `blocked` → reprise) et non par un arc arrière permanent. Aucune topologie, aucun contrat §9.4, aucune catégorie de journaux (§12) touché.
- **0.24** (2026-12-27) — Formulaires d'administration refondus et publication par route dédiée (décision D47, ADR-047 — amende D46 / ADR-046, précision de la révision 0.23) : la création (`/usine/administration`) et la modification (`/usine/<slug>/modifier`) d'un projet sont des **formulaires miroir** incluant la **sélection des Recipes par étape** (boutons radio natifs, zéro JavaScript — D3 ; pré-cochage sur le défaut global en création, sur les valeurs effectuelles en modification ; seuls les écarts au défaut global sont persistés en `surcharges.recipes`, §3.4/D44 ; validation des motifs D42 et de la présence au stock avant tout effet de bord ; anomalies d'agencement du stock affichées telles quelles). La section « Déposer une Recipe » est retirée des formulaires : le dépôt passe par la **route dédiée `POST /usine/publication`** (write-once §9.2, oracles Goose, empreinte SHA-256, journal global `logs/config-changes.jsonl`) — **sans formulaire navigateur pour le moment** (limite connue de la version 0.2.0). §9.1 (paragraphe « Stock atelier de Recipes ») précisé en conséquence. Aucune topologie, aucun arc, aucun contrat §9.4, aucune catégorie de journaux (§12) touché.
- **0.23** (2026-12-27) — Recipes au niveau de l'application (décision D46, ADR-046) : le dossier `recipes/` est retiré de l'arbre projet — la racine close ne conserve plus que `states/`, `project.yaml` et `.orchestrator/` (§9.1 amendé ; squelette, détection §10 et contrôle d'intégrité §11 alignés) ; les Recipes vivent dans un **stock atelier unique** au niveau de l'application (`storage.recipes_root`), une seule version disponible par étape, partagée par tous les projets — sélection §6.1 et résolution §6.2 amendées (référence `<bundle>@<libellé>[#<sha256>]` résolue depuis le stock ; épinglage au lancement D29 inchangé) ; publication write-once et empreintes SHA-256 (§9.2) inchangées, traçage au journal global `logs/config-changes.jsonl` (complétant D44) ; formulaire d'administration inchangé pour le moment. Aucune topologie, aucun arc, aucun contrat §9.4, aucune catégorie de journaux (§12) touché.
- **0.22** (2026-12-26) — §9.1 amendé (décision D45, ADR-045) : les douze dossiers de positions du workflow sont regroupés sous `states/` à la racine du projet — racine allégée (`states/`, `recipes/`, `project.yaml`, `.orchestrator/`) ; arbre clos §5.1 et contrôle d'intégrité §11 inchangés ; la position métier reste dérivée du chemin physique (§9.2/D17) — le nom du répertoire porteur demeure l'un des douze noms du catalogue (§3.1) ; les racines plates antérieures à l'ADR-045 ne sont pas gérées (aucune migration — propriétaire confirmé le 2026-12-26) ; point d'assemblage centralisé des chemins de positions en conception technique. Aucune topologie, aucun arc, aucun contrat §9.4, aucune catégorie de journaux (§12) touchés.
- **0.21** (2026-12-21) — Prérequis d'E10, arbitrages du propriétaire (décisions D37 et D38, ADR-037 et ADR-038) : Recipes par projet — dossier `recipes/` siégeant à la racine de chaque projet géré (§9.1), non partagé entre projets ; immuabilité write-once avec empreintes SHA-256 calculées par la Software Factory à la publication, référence `<chemin-relatif-au-projet>@<libellé-de-version>#<sha256>` consignée telle quelle aux journaux d'exécution (§6.1, §6.2, décision D29) ; la sélection puise dans le dossier propre au projet (§6.1) ; le scanner exclut `recipes/` de la détection des fonctionnalités (§10) ; le contrôle d'intégrité le reconnaît comme élément attendu de la racine (§11) ; le confinement V1 lui est applicable (§11.3) ; agencement interne diffré à la conception technique ; à terme, intégration via l'interface d'administration à la création du projet. Disponibilité de Goose — plancher 1.57.0, installation par binaire autonome, faux-exécuteur déterministe derrière le contrat G2 pour la CI continue, Goose réel réservé à la recette, doctrine anti-dérive (`goose update` interdit en recette) (ADR-038). Aucune topologie, aucun arc, aucune interdiction, aucune catégorie de journaux neuve (§12), aucun contrat §9.4 modifié.
- **0.20** (2026-12-21) — Clarifications éditoriales post-relecture croisée (décision D35, ADR-035) : légende du §3.1 précisant que la numérotation décrit le parcours nominal (§3.2) et non un paramètre configurable (graphe de transitions autorisées, D13) ; §6.2 recentré — la référence de Recipe est consignée telle quelle, pour chaque lancement, aux journaux d'exécution (§12, catégories existantes, sans catégorie neuve, D29), la structure propre de la tâche d'exécution côté orchestrateur relevant de la conception technique (§16), ce qui casse la boucle de renvois §6.2 ↔ §9.4 ; exclusion du §9.4 alignée (renvois §12 et §6.2) ; colonne « Échec fonctionnel » du §8.4 renommée « Échec fonctionnel ou refus humain » et cellule `delivery` complétée (échec de contrôle déterministe en `delivery`, possible par surcharge projet §7.1 : règle générale `blocked`) ; nullités de `description` et `criteres_acceptation` au §9.4 reformulées « dès l'admission dans `ready` (§4.2) », alignées sur la phrase d'ouverture du contrat et le régime des dossiers non admis (§4.2, §11.2). Aucune topologie, aucun arc, aucune interdiction, aucune catégorie de journaux neuve, aucune valeur chiffrée, aucun contrat §9.4 élargi.
- **0.19** (2026-12-20) — Arbitrage post-E8 sur le `project.yaml` racine (décision D34, ADR-034) : le §9.1 définit le fichier siégeant à la racine du projet — descripteur du projet lui-même, reprenant le contrat du manifeste V1 (D2, D6 à D9), distinct du `feature.yaml` par fonctionnalité (§9.4) ; exemple fourni par le propriétaire (`projects/portail-co/`) ; le dossier conteneur hébergeant les racines reste hors périmètre de parcours (D33 inchangé) ; évolution éventuelle du schéma diffrée à la conception technique. Aucune topologie, aucun arc, aucun contrat §9.4, aucune catégorie de journaux (§12) touchés.
- **0.18** (2026-12-20) — Arbitrages de clôture, suite du lot D32 (décision D33, ADR-033) : périmètre opérationnel V2 fixé à la **racine du projet** — l'arbre du §9.1 est redessiné depuis cette racine, la mention du dossier parent `projects/` ôtée de l'exemple, et le dossier parent déclaré hors périmètre : jamais parcouru par le scanner, Temporal, l'interface ni aucun traitement (§9.1, §10) ; toute question de coexistence ou de migration avec des arborescences parentes est dissoute par cette règle ; §11.2 détaillé pour la **suppression avant gel** — identité et position rétablies depuis le journal des déplacements, `feature.yaml` vide conforme au contrat (§9.4), régime des dossiers non admis (§4.2), compléments par disposition humaine explicite, aucune invention de contenu ; deux critères compagnons ajoutés au §15. Aucune topologie, aucun arc, aucun contrat (§9.4), aucune catégorie de journaux (§12) touchés.
- **0.17** (2026-12-20) — Corrections de clôture (décision D32, ADR-032) : lexique graphe assumé au §3.4 — le paramètre « Ordre des étapes » (vestige de la liste ordonnée, en contradiction avec D13) cède la place aux « transitions autorisées entre les étapes activées (graphe : nœuds et arcs, §3.6) », avec paragraphe doctrinal ; §3.5 (« modification du graphe »), interdiction 2 et critère du §15 alignés ; verbe du scanner aligné sur D12 au §10 (« émet les intentions », sans déclencher lui-même les traitements) ; phrase Git du §13 qualifiée en conditionnel prospectif (aucune étape du cadrage courant n'assigne d'opérations Git ; la garde-fou « activités Temporal exclusivement, jamais Goose » est conservée) ; point 7 du §14 annoté partiellement spécifié (D12), solde diffré en conception technique — la formule « §14 intégralement résolu » de la révision 0.15 est rectifiée ; préambule du §14 et date de l'en-tête mis à jour. Aucune topologie, aucun arc, aucun contrat (§9.4), aucune catégorie de journaux (§12), aucune interdiction touchés.
- **0.16** (2026-12-20) — §12 complété d'une règle d'écriture des journaux (décision D31) : un constat persistant est consigné une fois et suivi jusqu'à sa résolution, sans répétition aux ticks du scanner ; l'interface reflète l'état courant recalculé et non des événements répétés ; renvoi ajouté au §4.2 (dossier non admis) ; aucune catégorie ni criticité neuve (ADR-031).
- **0.15** (2026-12-20) — §7 précisé : critères de validation par type de tâche (décision D30) — squelette uniforme des jeux de critères ; matrice des modes par défaut (humain pour `analysis`, `specifications`, `architecture` ; automatique pour `development` et `correction` ; mixte pour `test` ; humain pour `delivery`, ancré §7.4) ; échec de contrôle automatique traité comme échec fonctionnel (§8.1), absorbé par la reprise existante (§8.2), aucun chemin neuf ; contrôles exécutés par Software Factory via Temporal, jamais par la Recipe évaluée ; critères et modes épinglés à chaque lancement comme les références de Recipes (D29), surcharge projet sans atteinte à l'ancre §7.4 ; frontière explicite avec les critères d'acceptation gelés (§4.3) ; sortie de boucle test↔correction définie par les critères de `test`, sans compteur ni borne ajoutés (§8.2, défi C1 parké) ; coquille du catalogue réparée (`specifications`) ; point 11 du §14 annoté comme spécifié ; critère compagnon ajouté au §15 (ADR-030). §14 intégralement résolu.
- **0.14** (2026-12-20) — §6.2 complété : versionnement des Recipes et reproductibilité des exécutions (décision D29) — référence explicite consignée telle quelle à chaque lancement au niveau de la tâche d'exécution ; immuabilité entendue contractuellement (un seul état de contenu, embarquements compris) ; horizon d'épinglage par lancement, règle uniforme pour les retries techniques et les rejeux après incident ; doctrine de couverture transitive des Subrecipes (graphe complet couvert par la référence, principe 10 intact, phrase ouverte du §6.2 fermée) ; reproductibilité entendue comme traçabilité et comparabilité (références épinglées, exigences gelées §4.3, journaux §12), régénération strictement identique exclue ; interactions D20, D19, D12/D25 câblées ; renvoi du §9.4 mis à jour ; point 10 du §14 annoté comme spécifié ; critère compagnon ajouté au §15 (ADR-029).
- **0.13** (2026-12-19) — §4.1 complété : validité des noms de dossiers, collisions et équivalences (décision D28) — liste blanche (lettres latines accentuées, chiffres, espaces, tirets, soulignés), interdits (contrôles, barre oblique, point en toute position, bordures, vide après suppression, plus de 100 points de code, noms réservés minimaux d'OS) ; comparaison sur forme canonique NFC avec repli déterministe de la casse, octets physiques jamais réécrits ; unicité au sein du projet, composition Temporal accusée et diffrée ; jumeaux équivalents exposés à l'interface, dispositions humaines, aucun départage automatique ; validité ajoutée aux contrôles d'admission (§4.2) ; tri du §5.2 qualifié comme ordre déterministe des points de code ; point 14 du §14 annoté comme spécifié ; critère compagnon ajouté au §15 (ADR-028).
- **0.12** (2026-12-19) — §4.2 complété : dossiers partiellement déposés dans `ready` (décision D27) — admission recalculée à chaque tick, jamais stockée ; dossier non admis non électible, tracé (« Refus et motifs », §12) et visible ; quatre voies de remède dont le retour en `backlog` par décision humaine explicite depuis l'interface — correction d'arrivée, non transition, réservé aux dossiers jamais admis (§9.3 et §11.1 intacts) ; suppression d'un jamais admis sans reconstruction (§11.2) ; incomplétude transitoire tolérée par le cadencement ; contrôle en amont pour le passage décidé, après coup pour le dépôt direct ; §5.2 qualifié (éligibles), renvoi du §10 ajouté, ligne interface complétée au §13 ; point 13 du §14 annoté comme spécifié ; critère compagnon ajouté au §15 (ADR-027).
- **0.11** (2026-12-19) — §10 complété : intervalle de scan fixé (décision D26) — valeur initiale de 60 secondes en secondes entières, plancher de 5 secondes, aucune borne haute imposée, valeur unique globale portée par la configuration applicative, réglage statique ; modification appliquée au tick suivant sans révision ni effet de bord sur les exécutions en cours (D20) ; périmètre du cadencement clarifié : latences d'entrée et de détection, non l'avancement inter-étapes confié aux workflows Temporal (D12) ; renvois des §8.2 et §8.4 mis à jour ; point 12 du §14 annoté comme spécifié ; critère compagnon ajouté au §15 (ADR-026).
- **0.10** (2026-12-19) — §8.5 créé : interruptions et terminaison des processus Goose (décision D25) — exécution sans terme classée erreur technique (§8.1 enrichi), borne de durée par exécution (valeurs en conception technique), arrêt depuis l'interface avec échelle gracieuse puis forcée tracée au §12 (sans identité, D16), terminaison en unité d'arbre de processus (Subrecipes incluses, §6.2), réconciliation au redémarrage sur le journal-mémoire (D24), cycle de vie propriété des activités Temporal (D12) ; catégories « Démarrage et fin des exécutions » portées critiques (§12) ; cellules « terminaison normale » du §3.6 complétées d'un renvoi au §8.5 ; responsabilité de l'interface complétée au §13 (arrêts d'exécution) ; point 8 du §14 annoté comme spécifié ; critère compagnon ajouté au §15 (ADR-025).
- **0.9** (2026-12-19) — Suppression accidentelle : mécanisme de reconstruction défini (§11.2, décision D24) — journal des déplacements porté critique comme mémoire indépendante (§12 : événements « Transitions » et « Déplacements de dossiers » écrits avant tout mouvement), investigation préalable selon §11.1, reconstruction automatique du squelette (identifiant, position d'avant suppression, exigences figées restaurées telles qu'au gel §4.3), livrables régénérés par le jeu normal des Recipes (§8.3), balisage en journaux uniquement (contrat §9.4 inchangé), détection au tick suivant et visibilité interface seules (D5/D16) ; frontière §8.4 refermée ; point 6 du §14 résolu ; critère compagnon ajouté au §15 (ADR-024).
- **0.8** (2026-12-19) — §4.5 créé : annulation vers le répertoire terminal `cancelled` — décision humaine explicite depuis l'interface, admise depuis toute position sauf `completed`, y compris `blocked` ; nœud terminal du graphe doté d'une septième interdiction (§3.6) ; levée de l'arrêt global si la fonctionnalité annulée était bloquée (§5.3) ; dossier intact, aucune réouverture. §9.4 créé : contrat minimal de `feature.yaml` (liste close, fenêtres de mutation, exclusions motivées) ; §9.1 redirigé vers ce contrat. Réparations de cohérence : §9.2 qualifié pour l'état suspendu `blocked` (résidu D21) et renvoi du schéma du graphe (§3.6) ramené à la conception technique. §8.4 : frontière d'annulation refermée, ligne `cancelled` ajoutée à la table de reprise. Renvois internes au §14.5 mis à jour vers §9.4. Points 4 et 5 du §14 annotés comme spécifiés ; critères compagnons ajoutés au §15 (décisions D22 et D23, ADR-022 et ADR-023).
- **0.7** (2026-12-19) — `blocked` promu nœud du graphe et position du workflow (§3.1, §3.6, §9.1) : remplacement de la doctrine du drapeau (D11/ADR-011 remplacé) et de l'interdiction 6 (ADR-018 amendé) ; position pré-blocage enregistrée dans `feature.yaml` avant tout mouvement (contrainte §14.5) ; sortie unique sous autorisation explicite depuis l'interface, y compris après réactivation d'une étape ; arrêt global maintenu hors `blocked` ; §3.6, §5.3, §7.3, §8.2 et §8.4 réécrits en conséquence ; point 2 du §14 annoté comme spécifié ; critère compagnon ajouté au §15 (décision D21, ADR-021).
- **0.6** (2026-12-19) — §3.5 précisé : application automatique des modifications de configuration sans approbation humaine ; absence de gestion de révision pour le moment (position provisoire) ; prévention des courses par renvoi à D12 et §10 ; journal du §3.5 aligné sur D15 (différence avant/après ajoutée) ; point 9 du §14 annoté comme spécifié (décision D20, ADR-020).
- **0.5** (2026-12-19) — §8.4 créé : politique de reprise par position (table position × échec fonctionnel, granularité étape entière, scanner comme canal de détection unique, absence de compteur, nuance du blocage global) ; renvoi depuis §8.2 ; point 3 du §14 annoté comme spécifié (décision D19, ADR-019).
- **0.4** (2026-12-19) — §3.6 créé : graphe des transitions autorisées (arcs, six interdictions, acteurs, graphe effectif, boucle `test ↔ correction` laissée sans borne pour le moment) ; renvois croisés depuis §3.2, §3.3, §5.3, §7.3, §8.2 ; point 1 du §14 annoté comme spécifié (décision D18, ADR-018).
- **0.3** (2026-12-19) — §7.4 : suppression de l'état `done` — le déplacement vers `completed` constitue la livraison, aucun état persistant supplémentaire ; ordre inversé (déplacement puis clôture du workflow) ; §12 : entrée « Livraisons » ajoutée (décision D17, ADR-017).
- **0.2** (2026-12-19) — §3.5 : retrait du champ « auteur » du journal des modifications ; la Software Factory V2 ne comporte pas d'authentification et n'enregistre aucune identité d'acteur (décision D16, ADR-016).
- **0.1** (2026-12-19) — version initiale, décisions consolidées.

---

# 1. Objet du document

Ce document définit le fonctionnement cible de la Software Factory V2.

La Software Factory est un orchestrateur intelligent de développement logiciel permettant de gérer le cycle de vie de fonctionnalités à travers un workflow matérialisé par des dossiers dans le filesystem.

Elle s'appuie sur trois composants principaux :

- **Software Factory** : gestion des règles métier, des fonctionnalités, des configurations et des transitions.
- **Temporal** : orchestration durable des exécutions, des transitions et des reprises.
- **Goose AI** : exécution des tâches au moyen de Recipes et de Subrecipes.

Le filesystem constitue la source de vérité de la position des fonctionnalités dans le workflow.

# 2. Principes fondamentaux

Les principes suivants doivent être respectés :

1. Le filesystem est la source de vérité de la position d'une fonctionnalité.
2. Chaque fonctionnalité est représentée par un dossier unique.
3. Le nom du dossier constitue l'identifiant de la fonctionnalité.
4. Une fonctionnalité ne peut pas être renommée.
5. Les dossiers sont déplacés entre les étapes du workflow par la Software Factory.
6. Goose ne réalise jamais directement les déplacements de dossiers.
7. Temporal orchestre les exécutions et les transitions.
8. Une seule fonctionnalité est traitée à la fois par projet.
9. Il n'existe aucune dépendance entre fonctionnalités.
10. Les tâches Software Factory sont plates : les Subrecipes restent internes à Goose.
11. Les Recipes sont sélectionnées par la Software Factory et référencées par des versions explicites et immuables.
12. Les journaux d'exécution sont conservés sans suppression automatique.
13. Aucune base de données applicative n'est introduite. Le filesystem reste la source de vérité métier. Temporal conserve sa propre persistance technique.

# 3. Organisation du workflow

## 3.1. Les neuf étapes standard

Le workflow standard comporte neuf répertoires. La numérotation décrit le parcours nominal (§3.2) ; ce n'est pas un paramètre configurable — le workflow est un graphe de transitions autorisées (§3.4, décision D13) :

| Ordre | Répertoire | Description |
|---:|---|---|
| 1 | `backlog` | Fonctionnalités en préparation |
| 2 | `ready` | Fonctionnalités prêtes à être traitées |
| 3 | `analysis` | Analyse du besoin et de l'existant |
| 4 | `specifications` | Production des spécifications |
| 5 | `architecture` | Définition de l'architecture |
| 6 | `development` | Réalisation de la fonctionnalité |
| 7 | `test` | Vérification de la fonctionnalité |
| 8 | `correction` | Correction des anomalies |
| 9 | `delivery` | Préparation et validation de la livraison |

Un répertoire supplémentaire `completed` accueille les fonctionnalités dont la livraison a été approuvée.

Un répertoire supplémentaire `blocked` accueille les fonctionnalités suspendues, en attente d'intervention (décision D21). Contrairement à `completed`, ce n'est pas un état terminal : c'est une position de suspension traversante (§3.6).

Un répertoire supplémentaire `cancelled` accueille les fonctionnalités annulées, en position terminale (décision D22). Contrairement à `blocked`, aucune sortie n'existe depuis `cancelled` : l'annulation clôt définitivement la fonctionnalité (§4.5).

## 3.2. Parcours nominal

Le parcours standard est :

`backlog → ready → analysis → specifications → architecture → development → test → delivery → completed`

L'entrée dans `ready` est une décision explicite de l'utilisateur.

Le passage dans `completed` nécessite obligatoirement une approbation humaine de la livraison.

Le détail des transitions autorisées entre ces étapes est défini au §3.6.

## 3.3. Boucle de correction

L'étape `test` comporte une branche conditionnelle :

- Si aucune correction n'est nécessaire, la fonctionnalité passe à `delivery`.
- Si une correction est nécessaire, elle passe à `correction`.
- Après correction, elle retourne obligatoirement à `test`.
- Le cycle se répète jusqu'à ce qu'aucune correction ne soit nécessaire.

Une correction ne peut jamais conduire directement à `delivery`.

**Distinction des deux branches (décision D49, §7.1).** Le **test concluant** est le verdict déterministe positif de l'étape `test` (Recipe conclue, marqueur livrable présent, exigences gelées disponibles, puis critères déterministes satisfaits — §7.1/D30) ; la **correction nécessaire** couvre tout autre résultat de `test`. Le test concluant suit l'unique successeur effectif hors `correction` du graphe effectif (`test → delivery` dans le graphe par défaut, §3.6) ; le test non concluant suit `correction` lorsque l'arc effectif `test → correction` existe, sinon l'échec fonctionnel suit le §8.4 (`blocked` + reprise). Les portes humaines d'un mode `humain` ou `mixte` s'appliquent après le contrôle automatique et ne changent pas la cible : un refus conduit à `blocked` (§7.3), une approbation suit la cible calculée.

Le graphe complet des transitions est défini au §3.6.

## 3.4. Workflow configurable

Le workflow est constitué d'un catalogue fixe de neuf étapes standard.

Aucune étape personnalisée ne peut être ajoutée par un projet.

Les paramètres configurables sont :

- Activation ou désactivation des étapes.
- Transitions autorisées entre les étapes activées (graphe : nœuds et arcs, §3.6).
- Recipe associée à chaque étape.
- Critères de validation.
- Mode de validation.
- Règles de reprise.

Conformément à la décision D13, la configuration porte un graphe de transitions et non une liste ordonnée : il n'existe pas de paramètre « ordre des étapes » indépendant — le parcours nominal (§3.2) résulte des arcs (§3.6), et une évolution de parcours se configure par les arcs, non par un rang.

Une étape désactivée est automatiquement sautée.

La configuration globale constitue la référence par défaut. Chaque projet peut surcharger individuellement certaines propriétés.

Les surcharges sont dynamiques : une propriété non surchargée hérite automatiquement de la configuration globale.

**Invariants d'un graphe exécutable.** La configuration (globale et surcharges de projet, une fois résolues) n'est admise que si le **graphe effectif** (§3.6) est exécutable. Sont refusés au chargement — une configuration non exécutable bloque le démarrage, doctrine D7 — : la désactivation de `delivery` (ancre de la validation humaine finale, §7.4) ou l'absence de toute étape activée ; un graphe où `ready` ou une étape activée hors `test` ne possède pas exactement un successeur effectif (impasse ou ambiguïté sans condition de routage) ; une branche `test` incohérente (le succès mène à `delivery` ; si `correction` est activée, `test → correction` et `correction → test` doivent exister ; `correction` ne s'active pas sans `test` ; sans `correction` activée, un échec de `test` est un échec fonctionnel routé vers `blocked`, §8.4) ; une étape activée inatteignable depuis `ready` ; tout arc sortant de `delivery` (seul `delivery → completed` existe, structurel, décision D17) ; tout arc arrière formant un cycle autre que la boucle `test ↔ correction` (§3.3). Décision D48 (ADR-048).

## 3.5. Modifications du workflow

Les modifications de configuration s'appliquent immédiatement aux projets concernés.

Les règles sont les suivantes :

- Les fonctionnalités en attente sont concernées.
- Les fonctionnalités déjà engagées sont concernées.
- Une étape désactivée doit être abandonnée immédiatement.
- Une étape réactivée doit être réintégrée dans les parcours concernés, y compris si elle avait déjà été dépassée.
- Une modification du graphe (ajout ou retrait d'arcs) peut modifier le graphe effectif (sauts par désactivation, réordonnancement) ; le retour vers une étape antérieure passe par la porte humaine (refus ou échec fonctionnel → `blocked` → reprise autorisée vers la position pré-blocage, §8.4) et non par un arc arrière permanent — seul le retour obligatoire `correction → test` forme un cycle exécutable (§3.3, décision D48/ADR-048).
- Les livrables d'une nouvelle exécution remplacent les précédents.

Une Recipe Goose déjà en cours termine néanmoins son exécution normalement avant l'application opérationnelle de la nouvelle configuration.

En cas de plusieurs modifications successives pendant une exécution, seule la dernière configuration effective est appliquée à la fin de la Recipe. L'intention de désactivation d'une étape est une notification de changement, pas une décision irréversible : l'étape occupée est vérifiée dans la configuration effective relue **à la fin de la Recipe** — si elle a été réactivée pendant la Recipe, l'intention est périmée et ignorée (trace technique « intention périmée », la fonctionnalité poursuit selon le graphe courant) ; si elle demeure désactivée, l'étape est abandonnée vers `blocked` selon D21 (décision D56).

La configuration actuelle est conservée. Les anciennes configurations ne sont pas maintenues comme versions restaurables.

Un journal des modifications doit conserver au minimum :

- La date.
- La nature de la modification.
- La différence avant/après.

Comme en V1, la Software Factory ne comporte pas d'authentification et n'enregistre aucune identité d'acteur. Les décisions humaines (approbations, refus, autorisations de reprise) restent tracées comme événements, sans identification de leur origine.

**Application automatique.** Toute modification de configuration s'applique automatiquement et immédiatement, sans approbation humaine préalable (décision D20). Les règles ci-dessus demeurent inchangées : une Recipe Goose déjà en cours termine son exécution normalement avant l'application opérationnelle de la nouvelle configuration ; en cas de plusieurs modifications successives pendant une exécution, seule la dernière configuration effective est appliquée à la fin de la Recipe.

**Absence de gestion de révision.** Pour le moment, aucune gestion de révision des configurations n'est prévue : aucune version restaurable, aucun retour arrière, aucun magasin de versions (décision D20 — position provisoire, explicitement reconsidérable). Le journal des modifications demeure la seule trace des changements : tracer une modification n'est pas la gérer comme une révision.

**Prévention des courses.** La prévention des courses entre scanner et Temporal repose sur les décisions existantes : le scanner émet des intentions sans jamais lancer de traitement lui-même (décision D12), l'identifiant de workflow est l'identifiant de la fonctionnalité (sémantique exactement-fois native) et le scanner est idempotent (§10). Tout lecteur de configuration observe le dernier état effectif ; la décision est prise au moment de la consommation de l'intention (lancement, admission), non au moment de son émission. Les détails d'implémentation — sérialisation des ticks, validation de l'intention au lancement — relèvent de la conception technique.

## 3.6. Graphe des transitions

Les transitions autorisées entre les étapes forment un graphe, conformément à la décision D13 : la configuration porte les nœuds et les arcs, et non une liste ordonnée.

**Nœuds.** Les nœuds du graphe sont les neuf étapes standard du catalogue (§3.1), l'état terminal `completed`, la position de suspension `blocked` (décision D21) et l'état terminal `cancelled` (décision D22). Le graphe effectif d'un projet est restreint aux étapes activées (§3.4) : une étape désactivée est sautée et ses voisines sont reliées directement dans le graphe effectif ; des désactivations consécutives compriment la chaîne. `blocked` est hors chaîne : il ne participe ni au saut ni à la compression. `cancelled` aussi : nœud terminal alimenté par décision humaine (§4.5), sans participation au saut ni à la compression.

**Position `blocked`.** `blocked` est un nœud du graphe et une position du workflow (décision D21 ; remplace la doctrine du drapeau — ADR-011 remplacé par ADR-021) : une fonctionnalité bloquée est physiquement déposée dans le répertoire `blocked` (§3.1, §9.1) et sa position pré-blocage est enregistrée dans `feature.yaml` (§9.4). Les formules « la fonctionnalité passe à `blocked` » (§5.3, §7.3, §8.2) désignent un mouvement réel de dossier, réalisé comme les autres arcs (§13). L'arrêt global du projet (§5.3) demeure un interrupteur de traitement : il suspend le travail sans transférer de dossiers vers `blocked`. La réintégration promise au §3.5 (« une étape réactivée doit être réintégrée dans les parcours concernés ») s'opère au moment de la reprise autorisée, non automatiquement (décision D21). L'annulation d'une fonctionnalité est spécifiée au §4.5 (décision D22).

**Entrées.** L'arrivée dans le workflow n'est pas un arc : `backlog` s'atteint par dépôt manuel ou création depuis l'interface (§4.1) ; `ready` s'atteint par décision explicite de l'utilisateur depuis `backlog`, ou par dépôt direct soumis aux mêmes contrôles d'admission (§4.2, décision D14).

**Arcs d'exécution.** Ces transitions sont réalisées par des mouvements de dossiers exécutés dans le cadre des workflows Temporal (activités prédéfinies, §13), après validation réussie de l'étape courante selon son mode de validation (§7.2) :

| Arc | Condition |
|---|---|
| `ready → analysis` | Sélection par ordre alphabétique (§5.2), séquentialité par projet (§5.1), idempotence du scanner (§10) ; protocole durable de démarrage : une tentative interrompue techniquement est reprise de façon idempotente, mouvement non rejoué, workflow jamais dupliqué (décision D57) |
| `analysis → specifications` | Validation de `analysis` |
| `specifications → architecture` | Validation de `specifications` |
| `architecture → development` | Validation de `architecture` |
| `development → test` | Validation de `development` |
| `test → delivery` | Test concluant : aucune correction nécessaire — successeur de succès par défaut du graphe effectif (décision D49) |
| `test → correction` | Test non concluant |
| `correction → test` | Retour obligatoire après correction |

**Démarrage durable (décision D57).** L'ouverture du workflow d'une fonctionnalité élue combine un mouvement `ready → première étape` et un démarrage Temporal ; ce lancement est protégé par un protocole durable dont l'intention d'élection `pending` est le journal de bord. Une défaillance technique du démarrage (serveur indisponible, timeout, erreur réseau) n'est pas une intention périmée : l'intention reste en attente et la consommation est retentée au cycle suivant. Si le dossier a déjà été déplacé dans une étape d'exécution par une tentative antérieure (échec technique ou incident) sans workflow ouvert, la reprise de lancement est **idempotente** : le mouvement n'est pas rejoué, seul le démarrage du workflow est retenté ; un workflow déjà ouvert solde l'intention sans duplication (exactement-fois natif, décision D12), une étape désactivée entre-temps rend le lancement périmé, un autre occupant apparu laisse l'intention en attente. La reprise de lancement ne consomme ni la séquentialité (§5.1) ni le plafond global.

**Arc à verrou humain.**

| Arc | Acteur | Garde |
|---|---|---|
| `delivery → completed` | Mouvement atomique réalisé par les activités Temporal prédéfinies (§13) | Approbation humaine préalable de la livraison (§7.4) ; le déplacement précède la clôture du workflow Temporal (décision D17) |

**Arc de décision manuelle.**

| Arc | Acteur | Garde |
|---|---|---|
| `backlog → ready` | Décision explicite de l'utilisateur | Contrôles d'admission (§4.2) ; jamais automatisé (décision D14) |

**Mouvements vers `blocked`.** Trois origines conduisent au mouvement vers `blocked` :

| Origine | Déplacement | Condition |
|---|---|---|
| Échec fonctionnel hors `test` | Depuis l'étape courante (`analysis`, `specifications`, `architecture`, `development`, `correction`) | §8.1, §8.4 : aucune relance automatique |
| Refus humain | `delivery → blocked` | §7.3 : motif enregistré, observations conservées |
| Désactivation d'une étape | Depuis toute étape occupée | §3.4, §3.5 : le mouvement intervient après terminaison normale d'une Recipe Goose en cours ; la configuration effective est relue à la fin de la Recipe — étape réactivée pendant la Recipe ⇒ intention périmée ignorée, poursuite selon le graphe courant (décision D56) ; fin de l'attente assurée par le §8.5 |

Dans les trois cas, la position pré-blocage est enregistrée dans `feature.yaml` avant le mouvement (invariant de reprise, décision D21 ; contrat au §9.4).

**Mouvement depuis `blocked`.**

| Arc | Acteur | Garde |
|---|---|---|
| `blocked → position pré-blocage` | Mouvement atomique réalisé par les activités Temporal prédéfinies (§13) | Autorisation humaine explicite depuis l'interface (§7.3, §8.2) ; détection par le scanner au tick suivant (décision D12) ; granularité d'étape entière (§8.4) ; la position cible doit figurer dans le graphe effectif du projet : si l'étape correspondante est désactivée, la reprise n'est pas admise et la fonctionnalité demeure en `blocked` (garde dérivée de §3.4, décision D21 ; vérifiée à la consommation de l'autorisation et revérifiée juste avant le mouvement — refus tracé, autorisation non consommée comme reprise effective, dossier maintenu en `blocked` — décision D55) |

Aucune autre sortie de `blocked` n'existe : pas de transition directe entre deux étapes via `blocked` (interdiction 4), pas de sortie automatique, y compris lors de la réactivation d'une étape désactivée (décision D21).

**Annulation vers `cancelled`.**

| Arc | Acteur | Garde |
|---|---|---|
| Toute position sauf `completed` → `cancelled` | Décision humaine explicite depuis l'interface (§4.5) | Mouvement après terminaison normale d'une Recipe Goose en cours (fin de l'attente assurée par le §8.5) ; l'annulation est traitée dès la fin normale de la Recipe, avant validation, routage, porte et tout mouvement intermédiaire (décision D59) ; levée de l'arrêt global si la fonctionnalité annulée était suspendue en `blocked` (§5.3) (décision D22) |

`cancelled` est terminal : aucun arc sortant (interdiction 7). Le dossier reste intact ; livrables et journaux sont conservés (§4.5, §12).

**Interdictions.**

1. `correction → delivery` : jamais (§3.3).
2. Aucun retour arrière en cours de parcours : l'évolution d'un besoin passe par une nouvelle fonctionnalité dans `backlog` (§4.3, §3.5). Le « retour vers une étape antérieure » résultant d'une modification de configuration (§3.5) est une mutation du graphe, pas une transition d'exécution ; il ne peut résulter d'un arc arrière permanent (refusé — décision D48).
3. `completed` est terminal : aucun arc sortant, aucune réouverture (§4.4).
4. Aucun contournement d'étape à l'exécution : le saut n'existe que par désactivation (§3.4).
5. Les retries d'erreurs techniques se font dans l'étape, sans mouvement (§8.1) : ils ne sont pas des transitions.
6. `blocked` ne possède qu'un arc sortant — vers la position pré-blocage enregistrée — sous autorisation humaine explicite depuis l'interface (§7.3, §8.2) : aucune sortie automatique, y compris lors de la réactivation d'une étape désactivée (décision D21).
7. `cancelled` est terminal : aucun arc sortant, aucune réouverture (§4.5, décision D22).

**Boucle de correction.** La boucle `test ↔ correction` est laissée volontairement sans borne pour le moment : il n'existe pas de compteur métier de tentatives (§8.2) et aucune limite n'est introduite par cette spécification. Cette position est provisoire et pourra être revue.

**Déplacements manuels.** Tout déplacement manuel hors des arcs définis ci-dessus est détecté par le scanner (§10) et traité comme une anomalie d'intégrité à enquêter (§11). Il n'est pas accepté silencieusement.

**Graphe exécutable.** Seuls les graphes effectifs exécutables sont admis (décision D48/ADR-048, §3.4) : `delivery` reste activée ; aucun arc sortant de `delivery` (seul `delivery → completed` existe, structurel, décision D17) ; seul cycle admis : `test ↔ correction` (§3.3) — tout arc arrière formant un autre cycle est refusé ; successeur effectif unique pour `ready` et pour toute étape activée hors `test` ; cohérence de la branche `test` ; toute étape activée atteignable depuis `ready`. Ces invariants sont contrôlés au chargement sur le workflow résolu (global + surcharges de projet).

Le schéma exact de représentation de ce graphe dans la configuration relève de la conception technique.

# 4. Gestion des fonctionnalités

## 4.1. Création

Une fonctionnalité est créée par dépôt manuel d'un dossier dans `backlog` ou par création depuis l'interface Software Factory.

La présence du dossier suffit pour identifier une fonctionnalité.

Aucun fichier descriptif n'est obligatoire dans `backlog`.

Le nom du dossier constitue son identifiant et doit être unique au sein du projet.

Le renommage est interdit.

**Nom valide.** Un nom de dossier de fonctionnalité n'est valide que s'il se compose exclusivement de lettres latines, accents compris, de chiffres, d'espaces, de tirets et de soulignés. Sont interdits : les caractères de contrôle, la barre oblique, le point en toute position, les espaces et les tirets en bordure, le vide après suppression des espaces, tout nom dépassant 100 points de code et les noms réservés par les systèmes d'exploitation (CON, PRN, AUX, NUL, COM1 à COM9, LPT1 à LPT9). La borne de 100 points de code s'exprime en caractères ; sa traduction exacte en octets relève de la conception technique.

**Forme canonique et casse.** Toute comparaison d'égalité ou d'unicité entre noms s'effectue sur leur forme canonique NFC, avec repli déterministe de la casse. Les octets physiques d'un dossier ne sont jamais réécrits : on canonlise pour comparer, pas pour muter, le renommage restant interdit. L'unicité est donc appréciée sans tenir compte de la casse, tandis que l'ordre d'élection (§5.2) demeure fondé sur les points de code.

**Portée de l'unicité.** L'unicité du nom est définie au sein du projet. L'identification des workflows Temporal combine le contexte du projet et l'identifiant de la fonctionnalité ; cette composition relève de la conception technique.

**Collisions et jumeaux.** Deux dossiers d'un même répertoire ne peuvent porter des noms strictement identiques ; l'attention porte donc sur les équivalences : formes Unicode distinctes mais canoniquement égales (NFC contre NFD), ou casse différente. Un tel couple de jumeaux est exposé à l'interface ; les deux dossiers ne sont pas admis tant qu'une disposition humaine n'est pas intervenue — annulation (§4.5) ou suppression de l'un des deux. Aucun départage automatique n'est prévu.

**Collision d'identité entre positions.** Les jumeaux ci-dessus ne couvrent que deux dossiers d'un même répertoire ; le nom étant l'identifiant unique de la fonctionnalité (§9.2), un même nom présent dans **plusieurs positions** du workflow constitue une collision d'identité. Elle est constatée globalement par un constat persistant (catégorie « Refus et motifs ») ; **aucune intention ni aucun mouvement automatique n'est émis pour ce nom** (élection comprise), aucune copie n'est supprimée ni départagée automatiquement. La résolution est une disposition humaine explicite — retrait ou renommage manuel de l'une des copies ; tant qu'elle n'est pas intervenue, toute action automatique ou humaine visant ce nom est refusée avec un motif explicite, afin qu'aucune copie ne soit choisie arbitrairement. Le constat est résolu au tick suivant lorsque l'unicité est rétablie.

**Application des contrôles.** La création depuis l'interface est soumise à un garde-fou en amont : un nom invalide y est refusé. Le dépôt manuel, dépourvu de moment de validation, voit son nom constaté après coup par le scanner (§10). Dans `ready`, un nom invalide entraîne un défaut d'admission (§4.2) : le motif est tracé aux journaux (§12, catégorie « Refus et motifs ») et rendu visible dans l'interface (§13) ; comme le nom ne se corrige ni sur place ni par le retour en `backlog`, la sortie passe par l'annulation (§4.5) ou la suppression, suivies d'une recréation. Dans `backlog`, un nom invalide est toléré mais constaté et exposé : il est consigné une fois, suivi jusqu'à résolution, sans répétition aux ticks du scanner.

**Création depuis l'interface.** La création depuis l'interface (décision D62) passe par un formulaire explicite de l'écran projet — nom obligatoire, description facultative ; Software Factory crée elle-même le dossier dans `backlog`, sous verrou projet, sans écrasement possible et sans jamais suivre de lien symbolique. Les garde-fous sont appréciés **en amont, avant toute écriture et toute trace** : nom valide (§4.1) ; unicité au sein du projet appréciée sur la forme canonique NFC avec repli de casse sur **toutes** les positions — aucune création ne vient aggraver une collision d'identité (§4.1) ; description conforme au contrat minimal (§9.4) si elle est renseignée. Une description non vide est écrite dans `feature.yaml` (critères d'acceptation nuls : l'admission §4.2 reste à compléter) ; vide, le dossier est nu — aucun fichier descriptif n'est obligatoire dans `backlog`. La création est **tracée aux journaux** (§12) avec une source nulle et la cible `backlog` : l'identité devient connue du journal, de sorte qu'une suppression ultérieure du dossier relève du §11.2. La création n'ouvre aucun workflow et n'émet aucune intention ; le passage à `ready` demeure une décision explicite distincte (§4.2).

## 4.2. Passage à ready

Le passage de `backlog` à `ready` est une décision manuelle de l'utilisateur.

Avant d'admettre une fonctionnalité dans `ready`, Software Factory vérifie la présence de :

- Une description.
- Des critères d'acceptation.
- Un nom de dossier valide (§4.1).

Ces informations sont conservées dans le dossier de la fonctionnalité.

Un dépôt direct dans `ready` est autorisé, mais doit respecter les mêmes contrôles.

Les informations restent modifiables tant que l'analyse n'a pas commencé.

**Dossier non admis.** Un dossier présent dans `ready` dont la description ou les critères d'acceptation sont absents, vides ou illisibles, ou dont le fichier comporte une clé inconnue (§9.4, décision D7), n'est pas admis : il n'est pas électible (§5.2) et attend une disposition humaine. Ce verdict est recalculé à chaque tick du scanner (§10) ; aucun état supplémentaire n'est stocké, conformément au contrat du §9.4. Le motif est consigné aux journaux (§12, catégorie « Refus et motifs ») et rendu visible dans l'interface (§13). La consignation suit la règle d'écriture du §12 : le motif est consigné une fois et suivi jusqu'à sa résolution, sans répétition aux ticks du scanner. Une incomplétude résultant d'une copie en cours est tolérée : l'idempotence du scanner (§10) et la revalidation au tick suivant l'absorbent ; tout mécanisme de stabilisation relève de la conception technique.

**Voies de remède.** Quatre voies sont reconnues : compléter les informations sur place — la fenêtre de mutation étant ouverte jusqu'à l'entrée dans `analysis`, la revalidation au tick suivant restaure l'éligibilité ; renvoyer le dossier dans `backlog` ; annuler la fonctionnalité depuis l'interface (§4.5, décision D22) ; supprimer le dossier. Le retour en `backlog` est une décision humaine explicite depuis l'interface (§13), exécutée par Software Factory de manière contrôlée, atomique et tracée (§9.3), consignée aux journaux (§12, catégorie « Déplacements de dossiers »). La suppression d'un dossier jamais admis ne déclenche aucune reconstruction (§11.2) : aucun mouvement de ce dossier n'a été journalisé.

**Nature du retour.** Le retour en `backlog` n'est pas une transition : l'arrivée dans le workflow n'est pas un arc (§3.6), et le retour corrige une arrivée prématurée d'un dossier qui n'a pas entamé son parcours. L'interdiction de retour arrière en cours de parcours (§3.6) reste inchangée ; aucun arc, aucun répertoire et aucune interdiction ne sont ajoutés au graphe.

**Périmètre du retour.** Le retour est réservé aux dossiers jamais admis. Un dossier admis mais non démarré ne peut pas être renvoyé : son évolution passe par une nouvelle fonctionnalité dans `backlog` (§4.3), son abandon par l'annulation (§4.5). Un glisser-déposer manuel vers `backlog` ne constitue jamais une autorisation (§9.3) : le déplacement manuel reste traité comme une anomalie, avec remise en place (§3.6, §11.1).

**Canaux de contrôle et redéploiement.** Pour le passage décidé depuis `backlog`, le contrôle joue en amont : la décision d'admission est refusée tant que les informations manquent, et le dossier reste dans `backlog`. Pour un dépôt direct, le constat est fait après coup par le scanner (§10). Les deux canaux conduisent au même traitement : dossier non admis, visible, tracé, en attente de complétion, de retour ou d'annulation. Un dossier revenu dans `backlog` peut y conserver une fiche imparfaite, sans effet : en `backlog`, aucun fichier descriptif n'est obligatoire (§4.1). Tout redépôt soumet de nouveau le dossier aux mêmes contrôles.

## 4.3. Gel des exigences

Dès l'entrée dans `analysis` :

- La description est figée.
- Les critères d'acceptation sont figés.
- Les exigences deviennent la référence pour l'ensemble du workflow.
- Aucune modification de ces informations n'est autorisée pendant le traitement.

Si le besoin évolue après ce point, une nouvelle fonctionnalité doit être créée dans `backlog`.

## 4.4. Fonctionnalités terminées

Une fonctionnalité terminée ne peut pas être réouverte.

Toute évolution d'une fonctionnalité présente dans `completed` doit faire l'objet d'une nouvelle fonctionnalité dans `backlog`.

Le dossier précédent reste intact dans `completed`.

## 4.5. Annulation

Une fonctionnalité peut être annulée à tout moment, depuis n'importe quelle position du workflow, à l'exception de `completed` (état terminal, interdiction 3 du §3.6), y compris `blocked` (décision D22). L'annulation est une décision humaine explicite, prise depuis l'interface Software Factory (§9.3) ; aucun mécanisme automatique ne l'initie.

L'annulation transfère le dossier dans le répertoire terminal `cancelled` (§3.1, §3.6). Le mouvement intervient après terminaison normale d'une Recipe Goose en cours, comme pour la désactivation d'une étape (§3.5), et est réalisé exclusivement par Software Factory (§9.3). L'annulation est traitée **dès la fin normale de la Recipe** — avant toute validation, tout routage, toute ouverture de porte humaine et tout mouvement intermédiaire vers l'étape suivante — et, de même, une annulation reçue pendant la validation l'est avant tout routage (décision D59) : la Recipe en cours va à son terme, le mouvement vers `cancelled` est direct, sans étape intermédiaire.

Conséquences de l'annulation :

- Le dossier reste intact dans `cancelled` : les livrables sont conservés et les journaux d'exécution restent conservés (§12).
- La fonctionnalité est définitivement close : aucune réouverture n'est possible. La règle d'évolution des fonctionnalités closes s'applique (§4.4) : toute évolution donne lieu à une nouvelle fonctionnalité dans `backlog`.
- Si la fonctionnalité annulée était suspendue en `blocked` et que l'arrêt global du projet en découle (§5.3), l'arrêt est levé : la cause d'attente disparaît. Aucune autre fonctionnalité n'est déplacée.

Sur le graphe des transitions (§3.6), `cancelled` est traité comme un nœud terminal : arcs entrants sous décision humaine explicite, aucun arc sortant (interdiction 7).

# 5. Exécution des fonctionnalités

## 5.1. Séquentialité

Une seule fonctionnalité peut être traitée simultanément dans un projet.

Plusieurs fonctionnalités peuvent être présentes dans `backlog` et `ready`.

Lorsqu'une fonctionnalité termine son parcours et rejoint `completed`, la suivante peut démarrer.

**Reprise de lancement (décision D57).** Une fonctionnalité déjà élue et déplacée dans sa première étape d'exécution par une tentative de lancement antérieure restée sans workflow ouvert (échec technique de démarrage, incident entre le mouvement et l'ouverture) ne bloque pas la séquentialité au détriment de la reprise : la reprise de lancement retente uniquement l'ouverture du workflow, sans nouveau mouvement ni nouveau décompte. Aucun autre occupant n'est admis pendant la fenêtre (séquentialité inchangée) et un arrêt global la diffère.

## 5.2. Ordonnancement

Les fonctionnalités prêtes sont sélectionnées selon l'ordre alphabétique du nom de leur dossier (parmi celles admises à `ready`, §4.2), cet ordre alphabétique étant entendu comme l'ordre déterministe des points de code (§4.1).

Aucune priorité numérique ni dépendance entre fonctionnalités n'est prévue.

## 5.3. Blocage global du projet

Lorsqu'une fonctionnalité passe à `blocked` :

- Son exécution est suspendue.
- Le projet entier cesse de traiter de nouvelles fonctionnalités.
- Les autres fonctionnalités restent en attente.
- L'utilisateur doit intervenir depuis l'interface.
- La reprise de la fonctionnalité bloquée est explicitement autorisée par l'utilisateur.

Une fois la fonctionnalité débloquée et son parcours terminé, le traitement des fonctionnalités suivantes peut reprendre.

`blocked` est une position du workflow (décision D21) : la fonctionnalité bloquée est physiquement déposée dans le répertoire `blocked` (§3.1, §3.6) et sa position pré-blocage est enregistrée (§9.4). L'arrêt global du projet reste un interrupteur de traitement : il ne transfère aucune autre fonctionnalité vers `blocked`.

L'annulation d'une fonctionnalité suspendue en `blocked` met fin à son attente et lève l'arrêt global qui en découlait (§4.5, décision D22) ; elle ne déplace aucune autre fonctionnalité.

# 6. Gestion des Recipes Goose

## 6.1. Sélection

La Software Factory sélectionne la Recipe adaptée à l'étape et au type de travail.

La sélection puise dans le stock atelier de Recipes au niveau de l'application (`storage.recipes_root`, décision D46/ADR-046) : une seule version disponible par étape, partagée par tous les projets. Le mapping explicite étape → référence demeure en configuration globale, avec surcharge possible par projet (§3.4).

Goose exécute la référence exacte fournie.

La sélection des Recipes n'est pas laissée à la décision autonome de Goose.

## 6.2. Versionnement

Les Recipes sont versionnées explicitement et immuables.

Une tâche conserve la référence exacte de la Recipe utilisée.

Une nouvelle version ne modifie pas rétroactivement les références déjà établies.

Les Subrecipes sont gérées en interne par Goose et ne constituent pas des tâches Software Factory.

**Référence épinglée.** La référence est la désignation explicite attachée à chaque version publiée d'une Recipe. Software Factory la sélectionne (§6.1), la transmet à Goose et la consigne telle quelle, pour chaque lancement, aux journaux d'exécution (§12, catégories existantes, sans catégorie neuve, décision D29) ; la structure propre de la tâche d'exécution côté orchestrateur relève de la conception technique (§16). L'immuabilité promise au présent article s'entend contractuellement : une référence désigne un seul état de contenu, à jamais, embarquements compris. L'hébergement et la distribution des Recipes, la résolution des références, la vérification d'empreinte et la politique de sélection fine relèvent de la conception technique et du spike G2.

**Subrecipes.** Le graphe complet des Subrecipes d'une Recipe est couvert transitivement par sa référence : une référence immuable engage tout ce qu'elle embarque. Le versionnement individuel des Subrecipes reste interne à Goose (principe 10 du §2) ; Software Factory n'en trace pas les composantes. Les Subrecipes demeurent présentes dans l'arbre de processus pour la terminaison (§8.5, décision D25), tout en restant hors de la gestion des tâches Software Factory.

**Reproductibilité.** La reproductibilité promise est celle de la traçabilité et de la comparabilité : les références épinglées de chaque lancement, les exigences gelées à l'entrée dans `analysis` (§4.3) et les journaux conservés indépendamment des livrables (§12) permettent d'explorer, d'auditer et de comparer toute exécution passée. La régénération strictement identique n'est pas promise : le moteur d'exécution produit des variations inhérentes. Reproduire une livraison consiste à la tracer, non à la refaire à l'identique.

**Interactions.** Une mise à jour de Recipe ne modifie que les lancements ultérieurs, sans révision (décision D20, §3.5). Les retries techniques d'une erreur (§8.1, interdiction 5 du §3.6) et le rejeu d'une étape après incident (§8.4, décision D19) suivent la même règle uniforme : chaque exécution établit sa référence à son lancement ; aucune fixation particulière n'est prévue pour les reprises. La référence de chaque lancement est consignée aux journaux (§12), sans catégorie spécifique ajoutée. Le cycle de vie des processus d'exécution reste propriété des activités Temporal (§8.5, décisions D12 et D25).

# 7. Validation des résultats

## 7.1. Critères

Les critères de validation sont définis par Software Factory pour chacun des types de tâches.

Le catalogue initial comporte :

- `analysis`
- `specifications`
- `architecture`
- `development`
- `test`
- `correction`
- `delivery`

Les Recipes exécutent le travail, mais ne peuvent pas modifier les critères de validation métier.

**Squelette des critères.** Tout jeu de critères précise, uniformément pour les sept types : le livrable attendu de l'étape (table du §3.1) ; les contrôles déterministes applicables, le cas échéant ; les dimensions d'appréciation, le cas échéant ; et, pour les types concernés, le rattachement aux exigences gelées à l'entrée dans `analysis` (§4.3). Le contenu exhaustif de chaque checklist relève de la configuration globale, sous réserve de surcharge projet — les critères étant un paramètre configurable (§3.4).

**Exécuteur et juge.** Les contrôles automatiques sont effectués par les contrôles de Software Factory, au moyen d'activités Temporal prédéfinies (§13) ; ils ne sont jamais confiés à Goose, ni à la Recipe évaluée. La clause de souveraineté de la présente section s'étend ainsi : celui qui exécute le travail ne juge pas son résultat.

**Régime et épinglage.** Critères et modes proviennent par défaut de la configuration globale, avec surcharge possible par projet (§3.4). La surcharge les adapte sans jamais supprimer la validation humaine obligatoire de `delivery` (§7.4), ni permettre à une Recipe de modifier les critères métier. Comme les références de Recipes (D29), les critères et les modes sont épinglés à chaque lancement : tout changement ne prend effet qu'aux lancements ultérieurs, sans révision (D20). Ils n'entrent jamais dans le contrat `feature.yaml` (liste close, D23).

**Critères structurés et verdicts (décision D51, ADR-051).** Les critères de validation ont deux natures formalisées. Les **contrôles déterministes exécutables** sont des identifiants d'un **catalogue fermé** possédé par Software Factory : `livrable_present` (marqueur `livrable.md` présent dans le dossier de l'étape — applicable aux sept étapes) et `exigences_gelees_lisibles` (contrat gelé lisible et critères d'acceptation non vides — applicable à `test` et `delivery`). Chaque contrôle est évalué sur des faits observables (filesystem, contrat gelé), jamais sur le seul succès de la Recipe ni sur la seule existence de `livrable.md`, et produit un verdict `passed`, `failed` ou `not_applicable` avec **preuve** ou **motif**. Les **dimensions d'appréciation** sont des libellés libres dont le verdict est **toujours** `requires_human` : la machine ne les marque jamais satisfaites, elles sont affichées à la porte humaine (modes humain/mixte §7.2) et recueillies par la décision humaine. Le contenu et la sémantique du catalogue relèvent du propriétaire : aucun critère métier n'est inventé par la Software Factory ; tout ajout est un moteur d'évaluation dédié. Le **plancher** §3.1 (Recipe conclue et marqueur livrable présent) conditionne le verdict déterministe global mais ne rend aucun critère satisfait : le verdict est valide si le plancher est tenu, qu'aucun contrôle n'échoue et qu'aucune appréciation ne soit présente en mode automatique. En configuration (§3.4), une checklist s'exprime par `controles` (identifiants du catalogue) et `appreciations` (libellés) : dès que l'un des deux champs est fourni, tout le bloc configuré prime (le champ omis vaut liste vide — jamais complété silencieusement) ; à défaut, le squelette s'applique, ses dimensions d'appréciation n'étant retenues que pour les modes humain/mixte. Les contrôles inconnus ou non applicables à l'étape, les doublons, les libellés vides, les checklists explicitement vides et les appréciations en mode automatique sont refusés au chargement (doctrine D7). Chaque verdict est consigné à l'événement « Résultats des validations » (§12, catégorie existante) et affiché à la porte humaine.

**Contexte de validation épinglé (décision D50, ADR-050).** Au début de chaque étape, au lancement de la Recipe, la Software Factory résout un **instantané immuable** : référence de Recipe épinglée, empreinte du manifeste canonique (meilleur effort — absente si la référence ne se résout pas), mode de validation, checklist effective (contrôles et appréciations, contenu configuré ou structure du squelette, avec sa source), livrable attendu et rattachement aux exigences gelées. Cet instantané est transporté par le workflow et consommé **tel quel** par la validation de l'étape : une modification de configuration intervenue pendant la Recipe ne change ni le mode, ni la checklist, ni les contrôles appliqués au verdict — la nouvelle configuration s'applique à l'étape suivante (D20). Seul le **graphe de routage** est relu à la borne d'étape. Le contexte est persisté dans le suivi technique du run (`.orchestrator/runs/`) ; les critères réellement utilisés, leur source, la référence de Recipe et son empreinte sont tracés à l'événement « Résultats des validations » (§12, catégorie existante) et au démarrage de l'exécution. Il reste interne à l'orchestrateur et n'entre pas dans le contrat `feature.yaml` (D23).

**Deux étages.** Les critères d'acceptation (par fonctionnalité, portés par `feature.yaml`, gelés à l'entrée dans `analysis`, §4.3) et les critères de validation (par type de tâche, possédés par Software Factory) sont deux étages distincts. `test` et `delivery` mesurent les résultats au regard des exigences gelées ; des critères de validation ne remplacent jamais des critères d'acceptation, et inversement.

**Sortie de boucle.** La sortie de la boucle test↔correction est définie par les critères de validation de `test` : suite verte au regard des exigences gelées et aucune anomalie ouverte après interprétation humaine (mode mixte) signifient qu'aucune correction n'est nécessaire (§3.3). Aucun compteur ni aucune borne n'est introduit : il n'existe pas de compteur métier de tentatives (§8.2), et la question de la boucle infinie reste parkée.

## 7.2. Modes de validation

La validation est hybride :

- Automatique lorsque les critères sont vérifiables par des contrôles déterministes.
- Humaine lorsque le résultat nécessite une appréciation ou une décision.
- Mixte lorsque les contrôles automatiques précèdent l'approbation humaine.

**Modes par défaut.** Chaque type bénéficie d'un mode par défaut, déduit des principes de la présente section et ancré par le §7.4 :

| Type | Mode par défaut |
|---|---|
| `analysis` | Humain |
| `specifications` | Humain |
| `architecture` | Humain |
| `development` | Automatique |
| `test` | Mixte |
| `correction` | Automatique |
| `delivery` | Humain (§7.4) |

Les pauses humaines se concentrent là où siège le jugement ; l'automatisme prévaut là où des contrôles mécaniques suffisent. Un échec de contrôle automatique est un échec fonctionnel (§8.1 : « validation métier échouée »), traité selon les règles de reprise existantes (§8.2), dont le passage en `blocked` lorsqu'une intervention humaine est nécessaire ; aucun chemin neuf n'est créé. En `test`, une suite rouge signifie qu'une correction est nécessaire : la fonctionnalité passe en `correction` (§3.3), puis retourne obligatoirement en `test`.

## 7.3. Approbation humaine

Lorsqu'une approbation humaine est requise, elle porte sur le résultat global de la tâche.

L'utilisateur peut approuver ou refuser.

**Porte humaine (décision D52, ADR-052).** Une porte humaine est ouverte pour une étape et une exécution de Recipe données : elle est identifiée par `id = <étape>#<run_id>`, le `run_id` étant celui de la Recipe dont le résultat a été validé. Elle n'existe qu'après un verdict déterministe valide, uniquement en mode `humain` ou `mixte` ; elle est fermée dès la décision consommée, au blocage et à l'annulation. L'interface l'interroge (query Temporal `porte_humaine`) et n'affiche approbation/refus que si une porte est ouverte pour l'étape où se trouve la fonctionnalité ; la décision porte le `gate_id` de cette porte. Une décision reçue hors de sa porte (sans `gate_id`, d'une porte close ou ancienne, ou reçue pendant une Recipe, un blocage ou une étape automatique) est **sans effet** et consignée rejetée ; elle ne peut jamais satisfaire une porte ultérieure. Les ordres globaux — annulation (§4.5), arrêt (§8.5), désactivation (§3.5) — ne sont pas liés à une porte ; l'autorisation de reprise (§8.4) reste portée par son intention.

**Commande humaine durable (décision D58, ADR-058).** Une approbation ou un refus est une commande durable : la décision est consignée **d'abord** au journal (§12, D24) sous un identifiant `decision_id` avec l'état de livraison `en_attente`, puis le signal Temporal portant `gate_id` et `decision_id` est livré et son issue consignée en accusé (`livree`, `non_livree` si aucun workflow n'est ouvert — définitif, `en_attente` si Temporal est injoignable ou si l'accusé n'a pas pu être consigné). Les commandes sans accusé définitif sont réconciliées à chaque cycle du lanceur (y compris après redémarrage) : le signal est rejoué et le workflow ignore silencieusement un `decision_id` déjà reçu (idempotence). L'interface n'annonce une décision comme réussie que lorsque sa trace durable et sa livraison sont acquises ; la décision consignée porte `decision_id`, `gate_id`, `etape` et `run_id`.

En cas d'approbation, le workflow poursuit son parcours.

En cas de refus :

- La fonctionnalité passe à `blocked`.
- Le motif du refus est enregistré.
- Les observations de l'utilisateur sont conservées.
- Aucune reprise automatique n'est autorisée.

La reprise nécessite une autorisation explicite depuis l'interface Software Factory.

Le statut `blocked` est une position du workflow (décision D21) : la fonctionnalité est déposée dans le répertoire `blocked` et sa position pré-blocage est enregistrée (§3.6, §9.4).

## 7.4. Livraison

La validation finale de `delivery` est obligatoirement humaine.

Après approbation :

1. Le dossier est déplacé vers `completed`. Ce déplacement constitue la livraison : la position du dossier est l'état métier de la fonctionnalité (§9.2). Aucun état persistant supplémentaire n'est créé.
2. Le workflow Temporal associé est clôturé, après que le déplacement a réussi.
3. La fonctionnalité suivante peut être sélectionnée.

L'approbation humaine, le déplacement et la clôture sont tracés dans les journaux (§12).

# 8. Gestion des erreurs et des reprises

## 8.1. Distinction des erreurs

Deux catégories d'erreurs sont distinguées.

**Échecs fonctionnels :**

- Résultat Goose non conforme.
- Critères d'acceptation non satisfaits.
- Validation métier échouée.

Ils sont traités selon les règles de reprise du workflow.

**Erreurs techniques :**

- Indisponibilité réseau.
- Interruption de processus.
- Exécution sans terme : processus vivant, sans progression ni achèvement (§8.5).
- Indisponibilité temporaire de service.
- Incident d'infrastructure.

Elles sont gérées par Temporal et ses mécanismes techniques de retry. La gestion des interruptions et de la terminaison des processus Goose est précisée au §8.5 (décision D25).

## 8.2. Reprise fonctionnelle

La stratégie de reprise dépend de la position de la fonctionnalité dans le workflow.

Il n'existe pas de compteur métier de tentatives.

Lorsqu'une intervention humaine est nécessaire, la fonctionnalité passe à `blocked`.

La reprise est uniquement autorisée depuis l'interface.

Le dossier séjourne dans `blocked` jusqu'à ce que la reprise soit autorisée ; il regagne alors sa position pré-blocage enregistrée (§3.6, décision D21).

Le statut `blocked` et le graphe des transitions sont décrits au §3.6 (décisions D18 et D21) ; la politique de reprise par position est définie au §8.4 (décision D19).

## 8.3. Livrables

Lors d'une reprise :

- Les nouveaux livrables remplacent les précédents.
- Les livrables précédents ne sont pas conservés comme versions actives.
- Les journaux d'exécution restent conservés.

## 8.4. Politique de reprise par position

La stratégie de reprise dépend de la position de la fonctionnalité dans le workflow (§8.2). Elle est définie ici selon deux axes : la nature de l'interruption et la position.

**Nature des interruptions.** Trois origines sont distinguées :

- Erreurs techniques (§8.1) : elles sont gérées par Temporal et ses mécanismes de retry, dans l'étape courante, sans mouvement de dossier. Elles ne relèvent pas de la présente politique.
- Échecs fonctionnels (§8.1) : ils suivent la table ci-dessous.
- Interventions humaines : le refus (§7.3) conduit au mouvement vers `blocked` (position du workflow, §3.6, décision D21). L'arrêt global du projet (§5.3) suspend le traitement sans transfert vers `blocked` (décision D21).

**Table de reprise par position.**

| Position | Échec fonctionnel ou refus humain | Effet de la reprise autorisée |
|---|---|---|
| `backlog` | Sans objet (fonctionnalité non engagée) | Rien à relancer : la fonctionnalité attend sa sélection (§5.1, §5.2) |
| `ready` | Sans objet (en file d'attente) | Rien à relancer : la fonctionnalité redevient électible au prochain tick du scanner |
| `analysis` | La fonctionnalité passe à `blocked` | Retour en `analysis` (position pré-blocage), puis relance de l'étape |
| `specifications` | La fonctionnalité passe à `blocked` | Retour en `specifications` (position pré-blocage), puis relance de l'étape |
| `architecture` | La fonctionnalité passe à `blocked` | Retour en `architecture` (position pré-blocage), puis relance de l'étape |
| `development` | La fonctionnalité passe à `blocked` | Retour en `development` (position pré-blocage), puis relance de l'étape |
| `test` | Chemin désigné : passage à `correction` (§3.3) — boucle normale, non reprise | Retour en `test` (position pré-blocage) |
| `correction` | La fonctionnalité passe à `blocked` | Retour en `correction` (position pré-blocage), rejeu de l'étape, puis retour obligatoire en `test` (§3.3) |
| `delivery` | Refus humain (§7.3) : la fonctionnalité passe à `blocked`. Un échec de contrôle déterministe en `delivery` (possible par surcharge projet, §7.1) suit la règle générale ci-dessous : `blocked` | Retour en `delivery` (position pré-blocage) ; le circuit d'approbation reprend, une approbation entraînant son déplacement vers `completed` (§7.4, décision D17) |
| `completed` | Sans objet : état terminal, aucune reprise (§4.4, §3.6) | Sans objet : évolution via une nouvelle fonctionnalité dans `backlog` |
| `cancelled` | Sans objet : état terminal, aucune reprise (§4.5) | Sans objet : évolution via une nouvelle fonctionnalité dans `backlog` (§4.4) |

Un échec fonctionnel survenant hors de `test` conduit donc toujours à `blocked` : aucune relance automatique d'une étape en échec fonctionnel n'est prévue. Chaque entrée en `blocked` enregistre la position pré-blocage avant le mouvement (§3.6, décision D21) ; la reprise autorisée réalise le mouvement inverse, vers cette position.

**Granularité.** La reprise se fait à granularité d'étape entière : l'étape courante est rejouée (Recipe rejouée), les nouveaux livrables remplacent les précédents (§8.3), les journaux d'exécution restent conservés (§12). Aucune reprise à mi-étape n'est prévue.

**Canal de détection.** La reprise est autorisée uniquement depuis l'interface (§7.3, §8.2). L'autorisation humaine est enregistrée comme événement (§12, sans identité d'acteur, décision D16) ; c'est le scanner qui détecte au tick suivant la fonctionnalité en `blocked` dont la reprise est autorisée et émet l'intention du mouvement de retour (décision D12) : canal de détection unique, aucune intention émise directement par l'interface. La latence de reprise est bornée par l'intervalle de scan (§10, décision D26). Temporal (re)lance alors le workflow identifié par l'identifiant de la fonctionnalité (décision D12) ; l'idempotence du scanner empêche tout lancement multiple (§10). L'admission de la reprise suit la configuration effective : si l'étape pré-blocage est désactivée, l'intention est rejetée à la consommation (motif clair, aucun signal, aucun événement « Reprises ») et le dossier reste en `blocked` ; la garde est revérifiée juste avant le mouvement, y compris dans un workflow déjà ouvert (décision D55). L'autorisation non soldée reste valable : la reprise redevient possible dès la réactivation de l'étape.

**Absence de compteur.** Il n'existe pas de compteur métier de tentatives (§8.2) : aucun cycle échec → bloqué → reprise n'est borné par cette spécification.

**Blocage global.** Lever le blocage ne relance pas immédiatement la file du projet : une fois la fonctionnalité débloquée et son parcours terminé, le traitement des fonctionnalités suivantes peut reprendre (§5.3). La séquentialité (§5.1) s'applique à la fonctionnalité jadis bloquée jusqu'à son arrivée dans `completed`.

**Traçabilité.** Chaque reprise est journalisée (§12 : « Reprises »), avec la date et la nature, sans identité d'acteur (§3.5, décision D16).

**Frontières laissées ouvertes.** Cette politique ne règle pas : les modifications de configuration pendant une exécution ou une reprise (§14.9, règles générales au §3.5) ; la valeur de l'intervalle de scan (§10, décision D26). Le dossier supprimé ou introuvable au moment de la reprise suit le mécanisme de reconstruction du §11.2 (décision D24). L'annulation d'une fonctionnalité, y compris bloquée, ne prolonge pas cette politique : elle clôt le cycle de vie vers `cancelled` (§4.5, décision D22).

## 8.5. Interruptions et terminaison des processus Goose

**Classification.** Une exécution sans terme — processus vivant mais sans progression ni achèvement — est une erreur technique (§8.1, décision D25). Toute interruption d'exécution, quelle qu'en soit la cause, conduit au rejeu de l'étape entière (§8.4) : aucune reprise à mi-parcours n'est prévue et aucun état partiel n'est sauvé ; les protections contre les états partiellement écrits restent applicables (§11.3) et les livrables résiduels sont remplacés au rejeu (§8.3).

**Borne de durée.** Chaque exécution est soumise à une borne de durée, au-delà de laquelle elle est considérée sans terme et traitée comme erreur technique (§8.1). La valeur de cette borne et sa configurabilité relèvent de la conception technique. Une borne de durée n'est pas un compteur de tentatives (§8.2) : elle ne contredit aucune décision antérieure.

**Arrêt depuis l'interface.** L'utilisateur peut arrêter l'exécution en cours depuis l'interface (§13). L'arrêt suit une échelle d'escalade : signal gracieux, délai borné, puis terminaison forcée. Chaque cran est consigné aux journaux (§12), sans identité d'acteur (décision D16). Ces mécanismes donnent une fin assurée aux attentes « après terminaison normale d'une Recipe Goose en cours » (§3.5, §3.6, §4.5) : ni une exécution suspendue ni un processus récalcitrant ne peuvent immobiliser indéfiniment le projet (§5.1) ni différer indéfiniment un mouvement vers `blocked` ou `cancelled`.

La demande d'arrêt est portée par l'activité d'exécution elle-même (annulation de l'activité, décision D53) : elle déclenche l'escalade réelle sur le groupe de processus de l'exécution en cours. La terminaison effective de l'arbre de processus est **confirmée** — processus terminé, crans d'escalade et fin forcée consignés aux journaux — avant tout rejeu ou mouvement ; l'étape interrompue est alors rejouée exactement une fois. Un signal d'arrêt déjà consommé n'entraîne jamais de relance en boucle.

**Unité d'arbre de processus.** La terminaison porte sur l'ensemble de l'arbre de processus de l'exécution, y compris les Subrecipes gérées en interne par Goose (§6.2) : interrompre le seul processus principal laisserait des descendants vivants écrire sur le dossier de la fonctionnalité, y compris après une relance. Ce principe sera validé en conception technique par le contrat d'invocation de Goose (spike G2).

**Hygiène au redémarrage.** Au redémarrage de Software Factory ou d'un worker Temporal, les exécutions démarrées sans fin enregistrée (§12) sont rapprochées de la réalité du filesystem et les processus orphelins neutralisés avant toute relance. Le rapprochement s'appuie sur le journal comme mémoire indépendante (décision D24) ; son mécanisme relève de la conception technique.

La réconciliation s'exécute au démarrage du service, avant le scanner et le lanceur, et avant toute nouvelle exécution d'étape (décision D54). Aucun signal n'est jamais émis sur la seule foi d'un identifiant de processus potentiellement réutilisé : l'identité de l'orphelin est vérifiée (cohérence du processus et de son groupe, démarrage dans une fenêtre horodatée bornée) avant toute neutralisation. Un orphelin identifié est neutralisé par l'escalade complète et la fin forcée est tracée avec ses crans ; un processus déjà terminé est clôturé sans signal. Lorsque l'identité ne peut pas être établie (métadonnées absentes ou illisibles, identité non vérifiée, neutralisation insuffisante), aucun signal arbitraire n'est émis : l'exécution reste ouverte, un constat persistant est consigné et aucune nouvelle exécution n'est autorisée — le service ne démarre pas — tant que la condition n'est pas levée (blocage sûr).

**Propriétaire du cycle de vie.** Le cycle de vie des processus Goose appartient aux activités Temporal : Temporal est le lanceur unique (décision D12) et tient la gestion technique des erreurs (§13). Software Factory ne met fin à aucun processus en dehors de ces activités.

**Hors périmètre du cadrage.** Ne relèvent pas de cette spécification : les valeurs numériques (borne de durée, délai gracieux), le choix des signaux, le suivi technique des processus (fichier d'identification éventuel dans `.orchestrator/`) et les limites de ressources entre projets — conception technique et spikes G2/G6.

# 9. Architecture filesystem

## 9.1. Structure proposée

```text
mon-projet/                     ← racine du projet (périmètre opérationnel exclusif)
├── states/                     ← douze positions du workflow (ADR-045/D45)
│   ├── backlog/
│   ├── ready/
│   ├── analysis/
│   ├── specifications/
│   ├── architecture/
│   ├── development/
│   ├── test/
│   ├── correction/
│   ├── delivery/
│   ├── completed/
│   ├── blocked/
│   └── cancelled/
├── project.yaml
└── .orchestrator/
```

**Racine du projet.** L'arborescence ci-dessus se lit depuis la **racine du projet** : ce répertoire constitue le périmètre opérationnel exclusif de la Software Factory V2. Le dossier parent qui héberge les racines de projets — par exemple `projects/` à la racine d'un dépôt — est **hors périmètre** : il n'est jamais parcouru par le scanner, Temporal, l'interface ni aucun traitement de l'usine (§10) ; chaque projet est présenté à l'usine directement, en tant que racine. La fabrique ne remonte jamais au-delà de sa racine et n'inspecte aucune arborescence voisine. Cette règle dissout toute question de coexistence ou de migration avec des arborescences préexistantes : l'usine n'a pas à connaître le dossier parent.

**`project.yaml` racine.** Le fichier `project.yaml` figurant dans l'arbre ci-dessus siège à la racine du projet et décrit le projet lui-même — il ne concerne aucune fonctionnalité individuelle, celles-ci étant décrites par leur `feature.yaml` (§9.4). Il reprend le contrat du manifeste projet de la V1 (décisions D2, D6 à D9 : identifiant slug immuable, nom, description, statut, horodatages UTC, métadonnées contrôlées et bornées). Un exemple de racine de projet est fourni par le propriétaire (`projects/portail-co/` : `project.yaml`, `README.md` documentaire, espace d'audit `.orchestrator/`) : la racine V2 prolonge ainsi l'implantation plate D2 du conteneur, laquelle accueille en outre l'arborescence de workflow (§3.1). Le dossier conteneur qui héberge les racines reste, selon la règle précédente, hors périmètre de parcours. Toute évolution du schéma de ce fichier pour la V2 relève de la conception technique.

**Stock atelier de Recipes (hors projet).** Depuis la décision D46 (ADR-046), le dossier `recipes/` ne figure plus dans l'arbre projet : les Recipes vivent dans un **stock atelier unique** au niveau de l'application (`storage.recipes_root`, par défaut `recipes/` à la racine du dépôt), partagé par tous les projets gérés — une seule version disponible par étape. La racine close ne conserve plus que `states/`, `project.yaml` et `.orchestrator/` ; le contrôle d'intégrité (§11) reconnaît ces trois éléments, tout autre élément y étant signalé sans être jamais supprimé. Chaque version publiée au stock y demeure immuable : une fois écrite, elle n'est jamais réécrite ; une correction produit une nouvelle version. La Software Factory calcule une empreinte SHA-256 à la publication, la revérifie à chaque lancement et consigne la référence `<bundle>@<libellé-de-version>[#<sha256>]` telle quelle aux journaux d'exécution (§6.2, décision D29). Les Subrecipes accompagnant un bundle siègent dans le même dossier : le graphe transitoire est ainsi couvert par les mêmes empreintes. La publication est write-once et consignée au journal global `logs/config-changes.jsonl` (D44) ; le dépôt passe par la route dédiée `POST /usine/publication` — formulaires d'administration refondus (création et modification miroir avec sélection des Recipes par étape), sans formulaire navigateur de dépôt pour le moment (décision D47, ADR-047, révision 0.24) ; le filesystem reste la source de vérité (principe 2).

Chaque fonctionnalité est représentée par un dossier unique.

Exemple :

```text
development/
└── authentication-system/
    ├── feature.yaml
    ├── README.md
    ├── requirements/
    ├── specifications/
    ├── architecture/
    ├── src/
    ├── tests/
    └── logs/
```

Le fichier `feature.yaml` contient les informations structurées de la fonctionnalité. Son contrat — liste close de champs, types, fenêtres de mutation — est défini au §9.4 (décision D23).

## 9.2. Source de vérité

La position physique du dossier détermine la position métier de la fonctionnalité.

Les métadonnées ne peuvent pas contredire cette position, sauf pour l'état suspendu `blocked`, où la position pré-blocage est portée par les métadonnées (§3.6, décision D21) ; hors `blocked`, le champ correspondant est nul (§9.4).

Temporal conserve l'état d'orchestration, mais ne constitue pas la source de vérité de la position physique.

La Software Factory doit garantir la cohérence entre les dossiers, les métadonnées et les exécutions Temporal.

## 9.3. Déplacements

Les déplacements sont exclusivement réalisés par Software Factory.

Ils doivent être contrôlés, atomiques autant que possible et traçables.

Goose ne peut pas déplacer les dossiers.

Un déplacement manuel ne constitue jamais une autorisation de transition ou de reprise.

## 9.4. Contrat du fichier `feature.yaml`

Le fichier `feature.yaml` siège à la racine du dossier de chaque fonctionnalité ; son contrat, établi par la décision D23, prend effet dès l'admission dans `ready` (§4.2) ; dans `backlog`, aucun fichier descriptif n'est obligatoire (§4.1).

**Liste close de champs.** La liste ci-dessous est exhaustive : toute clé inconnue rejette la lecture du fichier (décision D7, ADR-007).

| Champ | Type | Nullabilité | Rédacteur | Fenêtre de mutation |
|---|---|---|---|---|
| `description` | Texte | Non nul dès l'admission dans `ready` (§4.2) | Utilisateur | Modifiable jusqu'à l'entrée dans `analysis`, figée ensuite (§4.2, §4.3) |
| `criteres_acceptation` | Liste de textes | Non vide dès l'admission dans `ready` (§4.2) | Utilisateur | Idem (`description`) |
| `position_pre_blocage` | Étape du catalogue ou nul | Nul hors `blocked` | Software Factory | Écrit avant tout mouvement vers `blocked` (§3.6, décision D21) ; remis à nul lors du retour autorisé |
| `raison_blocage` | Texte ou nul | Facultatif | Acteur à l'origine du blocage : motif de refus (§7.3) ou échec fonctionnel (§8.4) | Écrit à l'entrée en `blocked` ; remis à nul lors du retour autorisé |

**Gel des exigences.** Les fenêtres de mutation encodent le gel du §4.3 : passé l'entrée dans `analysis`, la description et les critères d'acceptation sont figés. Le contrôle d'exécution de ce gel relève de la conception technique.

**Invariants.** Hors `blocked`, `position_pre_blocage` et `raison_blocage` sont nulles : les métadonnées ne contredisent jamais la position physique (§9.2). En `blocked`, la position pré-blocage est portée par les métadonnées (décision D21).

**Exclusions motivées.** Sont explicitement exclus du contrat :

- L'identifiant : porté par le nom du dossier (§2, principe 3 ; §4.1), jamais redondé dans les métadonnées.
- Toute identité d'acteur (décision D16).
- Tout état persistant supplémentaire : la position physique est l'état métier (§9.2, décision D17).
- Tout compteur de tentatives (§8.2).
- Toute valeur calculée : un indicateur dérivé se recalcule, il ne se stocke pas.
- Les références de Recipes : elles appartiennent aux tâches d'exécution — tracées aux journaux (§12) et spécifiées au §6.2 (décision D29) —, pas à la fiche fonctionnelle.
- Les informations d'orchestration et la sérialisation exacte du fichier : relèvent de la conception technique (§16).

**Métadonnées de suivi.** Aucune métadonnée de suivi n'est rendue obligatoire à ce stade ; un bornage éventuel (forme, volumétrie) sera fixé en conception technique, dans l'esprit des métadonnées contrôlées de la V1 (décision D9).

# 10. Scanner périodique

Software Factory dispose d'un scanner périodique.

Le scanner :

- Parcourt les répertoires du workflow, strictement confinés à la racine du projet — le dossier parent n'est jamais parcouru (§9.1).
- N'interprète pas comme des fonctionnalités les éléments d'infrastructure de la racine : dossiers d'étapes du workflow, `project.yaml`, `.orchestrator/` (§9.1).
- Détecte les nouveaux dossiers.
- Détecte les changements de position.
- Identifie les dossiers manquants ou incohérents.
- Vérifie les conditions d'admission (§4.2).
- Émet les intentions des traitements nécessaires (détecteur pur : il ne lance jamais un traitement lui-même, décision D12).

Aucun filesystem watcher n'est prévu.

L'intervalle de scan est configurable. Sa valeur initiale est de 60 secondes, exprimée en secondes entières ; il ne peut pas descendre sous 5 secondes. Ce plancher évite un cadencement agressif inutile ; aucune borne haute n'est imposée, une valeur longue n'ayant d'autre coût qu'une latence de détection accrue (§11.2, §15).

Une seule valeur s'applique à toute l'usine : elle est portée par la configuration applicative, au même titre que les autres réglages techniques. Le réglage est statique : aucune adaptation automatique selon l'activité n'est prévue.

Conformément à la décision D20, une modification de l'intervalle est appliquée automatiquement, sans révision : la nouvelle valeur s'applique au tick suivant, sans effet de bord sur les exécutions en cours, grâce à l'idempotence du scanner.

Ce cadencement borde les latences d'entrée et de détection : l'élection d'un dossier déposé dans `ready` (§5.2), la reprise après débloquage (§8.4), la détection des dossiers supprimés ou incohérents (§11.2) et des déplacements manuels hors arcs (§3.6). Il ne borde pas l'avancement entre étapes à l'intérieur d'une fonctionnalité en traitement : chacune dispose de son workflow Temporal (décision D12), dont le rythme est celui des Recipes. Cette limite de périmètre sera confirmée en conception technique.

Le scanner doit être idempotent et empêcher le lancement multiple d'une même fonctionnalité.

**Identité non ambiguë et exécutions en cours.** Le scanner construit un index global nom → positions : un nom présent dans plusieurs positions fait l'objet d'un constat persistant (§4.1) et n'est l'objet ni d'une intention ni d'un candidat d'élection. Un déplacement manuel constaté (§11.1) pour une fonctionnalité dont une exécution Goose est ouverte — dérivée du journal, démarrage sans événement de fin — n'est pas réparé immédiatement : le constat mentionne le report et l'intention de remise en place n'est émise qu'après la fin de l'exécution (§11.1).

# 11. Intégrité du filesystem

Le contrôle d'intégrité connaît les éléments attendus à la racine du projet (§9.1) : dossiers d'étapes du workflow, `project.yaml`, `.orchestrator/`. Un élément inattendu y est signalé ; rien n'est jamais supprimé automatiquement.

## 11.1. Déplacements accidentels

Lorsqu'un dossier connu est déplacé manuellement, Software Factory doit identifier son emplacement attendu et le remettre automatiquement en place.

Cette correction doit être tracée.

Un dossier inconnu ou dont l'identité ne peut pas être établie ne doit pas être déplacé arbitrairement.

**Réparation différée pendant une exécution.** La remise en place automatique est différée tant qu'une exécution Goose est ouverte pour la fonctionnalité : l'état « exécution ouverte » est dérivé du journal (§12, catégorie « Démarrage et fin des exécutions » — démarrage sans événement de fin), le verrou des mouvements ne bornant pas un processus Goose en cours. Le constat de déplacement manuel signale le report et aucune intention de remise en place n'est émise pendant l'exécution ; la réparation s'applique au tick suivant après la fin de l'exécution (ou le constat se résout si la position est redevenue cohérente). Une intention déjà émise est différée plutôt que rejetée (l'intention reste en attente, réessayée au cycle suivant), et aucune trace de mouvement n'est écrite tant que la réparation est différée.

## 11.2. Suppression accidentelle

Lorsqu'un dossier est supprimé accidentellement, Software Factory doit tenter de le reconstruire automatiquement (décision D24).

**Mécanisme de suivi indépendant.** Le journal des déplacements de dossiers (§12) constitue la mémoire indépendante de l'état du workflow : il survit à la suppression du dossier d'une fonctionnalité et permet d'établir son identité, sa dernière position connue et ses exigences figées. Les catégories « Transitions » et « Déplacements de dossiers » sont portées critiques (§12) : l'événement de journal précède tout mouvement de dossier, aucun mouvement n'existe sans trace. Un registre de détection calculé par rejeu de ce journal peut servir de cache : il se recalcule, il ne se stocke pas comme vérité concurrente — la position physique demeure la source de vérité (§9.2).

**Investigation préalable.** Un dossier porté manquant est d'abord recherché : un déplacement manuel hors des arcs définis est traité selon §11.1 (identification de l'emplacement attendu, remise en place tracée). Ce n'est une suppression présumée qu'à l'échec de cette recherche. Aucune identité n'est fabriquée : un dossier dont l'identité ne peut pas être établie n'est pas reconstitué arbitrairement (principe du §11.1).

**Reconstruction.** La reconstruction rétablit le dossier avec son nom d'origine — son identifiant (§4.1) —, sa position d'avant suppression et son `feature.yaml` conforme au contrat (§9.4) : pour un dossier ayant atteint `analysis`, la description et les critères d'acceptation sont restaurés tels qu'au gel (§4.3), jamais réécrits ; le cas de la suppression avant gel est traité au paragraphe suivant. Elle restaure les informations restaurables depuis le journal ainsi que les copies fortuitement disponibles ailleurs ; elle ne garantit pas la récupération des fichiers qui ne disposent d'aucune autre copie.

**Suppression avant gel.** Si le dossier supprimé n'avait jamais atteint `analysis` — positions `backlog` ou `ready` —, sa description et ses critères d'acceptation n'ont jamais été gelés (§4.3) et ne figurent dans aucune catégorie de journal (§12). La reconstruction rétablit alors l'identité et la position depuis le journal des déplacements, recrée un `feature.yaml` vide conforme au contrat minimal (§9.4), et le dossier rejoint le régime des dossiers non admis (§4.2) : visible dans l'interface, non électible tant que ses informations ne sont pas complètes. Le complément suit la voie déjà établie du §4.2 — édition autorisée hors `analysis`, admission recalculée au tick suivant — et relève d'une disposition humaine explicite ; aucune réécriture automatique, aucune invention de contenu. Les copies fortuitement disponibles ailleurs restent mobilisables comme au cas précédent.

**Régénération des livrables.** Les livrables ne sont pas recopiés : ils sont régénérés par le jeu normal des Recipes, conformément à leur caractère remplaçable (§8.3). La reconstruction rétablit un état antérieur : elle n'emprunte aucun arc du graphe des transitions (§3.6) et n'appelle aucune autorisation exceptionnelle — l'automaticité est celle déjà énoncée en tête de cette section.

**Traces et visibilité.** Chaque étape — constat du manque, recherche, reconstruction, régénération — est consignée aux journaux (§12). La fonctionnalité reconstruite est signalée dans les journaux uniquement : aucun champ supplémentaire n'est ajouté à son dossier (contrat clos, §9.4). La détection intervient au tick de scan suivant (§10) et la prise de connaissance relève de l'interface ; aucun mécanisme de notification externe n'existe (décisions D5 et D16).

**Coordination et limites.** Côté exécution, la disparition se manifeste comme une erreur technique (§8.1), traitée par les mécanismes de retry de Temporal ; la coordination précise entre reconstruction et exécutions en cours relève de la conception technique (§16). Les sauvegardes périodiques ne sont pas mandatées à ce stade : elles demeurent une question d'exploitation à traiter en conception technique (§16).

## 11.3. Sécurité

Les protections déjà établies pour la V1 restent applicables :

- Confinement des chemins.
- Protection contre les traversées de répertoires.
- Contrôle des liens symboliques.
- Écritures sécurisées.
- Gestion des accès concurrents.
- Protection contre les états partiellement écrits.

# 12. Conservation des journaux

Les journaux Goose et Temporal sont conservés sans suppression automatique.

Ils comprennent notamment :

- Démarrage et fin des exécutions.
- Résultats des Recipes.
- Erreurs techniques et fonctionnelles.
- Résultats des validations.
- Livraisons.
- Décisions humaines.
- Refus et motifs.
- Reprises.
- Transitions.
- Déplacements de dossiers.
- Modifications de configuration.

Les décisions humaines consignent la référence de la porte concernée (`gate_id`, `etape`, `run_id`) ; une décision rejetée (porte absente ou obsolète) est consignée dans la même catégorie avec la mention de rejet. Une décision humaine est une commande durable identifiée par un `decision_id` (décision D58) : l'événement de décision porte l'état de livraison `en_attente`, puis un accusé de livraison dans la même catégorie et avec le même `decision_id` porte `livree`, `non_livree` ou les motifs de report — aucune catégorie nouvelle n'est introduite (approbation en « Décisions humaines », refus en « Refus et motifs »).

La conservation des journaux doit rester indépendante du remplacement des livrables.

La création d'une fonctionnalité depuis l'interface (§4.1, décision D62) est consignée dans la catégorie « Déplacements de dossiers » avec une source nulle, la cible `backlog` et la mention de création — aucune catégorie nouvelle ne lui est consacrée.

Les catégories « Transitions » et « Déplacements de dossiers » sont portées critiques (décision D24) : l'événement de journal précède tout mouvement de dossier, et aucun mouvement n'existe sans son événement de journal. Cette exigence alimente le mécanisme de reconstruction des dossiers supprimés (§11.2).

Les catégories « Démarrage et fin des exécutions » sont également portées critiques (décision D25) : aucune exécution ne démarre sans son événement de démarrage, et toute terminaison — normale, anormale ou forcée — porte son événement de fin. Ces événements alimentent la détection des exécutions sans terme et la réconciliation au redémarrage (§8.5).

Un constat persistant — dossier non admis (§4.2), nom de dossier invalide (§4.1), anomalie de déplacement (§3.6) — est consigné une fois aux journaux et suivi jusqu'à sa résolution, sans répétition aux ticks du scanner. L'interface reflète l'état courant, recalculé à chaque tick, et non des événements répétés. La résolution est toute transformation qui met fin au constat : complétion des informations, retour en `backlog`, annulation, suppression ou disparition de la condition détectée.

# 13. Répartition des responsabilités

| Composant | Responsabilités |
|---|---|
| Software Factory | Règles métier, configuration, scanner, sélection des Recipes, contrôles et déplacements |
| Temporal | Orchestration durable, activités, reprises, gestion technique des erreurs |
| Goose AI | Exécution des Recipes et Subrecipes |
| Filesystem | Source de vérité de la position et stockage des données métier |
| Interface utilisateur | Gestion des fonctionnalités — création depuis l'interface comprise (décision D62) —, approbations, autorisations de reprise, arrêts d'exécution et retours en `backlog` des dossiers non admis |

Aucune étape du cadrage courant n'assigne d'opérations Git à l'usine. Si de telles opérations étaient confiées ultérieurement, elles seraient exclusivement réalisées par des activités Temporal prédéfinies ; Goose ne recevrait pas la responsabilité de les piloter directement.

# 14. Points restant à spécifier

Les décisions fonctionnelles principales sont consolidées. Les sujets suivants résument leur état de spécification : tous sont couverts, sauf un solde au point 7 (détails d'implémentation diffrés en conception technique).

1. Définition précise des transitions autorisées entre les neuf étapes — *spécifié au §3.6 (décision D18)*.
2. Représentation du cas où une étape est désactivée alors que le dossier se trouve déjà dans cette étape — *spécifié au §3.6 (décision D21)*.
3. Politique de reprise exacte pour chaque position du workflow — *spécifié au §8.4 (décision D19)*.
4. Gestion de l'annulation d'une fonctionnalité — *spécifié au §4.5 (décision D22)*.
5. Structure complète de `feature.yaml` — *contrat minimal spécifié au §9.4 (décision D23) ; sérialisation différée à la conception technique*.
6. Définition du mécanisme indépendant de reconstruction des dossiers supprimés — *spécifié au §11.2 (décision D24)*.
7. Stratégie de synchronisation entre le scanner et Temporal — *partiellement spécifié (décision D12 : scanner = détecteur pur émettant des intentions, Temporal = lanceur unique, sémantique exactement-fois par identifiant de workflow) ; le solde — sérialisation des ticks et validation de l'intention au lancement (§3.5) — relève de la conception technique.*
8. Gestion des interruptions et de la terminaison des processus Goose — *spécifié au §8.5 (décision D25)*.
9. Gestion des modifications de configuration pendant une exécution et prévention des courses concurrentes — *spécifié au §3.5 (décision D20)*.
10. Versionnement des Subrecipes et reproductibilité des exécutions — *spécifié au §6.2 (décision D29)*.
11. Définition précise des critères de validation par type de tâche — *spécifié au §7 (décision D30)*.
12. Valeur initiale et contraintes de l'intervalle de scan — *spécifié au §10 (décision D26)*.
13. Gestion des dossiers partiellement déposés dans `ready` — *spécifié au §4.2 (décision D27)*.
14. Traitement des collisions de noms et des noms de dossiers invalides — *spécifié au §4.1 (décision D28)*.

# 15. Critères généraux d'acceptation

La V2 devra notamment démontrer que :

- Une fonctionnalité peut être créée dans `backlog` par dépôt de dossier.
- L'admission dans `ready` exige description et critères d'acceptation.
- Une fonctionnalité admise dans `ready` possède un `feature.yaml` conforme au contrat (§9.4).
- Une seule fonctionnalité est exécutée simultanément par projet.
- L'ordre de sélection est alphabétique.
- Le workflow respecte les étapes activées et les transitions autorisées (§3.6).
- Une étape désactivée est sautée.
- Un dossier se trouvant dans une étape désactivée est conduit en `blocked`.
- Une modification de configuration est prise en compte après la fin de la Recipe en cours.
- Les corrections entraînent un retour obligatoire dans `test`.
- Une fonctionnalité ne rejoint `completed` qu'après approbation humaine de la livraison.
- Un refus humain provoque un blocage.
- Un blocage suspend le traitement des autres fonctionnalités du projet.
- L'annulation transfère le dossier dans `cancelled`, dont le contenu reste intact et la réouverture impossible.
- L'annulation d'une fonctionnalité bloquée lève l'arrêt global du projet.
- Une reprise exige une autorisation depuis l'interface.
- Les déplacements physiques sont contrôlés par Software Factory.
- La position physique reste la référence métier.
- Les erreurs techniques et fonctionnelles sont traitées séparément.
- Une exécution sans terme est traitée comme erreur technique, et l'utilisateur peut arrêter une exécution en cours depuis l'interface (§8.5).
- Un changement de l'intervalle de scan prend effet au tick suivant sans affecter les exécutions en cours (§10).
- Un dossier déposé directement dans `ready` sans informations complètes n'est ni élu ni perdu : il attend sa complétion, son retour en `backlog` ou une disposition humaine, de façon visible et tracée (§4.2).
- Un dossier dont le nom est invalide ou équivalent au nom d'un autre dossier du même répertoire n'est ni élu ni perdu : il est détecté, tracé et soumis à une disposition humaine (§4.1).
- Chaque exécution conserve la référence exacte de la Recipe utilisée ; les références, les exigences gelées et les journaux permettent de tracer et de comparer toute exécution passée (§6.2).
- Chaque type de tâche est validé selon ses critères et son mode ; la validation finale de `delivery` est humaine (§7).
- Les journaux sont conservés sans suppression automatique.
- Un dossier supprimé accidentellement est détecté au tick de scan suivant puis reconstruit automatiquement, avec traçabilité complète (§11.2).
- Les versions exactes des Recipes sont respectées.
- Le parcours du scanner se limite à la racine du projet ; le dossier parent n'est jamais parcouru (§9.1, §10).
- Un dossier reconstruit après une suppression survenue avant le gel de l'analyse reste non électible jusqu'à complétion humaine de ses informations (§11.2, §4.2).

# 16. Conclusion

La Software Factory V2 repose sur un workflow piloté par le filesystem, orchestré par Temporal et exécuté par Goose.

Le dossier d'une fonctionnalité progresse physiquement à travers les étapes du workflow. La configuration globale et ses surcharges par projet permettent d'adapter le parcours sans introduire d'étapes personnalisées.

L'exécution reste séquentielle par projet, les validations humaines sont intégrées au cycle de vie et les incidents sont gérés selon leur nature.

Ce document constitue la base fonctionnelle de référence pour la prochaine phase : la conception technique détaillée de la Software Factory V2.
