# Journal des versions

Ce projet adhère aux principes de [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
et au versionnage sémantique. Les décisions de conception sont consignées dans
`DECISIONS.md` et `docs/adr/` ; la spécification de référence porte sa propre
révision (actuellement **0.39**).

## [Non publié]

### Ajouté

- **E11-F09 — conception technique adoptée en bloc (2026-12-29)**. Document
  ``docs/conception-technique-e11-f09.md`` : architecture cible (deux mémoires
  paramétriques INDÉPENDANTES par projet — Conception / Développement — n'ayant
  jamais vocation à remplacer les sources de vérité), réponse aux quinze points du
  cadrage §18.11, protocole de spike comparatif falsifiable (E11-D45 : baseline RAG
  documentaire T0 contre candidats paramétriques locaux T1/T2/T2bis + distant en
  opt-in T3, sonde de plateforme CUDA/MPS/MLX, neuf métriques, critères de décision
  gain ≥ 15 points absolus sur T0 et latence p95 ≤ 2×T0 — le spike peut réfuter
  l'orientation), proposition REC-031…REC-042 et feuille d'arbitrage
  ARB-F09-01…15 adoptée en bloc par le propriétaire, ARB-F09-10 tranché le même
  jour : **GPU local comme axe principal, modèles distants paramétrables en
  opt-in explicite**. Convention de numérotation « E11-Dxx » adoptée (Q2) pour
  désambiguïser D34–D45 face au registre E10 D01–D62.

- **E11 — lot 9.1 : socle registre des Memory Models (E11-F09)** — première
  tranche de la conception ci-dessus, sans aucun engagement technologique modèle
  (gelé jusqu'au spike comparatif obligatoire E11-D45). Nouveau paquet
  ``memoire/`` : ``corpus.py`` (règles d'inclusion/exclusion versionnées dans
  ``configuration/corpus-memoires.yaml`` — expressions régulières compilées au
  chargement, identifiants de motifs uniques ; collecte déterministe avec denylist
  et refus des liens symboliques ; scanner de secrets à double filet qui BLOQUE
  toute construction avant tout effet de bord sans jamais reproduire la valeur
  détectée ; instantanés immuables à manifeste canonique et identifiant adressé par
  contenu ``inst-<empreinte[:16]>`` — déduplication propre, changement postérieur
  à l'instantané ⇒ identifiant distinct REC-033/034·E11-D41/D42 ; copie dans un
  dossier voisin + revérification SHA-256 octet à octet + ``os.rename`` atomique,
  comportement tout ou rien) ; ``registre.py`` (emplacements normalisés confinés
  sous ``storage.memories_root``, formats slug/version fermés validés avant tout
  accès disque, candidates liées à leur instantané jamais écrasables E11-D42,
  journal JSONL append-only à genres clos — une ligne non conforme lève
  franchement plutôt que de taire, intégrité rejouée pièce à pièce SANS
  réparation §11, pointeur de version active écrit atomiquement
  mkstemp+fsync+``os.replace``, résolution de version confinée inter-projets
  E11-D34/D36). Nouvelle clé ``storage.memories_root`` (défaut
  ``../software-factory-memoires`` — HORS dépôt git, arbitrage Q3 ; ancrage
  identique à ``projects_root``). 38 tests Tier 1 hermétiques (ni modèle, ni
  réseau, ni serveur Temporal — uniquement dépôts et racines temporaires) — suite
  complète portée à 1302 tests passés. Lots suivants conditionnés au spike : 9.2
  pipelines & constructeur, 9.3 porte humaine & publication, 9.4 épinglage &
  injection (impact du contrat Recipe/F06 soumis à arbitrage spécifique), 9.5
  réconciliation.

- **E11 — arbitrage « état global » : option B adoptée par le propriétaire (2026-12-29)**.
  La taxonomie restée ouverte depuis la conception (§5.2 F01) est tranchée : **trois
  niveaux clos**, chacun expliquable par des faits énumérés — « Attention requise »
  (alerte critique active OU source en échec, données indisponibles ou périmées
  comprises), « Surveillance » (fonctionnalité bloquée OU alerte d'avertissement
  active), « Actif » (sinon). Entre projets, le pire niveau gagne ; les erreurs de
  registre (racine manquante D44) comptent en « Attention requise ». Couche
  d'affichage pure — rien n'est stocké (CA-6 lecture seule préservée).
  Implémentation : ``pilote/lecture.py`` (``EtatGlobal``, ``_evaluer_etat``,
  ``etat_global``, ``etat_global_usine`` ; champs ``etat``/``motifs_etat`` des cartes
  recalculés à chaque relevé), route ``GET /usine`` (puce consolidée en tête de
  bandeau + badge par carte, faits justificatifs portés en titre), note datée dans la
  conception §E11-F01 honorant la mention d'origine comme trace. 11 tests Tier 1
  (escalade des trois niveaux, priorité entre projets, échec de source par chmod
  restauré, D44, verrou d'ensemble clos) — suite complète portée à 1264 tests passés.

- **E11 — lot 8 : tableau de bord global (E11-F01) — clôture de l'epic E11**. Route
  ``GET /usine`` promue en accueil consolidé sur place (conception : « remplace l'agrégat
  actuel » — aucune route nouvelle) : carte complète par projet inscrit. **Extension de
  ``pilote/lecture.py``** : modèle ``CarteProjet`` (nom/description du manifeste V1 via le
  lecteur officiel ``features.projet.lire_projet``, compteurs ×12 positions dérivés des
  dossiers ``states/`` — jamais stockés comme état métier, barre de distribution D03 des
  neuf étapes opérationnelles à segments nuls omis, nœuds structurels séparés REC-002,
  exécutions ouvertes §8.5/D25 liées à la fiche F04, alertes actives par gravité D09,
  collisions d'identité D31 signalées sans attribution arbitraire, dernière activité
  métier, fraîcheur horodatée par source §11) ; ``sonder_filesystem`` sonde ``states/`` —
  un dossier illisible ne devient jamais un zéro silencieux ; **mémoire éphémère** (ARB-11)
  de la dernière carte réussie marquant « périmé » les données en cas d'échec avec son vrai
  horodatage de relevé (REC-003/scénario 4), carte « indisponible » motivée sans mémoire
  antérieure — aucun zéro fabriqué ; ``dernier_scan`` lit le flux F07 ``scans.jsonl``.
  L'en-tête ne porte que des agrégats factuels (projets inscrits, blocages cumulés,
  alertes critiques cumulées, sources en échec) et les trois horodatages distincts exigés
  par le cahier F01 §4 (dernière actualisation, dernier scan, dernière activité métier) :
  **aucun libellé d'« état global » synthétisé n'est calculé** — la taxonomie reste à
  confirmer (conception §5.2 « taxonomie à confirmer »), elle est soumise au propriétaire
  plutôt qu'inventée. Les constats des cartes sont assainis (fait daté seul, la clé vit
  dans l'écran projet — doctrine E10). Lecture seule CA-6 prouvée par empreinte d'arbre
  complète (SHA-256) avant/après deux visites. Formes E10 verrouillées par tests : corbeille
  à confirmation explicite (§5.1/D44), formulaire d'intervalle (D26), silence du projet
  vide, erreur de registre D44. 21 tests Tier 1 (simulation REC-003 par chmod restauré,
  sonde injectée, remise à zéro de la mémoire par test) — suite complète portée à 1253
  tests passés. **Epic E11 achevé en 8 lots (F01…F08), les 12 arbitrages du cahier §8
  traduits en ADR-065…ADR-076.**

- **E11 — lot 7 : détail projet et navigation par onglets (E11-F02)**. Coque projet
  ``GET /usine/{slug}`` (onglet par défaut Workflow) + ``GET /usine/{slug}/{onglet}``
  (ensemble clos workflow | fonctionnalites | activite | alertes — toute autre valeur
  refusée franchement), routeur ``web/projet.py`` monté **après** ``web_usine`` pour que
  les routes E10 à segment littéral gardent la priorité (garde de masquage documentée
  ``/usine/administration``, verrouillée par test). **En-tête d'état persistant** :
  fragment autonome ``/usine/{slug}/etat`` rechargé par polling HTMX léger à
  ``factory.interface.intervalle_actualisation_s`` (ARB-01/ADR-065, bornes [2..300]) —
  bibliothèque vendorisée seule, zéro JavaScript maison (D3) ; agrégats factuels
  (totaux E10 réutilisés, exécutions ouvertes D25, constats D31, alertes actives par
  gravité, fraîcheur horodatée par source) — aucune taxonomie d'« état global » calculé
  n'est inventée (elle reste à confirmer pour F01). **Nouveau module
  ``pilote/lecture.py``** : modèles de lecture composeurs sans duplication (§5.1) —
  ``ModeleFraicheur`` (horodatage UTC + erreur par source, §11), chronologie d'activité
  datée des quatre familles closes nommées par la conception (transitions ←
  TRANSITIONS+DEPLACEMENTS_DOSSIERS, exécutions ← DEMARRAGE_FIN_EXECUTIONS, décisions ←
  DECISIONS_HUMAINES+REFUS_ET_MOTIFS+REPRISES, constats ← marqueur D31 prioritaire sur
  la catégorie), rendus défensifs qui n'échouent jamais, distribution D03 (neuf étapes
  opérationnelles backlog…delivery composées depuis les constantes existantes, nœuds
  structurels séparés), aplatissement alphabétique E10, filtres locaux clos et
  pagination ARB-11. Quatre gabarits d'onglets : Workflow (barre de distribution peinte
  avec la palette publiée en variables CSS, douze positions dans l'ordre E10, exécutions
  ouvertes liées à la fiche F04), Fonctionnalités (identité/position/accès au détail —
  deep-link vers la carte opérationnelle du journal E10 via ancre additive
  ``#fonctionnalite-<nom>``, filtre local douze positions), Activité (chronologie plus
  récent d'abord, filtre famille clos, panneau dédié « Historique illisible » — jamais
  une liste vide trompeuse, REC-005/scénario 3), Alertes (actives + historique résolu
  du projet via le cycle de vie F03, filtre période clos, consultation seule D09). Point
  d'entrée « Détail par onglets » au registre. **Correctif annexe (faille latente E10
  révélée par les tests)** : ``_constats_ouverts``, ``_derniers_verdicts`` et l'écran
  journal n'interceptaient pas ``CorruptProjectDataError`` — un journal corrompu faisait
  tomber le registre entier en enveloppe JSON ; clauses élargies conformes à l'intention
  documentée (« l'écran continue de rendre », §12 best-effort), l'onglet Activité F02
  affichant de son côté le motif franc. 31 tests Tier 1 (sonde injectée, horloge factice,
  deux projets temporaires) — suite complète à 1232 tests passés.

- **E11 — lot 6 : actions opérationnelles et alertes graduées (E11-F03)**. Dialogue de
  confirmation détaillé (CA-2) autour des cinq mutations E10 existantes — approbation/refus
  d'une porte humaine (D52/D58), arrêt (D53), reprise autorisée (D55), annulation (D22) :
  ``GET /usine/{slug}/{nom}/confirmation/{action}`` (ensemble clos), projet, fonctionnalité,
  position, conséquences énumérées, motif obligatoire pour le refus (§7.3) et recommandé pour
  l'annulation (tracé durablement au registre) ; formulaire natif zéro JavaScript (D3), les
  boutons-post directs de l'écran projet deviennent des liens vers le dialogue — toutes les
  gardes métier E10 sont inchangées et revalidées à la consommation. **Jetons d'idempotence**
  (``pilote/jetons.py``, conception §6.7/D07 — REC-008) : ``uuid4`` généré à l'ouverture du
  dialogue, rejoué tel quel, déduplication serveur dans un registre append-only
  (``<projet>/.orchestrator/actions/jetons.jsonl``) ; asymétrie documentée et assumée — issue
  terminale consumée (rejeu = même accusé), issue transitoire non consumée (marqueurs
  explicites : Temporal injoignable, livraison différée…), jeton régénéré à chaque visite
  (l'opérateur n'est jamais piégé). **Alertes graduées** (``pilote/alertes.py``, §6.3/ADR-069) :
  trois gravités closes critique/avertissement/information (D09), état actif→résolu, table de
  correspondance gravité ← catégorie figée à la revue d'implémentation ; dérivation depuis
  quatre sources — constats persistants D31, fins anormales/forcées D25, seuil temporel C5
  (``max_duration_s`` défaut 7200 s), sondes Temporal (injoignable/inconnu) — sur des flux
  append-only séparés (``<projet>/.orchestrator/alertes/alertes.jsonl``,
  ``logs/alertes-usine.jsonl``, sérialisation canonique ADR-073, état courant par rejeu) ;
  déduplication ARB-05 par empreinte normalisée avec compteur ``occurrences`` +
  ``derniere_vue`` et fenêtre de regroupement ``alertes.fenetre_regroupement_s`` (défaut 3600 s,
  bornes [60..86400]) ; résolution **uniquement** après vérification effective de la
  disparition par relecture de la source (§11 — jamais fictive), historique résolu consultable,
  aucune suppression depuis l'UI. Écran ``/usine/alertes`` : relevé frais à chaque visite,
  filtres locaux validés contre les ensembles clos (avis franc si valeur inconnue), pagination
  ordinaire ARB-11 ; badge de navigation à compteurs par gravité (décoration — cache TTL 5 s,
  panne réduite à un badge muet, jamais un écran cassé). Dérivation branchée best-effort dans
  la boucle scanner (zéro changement de cadence, §10/D26). Correctifs annexes : include
  ``_messages.html`` dupliqué supprimé sur cinq gabarits hérités (bandeau affiché deux fois) ;
  deux tests E10 adaptés au flux de liens (sémantique D52 préservée). 54 tests Tier 1 nouveaux
  (27 alertes + 27 actions opérationnelles) — suite complète à 1201 tests passés.

- **E11 — lot 5 : diagnostics et réconciliation contrôlée (E11-F07)**. Six sondes de santé
  (``pilote/sante.py``, ADR-071) : handshake Temporal (délai configurable 3 s [1..30]),
  version Goose ≥ plancher 1.57, fraîcheur du scanner (dernier tick < 2 × intervalle, d'après
  ``logs/scans.jsonl``), runs ouverts confrontés aux processus vivants, filesystem (racines
  listables/stat + collisions), écart d'orchestration ≤ tolérance ; états
  ``sain/dégradé/indisponible/inconnu`` — toute vérification impossible vaut inconnu, jamais
  sain (§11) ; cache TTL 5 s reconstructible et coutures d'injection (``_ping_temporal``,
  ``_version_goose_brute``, ``inspecteur=``, ``workflows_ouverts=``). Nouveaux modules
  ``pilote/diagnostics.py`` (flux séparés ADR-073 : ``logs/scans.jsonl``,
  ``logs/diagnostics-usine.jsonl``, ``<projet>/.orchestrator/diagnostics/diagnostics.jsonl`` —
  sérialisation canonique UTC ISO-8601 Z, clés triées, UTF-8 non échappé ; cinq genres
  OBSERVATION/PROPOSITION/DECISION/APPLICATION/VERIFICATION) et ``pilote/scan_manuel.py``
  (passage ajouté sans toucher la cadence périodique — même verrou single-flight D40,
  REC-021). **Matrice ADR-072 à six cas** : run ouvert sans processus (clôture via escalade
  D54, identité stricte pid+pgid+lstart ±120 s D63), déplacement manuel d'exécution terminée
  (primitive E10 différée D61, refus si exécution ouverte), collision d'identité (**aucune
  correction** — rappel de la disposition humaine D60), intention pending périmée (rejet tracé
  du lanceur existant, TOCTOU), fin absente mais processus vivant (**enquête seule**, blocage
  sûr), écart Temporal↔journal (réconciliation prudente D58, idempotence ``decision_id``).
  Décisions humaines par correction avec **revalidation des préconditions juste avant
  application** (REC-023), état différé tracé si le monde a changé (CA-6), protection des
  fonctionnalités en exécution active (REC-024/D61). Instrumentation best-effort de
  ``boucle_scanner`` : historisation des ticks, zéro changement de cadence (§10/D26 — un échec
  d'écriture n'interrompt jamais la boucle). Nouvel écran ``/usine/diagnostics`` (zéro
  JavaScript) : santé des composants, scans historisés, propositions en attente avec
  justification/précondition/risque/effet attendu, approbation/refus explicites, historique
  intégral (D25) ; lien « Diagnostics » dans la navigation. Correctif annexe signalé par mypy
  strict : la validation de configuration déclarait les moteurs contextuels E11 acceptés mais
  évaluait leur applicabilité sur un contrôle absent — branche rendue explicite. 37 tests Tier 1
  dédiés (``tests/test_diagnostic_e11.py``, ``tests/test_micro_lot_qualite_projet.py``) ;
  suite complète : 1147 tests verts.
