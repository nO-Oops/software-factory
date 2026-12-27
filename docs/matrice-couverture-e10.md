# Matrice de couverture §15 — Software Factory V2 (jalon E10.11, livrable E1)

> **Document historique** — état arrêté au **23 décembre 2026** (E10.11), avant D45/D46/D47/D48/D49/D50/D51/D52 : les compteurs de tests et les références citées sont ceux de cette date. À la version 0.2.0 (27 décembre 2026), la suite compte **861 tests passés + 1 skip documenté** — voir [`CHANGELOG.md`](../CHANGELOG.md) et [`conception-technique-e10.md`](conception-technique-e10.md). Les scripts de recette cités sont archivés sous `scripts/archive/` (voir `scripts/archive/README.md`).

Référence : [spécification 03 §15](../specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md)
— critères généraux d'acceptation. Méthode (ADR-036 pt 9) : **chaque critère → au moins
un test déterministe qui le démontre**, complété le cas échéant par un script de recette
exécuté sur serveur réel. Convention de citation : `fichier::test` (les tests portent
leurs scénarios en français ; le marqueur pytest `temporal` signale les tests exigeant
le serveur C1 — saut propre si le port 7233 est injoignable).

Dernière mise à jour : 23 décembre 2026 — suite complète **684 tests + 1 skip documenté** (compteur à la date du
document ; **861 tests + 1 skip** à la version 0.2.0), ruff et mypy propres.

## Critères → démonstrations

