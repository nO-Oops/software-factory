# Critères d'acceptation V1 — matrice de traçabilité

Référence : §14 du cahier des charges
([`specifications/01-software_factory_v1_gestion_projets.md`](../specifications/01-software_factory_v1_gestion_projets.md)).
Les 14 scénarios sont tous couverts automatiquement par la suite pytest
complète et recoupés par des preuves « réelles » (serveur uvicorn, script
curl, sonde de concurrence reproductible).

> **Note du 27 décembre 2026** — la surface web V1 (écrans projets) a été supprimée le
> 23 décembre 2026 (décision propriétaire, commit `4383987`) ; l'API `/api/v1` et le domaine
> V1 sont conservés. Cinq références `test_web_ui.py::…` de cette matrice (scénarios 2, 3, 5,
> 8 et 14) visaient les tests de cette surface, réécrits à cette date (redirection de
> l'accueil vers `/usine` et statiques vendorisés) — elles sont conservées pour mémoire,
> l'acceptation V1 correspondante ayant été établie avant cette suppression.

Légende des colonnes : *Tests* = fonctions pytest concernées (préfixe de
fichier omis quand évident).

| # | Scénario (§14) | Tests automatisés |
|---|----------------|-------------------|
| 1 | Créer un projet valide | `test_api_projects.py::creation_projet_valide` ; `test_project_service.py::creation_valide_persiste_un_projet_draft` ; `test_filesystem_repository.py::save_new_cree_les_artefacts_attendus` |
| 2 | Refuser un identifiant déjà existant | `test_api_projects.py::creation_identifiant_duplique_refusee` ; `test_filesystem_repository.py::save_new_doublon_refuse` ; `test_project_service.py::identifiant_deja_utilis_est_refuse` ; UI : `test_web_ui.py::creation_en_double_affiche_un_bandeau_sans_perdre_la_saisie` |
| 3 | Lister les projets existants | `test_api_projects.py::liste_tri_and_pagination`, `::parametres_de_page_hors_limites_refuses` ; `test_project_service.py::liste_ordonnee_de_la_plus_recente_a_la_plus_ancienne`, `::ex_aequo_d_horodatage_departage_par_identifiant` ; UI : `test_web_ui.py::liste_ordonee_des_projets_avec_liens` |
| 4 | Consulter un projet par son identifiant | `test_api_projects.py::consulter_projet_connu`, `::consulter_projet_inconnu_404_sans_fuite` ; `test_project_service.py::consulter_un_projet_inconnu_leve_introuvable` |
| 5 | Modifier sa description | `test_api_projects.py::modifier_la_description` ; `test_project_service.py::modifier_la_description`, `::description_nulle_efface_la_description` |
| 6 | Modifier ses métadonnées | `test_api_projects.py::modifier_les_metadonnees` ; `test_project_service.py::modifier_les_metadonnees`, `::remplacement_complet_des_metadonnees_permis` ; bornes : `test_models.py::formes_de_metadonnees_refusees` et dérivés ; UI : `test_web_ui.py::modification_enregistree_et_tracee_dans_l_historique` |
| 7 | Changer son statut selon les transitions autorisées | `test_api_projects.py::changement_statut_autorise` ; `test_project_service.py::transitions_autorises` ; `test_models.py::matrice_de_transitions_complete` |
| 8 | Refuser une transition interdite | `test_api_projects.py::changement_statut_interdit_409` ; `test_project_service.py::transitions_interdites_refusees` ; `test_models.py::auto_transition_interdite` ; UI : `test_web_ui.py::transition_interdite_renvoie_une_carte_inchangee_avec_erreur` |
| 9 | Archiver un projet sans perdre ses données | `test_api_projects.py::archivage_puis_terminal_sans_restauration` ; `test_project_service.py::archivage_conserve_toutes_les_donnees`, `::projet_archive_est_terminal_en_v1`, `::archivage_et_statut_emettent_le_meme_evenement` |
| 10 | Redémarrer l'application et retrouver les projets | `test_api_projects.py::redemarrage_visibilise_les_projets` ; `test_filesystem_repository.py::redemarrage_retrouve_les_projets` ; `test_project_service.py::nouveau_service_sur_meme_racine_retrouve_tout` |
| 11 | Gérer proprement un fichier `project.yaml` invalide | `test_api_projects.py::integrite_propre_puis_anomalie_signalee` ; `test_filesystem_repository.py::yaml_corrompu_lev_e_erreur_metier`, `::schema_invalide_rejete_proprement`, `::manifeste_corrompu_detecte_et_signale`, `::balayage_ignore_les_projets_corrompus`, `::manifest_absent_signale` |
| 12 | Empêcher un identifiant ou chemin malveillant de sortir du stockage | `test_api_projects.py::creation_identifiant_invalide_refusee`, `::identifiant_malforme_en_url_reste_sobre` ; `test_filesystem_repository.py::identifiants_non_slug_refuses`, `::symlink_vers_exterieur_refuse`, `::exists_sur_identifiant_malfarme_est_faux` ; `test_models.py::identifiants_invalides_rejetes` |
| 13 | Erreur d'écriture sans fichier partiellement écrit | `test_filesystem_repository.py::echec_de_replace_ne_laisse_aucun_fichier_partiel` (rollback `shutil.rmtree`), `::manifest_trop_volumineux_refuse` ; preuve réelle : sonde de concurrence ci-dessous |
| 14 | L'API ne révèle ni chemins locaux ni traces internes | `test_api_projects.py::aucune_reponse_derreur_ne_divulgue_le_stockage`, `::exception_imprevue_repond_par_un_500_generic` ; UI : `test_web_ui.py::detail_introuvable_repond_404_sobre` |

## Preuves complémentaires (hors pytest)

| Preuve | Contenu | Résultat constaté |
|--------|---------|-------------------|
| `scripts/e2e_demo.sh` (E5) | 12 vérifications curl contre un vrai serveur uvicorn isolé (`SOFTWARE_FACTORY_CONFIG`) : santé, création, doublon, pagination, PATCH, transitions, archivage, restauration refusée, historique, intégrité | **12 succès, 0 échec** |
| Sonde de concurrence (E5, rendue reproductible en E8.7) | `scripts/concurrency_probe.py` : 2 processus Python distincts effectuant chacun 15 mises à jour du même projet ; rejouée par `tests/test_concurrency.py` | **30/30 événements tracés, 0 anomalie**, écritures sérialisées par verrou `flock`, manifeste final entier, journal JSONL intact |
| Démo UI live (E6) | Serveur réel : formulaire natif, fragment HTMX, statiques vendorisés | POST → **303**, fragment `<div id="zone-carte">` échangé, `/static/*` → 200 |

## Comment rejouer

```bash
source .venv/bin/activate
pytest -q                          # suite complète
ruff check src tests scripts       # lint
mypy src                           # typage

# Sonde de concurrence reproductible (2 processus réels, 15 mises à jour chacun)
python scripts/concurrency_probe.py

# Démo API bout-en-bout (serveur isolé sur le port 8123)
mkdir -p /tmp/sf-demo && printf 'storage:\n  projects_root: /tmp/sf-demo/projects\n' > /tmp/sf-demo/application.yaml
SOFTWARE_FACTORY_CONFIG=/tmp/sf-demo/application.yaml \
  uvicorn orchestrator.api.main:app --port 8123 &
scripts/e2e_demo.sh                # 12 vérifications curl
```

## Avertissements connus (tiers, migration différée)

L'exécution de la suite pytest émet **un** avertissement, provenant d'une
dépendance et non du code applicatif :

> `Using httpx with starlette.testclient is deprecated; install httpx2 instead.`

Starlette 1.x annonce le remplacement de `httpx` par `httpx2` pour son
`TestClient`. Le code de ce dépôt n'utilise aucune de ces bibliothèques
directement : la bascule relève de la chaîne de dépendances amont. La
migration est donc **différée** (hors périmètre E8, aucun impact sur le
comportement observé). Les seuls avertissements de dépréciation émanant du
code applicatif ont été corrigés en E8 (`HTTP_422_UNPROCESSABLE_ENTITY` →
`HTTP_422_UNPROCESSABLE_CONTENT`, voir `src/orchestrator/api/errors.py`).