- **E11 — micro-lot (reliquat du lot F05) : formulaire des contrôles qualité propres au
  projet**. Les ajouts projet deviennent éditables depuis ``/usine/<slug>/modifier`` : socle
  commun figé rappelé à l'écran (fusion strictement additive REC-016 — aucun écran ni route ne
  peut le retirer ni l'affaiblir), options filtrées par applicabilité réelle (catalogue fermé
  D51), note honnête quand aucune saisie additionnelle n'est offerte, pré-cochage des valeurs
  effectuelles hors socle. Soumission validée **avant toute écriture** (identifiant inconnu ⇒
  refus ; étape hors cycle ⇒ refus ; combinaison invalide ⇒ rejet de la configuration avec
  retour arrière atomique après relecture intégrale), réécriture chirurgicale du registre sous
  verrou, **par étape** : les étapes exprimées prennent leurs valeurs cochées, les étapes non
  exprimées conservent la leur (le formulaire ne détruit jamais ce qu'il ne présente pas),
  jeton de section seul = remise à zéro explicite. Consignation au journal global
  ``config-changes.jsonl`` (famille ``surcharges_qualite`` avant/après, D16/D28).
- **E11 — lot 4 : catalogue et administration des Recipes (E11-F06)**. Nouveau module
  ``orchestrator/pilote/catalogue.py`` : inventaire du stock atelier par réutilisation de la
  résolution E10 ``reconnaitre`` (D42 « lister = résoudre »), étendue de l'espace réservé
  ``_`` (ADR-073 : flux ``_publications.jsonl``, répertoire ``_candidats/`` — jamais des
  anomalies d'agencement) ; fiche détaillée avec manifeste haché fichier par fichier et
  métadonnées réellement disponibles (CA-1/CA-2). Cycle de vie des candidates selon
  ADR-070 : statuts **clos** dérivés par rejeu d'un flux append-only
  ``<stock>/_publications.jsonl`` (sérialisation canonique ADR-073, aucun registre
  autoritaire) — dépôt multipart (la limite connue D47 est levée), contrôles automatiques
  immédiats (structurels puis oracles Goose best-effort D38 pt 4, mention explicite si le
  binaire est absent), validation/refus humains explicites (CA-3/CA-4), publication
  write-once déléguée à ``publier_recipe`` (oracles rejoués, traçage global D46/ADR-046),
  indisponibilité/remise à disposition tracées sans jamais supprimer (D19/CA-6).
  **Garde au lancement** dans ``run_recipe`` : une version marquée indisponible est exclue
  immédiatement des nouveaux lancements (refus fonctionnel non rechargeable) ; un flux
  illisible rend la disponibilité indéterminée → lancement refusé faute de preuve (§11).
  Nouveaux écrans web (zéro JavaScript) : ``/usine/recipes`` (inventaire + file des
  candidates + formulaire de dépôt) et ``/usine/recipes/<bundle>/<libellé>`` (fiche,
  manifeste, historique du cycle de vie, action de disponibilité) ; lien « Recipes » dans la
  navigation. Alignement du lot F04 sur l'ADR-073 : captures techniques désormais dans
  ``.orchestrator/logs/executions/<run-id>.{sortie,erreurs}.log`` (écriture, lecture et
  purge alignées ensemble). 36 tests Tier 1 dédiés (`tests/test_catalogue_recipes_e11.py`) ;
  suite complète : 1110 tests verts.
- **E11 — lot 3 : observabilité des exécutions (E11-F04)**. Les journaux techniques
  cessent d'être éphémères : l'exécuteur Goose dépose désormais ses captures dans
  ``<projet>/.orchestrator/logs/<run_id>-{sortie,erreurs}.log`` quand ``run_recipe``
  lui transmet ``dossier_logs`` + ``run_id`` (clés supplémentaires du contrat §8.1 —
  le factice les ignore, protocole inchangé) ; elles survivent à la terminaison du
  processus (REC-009), avec repli éphémère honnête et tracé si la destination est
  impossible ou le ``run_id`` non conforme (traversée refusée, §11.3). Nouveau module
  ``orchestrator/pilote/executions.py`` : liste des runs triée par récence avec
  jointure du journal (succès/motifs), suivi technique corrompu rendu tel quel
  (jamais de synthèse inventée), **fiche de synthèse** assemblée (début/fin/durée,
  terminaison D25, verdicts D51, chronologie des événements du run, livrable §3.1
  réel — lien symbolique jamais accepté), consultation bornée des captures (pagination
  ARB-11, filtres stdout/stderr, **masquage conservatif** des secrets évidents REC-012
  — heuristique assumée, pas un scan exhaustif) et **purge paresseuse** des captures
  expireées à la lecture (REC-011, ARB-02/ADR-066 — chirurgical : UUID + suffixes
  connus uniquement, liens et noms tiers intacts, aucun cron). Nouveaux écrans web en
  lecture seule (zéro JavaScript) : ``/usine/<slug>/executions`` (liste paginée) et
  ``/usine/<slug>/executions/<run_id>`` (fiche), liés depuis la fiche projet ; motifs
  d'absence explicites (factice, échec avant processus, rétention). 35 tests Tier 1
  dédiés (`tests/test_observabilite_e11.py`) ; suite complète : 1074 tests verts.
- **E11 — lot 2 : référentiel qualité strict (E11-F05)**. Socle commun
  `configuration/qualite-commune.yaml` (inventaire minimal ARB-03 :
  `livrable_present`, `exigences_gelees_lisibles`, `empreinte_recipe_verifiee` —
  cette dernière livrée facultative par prudence, promotion au propriétaire,
  doctrine D51), schéma strict à clés inconnues refusées et empreinte SHA-256
  canonique ; nouveau module `orchestrator/pilote/qualite.py` : fusion strictement
  additive socle + ajouts projet (REC-016 — aucun retrait ni affaiblissement du
  socle n'est opposable), instantané immuable épinglé au lancement dans
  `ContexteValidation` (champ optionnel rétrocompatible — migration douce des runs
  E10, REC-015), évaluation par moteurs propriétaires avec les cinq états
  (`passed`/`failed`/`not_run`/`requires_human` ≡ awaiting_human/`not_applicable`
  autorisé seulement si déclaré + justifié — ARB-04), moteur contextuel
  `empreinte_recipe_verifiee` (revérification du stock atelier D46), porte §9.5 :
  un contrôle obligatoire en échec ou non exécuté interdit la progression selon la
  politique d'échec classée avant lancement (`correction_test` via le cycle E10
  correction→test, `intervention_humaine`/`non_corrigeable_automatiquement` →
  blocage imposé, `informatif` tracé sans bloquer) ; fiche projet : carte «
  Référentiel qualité (E11-F05) » (contrôles applicables par étape, origines,
  obligations, politiques, empreinte du socle — motif honnête si source illisible).
  33 tests Tier 1 dédiés (`tests/test_qualite_referentiel_e11.py`) ; suite complète :
  1039 tests verts.
- **E11 — lot 1 : console de configuration centralisée (E11-F08)**. Arbitrages
  techniques E11 adoptés par le propriétaire le 2026-12-28 (conception
  `docs/conception-technique-e11.md` §8 — ADR-065 à ADR-076, registre DECISIONS).
  Nouvelle section stricte `factory:` de la configuration (interfaces d'actualisation
  UI bornées [2..300] s — ADR-065 ; conservation des logs techniques : purge seule
  30 j paresseuse — ADR-066 ; pointeur du socle qualité commun — ADR-067 ; sondes de
  diagnostic — ADR-071 ; fenêtre de regroupement des alertes — ADR-069 ; préférences
  d'affichage — ADR-074), nouveau paquet `orchestrator/pilote/` (service
  `configuration.py` : édition chirurgicale du YAML sous verrou, validation avant
  écriture avec rejet atomique REC-025, écriture atomique, relecture de vérification
  avec retour arrière, consignation au journal global), routeur web
  `orchestrator/web/pilotage.py` (`GET/POST /usine/configuration`,
  `GET /usine/configuration/historique`), écrans Jinja2 (console par sections avec
  marquage des paramètres sensibles D29, confirmation détaillée sans effet à
  l'annulation, historique consultatif non restaurable D28), lien de navigation
  « Configuration » dans l'en-tête commun. 20 tests Tier 1 dédiés
  (`tests/test_web_configuration_e11.py`) ; suite complète : 1006 tests verts.

### Corrigé

- **P0-R1 (recontrôle E10)** — une inspection du système de processus impossible
  (`ps` inexécutable, délai dépassé, code retour non nul, sortie inexploitable) n'est
  plus assimilée à un « groupe absent » : `ErreurInspectionProcessus` est levée et la
  réconciliation bascule sur le blocage sûr existant (constat `reconciliation:<run-id>`,
  run laissé ouvert, aucun signal, service non démarré et nouvelle Recipe refusée tant
  que la condition persiste — panne prise en compte aussi **en cours d'escalade**).
  Amendement ADR-054, décision D63 ; 9 tests Tier 1 dédiés.
- **P1-R1 (recontrôle E10)** — le redémarrage défensif d'un workflow lors d'une reprise
  bloquée sans workflow actif protège désormais sa panne Temporal : défaillance
  technique → `differe`, intention conservée pending, autorisation de reprise non
  consommée, aucun rejet tracé (auparavant : rejet sec et perte de l'autorisation).
  Sémantique de « workflow déjà ouvert » (`None`) unifiée avec l'élection : intention
  soldée `consomme` **et** traçabilité §8.4 conservée. Décision D64 ; 2 tests Tier 1
  dédiés (faux lanceur étendu d'une course).

## [0.2.0] — 2026-12-27

Première version du cœur fonctionnel V2 : pipeline validé de bout en bout
(moteur factice déterministe), stock de Recipes au niveau de l'application,
interface d'administration complète.

### Ajouté

- Regroupement des douze positions sous `states/` à la racine projet
  (ADR-045/D45, spécification rév. 0.22) — helpers centralisés
  `repertoire_etats()` / `chemin_position()`.
- Stock atelier de Recipes unique au niveau de l'application
  (`storage.recipes_root`, défaut `recipes/` à la racine du dépôt —
  ADR-046/D46, spécification rév. 0.23) : une seule version disponible par
  étape, partagée par tous les projets ; traçage global des publications au
  journal `logs/config-changes.jsonl` (append-only, fsync).
- Réglages `storage.recipes_root` et `logging.root` ancrés sur la racine du
  dépôt ; `factory.temporal.task_queue` rendu effectif (le lanceur et le
  worker lisent la configuration).
- Formulaires d'administration — création et modification miroir — avec
  sélection des Recipes par étape : boutons radio natifs mutuellement exclusifs
  (zéro JavaScript, D3), pré-cochés sur le défaut global (création) ou les
  valeurs effectuelles (modification) ; seuls les écarts sont persistés en
  `surcharges.recipes` (§3.4/D44) ; validation stricte avant tout effet de
  bord (patterns D42 + présence réelle au stock) — ADR-047/D47.
- Scénarios d'intégration Temporal isolés : file de tâches dédiée par
  exécution, stock et journaux hermétiques (plus de vol de workflows par un
  worker partagé).

### Modifié

- Squelette projet : plus de dossier `recipes/` projet (D46) — racine close
  réduite à `states/`, `project.yaml`, `.orchestrator/` ; whitelist du scanner
  alignée.
- Résolution des références de Recipes depuis le stock atelier (paramètre
  d'exécuteur `racine_recettes`) ; erreur explicite si absente.
- `publier_recipe` cible le stock et exige `repertoire_logs` (plus de repli
  silencieux vers le dépôt).
- Section « Déposer une Recipe » retirée des formulaires : la publication
  passe par la route dédiée `POST /usine/publication` (write-once §9.2, oracles
  Goose, empreinte SHA-256 consignée au journal global) — ADR-047/D47,
  spécification rév. 0.24.
- Invariants d'un graphe exécutable (ADR-048/D48, spécification rév. 0.25) :
  validation au **chargement** sur le workflow résolu (défauts globaux puis
  chaque projet) — `delivery` obligatoirement activée (ancre §7.4/D30),
  successeur effectif unique pour `ready` et toute étape activée hors `test`,
  branche `test` cohérente (`test ↔ correction` complète, correction sans test
  refusée), étape activée atteignable depuis `ready`, aucun arc sortant de
  `delivery`, aucun arc arrière hors `correction → test` (§3.5 amendé). Une
  configuration non exécutable bloque désormais le démarrage avec le motif et
  le niveau fautif (doctrine D7).
- Routage de `test` : le succès suit le successeur effectif du graphe
  (`successeur_de_succes`) au lieu de `delivery` codé en dur (P1-02) ; en
  défense en profondeur, un succès sans successeur effectif route vers
  `blocked` + attente durable au lieu d'une `ApplicationError` non rejouable
  immobilisant la fonctionnalité dans une étape active. Règle métier
  formalisée et unifiée (ADR-049/D49, spécification rév. 0.26) : « test
  concluant » = verdict déterministe §7.1 → unique successeur effectif hors
  `correction` ; « correction nécessaire » → `correction` si l'arc effectif
  existe, sinon `blocked` (§8.4) ; portes humaines sans effet sur la cible ;
  réordonnancement refusé au chargement (option A de D48).
- Contexte de validation épinglé au début de l'étape (ADR-050/D50, spécification
  rév. 0.27) : `ContexteValidation` immuable (référence de Recipe, empreinte du
  manifeste en **meilleur effort**, mode, checklist effective et sa source,
  livrable attendu, rattachement aux exigences gelées) résolu une seule fois par
  `run_recipe`, persisté dans `runs/<run-id>.json` (`contexte_validation`) et
  tracé aux événements de démarrage et de validation ; transmis verbatim par
  `FeatureWorkflow` à `validate_step` (5ᵉ paramètre obligatoire, contexte
  absent/invalide/incohérent → `ApplicationError` non rejouable) ; `validate_step`
  ne relit plus mode, checklist ni squelette — seul le graphe de routage est relu
  à la borne (D20), la nouvelle configuration s'appliquant à l'étape suivante.
- Critères de validation structurés et évalués critère par critère (ADR-051/D51,
  spécification rév. 0.28 — P1-04, DOC-05) : deux natures formalisées —
  contrôles déterministes du **catalogue fermé** (`features/controles.py` :
  `livrable_present`, `exigences_gelees_lisibles`, évalués sur faits observables
  avec preuve ou motif, jamais sur le seul succès de la Recipe) et dimensions
  d'appréciation (`requires_human`, jamais `passed` par la machine) ;
  `VerdictCritere` par critère (`passed`/`failed`/`not_applicable`/`requires_human`) ;
  plancher §3.1 distinct des critères ; configuration `controles` + `appreciations`
  (clé `criteres` refusée avec message ; bloc configuré pris en entier ; contrôles
  inconnus/non applicables, doublons, libellés vides, checklist vide et
  appréciations en mode automatique refusés au chargement ; dimensions du
  squelette « le cas échéant » — modes humain/mixte seulement) ; contexte épinglé
  D50 ajusté (`controles`/`appreciations`) ; événement « Résultats des
  validations » structuré (`criteres`, `controles_en_echec`, `motif_echec`) ;
  l'écran projet affiche les verdicts de l'étape courante avant la décision
  (statut francisé, preuve/motif, `requires_human` mis en évidence, zéro JS).
- Portes humaines identifiées par étape et par run (ADR-052/D52, spécification
  rév. 0.29 — audit P1-05) : modèle gelé `PorteHumaine`
  (`id = "<étape>#<run_id>"`) posé après un verdict déterministe valide en
  modes humain/mixte, fermé dès la décision consommée, remis à `None` au
  blocage ou à l'annulation ; query Temporal `porte_humaine` et méthode
  `porte_humaine` du lanceur (best effort → `None`) ; signaux `approbation` /
  `refus` portant `gate_id` — toute décision orpheline (sans `gate_id`, porte
  close/ancienne, doublon, arrivée hors porte) est sans effet et consignée
  rejetée (`approbation_rejetee` / `refus_rejete`, `motif`, `gate_id`,
  `etape_courante`, `porte_courante`) ; ordres globaux (annulation, arrêt,
  désactivation) restent non liés à une porte ; l'écran projet n'affiche
  approbation/refus que si la porte est ouverte (mention « porte ouverte —
  étape · run », champ caché `gate_id`, sinon « Aucune porte humaine
  ouverte ») ; les routes POST vérifient la porte (aucune porte, porte d'une
  autre étape ou `gate_id` divergent → refus sans signal ni consignation) et
  consignent `gate_id`, `etape`, `run_id`.
- Arrêt effectif d'une exécution Goose (ADR-053/D53, spécification rév. 0.30 —
  audit P0-01) : le signal `arret` annule l'activité `run_recipe` lancée par
  `workflow.start_activity` (`heartbeat_timeout` 10 s,
  `cancellation_type = WAIT_CANCELLATION_COMPLETED`) ; l'activité bat le
  heartbeat toutes les 0,5 s, et sur annulation déclenche l'escalade réelle sur
  le groupe de processus (`arreter(handle)`), confirme la terminaison (thread
  d'exécution terminé, journal de fin forcée avec les crans d'escalade) avant
  de propager l'annulation ; le workflow consomme le signal une seule fois et
  rejoue l'étape exactement une fois (course « annulation avant publication du
  handle » rattrapée par le drapeau partagé). `ExeciteurGoose` conserve le
  handle pendant toute la surveillance (`threading.Lock`), `arreter` est
  idempotent et sans effet si le processus est déjà terminé ;
  `ResultatExecution.forcee` et le callback `sur_metadonnees` étendent le
  contrat d'exécuteur (borne dépassée et arrêt donnent une fin `forcée`).
- Réconciliation des processus Goose orphelins au démarrage (ADR-054/D54,
  spécification rév. 0.31 — audit P0-02) : nouveau module
  `workflows/reconciliation.py` exécuté par `servir()` avant le scanner et le
  lanceur (rapport bloquant → `ReconciliationBloqueeError`, service non
  démarré) et par une garde mémoïsée par racine au début de chaque
  `run_recipe` (blocage → `ApplicationError` rejouable). Pour chaque run sans
  événement de fin : lecture stricte du journal, `runs/<run-id>.json` validé
  (symlink refusé), inspection `ps` (`lstart`, `LC_ALL=C`) et garde
  anti-réutilisation de PID (cohérence pid/pgid + fenêtre `debut ± 120 s`) ;
  groupe absent → clôture sans signal ; leader vérifié ou descendants
  orphelins → escalade complète et clôture `forcée` tracée ; PID réutilisé →
  aucun signal ; exécuteur sans processus → clôture ; identité non établie →
  blocage sûr (constat D31 `reconciliation:<run-id>` dans la catégorie
  existante, run laissé ouvert), constat ignoré par la boucle de résolution du
  scanner ; métadonnées `pid`/`pgid` persistées immédiatement après le `Popen`
  via `sur_metadonnees` (`ecrire_suivi_run`, atomique, partagée).
- Reprise d'une étape désactivée (ADR-055/D55, spécification rév. 0.32 — audit
  P0-03) : la garde du §3.6/D21 (la position pré-blocage doit figurer dans le
  graphe effectif) est effective aux deux chemins de reprise. À la consommation
  de l'autorisation, le lanceur rejette l'intention `REPRISE_BLOQUEE` si
  l'étape pré-blocage est désactivée (motif clair « désactivée dans la
  configuration effective — reprise non admise », aucun signal, aucun
  démarrage de workflow, aucun événement « Reprises », autorisation non soldée
  — reprise possible dès la réactivation) ; la primitive
  `deplacer_vers` revérifie la garde sous verrou juste avant le rename
  (`RepriseEtapeDesactiveeError`, sous-classe de `MouvementRefuseError`) et
  `deplacer_fonctionnalite` refuse avant toute trace (D24) ; l'activité
  `move_folder` transmet `workflow_resolu.etapes_activees` et traduit le refus
  en `ApplicationError(type="reprise_etape_desactivee", non_retryable=True)` ;
  `FeatureWorkflow` (`_tenter_reprise` / `_attendre_reprise`) consigne le
  motif dans « Refus et motifs » (`nature: reprise_refusee`,
  `etape_pre_blocage`) et maintient le dossier en `blocked`, sur le chemin de
  redémarrage comme sur la reprise d'un workflow ouvert ; le scanner n'émet
  plus l'intention et consigne le constat persistant
  `reprise-etape-desactivee:<nom>` (résolu à la réactivation) ; la route de
  reprise refuse sans consigner d'autorisation et la carte bloquée affiche
  l'étape pré-blocage et la raison du blocage.
- Intention de désactivation relue à la fin de la Recipe (ADR-056/D56,
  spécification rév. 0.33 — audit P0-04) : le signal `desactivation` est
  traité comme une notification de changement, pas comme une décision
  irréversible. `run_recipe` relit la configuration effective à la fin de la
  Recipe (`resoudre_workflow`) et retourne `etapes_activees` dans son résultat
  (instantané de la dernière configuration effective ; le contexte épinglé D50
  reste inchangé ; aucune activité nouvelle). Dans `FeatureWorkflow`, après la
  fin normale de la Recipe : étape de la position courante active dans
  l'instantané → intention périmée ignorée, trace technique « intention
  périmée » (catégorie existante « Erreurs techniques et fonctionnelles ») et
  poursuite selon le graphe courant ; étape toujours désactivée → traitement
  D21 inchangé (blocage après la Recipe, attente durable). Plusieurs
  modifications pendant la Recipe (désactivation, réactivation, réorganisation)
  sont réduites à la dernière configuration effective.
- Protocole durable de démarrage (ADR-057/D57, spécification rév. 0.34 — audit
  P1-06) : l'intention d'élection `pending` est le journal de bord du
  lancement. Une défaillance technique de `lanceur.demarrer` (Temporal
  indisponible, timeout, erreur réseau) produit un statut `differe` dans
  `ResultatConsommation` — l'intention reste `pending`, ni rename ni trace
  « intention périmée », réessayée au cycle suivant. Un dossier déjà déplacé
  dans une étape d'exécution (échec de démarrage ou crash avant clôture) est
  repris de façon idempotente (`reprise_lancement`) : mouvement non rejoué,
  étape active vérifiée dans la configuration effective (sinon rejet « lancement
  périmé »), aucun autre occupant ni arrêt global (`_occupation_racine(ignorer=…)`,
  sinon `differe` silencieux), `WorkflowAlreadyStartedError` soldé en
  `consomme` (exactement-fois natif, plus de faux rejet) ; `_election_en_reprise`
  laisse passer la reprise malgré séquence §5.1 et plafond. `signaler` ne
  renvoie `False` que sur `RPCStatusCode.NOT_FOUND` ; pour
  `reprise_bloquee`/`desactivation_etape`, Temporal injoignable → `differe`.
- Commandes humaines durables (ADR-058/D58, spécification rév. 0.35 — audit
  P1-09) : nouveau module `workflows/commandes.py` — approbation et refus sont
  consignés **d'abord** au journal (D24) sous un `decision_id` (uuid4) avec
  `livraison: en_attente`, dans la catégorie §12 inchangée (approbation
  « Décisions humaines », refus « Refus et motifs » avec motif et observations).
  Le signal porte `gate_id` et `decision_id` (+ `motif` pour un refus) ;
  l'issue est consignée en accusé (même catégorie, même `decision_id`) :
  `livree`, `non_livree` (aucun workflow ouvert — définitif) ou `en_attente`
  (Temporal injoignable ou accusé non consignable — rejoué). `FeatureWorkflow`
  ignore silencieusement un `decision_id` déjà reçu (`_decisions_vues`,
  idempotence) et reprend le `decision_id` dans les traces de rejet.
  `boucle_lancement` réconcilie les commandes en attente à chaque cycle avant
  les intentions (recalcul par replay du journal, jamais stocké), donc aussi
  après redémarrage ; l'interface n'annonce un succès que lorsque la trace
  durable et l'accusé sont acquis (bandeaux « non livrée » ou « consignée mais
  non encore livrée — livraison réessayée ») ; l'autorisation de reprise garde
  `autorisation: deblocage` avec un `decision_id`.
- Annulation traitée dès la fin normale de la Recipe (ADR-059/D59,
  spécification rév. 0.36 — audit P1-10) : helper `_annuler_si_demande` appelé
  au début de chaque tour de boucle, immédiatement après le retour de
  `run_recipe` — avant la prise en compte de la désactivation, la validation,
  le routage, l'ouverture d'une porte et tout mouvement intermédiaire — et
  après `validate_step` avant tout routage ou porte ; `_tenter_reprise` refuse
  une reprise si une annulation est demandée (départ direct en `cancelled`
  depuis `blocked`) ; la Recipe en cours va toujours à son terme ; mouvement
  vers `cancelled` direct, sans étape intermédiaire, dans les trois modes de
  validation (automatique, humain, mixte).
- Collision d'identité entre positions (D60/ADR-060) : index global nom → positions en
  passe 2 du scanner → constat persistant `collision-identite:<nom>` (préfixe réservé,
  aucune catégorie neuve), aucune intention ni élection pour le nom en collision,
  constat résolu au tick suivant l'unicité rétablie ; `positions_du_nom` et
  `localiser_unique` (`FonctionnaliteAmbigueError`, sous-classe de
  `MouvementRefuseError`) ; refus avant toute trace dans `deplacer_vers`,
  `deplacer_fonctionnalite`, `remise_en_place`, `revenir_en_backlog`, lanceur
  (intention rejetée avec motif) et routes web (approbation/refus, reprise,
  annulation avant tout signal, retour en `backlog` avant journal, vers-ready).
- Réparation d'un déplacement manuel différée pendant une exécution Goose
  (D61/ADR-061) : `fonctionnalites_en_execution` dérivé du journal (démarrage sans
  fin, aucune lecture d'état Temporal) ; le scanner mentionne le report dans le
  constat `deplacement-manuel:<nom>` et n'émet pas d'intention `remise_en_place`
  pendant l'exécution (émission au tick suivant, ou constat résolu) ; le lanceur
  répond `differe` (pending conservé, réessayé) ; `remise_en_place` refuse avant
  toute trace par `ExecutionEnCoursError` ; l'activité `restore_misplaced_folder`
  traduit ce refus en `ApplicationError` rejouable.

- Création d'une fonctionnalité depuis l'interface (ADR-062/D62,
  spécification rév. 0.39 — audit DOC-02) : formulaire explicite de l'écran
  projet (`POST /usine/{slug}/fonctionnalites`, nom obligatoire, description
  facultative), primitive `features/creation.py::creer_fonctionnalite` sous
  verrou projet (`mkdir` exclusif, liens symboliques refusés), garde-fous en
  amont avant toute écriture et toute trace (nom valide D28, unicité NFC +
  repli de casse sur l'index global nom → positions D60, description conforme
  §9.4) ; description renseignée → `feature.yaml` (critères nuls), vide →
  dossier nu ; dépôt tracé en « Déplacements de dossiers » (`source: null`,
  `cible: backlog`, `creation: true`) — l'identité devient connue du journal,
  une suppression ultérieure relève du §11.2 ; aucun signal, aucune intention.

### Archivé

- Cinq scripts d'acceptation E10 placés sous `scripts/archive/` (audit de
  confinement, parcours fonctionnel, sonde de concurrence multi-projets,
  spikes G2/G6), avec charte et mapping vers leurs équivalents pytest.
  Conservés : `concurrency_probe.py`, `livrer_e10_11.py`, `e2e_demo.sh`.

### Sécurité

- Stock atelier de Recipes : `resoudre_reference` refuse tout lien symbolique
  (maillons du chemin, `recipe.yaml`, tout élément du bundle) et calcule
  l'empreinte d'exécution sur le manifeste canonique du bundle — Subrecipes
  comprises, alignée sur l'empreinte publiée (§9.2).
- Configuration applicative (`configuration/application.yaml`) : éditions du
  registre et de l'intervalle sérialisées par verrou `flock` (verrou système
  hors dépôt, mode 0600, `O_NOFOLLOW`, attente 5 s) ; retours arrière
  désormais atomiques (`mkstemp` + `fsync` + `os.replace`).
