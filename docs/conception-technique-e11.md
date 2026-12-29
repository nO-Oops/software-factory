# Conception technique E11 — Pilotage opérationnel de la Software Factory

**Version :** 0.1 — brouillon d'étude (28 décembre 2026)
**Statut :** VALIDÉ le 2026-12-28 — le propriétaire a adopté la totalité des
recommandations du §8 (« j'adopte toutes les recommandations §8 ») ; les douze
arbitrages sont consignés en **ADR-065 à ADR-076**. Portes cadrage et conception
franchies ; développement engagé selon l'itinéraire §9 (lot 1 : E11-F08).
**Sources :** `specifications/E11_cadrage_fonctionnel_et_specs/` (cahier v0.1,
décisions D01–D33, spécifications E11-F01…F08, matrice de recette REC-001…REC-030,
contraintes d'intégration, plan de développement) et inventaire du code E10
(v0.2.0 + correctifs P0-R1/P1-R1, décisions E10 jusqu'à D64).

---

## 1. Objet et méthode

E11 ajoute à la Software Factory V2 une couche de **pilotage opérationnel** :
tableau de bord global, détail projet par onglets, actions et alertes,
observabilité des exécutions, référentiel qualité strict, catalogue des Recipes,
diagnostic/réconciliation contrôlés et console de configuration.

Méthode retenue pour cette étude :

1. inventaire du socle E10 existant (ce qui sera réutilisé, jamais dupliqué) ;
2. cartographie lot par lot des besoins E11 vers les modules, routes, templates
   et stockage cibles ;
3. formalisation des contrats transverses (fraîcheur, santé, alertes, snapshots,
   journaux additionnels) ;
4. feuille d'arbitrage des points laissés ouverts par le cadrage (§17 du cahier),
   avec options, recommandations et réversibilité ;
5. itinéraire de développement conforme au `plan_developpement_E11.md`.

Principe directeur : **E11 est additive**. Elle n'introduit ni seconde source de
vérité métier, ni base de données, ni moteur de recherche transversal, ni export,
ni authentification, ni chaîne Node/SPA. Les templates ne décident jamais ; les
services valident ; les primitives de sécurité E10 font tout.

## 2. Rappel du périmètre

### 2.1 Les huit lots

| Lot | Intitulé | Résultat principal | Dépendances déclarées |
|---|---|---|---|
| E11-F01 | Tableau de bord global | Vision consolidée de tous les projets | E10 stable ; F02 (cohérence visuelle) |
| E11-F02 | Détail projet et navigation | Quatre onglets + distribution | F01 ; services de lecture E10 |
| E11-F03 | Actions opérationnelles et alertes | Commandes UI + cycle de vie alertes | Commandes E10-D52/D58 ; F02 |
| E11-F04 | Observabilité des exécutions | Fiche de run, synthèse, logs | Runs E10, journal JSONL, D50, logs Goose |
| E11-F05 | Référentiel qualité strict | Socle/projet, snapshots, blocages | Workflow E10, D30/D50/D51, correction/test |
| E11-F06 | Catalogue des Recipes | Liste, fiches, publication, indispo. | Stock D46, write-once, SHA-256, journal global |
| E11-F07 | Diagnostic et réconciliation | Santé, scan manuel, corrections approuvées | Scanner, Temporal, Goose, D54, verrous |
| E11-F08 | Configuration centralisée | Paramètres, application immédiate, historique | Config Pydantic, journaux config E10 |

Ordre de réalisation proposé par le plan (à respecter sauf justification de code) :
**0 conception → F08 → F05 → F04 → F06 → F07 → F03 → F02 → F01.**

### 2.2 Exclusions fermes (rappel opposable aux développements)

Authentification/comptes/rôles ; moteur de recherche transversal ou index global ;
export CSV/JSON/PDF ; notifications e-mail/push/système ; éditeur de Recipe dans
navigateur ; amélioration autonome de Recipes par IA ; réparation automatique ;
multi-utilisateur ; orchestration concurrente supplémentaire dans un projet ;
modification du workflow E10 ou des règles de reprise sans décision distincte ;
base de données applicative pour le tableau de bord.

### 2.3 Invariants E10 préservés (extraits du cadrage §4)

Filesystem autoritaire pour la position ; Temporal = orchestration durable seulement ;
Goose n'oriente jamais les dossiers ni ne fait de Git ; mouvements/Git uniquement via
activités prédéfinies ; agrégation sans cache autoritaire (cache reconstructible admissible) ;
mono-utilisateur local, écoute 127.0.0.1 ; une fonctionnalité active par projet ;
nom de dossier = identité ; Recipes au stock global `storage.recipes_root`, versions
immuables, empreintes SHA-256, référence épinglée ; FastAPI/Jinja2/HTMX ; scanner
périodique détecteur/producteur d'intentions ; graphe E10 validé et douze positions.

## 3. Inventaire du socle E10 réutilisable

Vérifié dans le code (v0.2.0 + correctifs non publiés). Rien de ceci n'est à reconstruire.

| Domaine | Module existant | Apport pour E11 |
|---|---|---|
| Positions, graphe, arcs | `features/positions.py`, `features/graph.py` | Douze positions, `ETAPES_EXECUTION`, graphe effectif résolu (D48/D49) — base des compteurs et de la barre de distribution (F01/F02) |
| Lecture filesystem projet | `filesystem/project_repository.py`, `web/usine.py::_donnees_projet` | Groupes par position, verdicts READY recalculés, constats ouverts — graine du modèle de lecture F01/F02 |
| Mouvements sécurisés | `features/mouvements.py` (verrous, TOCTOU, `localiser_unique`) | Primitives obligatoires de toute réconciliation (F07) |
| Journal append-only | `journal/ecrivain.py`, `journal/evenements.py` | Onze catégories closes (§12/D31), écritures critiques synchrones, `fonctionnalites_en_execution` (D61) — source d'activité, d'exécutions ouvertes et de détection d'alertes (F02/F03/F04) |
| Commandes humaines durables | `workflows/commandes.py` (D58), portes D52 | `decision_id`, accusés `livree/non_livree/en_attente`, réconciliation — socle exact des actions F03 (D07 « revalidé côté serveur ») |
| Workflows Temporal | `workflows/lancement.py` (LanceurTemporal : queries `porte_humaine`, workflows ouverts), `feature.py`, `activites.py` | État d'orchestration, signaux, arrêt effectif D53 — dimension « orchestration » des écrans et de la santé (F07) |
| Suivi des runs | `.orchestrator/runs/<run-id>.json` + événements de démarrage/fin | Identité pid/pgid/lstart, référence épinglée, contexte D50 — fiche d'exécution F04 |
| Réconciliation orphelins | `workflows/reconciliation.py` (D54/D63), `InspecteurProcessus` | Inspection `ps` sûre, escalades, blocages — briques du diagnostic F07 |
| Scanner | `scanner/balayage.py` (sept passes, single-flight), `scanner/boucle.py` (relecture config à chaque cycle), `scanner/intentions.py` | Pipeline réutilisable tel quel pour le scan manuel F07 (D23) ; constats persistants = matière première des alertes F03 |
| Contrôles qualité | `features/controles.py` (catalogue fermé D51), `features/criteres.py`, `workflows/taches.py` (`ContexteValidation` D50) | Verdicts structurés avec preuve/motif, épinglage au lancement — socle du référentiel strict F05 |
| Recipes | `features/recipes.py`, `features/publication.py` (write-once, oracles, SHA-256), route `POST /usine/publication` | Stock atelier D46/D47, empreintes, journal global `logs/config-changes.jsonl` — base du catalogue F06 |
| Configuration stricte | `config.py` (Pydantic `extra="forbid"` partout), `_ecrire_configuration`, `_consigner_configuration`, ADR-015/ADR-020 | Écriture sous verrou + traçabilité non restaurable — mécanique exacte de la console F08 (déjà éprouvée par `reglage-intervalle`) |
| Interface | `web/usine.py` (1 927 l.), `templates/base.html` + `usine/*.html`, Tailwind/HTMX vendorisés, zéro JS (D3) | Patterns formulaire/303/bandeaux, thème sémantique — F01…F08 étendent ces conventions |
| Tests | 975 tests Tier 1 (sans Temporal/Goose), marqueur `temporal`, doubles injectables | Stratégie de recette E11 par prolongement (§10) |

**Écarts constatés entre l'existant et E11** (à combler, cf. §§6–7) :

1. **Logs Goose éphémères** : `executors/goose.py` capture stdout/stderr dans des
   `mkstemp` **supprimés après l'exécution** (seul un tail stderr survit au motif).
   E11-D12/F04 exige des logs techniques consultables à durée limitée configurable :
   la capture devra être persistée dans l'espace machine puis purgée selon politique.
2. **Aucun système d'alertes** : les constats D31 et erreurs techniques existent mais
   ne sont ni gradués (critique/avertissement/info), ni dédupliqués, ni résolus avec motif.
3. **Aucune notion de santé composant** normalisée (healthy/dégradé/indisponible/inconnu).
4. **Pas de vue liste/fiches du stock Recipes** : seule la route de publication existe,
   sans formulaire navigateur (limite connue 0.2.0, D47) ni gestion d'indisponibilité.
5. **Référentiel qualité à un niveau** : pas de socle commun distinct et empreinté des surcharges
   projet, pas de classification préalable des échecs, pas d'état `not_run`.
6. **Intervalle d'actualisation UI inexistant** (le seul réglage existant est l'intervalle
   de scan E10) ; pas de fraîcheur affichée par source.
7. **Scan manuel impossible sans décalage** : la boucle périodique n'a pas de point
   d'entrée ponctuel réutilisable hors cadence.

## 4. Principes directeurs de l'implémentation E11

1. **Additivité** : nouveaux modules dans un paquet dédié ; aucune signature E10
   modifiée en place sauf extensions argumentées (ex. `ContexteValidation`).
2. **Lecture sans autorité** : les vues agrègent filesystem + journaux + suivis de runs
   + queries Temporal best-effort. Tout cache mémoire est court, clé par mtime,
   reconstructible, jamais affiché comme frais s'il est douteux.
3. **Fraîcheur honnête** (cahier §4.1/§14.1/§14.5) : chaque vue porte l'horodatage de
   sa dernière lecture réussie par source ; erreur de source ≠ liste vide ≠ état sain ;
   instantané périmé marqué comme tel et **toute commande mutante est refusée si elle
   reposerait sur un instantané périmé** (revalidation serveur obligatoire).
4. **Serveur décide** : les templates rendent ; les routes valident l'état au moment du
   clic (patron déjà en place pour approbation/refus D52/D58) ; idempotence contre double
   clic/retry (jetons `decision_id`/`intent_id` existants + garde spécifique E11).
5. **Réutilisation des primitives de sécurité** (§14.4) : confinement, refus symlinks,
   écritures atomiques, verrous `fcntl`, TOCTOU — aucune nouvelle primitive IO maison.
6. **Traçabilité append-only** : كل artefact E11 (alertes, diagnostics, publications,
   scans, historique config) vit dans un flux JSONL canonique séparé ; le journal métier
   §12 garde ses onze catégories closes (aucune catégorie nouvelle — doctrine D31/E10).
7. **Zéro JavaScript décoratif** : HTMX déclaratif (polling `hx-trigger="every …"`,
   fragments), formulaires natifs, `<dialog>` natif pour les confirmations détaillées
   (progressive enhancement : le formulaire complet reste valable sans JS).
8. **Configuration stricte** : nouvelles sections Pydantic `extra="forbid"`, validation
   au chargement, aucune valeur inventée silencieusement — les valeurs en attente
   d'arbitrage portent un défaut explicitement annoté « provisoire ».

## 5. Architecture cible

### 5.1 Paquet applicatif additionnel : `src/orchestrator/pilote/`

Un paquet unique « pilotage » (E11), structuré par domaine, consommé par la couche web :

```text
src/orchestrator/pilote/
├── lecture.py        # modèles de lecture : inventaire projets, cartes F01, onglets F02,
│                     # fraîcheur par source (ModeleFraicheur), agrégats déterministes
├── sante.py          # sondes de composants + contrat EtatSante (F07)
├── alertes.py        # cycle de vie des alertes : ouverture, déduplication, résolution
│                     # vérifiée, flux persistants (F03)
├── qualite.py        # référentiel à deux niveaux, fusion socle+surcharges, instancié
│                     # immuable par étape, évaluation et rattachement des preuves (F05)
├── executabilite.py? — non : la fiche de run lit directement runs/+journal (F04)
├── catalogue.py      # vue liste/fiches du stock Recipes, statuts de disponibilité,
│                     # rapport de contrôles de publication (F06)
├── diagnostic.py     # moteur de diagnostic, matrice d'incohérences, propositions de
│                     # correction, protocole d'approbation/revalidation (F07)
└── scan_manuel.py    # déclenchement ponctuel du pipeline de balayage sans cadencer (F07)
```

Nommage français cohérent avec le reste du code (`balayage`, ` intentions`, etc.).
Les services existants (`features/`, `journal/`, `workflows/`) restent propriétaires
de leur domaine ; `pilote/` les compose sans les dupliquer.

### 5.2 Couche web

- Nouveau routeur `src/orchestrator/web/pilotage.py` monté **sous le préfixe `/usine`**
  (continuité D3/ADR-003) : les anciennes routes restent servies ; les nouvelles pages
  E11 les remplacent progressivement lot par lot (alias/redirections courtes où utile).
- Templates dans `templates/usine/` : `pilotage_accueil.html` (F01),
  `projet_*.html` × 4 onglets (F02), `run.html` (F04), `catalogue_liste.html` +
  `catalogue_fiche.html` (F06), `alertes.html` (F03), `diagnostic.html` (F07),
  `configuration.html` (F08), plus des fragments HTMX (`_carte_projet.html`,
  `_barre_distribution.html`, `_fragment_alertes.html`, `_confirmation_action.html`, …).
- En-tête commun étendu (cahier §6.1) : identité Factory, pastille de santé globale,
  accès Alertes et Configuration, horodatage de dernière actualisation réussie.

Routes principales proposées (verbatim à figer en revue de conception) :

```text
GET  /usine                              # F01 accueil consolidé (remplace l'agrégat actuel)
GET  /usine/{slug}                       # F02 coque projet + onglet par défaut
GET  /usine/{slug}/{onglet}              # F02 workflow|fonctionnalites|activite|alertes
GET  /usine/explorations/{run_id}        # F04 fiche d'exécution (+ ?vue=logs bruts)
GET  /usine/catalogue                    # F06 liste (filtres locaux bundle/étape/statut/date)
GET  /usine/catalogue/{bundle}/{libelle} # F06 fiche version
POST /usine/catalogue/publication        # F06 dépôt candidate (formulaire multipart — comble D47)
POST /usine/catalogue/{bundle}/{libelle}/controles   # F06 relance contrôles auto
POST /usine/catalogue/{bundle}/{libelle}/validation  # F06 approbation/refus humain
POST /usine/catalogue/{bundle}/{libelle}/disponibilite # F06 indisponible/remise dispo
GET  /usine/alertes                      # F03 actives + historique (?gravité, projet, catégorie, période)
POST /usine/actions/{action}             # F03 approbation|refus|reprise|annulation|arret
                                         #     (enveloppent les routes D52/D58 existantes + jeton idempotence)
GET  /usine/diagnostic                   # F07 santé composants + historique
POST /usine/diagnostic/sante             # F07 revérification
POST /usine/diagnostic/scan              # F07 scan manuel (D23)
POST /usine/diagnostic/processus         # F07 vérification processus/identité
POST /usine/diagnostic/reconciliation    # F07 lancer diagnostic
POST /usine/diagnostic/corrections/{id}  # F07 approuver/refuser chaque correction
GET  /usine/configuration                # F08 écran unique, sections
POST /usine/configuration                # F08 modification (ordinaire/sensible + confirmation)
GET  /usine/configuration/historique     # F08 historique consultatif
```

Les mutations sensibles passent par un **dialogue de confirmation détaillé** (D08) :
objet, projet/fonctionnalité, position, étape/run, conséquences, précautions, motif
obligatoire (refus) ou recommandé (annulation), boutons confirmer/annuler. Implémentation
zéro-JS : page/fragment de confirmation dédié avec POST final (pas de simple fermeture
du dialogue = aucun effet, exigence D08 respectée par construction).

### 5.3 Stockage des artefacts E11 (tout append-only, rien d'autorisatif)

Arbre projet (espace machine existant `.orchestrator/`, compatible racine close §9.1) :

```text
<racine-projet>/.orchestrator/
├── journal/events.jsonl          # existant — métier §12 (inchangé)
├── runs/<run-id>.json            # existant — suivi d'exécution
├── intents/…                     # existant — intentions C4
├── alertes/alertes.jsonl         # NOUVEAU (F03) — ouvertures/résolutions d'alertes projet
├── diagnostics/diagnostics.jsonl # NOUVEAU (F07) — diagnostics, propositions, décisions
└── logs/executions/<run-id}.{sortie,erreurs}.log  # NOUVEAU (F04/D12) — captures Goose
                                                     persistées puis purgées (cf. §8 ARB-02)
```

Niveau application :

```text
logs/                             # logging.root (existant)
├── config-changes.jsonl          # existant — publications Recipes + modifications config
├── alertes-usine.jsonl           # NOUVEAU (F03/F07) — alertes composants (Temporal, scanner…)
├── scans.jsonl                   # NOUVEAU (F07/D23) — ticks périodiques ET manuels historisés
└── diagnostics-usine.jsonl       # NOUVEAU (F07) — diagnostics transverses (santé, cohérence)

recipes/                          # stock atelier (existant)
└── _publications.jsonl           # NOUVEAU (F06) — journal write-once des évènements de cycle
                                   # de vie (depot, controles, validee, refusee, publiee,
                                   # indisponible, remise_disponible) — état courant dérivé
```

Chaque flux reprend la sérialisation canonique d'`EvenementJournal` (UTC ISO-8601 `Z`,
UTF-8 non échappé, clés ordonnées, parseur strict). Ces flux sont des **journaux E11**
et non des catégories §12 : le journal métier reste clos (doctrine D31 respectée).
Aucun de ces fichiers n'est requis pour rejouer le workflow Temporal ; ce sont des
supports de vue et d'audit, reconstructibles là où l'est possible.

### 5.4 Configuration — nouvelles sections strictes

Extension additive de `FactorySettings` (clés inconnues refusées, doctrine D7) :

```yaml
factory:
  interface:            # F08/D05-D06 — actualisation UI【ARB-01 : bornes à valider】
    intervalle_actualisation_s: 10     # défaut provisoire, gé Bornes [2..300]
  conservation:         # F08/D12 — logs techniques【ARB-02】
    jours_conservation_logs: 30        # défaut provisoire
    purge_a_la_lecture: true           # purge paresseuse bornée (cf. §8)
  diagnostic:           # F08/D21-D24 — paramètres de diagnostic【ARB-07/08】
    delai_sonde_temporal_s: 3
    tolerance_ecarts_orchestration: …
  qualite:              # F08/D13-D16 — pointage du socle commun
    fichier_socle: configuration/qualite-commune.yaml   # schéma strict propre + empreinte
```

Le **socle qualité commun** vit dans son propre fichier YAML à schéma strict
(`configuration/qualite-commune.yaml`), distinct d'`application.yaml` pour trois raisons :
(1) il est versionné et empreinté indépendamment (D16 : l'instantané d'étape embarque
la version/empreinte du socle) ; (2) sa modification est un acte sensible confirmé
(D29) ; (3) les surcharges projet ne peuvent l'altérer que par ajout (fusion contrôlée).
Les paramètres E10 existants (scan, temporal, execution, workflow, projets) restent
gérés Telquel — E11 n'ajoute aucune configuration contradictoire (D26/D28, contrainte 5
des intégrations).

