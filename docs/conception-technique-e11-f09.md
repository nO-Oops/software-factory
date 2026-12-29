# Software Factory V2 — E11-F09 « Memory Models par projet »

## Conception technique — ADOPTÉE (propriétaire, 2026-12-29)

**Date :** 29 décembre 2026
**Statut :** ADOPTÉ — feuille §9 adoptée en bloc par le propriétaire le 2026-12-29 (« mettre en place tes recommandations »), ARB-F09-10 arbitré le même jour. L'implémentation reste conditionnée à l'achèvement du spike comparatif obligatoire (E11-D45) pour tout ce qui engage la technologie modèle ; le lot 9.1 « socle registre » (zéro technologie modèle) démarre dès cette adoption.
**Références :** cadrage fonctionnel E11 §18 (v0.1 amendé / v0.2), spécification `E11-F09_memory-models-par-projet.md`, registre des décisions E11-D34…E11-D45, contraintes d'intégration F09, plan de développement E11.
**Convention de numérotation :** les décisions E11 sont citées avec le préfixe « E11-Dxx » pour éviter toute homonymie avec le registre E10 (D01–D62) — arbitrage propriétaire du 2026-12-29 (Q2). Exemple : E11-D45 (spike obligatoire) ≠ D45 E10 (regroupement `states/`, ADR-045).
**Décision matériel (propriétaire, 2026-12-29) :** GPU local comme axe principal, avec possibilité de paramétrer des modèles distants — ARB-F09-10 est arbitré ; cf. §4.12, §5.4, §5.9.

---

## 1. Objet et périmètre

Fournir à chaque projet géré deux **Memory Models** indépendants — *Conception* et *Développement* — constitués de connaissances spécialisées dérivées, vérifiables et traçables vers les sources de vérité. Les modèles exécutifs du projet interrogent ces mémoires selon le type de tâche ; un service de réconciliation les compare en lecture seule.

Ce document fixe : l'architecture cible, les réponses proposées aux quinze points à arbitrer du cadrage §18.11, le protocole détaillé du spike comparatif imposé par E11-D45, l'aperçu des lots d'implémentation post-spike, la proposition de critères de recette (REC-031…REC-042) et la feuille d'arbitrage (§9) soumise au propriétaire.

**Hors périmètre confirmé** (spec F09) : mémoire commune inter-projets, mémoire globale partagée entre rôles, modification automatique des spécifications à partir du code, modification automatique du code à partir de la réconciliation, publication automatique d'une candidate, injection de changements dans un corpus figé, assimilation présumée de Memory as a Model à un simple RAG.

## 2. Principes actés

Les douze décisions E11-D34…E11-D45 du registre (toutes « Validée ») sont reprises telles quelles. S'y ajoutent deux arbitrages supplémentaires du propriétaire (2026-12-29) :

| # | Arbitrage | Portée |
|---|---|---|
| Q2 | Préfixe « E11-Dxx » pour toute citation de décision F09 | Documentation, code, journaux |
| Q3 | Artefacts de modèles stockés **hors dépôt git**, concept validé | Stratégie de stockage (§4.4, §3.2) |