- Changements de configuration consignés au journal global
  `logging.root/config-changes.jsonl` : création de projet, modification des
  surcharges, intervalle de scan, suppression de projet — suppression physique
  refusée sans trace au journal ; suppression refusée si des workflows Temporal
  sont encore ouverts pour le projet (`workflows_ouverts` du lanceur).

### Vérifié

- Pipeline de bout en bout sur projet live : backlog → ready → élection →
  Temporal → sept étapes exécutées avec références épinglées (D29) → portes
  humaines → delivery → approbation → completed (workflow Temporal COMPLETED,
  six exécutions à terminaison normale).
- Sept Recipes méthodologiques validées aux doubles oracles Goose
  (`goose recipe validate` + `--render-recipe`), résolvables avec empreintes.
- Stock livré : test de cohérence `tests/test_stock_recipes_livre.py` sur
  les 49 YAML de `recipes/` (placeholders ↔ paramètres, `default` des
  optionnels, mapping par défaut résolu vers le stock).
- Graphe exécutable : tests des refus d'arcs (sortant de `delivery`, arrière),
  des invariants G1–G5 (`test_features_graphe.py`), du refus au chargement
  des graphes incohérents et par surcharge projet (`test_configuration_v2.py`),
  du routage générique de `test` et du repli `blocked` du workflow
  (`test_workflows_activites.py`, `test_workflows_feature.py`).