Historique des modifications : réutilise le mécanisme ADR-015/ADR-020
(`logs/config-changes.jsonl`, traçable, non restaurable) étendu aux nouvelles sections,
avec les champs exigés par D28 (date, paramètre, ancienne/nouvelle valeur, périmètre,
résultat). La page Historique (F08) lit ce flux en lecture seule.

## 6. Contrats transverses

### 6.1 Fraîcheur d'une source (`pilote/lecture.py`)

```python
@dataclass(frozen=True)
class ModeleFraicheur:
    source: str            # "filesystem" | "journal" | "temporal" | "runs" | "stock-recipes"
    derniere_lecture_ok: str | None   # horodatage UTC Z ou None
   etat: str               # "ok" | "perime" | "erreur" | "inconnu"
    partiel: bool          # lecture incomplète (ex. un projet illisible sur N)
    message: str | None    # motif brut, jamais masqué
```

Règles : (a) toute carte/ligne/tablette affiche la fraîcheur de ses sources ;
(b) `etat != ok` se rend visuellement (couleur sémantique + texte), jamais en blanc ni
en zéro ; (c) une commande mutante dont la revalidation serveur échoue est refusée avec
message et l'écran est actualisé (D07) ; (d) le bouton manuel d'actualisation ne
déclenche **que** des lectures (D05).