Principes transverses hérités et appliqués sans exception : filesystem source de vérité métier (aucune base de données — réaffirmé par E11-F09 et les contraintes d'intégration), intégrité §11 (liens symboliques refusés, anomalies affichées jamais corrigées en silence, fraîcheur honnête), écritures atomiques mkstemp+fsync+os.replace, sérialisation canonique des flux JSONL (esprit ADR-073), français intégral, zéro JavaScript pour toute surface web ultérieure, tests Tier 1 hermétiques.

## 3. Architecture cible

### 3.1 Composants

```
┌───────────────────────────── Projet ─────────────────────────────┐
│  states/ · project.yaml · .orchestrator/                         │
│        └── memoires/epingles.jsonl   ← épinglage des exécutions   │
└──────────────────────────────────────────────────────────────────┘
                    ▲ injection (références immuables)
┌──────────────── Service Mémoires (nouveau, hors dépôt) ──────────┐
│  Registre            Pipeline conceptions   Pipeline développements│
│  (versions actives,                                        │      │
│   historiques)          ├── collecteurs corpus              │      │
│       ▲                 ├── instantané immuable + empreintes│      │
│       │ publication     ├── constructeur (technologie       │      │
│  atomique               │    choisie par le spike)          │      │
│       │                 ├── évaluation automatisée          │      │
│  Porte humaine          │   (jeu de questions de référence) │      │
│  (approbation/refus,    └── candidate → dossier figé        ▼      │
│   motif, horodatage)                                          │   │
│       ▲                                                        │   │
│       └──────────────── présentation opérateur ◄───────────────┘   │
│                                                                    │
│  Réconciliation (lecture seule) ──► rapport d'écarts sourcé        │
└────────────────────────────────────────────────────────────────────┘
```

| Composant | Rôle | Écriture ? |
|---|---|---|
| Registre des mémoires | Versions actives et historiques par projet × type | Oui — publication uniquement |
| Pipelines de corpus (×2) | Collecte, qualification, instantané, empreintes, manifeste | Oui — dossiers candidats/snapshots |
| Constructeur (×2) | Construit la candidate mémoire (technologie post-spike) | Oui — dossier candidate |
| Évaluateur automatisé | Jeu de questions de référence, contrôles de cohérence | Oui — résultats d'évaluation |
| Porte humaine | Approbation ou refus explicite (motif, horodatage, identité) | Oui — acte de publication |
| Publication | Bascule atomique de la version active, conservation de la précédente | Oui — pointeur `actif.json` |
| Épinglage aux exécutions | Référence exacte (version + empreinte) consignée au démarrage | Oui — flux projet `epingles.jsonl` |
| Réconciliation | Compare les deux mémoires, produit des écarts sourcés | Rapport uniquement — **jamais** les mémoires ni les sources |

### 3.2 Emplacement de stockage (hors dépôt git — arbitrage Q3)

Nouvelle clé `storage.memories_root` dans `StorageSettings` (même pattern que `projects_root`/`recipes_root`, chemin relatif ancré sur la racine du dépôt) :

```
<memories_root>/
└── <slug-projet>/
    ├── conception/
    │   ├── actifs/v<N>/                  # versions publiées, immuables
    │   │   ├── modele/                   # artefacts (volume — hors git)
    │   │   ├── manifeste.json            # sources + empreintes SHA-256
    │   │   ├── evaluation.json           # résultats sur jeu de référence
    │   │   └── publication.json          # approbateur, horodatage, motif refus le cas échéant
    │   ├── actif.json                    # pointeur atomique {version, publie_le, …}
    │   ├── snapshots/<id>/               # instantanés immuables du corpus
    │   ├── candidats/<id>/               # candidates en cours (figées à leur snapshot)
    │   └── journal.jsonl                 # historique auditable (append-only)
    ├── developpement/                    # même structure, corpus distinct
    └── reconciliation/                   # rapports d'écarts (datés, immuables)
```

Aucun artefact volumineux n'entre dans le dépôt git. Les manifestes, journaux et pointeurs sont petits mais restent sous `memories_root` pour cohérence ; le projet ne connaît que des **références** (identifiant de version + empreinte), jamais les poids.

### 3.3 Épinglage des exécutions — flux dédiés, catégorie §12 intacte

La contrainte E11 (« aucune catégorie §12 nouvelle ») interdit d'étendre `events.jsonl`. L'épinglage suit le précédent des flux séparés ADR-073 (alertes, jetons) : `<projet>/.orchestrator/memoires/epingles.jsonl`, append-only, une ligne par exécution démarrée :

```json
{"horodatage":"…Z","run_id":"…","memoires":{"conception":{"version":"v3","empreinte":"sha256:…"},"developpement":{…}},"motif_absence":null}
```

Une mémoire indisponible au démarrage s'enregistre avec son motif franc (`motif_absence`) — jamais un épinglage silencieux absent (doctrine §11, E11-D44 analogie « signalement explicite »). Le contexte d'exécution remis au modèle porte ces références exactes ; une publication ultérieure ne les modifie pas (E11-D43).

### 3.4 Relation aux sources de vérité

La mémoire est une **représentation dérivée et vérifiable** : toute connaissance retournée doit être traçable vers un document ou artefact source (manifeste = preuve d'appartenance du corpus). Documents, code, tests et historiques demeurent autoritaires ; en cas de divergence mémoire/source, la source gagne et l'écart est signalé (jamais résilié silencieusement).

## 4. Points du cadrage §18.11 — options et recommandations

Chaque point reçoit une recommandation unique, soumise à l'arbitrage §9. Rien n'est engagé avant validation.

### 4.1 Format de corpus et de manifeste
Corpus normalisé : fichiers texte/Markdown copiés tels quels dans l'instantané (aucune transformation destructive), plus un `manifeste.json` canonique (tri de clés, `ensure_ascii=False`, séparateurs compacts — esprit ADR-073) listant chaque source : chemin relatif, taille, SHA-256, catégorie d'inclusion, horodatage d'instantané. Empreinte globale du corpus = SHA-256 concaténé des empreintes individuelles (stable, vérifiable pièce par pièce).

### 4.2 Règles d'inclusion/exclusion
Liste codée dans un fichier versionné du dépôt (`configuration/corpus-memoires.yaml`), jamais enfouie dans le code :
- **Conception** : `specifications/**`, `docs/adr/**`, `docs/conception-*.md` — exclut logs, temporaires, artefacts de build, versions documentaires anciennes (consultables dans l'historique documentaire pour analyses historiques explicites, §18.3) ;
- **Développement** : `src/**/*.py`, `tests/**/*.py`, `pyproject.toml`, documentation technique — exclut `.venv/`, `__pycache__/`, `*.pyc`, secrets (§4.10) ;
- Détection des collisions de chemins inter-corpus signalée (un fichier dans les deux corpus est licite mais tracé).

### 4.3 Identifiants de versions
`v<N>` monotone croissant par projet × type de mémoire (N jamais réattribué), doublé de l'empreinte de contenu `sha256:<16 hex>` du corpus+modèle. La version publiée est immuable ; toute correction produit `v<N+1>`. Pas d'horodatage dans l'identifiant (l'horodatage vit dans `publication.json`).

### 4.4 Stratégie de stockage des modèles
`storage.memories_root` hors dépôt (Q3). Volume borné par la rétention §4.8 et la limite de taille §4.11. Intégrité : chaque artefact est revérifié à la lecture par empreinte du manifeste (écho de la vérification SHA-256 des bundles Recipes, D29/E10) ; altération détectée = signal franc, quarantaine du dossier, jamais de réparation silencieuse.

### 4.5 Interfaces de consultation
Module Python `orchestrator/memoire/` exposant des fonctions de **lecture seule** (résolution version→chemin, vérification d'appartenance projet, chargement du manifeste). La forme exacte de l'interrogation des poids (API locale, processus dédié, injection de contexte) dépend de la technologie choisie par le spike — contrat gelé après mesures, pas avant. Le modèle exécutif reçoit des références immuables, jamais de chemins libres.

### 4.6 Authentification interne des appels
Pas d'authentification réseau dans le périmètre initial (processus locaux, doctrine E11 « pas d'auth »). Contrôle strict à la résolution : confinement du chemin sous `memories_root/<slug>/` + vérification que la version demandée appartient bien au projet appelant (E11-D36 : « ne jamais résoudre une mémoire à partir d'un identifiant non rattaché au projet courant »). Un jeton de capacité HMAC (projet, type, version) est envisageable plus tard si une frontière réseau apparaît — hors périmètre initial.

### 4.7 Mécanisme de publication atomique
Pointeur `actif.json` réécrit par mkstemp+fsync+`os.replace` sous `fcntl.flock` (pattern établi E10/E11). Séquence : candidate évaluée → présentation opérateur → approbation (acte humain horodaté) → copie/promotion du dossier candidate vers `actifs/v<N>/` (immuable) → mise à jour du pointeur → ligne de journal. Un crash en pleine séquence laisse l'ancienne version active (le pointeur ne bouge qu'en dernier) — rollback naturel, jamais de demi-publication visible.

### 4.8 Politique de conservation
Par défaut : **3 dernières versions publiées** conservées intégralement par mémoire (K configurable, ≥1) ; manifestes, évaluations, journaux et actes de publication conservés **indéfiniment** (petits volumes). Au-delà de K, les artefacts volumineux ne sont purgés que par **action humaine explicite** (jamais automatiquement — écho de la doctrine E11 « pas de réparation/purge automatique non sollicitée »). La version épinglée par une exécution vivante n'est jamais purgable (vérification au moment de la purge).

### 4.9 Taxonomie des évaluations
Six familles de métriques (détaillées §5.5) : fidélité, couverture, robustesse aux contradictions, traçabilité, abstention négative, latence/coût. Résultats par question en JSONL (question, réponse système, réponse dorée, verdict, justification, source citée). Juges déterministes privilégiés (correspondance exacte, recouvrement de citations, entailment vérifiable) ; un juge LLM n'est admis qu'au spike, explicitement documenté comme non déterministe, jamais comme mesure sola.

### 4.10 Traitement des secrets
Double filet : (1) denyliste du fichier de règles §4.2 (`*.pem`, `*.key`, `secrets*`, `.env*`, motifs de jetons) ; (2) **scanner préalable à l'instantané** (expressions régulières : clés AWS/GitHub/OpenAI…, mots de passe en clair, JWT) — toute détection **bloque la construction** de la candidate avec signal franc (chemin+ligne, jamais le secret lui-même rejoué dans les journaux). Les données personnelles non nécessaires sont exclues par la règle d'inclusion.

### 4.11 Limites de taille
Corpus texte : plafond par défaut **50 Mo par mémoire** (configurable, bornes 1…500 Mo) — dépassement = signal franc, candidate refusée à la construction. Artefacts de modèles : plafond fixé **après spike** selon la tranche matériel retenue (aucun chiffre inventé aujourd'hui).

### 4.12 Ressources de calcul
Tranches documentées au §5.4. **Décision du 2026-12-29 (ARB-F09-10 arbitré) :** GPU local comme axe principal, modèles distants en option paramétrable. Le spike exécute au moins la baseline T0 (faisable partout) puis les candidats paramétriques locaux joignables sur la plateforme du propriétaire — sonde de plateforme en étape 0 (§5.4).

### 4.13 Seuils de qualité
**Différés après mesures du spike** — principe honnête : aucun seuil absolu ne peut être fixé avant d'avoir mesuré le couple fidélité/coût réel. Le spike propose des critères relatifs (§5.7) ; les seuils absolus éventuels seront tranchés avec le propriétaire sur la base des chiffres.

### 4.14 Procédures de rollback
Le rollback n'efface jamais l'historique : il consiste à **republier** une version antérieure conservée (§4.8) par le circuit humain complet (évaluation rapide + approbation explicite), produisant une nouvelle version `v<M>` dont le manifeste référence la version antérieure réadoptée. L'append-only reste vrai ; la trace de décision explique le retour arrière.

### 4.15 Exigences de reproductibilité et de sécurité
Graines fixées et consignées, dépendances épinglées (verrouillage existant), version du pipeline de préparation enregistrée dans chaque `publication.json`, empreintes partout, aucune sortie réseau pendant la construction sauf tranche API explicitement arbitrée (§5.9), privilège minimum (écriture limitée à `memories_root` + flux d'épinglage projet).

## 5. Spike comparatif obligatoire (E11-D45) — protocole détaillé

### 5.1 Objet et non-objets
**Objet** : déterminer si une mémoire paramétrique spécialisée bat une baseline documentaire/RAG sur le corpus et les questions de ce dépôt, à quel coût, avec quelles garanties de traçabilité — avant de figer quoi que ce soit.
**Non-objets** : produire une mémoire utilisable en production ; optimiser au maximum ; choisir un fournisseur ; présumer un gain (aucun n'est admis d'avance).

### 5.2 Corpus représentatif — le dépôt lui-même (mesuré le 2026-12-29)
- **Corpus conception** : `specifications/` (dont corpus E10, E11 et `_Memo`) + `docs/` (ADR-001…076, conceptions techniques) ≈ **13 600 lignes Markdown (~1,6 Mo)** — genres hétérogènes réalistes : specs, décisions, contrats, procédures.
- **Corpus développement** : `src/` + `tests/` + `scripts/` ≈ **44 600 lignes Python (~2–3 Mo de source)**, plus `pyproject.toml`/config non secrète.
- Instantanés figés au commit courant (`a9cdcbb`), empreintés selon §4.1. Représentativité : c'est le corpus réel de l'outil, en français, avec une histoire d'évolution riche (ADR successives, amendements) — idéal pour tester contradictions et primauté de la source récente.

### 5.3 Jeu de questions de référence
**60 à 100 questions** à réponses dorées vérifiées, construites AVANT toute exécution de candidat (anti-biais), chacune avec : question, réponse dorée, sources attendues (fichier+section), catégorie. Répartition proposée :
- **Rappel factuel** (~30 %) : contrats, constantes, décisions (ex. « Quelle est la borne haute de `fenetre_regroupement_s` ? ») ;
- **Synthèse inter-documents** (~25 %) : règles réparties entre specs et ADR ;
- **Évolution/contradiction** (~20 %) : là où une décision recente_amende l'ancienne (ex. D46 E10 retire `recipes/` du projet — la mémoire doit primer la version récente et signaler l'obsolète) ;
- **Abstention négative** (~15 %) : sujets absents du corpus — bonne réponse = dire « je ne sais pas » / signaler l'absence, jamais halluciner ;
- **Traçabilité** (~10 %, transverse) : chaque réponse doit citer ses sources.
Le jeu est ébauché par le développeur puis **validé oracle par oracle par le propriétaire** (pas de correction de sa propre copie sans témoin : les réponses dorées sont figées et archivées avant expérimentation).

### 5.4 Candidats comparées (tranches matérielles)

| ID | Approche | Matériel requis | Coût indicatif | Notes |
|---|---|---|---|---|
| **T0** | Baseline documentaire/RAG : chunking + embeddings locaux + récupération + prompt à contexte long | CPU (ou GPU optionnel) | ~0 € (embeddings locaux) | Mesure le « simple RAG » que F09 refuse d'assimiler — barrière de référence |
| **T1** | Adaptation légère paramétrique : LoRA/QLoRA sur petit modèle ouvert (≤3–4 Md params) | GPU 8–12 Go ou CPU lent | Heures GPU | Faisabilité douteuse à cette échelle — c'est précisément ce que le spike mesure |
| **T2** | Fine-tuning LoRA standard, modèle ouvert 7–8 Md (licence à vérifier) | GPU 16–24 Go (local ou loué) | 5–30 € de location | **Candidat principal — GPU local acté (2026-12-29)** |
| **T2bis** | Continual pre-training court sur le corpus texte puis affinage QA | GPU 24 Go+ | Plus cher | Option si T2 insuffisant en couverture |
| **T3** | Modèle distant paramétrable (API d'inférence ou fine-tuning managé) | Aucun matériel local | Par jeton | Option configurable actée (2026-12-29) — opt-in explicite par endpoint, confidentialité §5.9 |

Le spike exécute T0 systématiquement, puis les candidats paramétriques locaux que la plateforme du propriétaire rend joignables. **Étape 0 du protocole — sonde de plateforme**, exécutée avant tout choix de framework : disponibilité CUDA, accélération Apple MPS/Metal, prise en charge MLX le cas échéant ; mémoire GPU mesurée et consignée au rapport. T2 est l'objectif principal ; T2bis n'est engagé que si la mémoire GPU le permet et que T2 s'avère insuffisant en couverture. Chaque candidat est construit par le même pipeline (mêmes instantanés, mêmes empreintes) — seule la technologie varie.

### 5.5 Métriques — définitions opérationnelles

| Métrique | Définition opérationnelle | Mesure |
|---|---|---|
| Fidélité | Proportion d'affirmations soutenues par la réponse dorée/corpus | Grille manuelle assistée + vérification automatique quand possible |
| Couverture | Proportion de questions correctement répondues (score > seuil de correction défini par catégorie) | Automatique sur réponses dorées |
| Contradictions | Score dédié aux questions d'évolution/primauté récente | Automatique (réponses discriminantes) |
| Traçabilité | Proportion de citations correctes (fichier+section attendus) | Automatique (comparaison de chemins) |
| Abstention négative | Proportion de « je ne sais pas » correctes sur questions hors corpus | Automatique |
| Latence | p50/p95 par interrogation (construction exclue) | Chronométrage du harnais |
| Coût construction | Heures-GPU ou €, temps mural, énergie si mesurable | Journal d'exécution |
| Coût inférence | € par millier de requêtes ou empreinte matérielle | Calcul/hardware |
| Reproductibilité | Variance entre répétitions à graine fixée (échantillon de 20 questions × 3 runs) | Harness |

### 5.6 Protocole expérimental
Harnais Python scripté et rejouable (dépendances épinglées, graines consignées) ; jeu de données versionné (questions + oracles archivés avant expérience) ; **réponses anonymisées** pendant l'évaluation (l'évaluateur ne sait pas quelle sortie vient de quel candidat tant que le scoring n'est pas fait) ; n=3 répétitions pour tout candidat stochastique ;chaque machine et chaque run consigné (environnement, versions, graines) ; résultats bruts en JSONL + rapport Markdown synthétique.

### 5.7 Critères de décision
Une approche paramétrique est **validée** si et seulement si, sur le score composé (fidélité, couverture, contradictions, traçabilité, abstention) :
1. gain **≥ 15 points absolus** sur la baseline T0 ;
2. latence p95 ≤ 2 × celle de T0 ;
3. coût de construction et d'inférence acceptables au regard du gain (jugé par le propriétaire sur chiffres réels).

**Issue que la gouvernance assume** : si aucune approche paramétrique ne satisfait ces critères, le spike conclut honnêtement à la réfutation de l'orientation « Memory as a Model » au profit d'une approche documentaire améliorée — cette conclusion est alors soumise au propriétaire pour révision de la prémisse de F09 (le cadrage interdit de *présumer* l'équivalence RAG, pas de mesurer puis de conclure). Aucun attachement à une approche ne prime sur la mesure.

### 5.8 Livrables et planning estimatif

| Livrable | Effort estimé (agent) | Dépendance |
|---|---|---|
| Corpus instantanés + manifestes (2 types) | 0,5 j | Validation §9 |
| Jeu de questions + oracles (60–100) | 1–1,5 j | **Validation oracles propriétaire** |
| Harness + baseline T0 | 1–2 j | Matériel CPU suffisant |
| Candidats T1/T2 (selon tranche) | 2–5 j + temps machine | **Décision matériel/API (§9)** |
| Scoring + rapport comparatif + recommandation | 1 j | Tous les runs |

Total agent : ~6–10 jours travaillés ; durée calendaire dominée par l'accès matériel et la validation du jeu d'oracles.

### 5.9 Contraintes : confidentialité, API externes, coûts
- **Modèles distants — option paramétrable actée par le propriétaire (2026-12-29).** L'architecture prévoit la configuration de points d'inférence distants ; chaque endpoint distant n'est utilisé que par **opt-in explicite dans la configuration**, avec conscience du transfert du corpus et des invocations vers ce service. Le défaut reste le local (GPU + poids ouverts) ; aucun appel distant n'est émis sans activation nominative.
- Aucun achat/cloud n'est engagé sans accord préalable du propriétaire (budget chiffré présenté avant run).
- Les licences de modèles ouverts sont vérifiées et consignées (compatibilité d'usage commercial/modification).

## 6. Lots d'implémentation après spike (aperçu — sous réserve de la décision du spike)

Découpage proposé, chaque lot avec tests Tier 1 hermétiques (aucun entraînement réel en CI ; constructeurs injectables comme les coutures `sonde_temporal=`/`validateur=` d'E11) :

| Lot | Contenu | Recette |
|---|---|---|
| **9.1 Socle registre** | `storage.memories_root`, registre, instantanés immuables, manifestes/empreintes, scanners secrets, journal.jsonl — **sans modèle** (corpus purs) | REC-032/033/034/040 |
| **9.2 Pipelines & constructeur** | Intégration de la technologie choisie au spike, construction candidate, évaluation automatisée | REC-033/035 |
| **9.3 Porte humaine & publication** | Présentation opérateur, approbation/refus motivé, publication atomique, rétention, rollback republié | REC-035/036/041 |
| **9.4 Épinglage & injection** | Flux `epingles.jsonl`, injection au démarrage d'exécution, déclaration Recipe des types requis, contrôle d'appartenance | REC-031/037 |
| **9.5 Réconciliation** | Service lecture seule, rapport d'écarts sourcé, surfacing UI éventuel (écran dédié, zéro JS) | REC-038/039 |

L'impact sur le contrat Recipe (champ déclaratif des mémoires requises) touche le territoire E10/F06 (catalogue, validation des bundles) — il sera soumis à arbitrage spécifique au lot 9.4, jamais introduit en douce.

## 7. Proposition de critères de recette (matrice à compléter post-validation)

| REC | Critère | Source |
|---|---|---|
| REC-031 | Deux mémoires indépendantes par projet ; accès inter-projets refusé **et testé** | Spec/cahier 18.10, E11-D34/D36 |
| REC-032 | Corpus conception et développement séparés, inspectables, versionnés indépendamment | 18.10 |
| REC-033 | Toute candidate liée à un instantané immuable + manifeste/empreintes des sources | E11-D41 |
| REC-034 | Changement postérieur à l'instantané sans effet sur la candidate en cours | E11-D42 |
| REC-035 | Évaluation automatisée + approbation humaine obligatoires avant publication | E11-D40 |
| REC-036 | Refus ou échec d'évaluation laisse la mémoire active inchangée | 18.5/18.10 |
| REC-037 | Exécutions épinglant les versions exactes au démarrage, sans bascule à chaud | E11-D43 |
| REC-038 | Résultats de tests contextualisés (commit/config/environnement/date), jamais présentés comme actuels sans correspondance | 18.4/18.10 |
| REC-039 | Réconciliation en lecture seule produisant des écarts traçables, modifiant rien | E11-D44 |
| REC-040 | Indisponibilités/obsolescences explicitement signalées, jamais converties en vide ou état sain | 18.10, §11 |
| REC-041 | Historique auditable des reconstructions, évaluations et validations | Spec F09 |
| REC-042 | Spike comparatif mené et mesuré avant tout engagement de contrat | E11-D45 |

## 8. Compléments de glossaire (proposition)

- **Memory Model** : composant de connaissance spécialisé, dérivé d'un corpus projet, interrogeable par les modèles exécutifs — ne remplace jamais les sources de vérité.
- **Corpus (conception/développement)** : ensemble figé des sources d'où dérive une mémoire, selon les règles d'inclusion/exclusion versionnées.
- **Instantané immuable** : copie datée et empreintée du corpus à un instant donné ; toute candidate y est strictement liée.
- **Manifeste** : document canonique listant les sources d'un instantané avec tailles et empreintes SHA-256.
- **Candidate** : mémoire en construction, liée à son instantané ; recevable ou refusée, jamais mutée en cours.
- **Publication** : acte humain + technique rendant une candidate version active, atomique et tracé.
- **Épinglage** : consignation au démarrage d'exécution des versions exactes de mémoires utilisées, figées pour la durée de l'exécution.
- **Réconciliation** : comparaison en lecture seule des deux mémoires produisant un rapport d'écarts sourcé.
- **Jeu de questions de référence** : banque de questions — énoncé, réponse dorée vérifiée et sources attendues — servant à l'évaluation comparable des candidats.
- **Baseline RAG** : approche documentaire de référence (retrieval + prompt long) contre laquelle toute approche paramétrique est mesurée.

## 9. Feuille d'arbitrage — ADOPTÉE EN BLOC (propriétaire, 2026-12-29)

Miroir de la feuille §8 d'E11 : adoptée en bloc sur les recommandations du développeur ; ARB-F09-10 avait été arbitré séparément le même jour à partir de la réponse matériel du propriétaire (GPU local principal, modèles distants paramétrables).

| # | Question | Recommandation |
|---|---|---|
| ARB-F09-01 | Emplacement `memories_root` | Clé `storage.memories_root`, défaut `../software-factory-memoires` (à côté du dépôt, hors git), ancrage comme `projects_root` |
| ARB-F09-02 | Identifiants de versions | `v<N>` monotone + empreinte `sha256:<16>` ; immuabilité post-publication |
| ARB-F09-03 | Où consigner l'épinglage | Flux projet `.orchestrator/memoires/epingles.jsonl` (précédent ADR-073) — aucune catégorie §12 touchée |
| ARB-F09-04 | Authentification interne | Confinement + vérification d'appartenance à la résolution ; pas d'auth réseau initiale ; HMAC capacity ultérieur si frontière réseau |
| ARB-F09-05 | Publication atomique | Pointeur `actif.json` mkstemp+fsync+os.replace sous flock ; promotion dossier en dernier |
| ARB-F09-06 | Rétention | 3 dernières versions publiées (K configurable ≥1) ; méta-données indéfiniment ; purge des artefacts anciens = action humaine explicite ; version épinglée vivante non purgable |
| ARB-F09-07 | Taxonomie d'évaluation | Six familles §5.5 ; juges déterministes privilégiés ; juge LLM limité au spike, documenté |
| ARB-F09-08 | Secrets | Denylist + scanner pré-instantané bloquant ; détection = signal franc sans reproduction du secret |
| ARB-F09-09 | Limites de taille | Corpus 50 Mo/mémoire défaut (bornes 1…500) ; artefacts modèles plafonnés post-spike |
| ARB-F09-10 | Tranche matériel du spike | **Arbitré (propriétaire, 2026-12-29) : GPU local comme axe principal + modèles distants paramétrables en option configurable.** Implications : T2 candidat principal, T3 en opt-in explicite (§5.9), sonde de plateforme en étape 0 (§5.4) |
| ARB-F09-11 | Seuils de qualité | Différés après mesures (critères relatifs §5.7 d'abord) |
| ARB-F09-12 | Rollback | Nouvelle publication, par circuit humain complet, d'une version antérieure conservée — historique jamais réécrit |
| ARB-F09-13 | Reproductibilité/sécurité | Graines et dépendances épinglées, versions de pipeline consignées, pas de réseau sortant sauf T3 arbitrée, écriture confinée |
| ARB-F09-14 | Déclaration Recipe des mémoires requises | Champ déclaratif proposé — impact contrat E10/F06 soumis à arbitrage spécifique au lot 9.4 |
| ARB-F09-15 | Jeu d'oracles du spike | Ébauché par le développeur, validé oracle par oracle par le propriétaire avant toute exécution |

---

*Document proposé puis adopté le 29 décembre 2026. L'ordre imposé par E11-D45 et le plan de développement est respecté : conception validée → lot 9.1 (socle registre, sans technologie modèle) et draft du jeu d'oracles du spike → validation oracle par oracle → mesures → décision du propriétaire → lots 9.2…9.5.*