- Routage de `test` (D49/ADR-049) : fonction pure `prochaine_etape` testée sur
  graphe par défaut, graphe personnalisé, ambiguïté et absence de `correction`
  (`test_features_graphe.py`) ; graphes personnalisés admis (correction
  désactivée, test + correction désactivés) et refus du réordonnancement au
  chargement (`test_configuration_v2.py`) ; `validate_step` sans correction
  et blocage `blocked` d'un test non concluant
  (`test_workflows_activites.py`, `test_workflows_feature.py`).
- Contexte épinglé (D50/ADR-050) : `ContexteValidation` gelé et persistance dans
  la tâche (`test_workflows_taches.py`) ; verdict rendu avec le mode et la
  checklist épinglés malgré un changement de configuration pendant la Recipe,
  graphe relu à la borne, refus des contextes absent/invalide/incohérent
  (`test_workflows_activites.py`) ; transmission verbatim par le workflow
  (`test_workflows_feature.py`) ; empreinte du manifeste au lancement et
  meilleur effort sans stock (`test_executeur_goose.py`).
- Critères structurés (D51/ADR-051) : catalogue fermé, preuves/motifs et
  `not_applicable` non bloquant (`test_criteres_validation.py`) ; contrôle en
  échec avec Recipe + livrable présents → verdict global faux, et inversement
  (`test_criteres_validation.py`) ; appréciations `requires_human` et
  affichage des verdicts à la porte humaine (`test_criteres_validation.py`,
  `test_web_usine.py`) ; configuration invalide refusée au chargement (clé
  `criteres`, contrôle inconnu ou non applicable, appréciation en mode
  automatique, checklist vide, doublons) ; dimensions du squelette absentes en
  mode automatique (`test_criteres_validation.py`, `test_workflows_taches.py`).