### 6.2 Santé des composants (`pilote/sante.py`)

Contrat minimal du glossaire E11, étendu par sonde :

| Composant | Sonde proposta【ARB-07】 | Preuve de « sain » |
|---|---|---|
| Temporal | connexion gRPC + ping court (timeout `delai_sonde_temporal_s`) | handshake réussi |
| Goose | présence binaire + `goose --version` vs plancher 1.57 (D38) | version ≥ plancher |
| Scanner | dernier tick lu dans `logs/scans.jsonl` + échéance attendue | tick récent (< 2× intervalle) sans erreur |
| Exécutions | runs ouverts (journal) confrontés aux processus (`InspecteurProcessus`, D54/D63) | aucun run ouvert orphelin/anormal |
| Filesystem | listing + stat des racines inscrites (lecture seule) | toutes racines lisibles, collisions signalées |
| Orchestration | comparaison best-effort workflows ouverts (query Temporal) ↔ runs ouverts (journal) | écarts ≤ tolérance, sinon « dégradé » + détail |

États : `sain` / `dégradé` / `indisponible` / `inconnu`. **Règle absolue** (D21,
contrainte 5) : toute vérification non exécutée, échouée ou impossbile ⇒ jamais `sain`.
Les sondes sont courtes, mise en cache quelques secondes (TTL court, reconstructible),
déclenchables à la demande (D22) et lors des ticks de diagnostic.