| # | Critère (§15, abrégé) | Tests déterministes | Recette (script/sonde) |
|---|---|---|---|
| 1 | Création en `backlog` par dépôt de dossier | `test_features_scenarios_e10.py::test_scenario_creation_en_backlog` ; passe 2 du scanner (`test_scanner_balayage.py::test_depot_sans_trace_en_position_entree_normal`) | — |
| 2 | Admission en `ready` exige description + critères d'acceptation | `test_features_admission.py` (15 tests — verdicts recalculés, jamais stockés D27) ; `test_features_scenarios_e10.py::test_scenario_admission_ready_exigeante` | — |
| 3 | Fonctionnalité admise : `feature.yaml` conforme au contrat (§9.4) | `test_features_contrat.py` (18 tests — liste close, `extra="forbid"`, gel D41) ; TOCTOU b du lanceur (`test_workflows_lancement.py::test_toctou_b_contrat_invalide`, `::test_toctou_b_invariant_violé`) | — |
| 4 | Une seule fonctionnalité exécutée simultanément par projet (§5.1) | `test_workflows_lancement.py::test_election_une_seule_par_projet_et_par_cycle`, `::test_toctou_e_sequentialite_etape_occupee` ; intégration `test_temporal_integration.py::test_sequentialite_une_election_a_la_fois_puis_levee` | `scripts/archive/probe_concurrence_multi_projet.py` (multi-projets, serveur réel) |
| 5 | Ordre de sélection alphabétique (§5.2) | `test_scanner_balayage.py::test_election_ordre_alphabetique_des_points_de_code` | — |
| 6 | Workflow respecte les étapes activées et les transitions autorisées (§3.6) | `test_features_graphe.py` (21 tests — sept interdictions en invariants code) ; intégration `test_temporal_integration.py::test_election_chaine_complete_jusqu_a_completed` | parcours scripté (chaîne nominale §3.2) |
| 7 | Une étape désactivée est sautée (§3.5) | `test_features_scenarios_e10.py::test_scenario_compression_lors_d_un_saut` ; boucle d'étapes `test_workflows_taches.py` | — |
| 8 | Dossier dans une étape désactivée conduit en `blocked` (§3.5/D21) | `test_scanner_balayage.py::test_etape_desactivee_occupee_intention_blocage` ; `test_workflows_lancement.py::test_desactivation_sans_workflow_mouvement_direct`, `::test_desactivation_workflow_ouvert_signal` | — |
| 9 | Modification de configuration prise en compte après la Recipe en cours (§3.5/D20) | `test_workflows_lancement.py::test_desactivation_workflow_ouvert_signal`, `::test_desactivation_etape_reaktivee_perimee` ; configuration relue à chaque cycle (scanner et lanceur) | — |
| 10 | Les corrections entraînent un retour obligatoire dans `test` (§3.3) | intégration `test_reprises_integration.py::test_boucle_correction_obligatoire_sans_porte_humaine` (séquence exacte de 9 mouvements) | — |
| 11 | `completed` uniquement après approbation humaine de la livraison (§7.4/D30, D17) | intégrations `test_reprises_integration.py::test_circuit_reprise_delivery_approbation_puis_completed`, `test_temporal_integration.py::test_election_chaine_complete_jusqu_a_completed` | parcours scripté (porte `delivery`) |
| 12 | Un refus humain provoque un blocage (§7.3) | intégration `test_temporal_integration.py::test_refus_humain_bloque_puis_reprise` ; web `test_web_usine.py::test_refus_journalise_motif_et_signale`, `::test_refus_sans_motif_jamais_signale` | — |
| 13 | Un blocage suspend le traitement des autres fonctionnalités (§5.3) | intégration `test_reprises_integration.py::test_blocage_global_jusqu_a_completion_puis_election` ; `test_workflows_lancement.py::test_toctou_e_arret_global` | — |
| 14 | Annulation → `cancelled`, contenu intact, réouverture impossible (§4.5/D22) | `test_features_mouvements.py` (arcs d'annulation depuis toute position sauf `completed`) ; web `test_web_usine.py::test_annulation_completed_refusee` | — |
| 15 | L'annulation d'une fonctionnalité bloquée lève l'arrêt global (§4.5/§5.3) | intégration `test_temporal_integration.py::test_sequentialite_une_election_a_la_fois_puis_levee` (levée par annulation) | — |
| 16 | Une reprise exige une autorisation depuis l'interface (§8.4) | web `test_web_usine.py::test_reprise_autorisation_journal_deblocage`, `::test_reprise_sans_pre_blocage_refusee` ; passe 6 du scanner (`test_scanner_balayage.py::test_reprise_bloquee_apres_autorisation_humaine`) ; intégration `test_reprises_integration.py::test_echec_fonctionnel_analysis_bloque_puis_reprise_chaine_complete` | — |
| 17 | Les déplacements physiques sont contrôlés par Software Factory (§9.3/§11.1) | `test_features_mouvements.py` (arcs validés contre le graphe effectif, verrou projet) ; scanner `test_scanner_balayage.py::test_deplacement_manuel_identifie_remis_en_place`, `::test_deplacement_manuel_non_identifie_jamais_mouvement_arbitraire` | audit `s4-nom-traversal`, `s4-verrou-exclusif` |
| 18 | La position physique reste la référence métier (§9.2/D17) | `test_features_scenarios_e10.py::test_position_dérivée_du_chemin_seul`, `::test_dossier_hors_arborescence_connu` | — |
| 19 | Erreurs techniques et fonctionnelles traitées séparément (§8.1) | `test_executeur_goose.py::test_surveiller_classification_81` (codes G2 → natures) ; intégration `test_temporal_integration.py::test_injection_panache_technique_rejeu_dans_l_etape` | — |
| 20 | Exécution sans terme = erreur technique ; arrêt possible depuis l'interface (§8.5) | `test_journal_consignation.py` (`executions_sans_termine`, D25) ; web `test_web_usine.py::test_arret_signale` ; exécuteur `test_executeur_goose.py::test_surveiller_borne_depassee_escalade_complete`, `::test_arreter_escalade_gracieuse_puis_surveiller` | spike G2 (SIGTERM → mort 0,02 s) |
| 21 | Changement d'intervalle de scan au tick suivant, sans affecter les exécutions (§10/D26) | web `test_web_usine.py::test_reglage_intervalle_ecrit_et_valide`, `::test_reglage_intervalle_plancher_refuse` ; boucle scanner (configuration relue à chaque cycle) | — |
| 22 | Dossier `ready` incomplet : ni élu ni perdu, visible et tracé (§4.2/D27) | `test_scanner_balayage.py::test_depot_direct_en_ready_sans_informations_ni_electible_ni_perdu` ; web `test_web_usine.py::test_retour_backlog_deplace_directement_et_trouve`, `::test_retour_backlog_propose_seulement_aux_non_admis` | — |
| 23 | Nom invalide ou jumeau : ni élu ni perdu, détecté et tracé (§4.1/D28) | `test_features_noms.py` (18 tests — NFC, jumeaux) ; scanner `test_scanner_balayage.py::test_jumeaux_du_meme_repertoire_traces_et_non_admis`, `::test_nom_invalide_en_backlog_constate` | — |
| 24 | Chaque exécution conserve la référence exacte de la Recipe (§6.2) | `test_executeur_goose.py::test_resoudre_reference_valide`, `::test_run_recipe_selectionne_goose_et_epigne_metadonnees` ; journal « Résultats des Recipes » | — |
| 25 | Chaque type validé selon ses critères et son mode ; `delivery` humaine (§7) | `test_criteres_validation.py` (14 tests — squelette uniforme §7.1, modes §7.2) ; intégration circuit `delivery` | — |
| 26 | Journaux conservés sans suppression automatique (§12) | `test_journal_consignation.py` (32 tests — append-only, replay strict) ; introspection sans API de purge | audit `s2-sans-purge`, `s2-replay-strict` |
| 27 | Dossier supprimé accidentellement : détecté au tick suivant, reconstruit, tracé (§11.2/D24) | `test_scanner_balayage.py::test_suppression_d_un_dossier_connu_reconstruction` ; lanceur `test_workflows_lancement.py::test_reconstruction_exigences_gelees_restaurtees_telles_quelles`, `::test_reconstruction_dossier_present_sans_objet` | — |
| 28 | Les versions exactes des Recipes sont respectées (§6.2/D29) | `test_executeur_goose.py::test_resoudre_reference_empreinte_divergente` ; publication `test_web_administration.py` (empreinte SHA-256 du manifeste canonique) | audit `s5-empreinte-canonique`, `s7-empreinte-divergente` |
| 29 | Parcours du scanner limité à la racine ; parent jamais parcouru (§9.1/D33) | `test_features_scenarios_e10.py::test_dossier_hors_arborescence_connu` ; squelette `test_web_administration.py::test_squelette_arbre_clos_et_manifeste_v1` (arbre §9.1 fixé) | audit `s6-arbre-clos`, `s3-element-inattendu` |
| 30 | Dossier reconstruit avant gel : non électible jusqu'à complétion humaine (§11.2/§4.2) | `test_workflows_lancement.py::test_reconstruction_pre_gel_yaml_vide_non_electible` ; investigation E10.9 `::test_reconstruction_investigation_racine_rejetee` | — |

## Scripts de recette (au-delà des tests unitaires)

| Script | Critères démontrés en conditions réelles | Prérequis |
|---|---|---|
| `scripts/archive/audit_confinement_e10_11.py` | §11.3 sur toutes les surfaces E10 (26, 29 + confinement transversal) ; doctrine D3 | aucun (Tier 1 — arbres temporaires) |
| `scripts/archive/probe_concurrence_multi_projet.py` | 4 (séquentialité par projet sous charge), 5, plafond D44 pt 7 — scanner vs exécuteurs | serveur Temporal C1 + moteur factice |
| `scripts/archive/parcours_fonctionnel_e10.py` | 6, 11, 12, 16 (chaîne nominale + portes humaines sur projet jetable tracé) | serveur Temporal C1 ; `--goose` → Tier 3 |
| `scripts/archive/spike_g2_contrat_invoquer.py` | 19, 20 (contrat CLI Goose réel — clôturé) | Goose ≥ 1.57.0 installé (O5) |
| `scripts/archive/spike_g6_limites_projets.py` | 4 (bornes inter-projets — clôturé) | serveur Temporal C1 |

## Notes de méthode

- **Tests d'intégration** (`test_temporal_integration.py`, `test_reprises_integration.py`) :
  serveur Temporal réel de dev (C1), moteur factice déterministe, attentes sur le journal
  (D24 — écrit avant le mouvement, donc sans condition de course) ou sur les compteurs de
  validations — jamais sur un état transitoire de répertoire (leçon E10.6).
- **Confinement** : les audits dynamiques (liens symboliques, traversées, write-once,
  verrous) sont doubles — tests déterministes dans la suite **et** sondes du script
  d'audit E10.11 (surface réelle, y compris routes web via `TestClient`).
- **Skip documenté** : sonde runtime des jumeaux physiques sur filesystem insensible à la
  casse (macOS) — détection couverte au niveau pur (`test_features_noms.py`), exécution
  prévue sur filesystem distinctif (CI Linux).