- Portes humaines (D52/ADR-052) : `PorteHumaine` gelée et contrat clos
  (`test_workflows_taches.py`) ; approbation pendant une Recipe sans effet,
  deux portes successives exigent deux `gate_id` distincts, refus puis reprise
  avec nouvelle porte, annulation sans `gate_id` (`test_workflows_feature.py`) ;
  approbation sans porte ouverte / `gate_id` divergent / porte d'une autre
  étape refusée sans signal ni journal, boutons conditionnels sur l'écran
  projet (`test_web_usine.py`) ; approbation orpheline sans effet puis porte
  réelle sur serveur Temporal réel (`test_temporal_integration.py`,
  `test_reprises_integration.py`).
- Arrêt effectif (D53/ADR-053) : faux binaire Goose en sous-processus réel —
  arrêt pendant la surveillance (thread) tue le leader et son descendant avant
  la borne, processus récalcitrant escaladé jusqu'à SIGKILL, processus déjà
  terminé (no-op), aucun fichier écrit après l'arrêt
  (`test_arret_effectif.py`) ; annulation d'activité → `arreter` + confirmation
  de la fin forcée avant propagation, et course « annulation avant handle »
  rattrapée par le thread ; configuration `start_activity` (heartbeat 10 s,
  `WAIT_CANCELLATION_COMPLETED`) et rejeu unique (`test_workflows_feature.py`) ;
  handle joignable pendant la surveillance, idempotence (`test_executeur_goose.py`).