### 6.3 Alertes (`pilote/alertes.py`)

Modèle (champs minimum du cadrage §7.3) :

```text
alerte_id, gravité ∈ {critique, avertissement, information}, catégorie,
sujet {projet?, fonctionnalité?, composant?, run_id?}, description,
ouverture (UTC Z), état ∈ {active, resolue}, résolution (date + motif vérifié),
empreinte_dedup, références (événements/preuves), occurrences, derniere_vue
```

- **Déduplication**【ARB-05】 : clé = hash(catégorie stabilisée + sujet + motif normalisé).
  Une alerte active même clé n'est pas dupliquée : compteur `occurrences` et
  `derniere_vue` mis à jour dans le flux. Regroupement temporel : fenêtre glissante
  configurable (proposition : 1 h) avant nouvelle occurrence distincte.
- **Ouverture** : produite par (1) dérivations des constats D31 existants
  (`collision-identite:*`, `deplacement-manuel:*`, `dossier-manquant:*`,
  `reconciliation:*`, `reprise-etape-desactivee:*`), (2) événements techniques
  (fin anormale/forcée d'exécution, échec de contrôle obligatoire, Temporal injoignable,
  recipehash divergent…), (3) seuils temps (durée d'exécution anormale > borne C5).
  Table de correspondance gravité/catégorie figée en conception (taxonomie initiale
  courte — pas d'invention de catégories métier).
- **Résolution** : uniquement après **vérification effective** de la disparition de la
  condition (relecture de la source au tick suivant) ; motif consigné ; jamais de suppression
  depuis l'UI (D09). L'historique résolu reste consultable (filtres locaux).
- **Stockage** : flux §5.3 (projet : `.orchestrator/alertes/alertes.jsonl` ; composants :
  `logs/alertes-usine.jsonl`). État courant = replay du flux (même spiritque que
  `commandes_en_attente`, D58 — jamais de fichier d'état autoritaire).
- **Affichage** : badge global (nombre d'actives par gravité), page Alertes, encart
  projet (onglet), bandeau dashboard. Aucune notification externe (D10).

### 6.4 Instantané qualité immuable (F05, extension de D50/D51)

- Définition d'un contrôle (modèle conceptuel du cadrage adapté au vocabulaire existant) :
  `id`, `libellé`, `etape`s applicables, `portee ∈ {socle, projet}`, `obligatoire: bool`,
  `nature ∈ {deterministe, humaine}`, `politique_echec ∈ {correction_test,
  intervention_humaine, non_corrigeable, informatif}`, `execution` (commande/timeout/travail),
  `preuve_attendue`, `applicabilite` (règle + justification si `non_applicable`).
- **Fusion** : socle ∪ ajouts projet. Interdictions appliquées à la résolution **et** au
  chargement : un projet ne peut ni retirer, ni désactiver, ni affaiblir (rendre
  facultatif/informatif) un contrôle du socle — tentative = erreur de configuration
  explicite (REC-016). Seuls des **ajouts** sont admis en surcharge.
- **Instantané** : au lancement d'étape, `run_recipe` capture un `InstantaneQualite`
  gelé (extension de `ContexteValidation`, D50) : liste des contrôles effectifs avec
  paramètres/politiques, empreinte SHA-256 du socle + des surcharges, versions d'outils si
  disponibles, règle de validation humaine. Les résultats (`VerdictCritere` enrichi de
  `not_run`) sont **rattachés à l'identifiant d'instantané** ; changer le référentiel
  pendant un run ne change rien audit du run (REC-015).
- **États de résultat** : `passed | failed | not_run | awaiting_human | not_applicable`
  (mapping depuis l'existant : `requires_human` → `awaiting_human` ; `not_run` nouveau —
  contrôle prévu mais non évalué, p.ex. run interrompu). `not_applicable` seulement si
  le référentiel l'autorise **et** justification enregistrée.
- **Porte de progression** (cahier §9.5) : progression ⟺ contrôles obligatoires
  déterministes `passed` ∧ preuves présentes/valides ∧ validations humaines requises
  approuvées ∧ routage E10 l'autorise. Sinon : application de la `politique_echec`
  préclassée — `correction_test` ⇔ arc effectif test→correction disponible (mécanisme
  E10 existant, D49) ; autres politiques ⇒ blocage `blocked` avec motif classé tracé.
  Goose ne valide jamais seul (principe D51 inchangé). Aucun compteur de tentatives.
- **Socle initial**【ARB-03】 : proposition minimale non inventive — reprise du catalogue
  fermé existant (`livrable_present` sur les sept étapes, `exigences_gelees_lisibles`
  test/delivery) **+** `empreinte_recipe_verifiee` (intégrité du hash épinglé au
  démarrage, fait observable déjà calculé par D50). L'inventaire exhaustif par étape/langage
  reste la travail du propriétaire (doctrine D51 : la SF ne complète jamais silencieusement).

### 6.5 Cycle de vie des Recipes (F06)

Évènements du flux `recipes/_publications.jsonl` (append-only, write-once par version) :

```text
deposee → controles_reussis|controles_echoues → validee|refusee → publiee
publiee → indisponible → (remise_disponible | conservée pour consultation)
```

- Statuts dérivés par replay (ensemble clos ci-dessus — proposition【ARB-06】, à figer).
- **Publication** : dépôt candidate (formulaire multipart comblant la limite D47, mêmes
  champs que la route existante : `bundle`, `libelle`, `fichier`, `sub_recipes`,
  `specifications`) → contrôles automatiques (structure, métadonnées, fichiers
  obligatoires, versionnement, oracles Goose disponibles, intégrité) → rapport détaillé
  affiché → validation/refus **humain explicite** → publication write-once (réutilisation
  de `publier_recipe` : empreinte SHA-256, inscription au journal global). Un contrôle
  auto en échec interdit la publication ; un refus humain laisse la candidate non publiée ;
  une correction produit une **nouvelle** candidate (jamais d'écrasement — REC-017/018).
- **Indisponibilité** (D19) : marqueur dans le flux ; exclusion immédiate de toute
  nouvelle sélection (la résolution de référence au lancement filtre les versions
  `indisponible`) ; les runs engagés continuent avec leur référence épinglée ; la version
  n'est jamais supprimée physiquement ; remise à disposition = action explicite tracée.
- **Consultation** : vue liste (filtres locaux bundle/étape/version/statut/date) et fiche
  par version (description, objectif, étapes, entrées/sorties, hash, dates, statut,
  historique des versions, utilisations connues dérivées du journal + runs, liens internes).
  Deux présentations d'un même référentiel — aucune duplication autoritaire.

### 6.6 Diagnostic et réconciliation (F07)

Protocole en 7 temps (D24), chacun tracé dans `diagnostics.jsonl` :

1. **Collecte** : sondes §6.2 + inspections (runs ouverts vs processus, constats,
   collisions, intents pending, écarts d'orchestration) — lecture seule.
2. **Classement** des incohérences détectables — matrice initiale proposée【ARB-08】 :

| Incohérence détectable | Correction propuesta | Risque résiduel | Garde |
|---|---|---|---|
| Run ouvert sans processus vivant (orphelin) | clôture technique via escalade D54 | faible | identité pid+lstart établie |
| Déplacement manuel constaté, exécution terminée | `remise_en_place` (primitive existante) | faible | refus si exécution ouverte (D61) |
| Collision d'identité multi-positions | **aucune correction auto** — rappel disposition humaine | — | D60 inchangé |
| Intent pending périmé/bloqué | rejet tracé (mécanisme lanceur existant) | faible | revalidation TOCTOU |
| Fin de run absente au journal mais processus vivant | investigation seule (pas de correction) | élevé | blocage sûr D63 |
| Écart workflow Temporal ↔ journal | proposition prudente (relance réconciliation commandes D58) | moyen | idempotence decision_id |

3. **Propositions** : chaque correction porte justification, préconditions, risque,
   effet attendu — aucune n'est appliquée sans décision.
4. **Décision humaine explicite par correction** (approuver/refuser, motif) — les refus
   sont conservés (D25).
5. **Revalidation juste avant application** : les préconditions sont revérifiées ; si
   l'état a changé, la correction est refusée/différée (REC-023).
6. **Application uniquement des opérations encore sûres**, via les primitives E10
   (verrous,TOCTOU, activités) ; toute opération visant une fonctionnalité en exécution
   active est refusée/différée (REC-024, D61) ; identité de processus incertaine ⇒ blocage.
7. **Vérification postérieure** + clôture tracée (résultat, diffs constatés).

**Scan manuel** (D23) : `scan_manuel.py` appelle le **même** pipeline
(`balayer_si_libre` par projet, single-flight conservé) en tâche ponctuelle avec
`tick_id` marqué `manuel`, sans toucher à la chronologie de `boucle_scanner` (dont
l'attente asyncio continue son cours — aucun décalage de l'échéance périodique,
REC-021). Concurrent-périodique-safe par les verrous existants. Résultat historisé
dans `logs/scans.jsonl` (alimente aussi la sonde « scanner »).

**Vérification des processus** (D22) : expose l'inspection `ps` déjà robuste (D63 :
inspection impossible ≠ groupe absent) avec identité pid/pgid/lstart par run ouvert.

### 6.7 Idempotence et concurrence des commandes UI (transverse, D07/§14.2)

Chaque mutation E11 porte un jeton d'idempotence : réutilisation des identifiants
existants quand ils existent (`decision_id` D58, `intent_id`, `gate_id` D52) ; sinon
`commande_id` uuid généré à l'ouverture du formulaire de confirmation et rejoué tel quel.
Le serveur déduplicate par identifiant (rejeu → même accusé, second effet nul). Courses
couvertes par : revalidation d'état sous verrou au moment de la consommation (patterns
D55/D57), single-flight scanner, verrous projet pour tout mouvement. Tests de course
obligatoires par lot (matrice recette : REC-008/009/023/024).

## 7. Conception par lot (résumé opérationnel)

### E11-F08 — Console de configuration (ordre 1)

- `config.py` : sections `interface`, `conservation`, `diagnostic`, `qualite` (§5.4),
  validateurs de bornes, messages d'erreur explicites (doctrine D7).
- `pilote/configuration.py` : lecture/écriture stricte sous verrou (réutilise
  `_verrou_configuration`/`_ecrire_configuration`/`_consigner_configuration`), détection
  ordinaire-vs-sensible (liste figée : socle qualité, politiques d'échec, conservation,
  diagnostic/réconciliation → D29), application immédiate (relecture à la consumption,
  patterns D20/D56 existants).
- Web : `GET/POST /usine/configuration` + historique ; dialogues de confirmation
  sensibles (valeur actuelle, nouvelle, conséquences, risques) ; la route legacy
  `/usine/reglage-intervalle` devient un alias vers la console (compatibilité).
- Tests : rejet atomique clé invalide/inconnue (REC-025), sensibilité confirmée
  (REC-026), retour arrière = nouvelle entrée (REC-027), snapshot de run inchangé
  pendant modification, historique corrompu signaled sans fausse valeur.
- Dépend : arbitrages ARB-01/02/07 (valeurs provisoires annotées si non tranchés).

### E11-F05 — Référentiel qualité strict (ordre 2)

- `configuration/qualite-commune.yaml` + schéma strict + empreinte ; `pilote/qualite.py`
  (fusion, interdictions, instancié immuable, évaluation, rattachement preuves) ;
  extension `ContexteValidation` → instantané (rétrocompatible : champ optionnel ajouté,
  migration douce au run suivant) ; `validate_step` applique la porte §9.5 et les
  politiques préclassées (correction_test via graphe effectif existant).
- UI : affichage des contrôles applicables/verdicts par étape (écran projet existant,
  onglet Activité en F02), édition des ajouts projet (formulaire administration).
- Tests : REC-013/014/015/016 + scénarios du lot (course validation/config, cinq états,
  trois politiques d'échec).
- Dépend : ARB-03 (inventaire socle initial), ARB-04 (formats preuve/applicabilité).

### E11-F04 — Observabilité des exécutions (ordre 3)

- `executors/goose.py` : persistance des captures dans
  `.orchestrator/logs/executions/<run-id>.{sortie,erreurs}.log` (atomique, confinée,
  symlink refusé) au lieu des mkstemp éphémères ; le tail stderr du motif reste.
- `pilote/executions.py` (ou fonctions de `lecture.py`) : assemblage fiche = runs JSON +
  événements journal (démarrage/fin/contexte D50/verdicts D51) + références livrables +
  synthèse (début, fin, étapes significatives, transitions, avertissements, erreurs,
  contrôles, décisions) + accès logs bruts paginés (lecture seule, filtres niveau si
  format le permet, masquage des contenus sensibles selon règles à figer).
- Purge (D12) : purge paresseuse planifiée (à chaque démarrage puis au plus 1×/heure
  à la lecture) selon `conservation.jours_conservation_logs`【ARB-02】 ; la purge ne touche
  jamais journal métier, runs JSON, snapshots ni preuves ; fiche survivante avec mention
  « détail technique expurgé » (REC-012).
- Tests : REC-011/012 + runs réussis/échoués/interrompus/bloqués/sans fin, hash divergent,
  logs volumineux/corrompus (signalés sans fausse synthèse).

### E11-F06 — Catalogue Recipes (ordre 4)

- `pilote/catalogue.py` : inventaire du stock (bundles/libellés/versions, recipe.yaml,
  sub_recipes, Empreintes), statuts dérivés du flux `_publications.jsonl`, rapport de
  contrôles, rattachement des utilisations connues (journal + runs).
- Routes/formulaires §5.2 ; réutilisation de `publier_recipe` et des oracles ;
  filtrage `indisponible` au point de sélection (lancement) sans toucher aux runs pins.
- Tests : REC-017/018/019 + candidate invalide/hash divergent/subrecipe absente,
  republication identique refusée, indisponibilité pendant run actif, stock corrompu.

### E11-F07 — Diagnostic et réconciliation (ordre 5)

- `pilote/sante.py`, `pilote/diagnostic.py`, `pilote/scan_manuel.py` (§6.2/§6.6) ;
  instrumentation de `boucle_scanner` (historisation tick dans `scans.jsonl` — léger
  hook d'écriture best-effort, sans changement de cadence) ; UI santé + actions +
  historique complet (D25).
- Tests : REC-020/021/022/023/024 + Temporal/Goose/scanner/fs UP/DOWN, scan parallèle
  au tick, crash avant/après approbation, idempotence, PID réutilisé (D63).

### E11-F03 — Actions opérationnelles et alertes (ordre 6)

- Dialogues de confirmation détaillés autour des routes existantes (approbation/refus
  D52/D58, reprise D55, annulation D59, arrêt D53) + jetons d'idempotence §6.7 ;
  `pilote/alertes.py` (§6.3) branché sur constats/événements/sondes ; pages Alertes
  (actives + historique, filtres locaux) ; badges globaux.
- Tests : REC-006/007/008/009/010 + porte fermée, signal périmé, décision déjà reçue,
  Temporal down, double clic, dédup/résolution d'alertes.

### E11-F02 — Détail projet (ordre 7)

- Coque projet + quatre onglets (Workflow, Fonctionnalités, Activité, Alertes), en-tête
  persistant ; pagination/filtres locaux ; erreurs de source visibles par onglet (jamais
  de liste vide trompeuse) ; chronologie d'activité dérivée du journal (transitions,
  exécutions, décisions, constats).
- Tests : REC-004/005 + navigation, projet vide, historique volumineux, événement illisible.

### E11-F01 — Tableau de bord global (ordre 8)

- `pilote/lecture.py` : cartes projet complètes (nom/description courtes issues du
  manifeste, état global calculé par règles explicites【taxonomie à confirmer】, total,
  compteurs ×12 positions, **barre de distribution des neuf étapes opérationnelles**
  (backlog…delivery ; blocked/completed/cancelled séparés — D03), fonctionnalité/étape
  en cours, alertes récentes + nombre actives, dernière activité métier, fraîcheur/santé
  des sources, indicateur global en-tête).
- Collisions d'identité et lectures partielles signalées, jamais comptées arbitrairement.
- Tests : REC-001/002/003 + projet vide/plein/bloqué, fs inaccessible, manifeste invalide,
  collision, actualisation réussie puis échec (instantané marqué périmé).

> **Arbitrage propriétaire du 2026-12-29 — taxonomie de l'« état global » : option B
> retenue.** Trois niveaux clos, règle explicite et explicable par des faits énumérés :
> « Attention requise » (alerte critique active OU source en échec — données
> indisponibles ou périmées comprises), « Surveillance » (fonctionnalité bloquée OU
> alerte d'avertissement active), « Actif » (sinon). Entre projets, le pire niveau
> gagne ; les erreurs de registre (racine manquante D44) comptent en « Attention
> requise ». Couche d'affichage pure — rien n'est stocké (CA-6). Implémenté dans
> ``pilote/lecture.py`` (``EtatGlobal``, ``etat_global``, ``etat_global_usine``) ; la
> mention【taxonomie à confirmer】ci-dessus reste la trace de la question ouverte
> avant arbitrage.

## 8. Feuille d'arbitrage (cahier §17) — **ADOPTÉE EN TOTALITÉ le 2026-12-28** (ADR-065…ADR-076)

Légende : **Rec.** = recommandation de cette étude ; chaque point reste à valider par
le propriétaire. Toutes les valeurs proposées sont des configurations bornées et
modifiables (F08) — réversibilité élevée sauf indication.

| # | Question | Options | Rec. | Impact si non tranché | Réversibilité |
|---|---|---|---|---|---|
| ARB-01 | Intervalle d'actualisation UI : valeur initiale + bornes | 5/10/30 s ; bornes basses 2–5 s, hautes 120–600 s | **10 s, bornes [2..300]** (polling HTMX léger, pages légères) | F01/F02 non livrables en l'état | Très forte (config) |
| ARB-02 | Conservation logs techniques : durée, taille, archivage vs purge, fréquence | purge seule / archive zip / hybride ; quotidien vs paresseux | **purge seule, 30 j défaut, paresseuse (démarrage + ≤1×/h)**, pas de plafond taille en Phase 1 (volume mono-poste) | F04 incomplète ; risque disque | Forte (config + code localisé) |
| ARB-03 | Inventaire initial du socle qualité commun | minimun existant+hash / étendu par langage | **minimal : `livrable_present`, `exigences_gelees_lisibles`, `empreinte_recipe_verifiee`** — l'enrichissement métier appartient au propriétaire (doctrine D51) | F05 livre un cadre vide de contenu métier | Forte (fichier versionné) |
| ARB-04 | Formats de preuve + définition `not_applicable` | preuve = dict faits observés (existant) vs artefact fichier | **preuve = faits observés sérialisés (pattern `VerdictCritere.preuve`) ; `not_applicable` autorisé seulement si le contrôle le déclare + justification obligatoire** | Ambiguïtés de recette | Moyenne (schémas) |
| ARB-05 | Taxonomie/dédup/groupement des alertes | dérivation stricte constats / extended events / seuils temps | **dérivation+couches decrites §6.3 ; clé = catégorie+sujet+motif normalisé ; fenêtre regroupement 1 h** ; table gravités figée en revue | F03 non implémentable tel quel | Forte (tables de correspondance) |
| ARB-06 | Statuts du cycle candidate Recipe + dépôt | 5 statuts vs 7 ; formulaire navigateur oui/non | **clos : deposee/controles_{reussis,echoues}/validee/refusee/publiee/indisponible(+remise) ; OUI formulaire multipart (comble la limite D47)** | F06 bloquée | Moyenne (flux append-only) |
| ARB-07 | Sources/commandes des contrôles de santé | voir §6.2 | **celles du tableau §6.2 (sondes courtes, cache TTL ~5 s)** | F07 sans contrat | Forte |
| ARB-08 | Matrice incohérences ↔ corrections propostas | cf. §6.6 | **matrice initiale §6.6 (6 cas, dont 2 « investigation seule »)** ; extensible par ADR | F07 partielle | Forte |
| ARB-09 | Schémas/emplacements des nouveaux événements | flux séparés (§5.3) vs catégories §12 étendues | **flux séparés E11 — categories §12 restent closes (D31)** | Conflictualité doctrinale | Forte |
| ARB-10 | Pagination/volumétrie | 25/50/100 par page ; logs : derniers N Ko + navigation | **50/page ; logs : 200 dernières lignes + ranges** | UX volumes | Forte |
| ARB-11 | Stratégie de fraîcheur sans BD | calcul à la demande / cache mtime / hybrid | **calcul à la demande + cache mémoire court clé-mtime (reconstructible)** ; pas d'instantané atomique prétendu | Perf acceptable mono-poste | Forte |
| ARB-12 | Accessibilité/navigateurs | evergreen seuls / AA strict | **evergreens (Chrome/Firefox/Safari/Edge modernes), HTML sémantique, contrastes du thème existant, navigation clavier des formulaires/dialogues** | Dette a11y | Forte |

Points **non** arbitrés à ne surtout pas inventer (rappel README) : valeurs ARB-01/02,
inventaire ARB-03, taxonomie ARB-05, statuts ARB-06, contrats ARB-07/08, schémas ARB-09.

## 9. Itinéraire de développement et portes

Conforme au `plan_developpement_E11.md` ; granularité « tâches » à détailler par lot
après validation de la conception (les lots ne sont pas atomiques).

| Séquence | Contenu | Livrables types | Portes |
|---|---|---|---|
| 0 | Présentation/validité de ce document + arbitrages §8 | ADRs E11 (un par arbitrage acté) + mise à jour DECISIONS | **Porte cadrage + conception** |
| 1 | F08 Configuration (sections, console, historique, sensibilité) | code+tests+README/config exemples | Porte lot |
| 2 | F05 Référentiel qualité (socle, fusion, instantané, porte, politiques) | idem + `qualite-commune.yaml` initial | Porte lot |
| 3 | F04 Observabilité (persistance captures, fiche, synthèse, logs, purge) | idem | Porte lot |
| 4 | F06 Catalogue Recipes (liste/fiches, publication formulée, statuts, indispo.) | idem | Porte lot |
| 5 | F07 Diagnostic/réconciliation (sondes, scan manuel, protocole corrections, historique) | idem | Porte lot |
| 6 | F03 Actions+alertes (confirmations, idempotence, cycle alertes, pages) | idem | Porte lot |
| 7 | F02 Détail projet (coque, 4 onglets, pagination, erreurs visibles) | idem | Porte lot |
| 8 | F01 Dashboard global (cartes complètes, barre, santé, fraîcheur) | idem | Porte lot |
| 9 | Intégration : recette E10 complète + E11 (matrice REC-001…030), archives, rollout | rapports de recette, empreinte livraison | **Portes intégration + livraison** |

Estimation indicative (hors arbitrages) : F08 ≈ S ; F05 ≈ L ; F04 ≈ M-L ; F06 ≈ M ;
F07 ≈ L ; F03 ≈ M-L ; F02 ≈ M ; F01 ≈ M. Chaque lot inclut tests Tier 1 (défaut),
scénarios de course/idempotence, et mis à jour documentaire (CHANGELOG, DECISIONS,
ADR si choix architectural).

Adossement dogfood optionnel après la séquence 1 : créer le projet interne « E11 »
dans le registre et y déposer les huit gabarits `06_dossiers_fonctionnalites_a_creer/`
transformés en vraies fonctionnalités (description + critères validés) — uniquement
si le propriétaire le mandate (le README du dossier l'encadre ainsi).

## 10. Stratégie de tests et de recette

1. **Tier 1 par défaut** : aucune dépendance Temporal/Goose de production ; doubles
   déterministes (exécuteur factice, faux lanceur, inspection `ps` injectée — patterns
   existants)； horloge injectable pour fraîcheur/purge/dédup.
2. **Marqueur `temporal`** : intégrations réelles (queries portes/workflows, signaux,
   arrêts D53) — saut propre si serveur injoignable (mécanisme existant).
3. **Scénarios imposés par lot** (tirés des specs §6 et de la matrice REC) : courses
   (double clic, signal périmé, changement de référentiel pendant run, scan manuel ||
   tick périodique, crash avant/après approbation), pannes de sources (fs, Temporal,
   stock recipes, journal corrompu), volumétrie (pagination, gros logs).
4. **Non-régression** : suite E10 (975 tests) verte à chaque lot ; invariants §2.3
   protégés par tests dédiés (ex. « aucune catégorie §12 nouvelle », « socle non
   affaiblissant », « purge sans toucher au métier », « scan manuel sans décalage »).
5. **Preuves de recette** : chaque ligne REC-xxx associée à un test automatisé ou une
   preuve manuelle reproductible (règle du référentiel recettes E11) ; rapport par lot.

## 11. Risques majeurs et mitigations

| Risque | Mitigation |
|---|---|
| Agrégation multi-sources sans transaction | fraîcheur par source exposée (§6.1) ; pas de promesse d'instantané atomique (risque déclaré cadrage §15) |
| Temporal indisponible | actions désactivées/refusées côté serveur ; vues dégradées explicites ; réconciliation commandes D58 reprend les livraisons |
| Volume/payload des logs | pagination streaming, plafonds mémoire (§ARB-10), purge D12 |
| Réconciliation dangereuse | protocole 7 temps §6.6 ; revalidation ; primitives E10 ; « investigation seule » par défaut sur cas douteux |
| Référentiel trop générique/inventé | socle minimal ARB-03 ; enrichment = propriétaire ; interdiction d'affaiblissement testée |
| Dérive de périmètre (search/export/auth) | liste d'exclusions §2.2 opposable ; tests REC-028/029 de périmètre |
| Race UI↔workflow↔filesystem | revalidation serveur systématique + jetons d'idempotence + verrous existants ; tests de course obligatoires |
| Persistance logs Goose = croissance disque | purge bornée ARB-02 + monitoring taille dans diagnostic (phase ultérieure si besoin) |

## 12. Non-régression protégée (rappel contractuel)

Toute implémentation E11 doit laisser intacts : catégories §12 closes ; contrat
`feature.yaml` (4 clés) ; graphe/transitions E10 et invariants D48/D49 ; protocole
commandes D52/D58 ; épinglage D50 ; réconciliation orphelins D54/D63 ; création
D62 ; collisions D60 ; réparation différée D61 ; stop effectif D53 ; annulation fin
Recipe D59 ; démarrage défensif D64/D57 ; écoute locale sans auth (ADR-005) ; zéro CDN
(ADR-003) ; config stricte (ADR-007) ; recipes write-once (ADR-029/046).

---

*Fin du document — §8 adopté en totalité le 2026-12-28 ; développement engagé selon §9.*