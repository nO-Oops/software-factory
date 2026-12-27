# Registre des Architectural Decision Records (ADR) — Software Factory

Chaque décision structurante de la Software Factory (V1 puis V2) est consignée ici sous forme d'ADR autonome
(contexte, décision, conséquences). Le registre chronologique global reste
[`DECISIONS.md`](../../DECISIONS.md) à la racine ; les deux documents doivent
évoluer ensemble.

Convention : le corps d'un ADR n'est jamais modifié après acceptation ; une
évolution passe par un nouvel ADR qui supersède ou amende l'ancien. Les renvois
(« Remplacé par ADR-XXX », « Amendement », « Note de clôture », « Note de
rectification ») s'ajoutent uniquement dans les métadonnées d'en-tête, sous la
ligne de statut — le corps reste intact.

| N° | Sujet | Décision | Statut |
|----|-------|----------|--------|
| [ADR-001](ADR-001-statut-archive-terminal.md) | Cycle de vie | `archived` est terminal en V1 (restauration hors périmètre) | Accepté (D1) |
| [ADR-002](ADR-002-stockage-plat.md) | Stockage | Arborescence plate `projects/<id>/`, statut uniquement dans `project.yaml` | Accepté (D2) |
| [ADR-003](ADR-003-frontend-htmx.md) | Interface | Frontend HTMX/Jinja2 plutôt que React/TypeScript | Accepté (D3) |
| [ADR-004](ADR-004-temporal-absent.md) | Orchestration | Temporal absent du code V1 | Accepté (D4) |
| [ADR-005](ADR-005-pas-authentification.md) | Sécurité | Aucune authentification en V1 (bind local) | Accepté (D5) |
| [ADR-006](ADR-006-id-fourni-par-client.md) | Données | Identifiant fourni par le client, slug validé et immuable | Accepté (D6) |
| [ADR-007](ADR-007-entrees-strictes.md) | Données | Entrées strictes `extra="forbid"` (sauf projections de sortie) | Accepté (D7) |
| [ADR-008](ADR-008-status-et-archive.md) | API | `/status` et `/archive` : deux points d'entrée, une seule règle | Accepté (D8) |
| [ADR-009](ADR-009-metadata-controlees.md) | Données | Métadonnées bornées : carte plate, profondeur 1, tailles plafonnées | Accepté (D9) |
| [ADR-010](ADR-010-depot-dedicace.md) | Dépôt | Travail confiné à `software-factory/`, dépôt git dédié | Accepté (D10) |
| [ADR-011](ADR-011-blocage-par-drapeau.md) | Cycle de vie | Fonctionnalité bloquée : position conservée, drapeau + marqueur latéral | Remplacé (ADR-021) |
| [ADR-012](ADR-012-scanner-detecteur-temporal-lanceur.md) | Orchestration | Scanner = détecteur pur émettant des intentions ; Temporal seul lanceur | Accepté (D12) |
| [ADR-013](ADR-013-graphe-transitions.md) | Configuration | Graphe de transitions configurable plutôt que liste ordonnée | Accepté (D13) |
| [ADR-014](ADR-014-entree-manuelle-dans-ready.md) | Cycle de vie | Entrée dans `ready` exclusivement manuelle (aucune promotion automatique) | Accepté (D14) |
| [ADR-015](ADR-015-config-tracee-non-restaurable.md) | Configuration | Modifications de configuration : journal append-only, aucune restauration | Accepté (D15) |
| [ADR-016](ADR-016-aucune-identite-enregistree.md) | Sécurité | Aucune authentification ni identité enregistrée en V2 (prolonge D5) | Accepté (D16) |
| [ADR-017](ADR-017-suppression-etat-done-livraison-par-position.md) | Cycle de vie | Livraison = position dans `completed` ; état `done` supprimé | Accepté (D17) |
| [ADR-018](ADR-018-graphe-des-transitions-autorisees.md) | Cycle de vie | Graphe des transitions autorisées entre les étapes (§3.6) | Accepté (D18, amendé par ADR-021, complété par ADR-022) |
| [ADR-019](ADR-019-politique-reprise-par-position.md) | Cycle de vie | Politique de reprise par position (§8.4) ; échec fonctionnel hors `test` → `blocked` | Accepté (D19) |
| [ADR-020](ADR-020-application-automatique-config-sans-revisions.md) | Configuration | Application automatique des configurations ; aucune gestion de révision pour le moment | Accepté (D20) |
| [ADR-021](ADR-021-blocked-noeud-du-graphe-et-position.md) | Cycle de vie | `blocked` : nœud du graphe et position du workflow ; sortie par autorisation interface | Accepté (D21) |
| [ADR-022](ADR-022-annulation-repertoire-terminal-cancelled.md) | Cycle de vie | Annulation : répertoire terminal `cancelled`, décision humaine depuis l'interface | Accepté (D22) |
| [ADR-023](ADR-023-contrat-minimal-feature-yaml.md) | Données | Contrat minimal de `feature.yaml` : liste close, fenêtres de mutation | Accepté (D23) |
| [ADR-024](ADR-024-reconstruction-apres-suppression.md) | Fiabilité | Suppression accidentelle : reconstruction du squelette depuis le journal critique | Accepté (D24) |
| [ADR-025](ADR-025-interruptions-terminaison-processus-goose.md) | Orchestration | Interruptions et terminaison des processus Goose : borne de durée, arrêt depuis l'interface, arbre de processus | Accepté (D25) |
| [ADR-026](ADR-026-intervalle-scan-valeur-initiale-et-contraintes.md) | Orchestration | Intervalle de scan : valeur initiale 60 s, plancher 5 s, portée globale, changement à chaud sans effet de bord | Accepté (D26) |
| [ADR-027](ADR-027-dossiers-non-admits-dans-ready.md) | Cycledevie | Dossiers partiellement déposés dans ready : admission recalculée, quatre voies de remède, retour en backlog via interface | Accepté (D27) |
| [ADR-028](ADR-028-validite-et-collisions-des-noms-de-dossiers.md) | Données | Validité des noms de dossiers : liste blanche, forme canonique NFC, jumeaux et dispositions humaines | Accepté (D28) |
| [ADR-029](ADR-029-versionnement-recipes-reproductibilite.md) | Orchestration | Versionnement des Recipes : référence épinglée par lancement, immuabilité contractuelle, Subrecipes couvertes transitivement | Accepté (D29) |
| [ADR-030](ADR-030-criteres-validation-par-type-de-tache.md) | Configuration | Critères de validation par type de tâche : squelette uniforme, matrice des modes par défaut, épinglage par lancement | Accepté (D30) |
| [ADR-031](ADR-031-consignation-journaux-sans-repetition.md) | Fiabilité | Constats persistants consignés une fois, suivis jusqu'à résolution, sans répétition aux ticks | Accepté (D31) |
| [ADR-032](ADR-032-corrections-cloture-cadrage-v2.md) | Gouvernance | Corrections de clôture : lexique graphe (§3.4/§3.5/§15), Git qualifié (§13), scanner aligné D12 (§10), statut du point 7 du §14 | Accepté (D32) |
| [ADR-033](ADR-033-perimetre-racine-projet-suppression-avant-gel.md) | Périmètre | Racine du projet = périmètre V2 exclusif (dossier parent jamais parcouru) ; suppression avant gel détaillée (§11.2) | Accepté (D33) |
| [ADR-034](ADR-034-project-yaml-racine-du-projet.md) | Données | `project.yaml` racine : descripteur du projet à la racine (contrat manifeste V1), distinct du `feature.yaml` | Accepté (D34) |
| [ADR-035](ADR-035-clarifications-editoriales-cadrage-v2.md) | Gouvernance | Clarifications éditoriales du cadrage V2 : légende §3.1, consignation §6.2/§12, colonne et cellule §8.4, nullités §9.4 | Accepté (D35) |
| [ADR-036](ADR-036-methodologie-deploiement-e10.md) | Gouvernance | Méthodologie de déploiement d'E10 : 11 jalons en 8 phases, règle du jalon vert, spikes comme portes, extension additive du monolithe, intentions en fichiers JSON, recette avec matrice §15 | Accepté (D36) |
| [ADR-037](ADR-037-recipes-par-projet.md) | Données | Recipes par projet : `recipes/` à la racine de chaque projet, non partagé, immuabilité write-once + empreintes SHA-256, interface d'administration à terme | Accepté (D37) |
| [ADR-038](ADR-038-disponibilite-goose-et-ci.md) | Toolchain | Disponibilité de Goose : plancher 1.57.0, binaire autonome, doctrine anti-dérive, CI Tier 1 faux-exécuteur derrière le contrat G2, Tier 3 Goose réel en recette | Accepté (D38) |
| [ADR-039](ADR-039-topologie-temporal-et-tache-execution.md) | Orchestration | Topologie Temporal : un `FeatureWorkflow` par fonctionnalité, identifiant `<slug>::<nom-NFC>`, file unique, activités prédéfinies §13, structure `ExecutionTask` (§6.2/D35) | Accepté (D39) |
| [ADR-040](ADR-040-scanner-intentions-validation-lancement.md) | Orchestration | Scanner : sérialisation des ticks (single-flight par projet), contrat d'intentions JSON, validation au lancement (solde §14 pt 7), pas de fenêtre de stabilisation | Accepté (D40) |
| [ADR-041](ADR-041-feature-yaml-serialisation-et-gel.md) | Données | `feature.yaml` : sérialisation canonique (quatre clés toujours écrites), gel positionnel avec photographie au journal, borne des noms en points de code NFC | Accepté (D41) |
| [ADR-042](ADR-042-recipes-agencement-interne-et-empreintes.md) | Données | Recipes : agencement `recipes/<bundle>/<libellé>/` sans registre distinct, publication write-once, empreinte SHA-256 du bundle (manifeste canonique), revérification au lancement | Accepté (D42) |
| [ADR-043](ADR-043-cycle-vie-goose-et-bornes-C5.md) | Orchestration | Cycle de vie Goose : contrat d'exécuteur + faux-exécuteur, groupe de processus et `runs/`, escalade SIGTERM→SIGKILL tracée, bornes C5 provisoires (7200 s / 60 s), réconciliation au redémarrage | Accepté (D43) |
| [ADR-044](ADR-044-configuration-registre-projets-et-exploitation.md) | Configuration | Registre de projets dans la configuration, graphe en arcs + invariants code, `project.yaml` sans évolution (D34), sauvegardes non mandatées, limites inter-projets provisoires (G6) | Accepté (D44) |
| [ADR-045](ADR-045-regroupement-des-positions-sous-states.md) | Données | Douze positions du workflow regroupées sous `states/` à la racine du projet — racine allégée et arbre §9.1 clos inchangé, helper central `chemin_position`, arbres plats antérieurs non gérés (aucune migration) | Accepté (D45) |
| [ADR-046](ADR-046-recipes-au-niveau-de-l-application.md) | Données | Recipes au niveau de l'application : stock atelier unique (`storage.recipes_root`) partagé par tous les projets, une seule version disponible par étape ; `recipes/` retiré définitivement de l'arbre projet (racine close réduite à `states/`, `project.yaml`, `.orchestrator/`) ; référence `<bundle>@<libellé>[#<sha256>]` résolue depuis le stock ; traçage global `logs/config-changes.jsonl` (complément de D44) | Accepté (D46, amendé par ADR-047) |
| [ADR-047](ADR-047-formulaires-administration-et-publication-sans-formulaire.md) | Interface | Formulaires d'administration refondus (création et modification miroir, sélection des Recipes par étape — radios natifs, zéro JavaScript, surcharges seules persistées) ; section « Déposer une Recipe » retirée, publication par la route dédiée `POST /usine/publication` sans formulaire navigateur (limite connue 0.2.0) | Accepté (D47, amende ADR-046) |
| [ADR-048](ADR-048-invariants-graphe-executable.md) | Configuration | Invariants d'un graphe exécutable (D48) : refus au chargement des graphes non exécutables — `delivery` obligatoirement activée, successeur effectif unique pour `ready` et chaque étape activée hors `test`, branche `test` cohérente, atteignabilité depuis `ready`, aucun arc sortant de `delivery`, aucun arc arrière hors `correction → test` (§3.5 amendé) ; routage du succès `test` dérivé du graphe ; défense en profondeur → `blocked` au lieu d'un échec non rejouable | Accepté (D48, amende §3.5, complète ADR-044) |
| [ADR-049](ADR-049-regle-de-routage-de-test.md) | Configuration | Règle de routage de l'étape `test` (D49) : définitions « test concluant » / « correction nécessaire » (verdict déterministe §7.1), fonction pure `prochaine_etape` (succès → unique successeur hors `correction`, jamais codé en dur ; échec → `correction` si l'arc effectif existe, sinon `blocked` §8.4), portes humaines sans effet sur la cible, réordonnancement refusé au chargement (§3.3/§3.6 précisés) | Accepté (D49, précise §3.3/§3.6, complète ADR-048) |
| [ADR-052](ADR-052-portes-humaines-identifiees-par-etape-et-run.md) | Orchestration | Portes humaines identifiées par étape et par run (D52, P1-05) : `id = <étape>#<run_id>`, query `porte_humaine`, signaux `approbation`/`refus` portant `gate_id`, décisions orphelines sans effet et consignées rejetées, boutons affichés seulement si porte ouverte, ordres globaux inchangés (§7.3/§7.4 précisés) | Accepté (D52, précise §7.3/§7.4/D30, complète ADR-039 et ADR-047) |
| [ADR-053](ADR-053-arret-effectif-annulation-activite.md) | Orchestration | Arrêt effectif d'une exécution Goose par annulation d'activité (D53, P0-01) : `run_recipe` lancé par `start_activity` (`heartbeat_timeout` 10 s, `WAIT_CANCELLATION_COMPLETED`), heartbeat 0,5 s, `CancelledError` → `arreter(handle)` + confirmation de terminaison avant propagation, rejeu unique ; handle conservé pendant la surveillance, `arreter` idempotent, `ResultatExecution.forcee`, escalade SIGTERM → grâce → SIGKILL tracée en fin forcée (§8.5 précisé) | Accepté (D53, précise §8.5/D25, amende ADR-025 et ADR-043) |
| [ADR-054](ADR-054-reconciliation-orphelins-au-demarrage.md) | Orchestration | Réconciliation des processus Goose orphelins au démarrage (D54, P0-02) : lecture stricte du journal, `runs/<run-id>.json` validé, inspection `ps` (lstart) + garde horodatage ±120 s, clôture sans signal / escalade complète / PID réutilisé sans signal / blocage sûr (constat D31 `reconciliation:<run-id>`), `ReconciliationBloqueeError` au démarrage, garde mémoïsée avant toute Recipe, callback `sur_metadonnees` dès le `Popen` (§8.5 précisé) | Accepté (D54, précise §8.5/D25, amende ADR-025 et ADR-043) |
| [ADR-051](ADR-051-criteres-structures-et-evalues.md) | Validation | Critères de validation structurés et évalués critère par critère (D51) : deux natures (contrôles déterministes du catalogue fermé / appréciations `requires_human`), catalogue initial `livrable_present` + `exigences_gelees_lisibles` avec preuves, verdicts `passed`/`failed`/`not_applicable`/`requires_human`, plancher §3.1 distinct des critères, configuration `controles` + `appreciations` (clé `criteres` refusée, cohérence mode/appréciations), journal structuré et affichage à la porte humaine (§7.1 précisé) | Accepté (D51, précise §7.1/D30, complète ADR-050, amende ADR-044 pt 9) |
| [ADR-050](ADR-050-contexte-validation-epingle.md) | Validation | Contexte de validation épinglé au début de l'étape (D50) : `ContexteValidation` immuable résolu par `run_recipe` (référence, empreinte best effort, mode, checklist effective + source, livrable attendu, exigences gelées), transporté par le workflow et consommé tel quel par `validate_step` ; seul le graphe de routage est relu à la borne (D20) ; persisté dans `runs/<run-id>.json` et tracé aux événements de démarrage et de validation (§7.1 précisé) | Accepté (D50, précise §7.1/D30) |

> Note de numérotation : lors d'E8, le numéro ADR-011 a été évoqué pour le sujet
> « journalisation best effort », mais l'arbitrage utilisateur a écarté la création
> d'un ADR (voir [`rapport-validation-e8.md`](../rapport-validation-e8.md)) ; aucun
> ADR-011 n'a été créé à ce moment-là. Le numéro est attribué ici, pour la première
> fois, à la décision D11.