- Réconciliation des orphelins (D54/ADR-054) : clôture sans signal, escalade
  complète (SIGTERM puis SIGKILL) avec clôture forcée, descendants orphelins
  sans leader, PID réutilisé (aucun signal), blocage sûr avec constat D31 et
  résolution à la clôture, journal illisible, garde mémoïsée et réinitialisée,
  `run_recipe` refusé tant que la réconciliation est bloquée, `servir()` qui
  refuse de démarrer, scanner qui ne résout pas les constats `reconciliation:`
  (`test_reconciliation.py`, inspecteur de processus injecté).
- Reprise d'une étape désactivée (D55/ADR-055) : lanceur — intention
  `REPRISE_BLOQUEE` rejetée avec motif, aucun signal ni « Reprises »,
  autorisation non soldée, réactivation admise et reprise sans workflow
  rouvrant vers la pré-blocage (`test_workflows_lancement.py`) ; primitive —
  `RepriseEtapeDesactiveeError` sous verrou, dossier intact, étape active
  permise (`test_features_mouvements.py`) ; activité `move_folder` —
  `ApplicationError` typée non rejouable sans événement « Déplacements de
  dossiers » (`test_workflows_activites.py`) ; workflow — redémarrage bloqué
  avec étape désactivée (refus tracé puis reprise effective, ou annulation)
  (`test_workflows_feature.py`) ; scanner — constat
  `reprise-etape-desactivee:<nom>` sans intention puis résolution à la
  réactivation (`test_scanner_balayage.py`) ; interface — route de reprise
  refusée sans autorisation, autorisation consignée après réactivation,
  carte affichant l'étape pré-blocage et la raison
  (`test_web_usine.py`).
- Intention de désactivation périmée (D56/ADR-056) : désactivation puis
  réactivation pendant la Recipe → aucun passage en `blocked`, trace
  « intention périmée » consignée, poursuite vers l'étape suivante ; étape
  toujours désactivée en fin de Recipe → blocage D21 puis rejeu complet après
  reprise ; désactivations/réactivations multiples → seule la dernière
  configuration effective compte (`test_workflows_feature.py`) ; `run_recipe`
  relit la configuration effective à la fin de la Recipe
  (`etapes_activees` du résultat) sans toucher au contexte épinglé
  (`test_executeur_goose.py`).
- Démarrage durable (D57/ADR-057) : échec de démarrage Temporal → intention
  conservée `pending` sans rejet puis reprise de lancement (mouvement non
  rejoué, un seul démarrage) ; workflow déjà ouvert → `consomme` sans rejet ;
  panne, réponse perdue et crash entre mouvement et clôture ; reprise dans la
  boucle malgré séquence et plafond ; étape désactivée → lancement périmé
  rejeté ; autre occupant → `differe` silencieux
  (`test_workflows_lancement.py`).
- Commandes humaines durables (D58/ADR-058) : consignation `en_attente` puis
  accusé `livree`/`non_livree`, refus dans « Refus et motifs » avec motif et
  observations, commandes multiples, Temporal injoignable puis réconciliation
  idempotente, décision inconnue refusée, rejeu d'un même `decision_id` ignoré
  sans rejet (`test_commandes_humaines.py`), journal inaccessible → aucun
  signal, Temporal injoignable → bandeau honnête puis réconciliation, accusé
  non consigné puis relivré sans doublon (`test_web_usine.py`,
  `test_workflows_feature.py`, `test_workflows_lancement.py`).
- Annulation à la fin de Recipe (D59/ADR-059) : annulation pendant la Recipe
  dans les trois modes (automatique, humain, mixte) → `cancelled` sans
  validation ni porte ni mouvement intermédiaire ; annulation pendant la
  validation traitée avant routage (`test_workflows_feature.py`).
- Collision d'identité entre positions (D60/ADR-060) : collision `ready` + `completed` →
  constat `collision-identite:f` sans intention, résolu au tick suivant ; collision
  `blocked` + `completed` → aucune intention de reprise ; `localiser_unique` et
  `deplacer_vers` refusent l'ambiguïté sans déplacer de copie ; intention visant un nom
  en collision rejetée avec motif ; annulation web refusée sans signal
  (`test_scanner_balayage.py`, `test_features_mouvements.py`,
  `test_workflows_lancement.py`, `test_web_usine.py`).
- Réparation différée pendant une exécution (D61/ADR-061) : déplacement manuel pendant
  une exécution ouverte → constat « réparation différée » sans intention puis intention
  émise après la fin ; intention `remise_en_place` différée puis appliquée ; remise en
  place directe refusée pendant l'exécution sans mouvement journalisé
  (`test_scanner_balayage.py`, `test_workflows_lancement.py`).
- Création d'une fonctionnalité depuis l'interface (D62/ADR-062) : dossier
  `states/backlog/<nom>` créé et tracé (`source: null`, `cible: backlog`,
  `creation: true`), description facultative écrite au contrat (§9.4),
  description vide → dossier nu ; noms invalides, doublons (casse, NFD),
  collision d'identité entre positions, description hors bornes, `backlog`
  absent ou lié par lien symbolique → refus sans écriture ni trace ; création
  tracée puis supprimée → intention `reconstruction` vers `backlog`
  (`test_features_creation.py`, `test_web_usine.py`, `test_scanner_balayage.py`).
- Audit correctif E10 — recette et livraison (28 décembre 2026) : venv frais depuis
  l'archive (`pip install -e ".[dev]"`) → **975 passed, 1 skipped** dont **13
  intégrations Temporal réelles** (serveur C1 joignable) ; venv frais depuis le dépôt →
  `ruff` propre, `mypy` 52 fichiers sans erreur, pytest 975 passed + 1 skipped ;
  archive `software-factory-v2-e10.zip` reconstruite (`--force --preuve-venv-frais`),
  empreinte SHA-256 consignée hors archive (`docs/empreinte-livraison-e10.txt`), archive
  historique conservée intacte sous `software-factory-v2-e10-v0.2.0-20261227.zip` ;
  rapport avant/après `docs/rapport-correction-audit-e10.md` ; sections E/F du rapport
  de recette renseignées. Suite de tests : 975 passés / 1 skip légitime ; ruff et mypy
  clean (52 fichiers sourcés).

### Limites connues

- Moteur d'exécution encore `factice` par défaut ; le basculement `goose`
  reste à répéter une fois avant production.
- Publication des Recipes sans interface navigateur (route API uniquement —
  ADR-047/D47).
- Pas d'authentification (ADR-005/D5) : usage local mono-propriétaire assumé ;
  l'écoute par défaut reste `127.0.0.1:8000` (`configuration/application.yaml`).
- Boucle `test ↔ correction` volontairement sans borne ni compteur (D30/§8.2) :
  risque documenté, intervention humaine possible (annulation §4.5, arrêt §8.5).

## [0.1.0] — 2026-12-23

Base V1 + jalons E10.1 à E10.11 (« recette finale » : scripts d'acceptation,
matrice de couverture §15, traçabilité). Voir `docs/rapport-recette-e10.md`
et `docs/matrice-couverture-e10.md`.