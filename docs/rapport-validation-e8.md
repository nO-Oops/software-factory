# Rapport de validation E8 — Hardening et fiabilisation de la Software Factory V1

- **Date** : 19 décembre 2026
- **Établi par** : assistant goose (AAIF), sous la supervision d'Arnaud Neuille
- **Référence mission** : `specifications/02-Hardening_et_fiabilisation_de_Software_Factory_V1.md`
- **Base de départ** : commit `0c4ddc0` (« Software Factory V1 complète, jalons E0 à E7 », 173 tests verts)
- **Livrée** : commits `83276fd` (E8) puis `5876163` (portabilité nom ADR-007), branche `main`
- **Révision 2** : 20 décembre 2026 — régénération après livraison : intégration du commit `85c3a10` (clés YAML inconnues refusées, doctrine D7), assainissement des chemins personnels, chiffres actualisés (236 tests), nouvelle archive `software-factory-v1-e8-r2.zip` produite sans toucher l'archive source (étape 5, §7 de la mission)
- **Révision 3** : 21 décembre 2026 — régénération de l'archive (`software-factory-v1-e8-r3.zip`) après la révision 0.20 du cadrage V2 (décision D35, clarifications éditoriales) ; code, tests et configuration strictement inchangés depuis `85c3a10` ; suite toujours 236/236 — preuve de reproductibilité de la révision 2 transférable

---

## A. Résumé

Le chantier E8 a renforcé l'implémentation existante **sans aucun changement
architectural** : Python/FastAPI/Pydantic/YAML/Jinja2-HTMX, filesystem
source de vérité, monolithe modulaire, séparation api/services/repository —
tout est conservé. Les décisions D1 à D10 restent valables ; aucune n'a été
modifiée (arbitrage utilisateur : pas de nouvel ADR, documentation ici et au
README).

Résultats :

- **8 sujets traités** (E8.1 à E8.8), dont une faille découverte et fermée en
  cours de route (`rename(2)`/`os.replace` remplaçait un manifeste lié au lieu
  de le refuser) ;
- **tests : 173 → 233** (+60 nouveaux, 0 échec), puis **236** en révision 2
  (+3 cas de non-régression, commit `85c3a10`) ;
- **outils qualité** : ruff et mypy propres sur `src`, `tests` et `scripts` ;
- **validation réelle effectuée** : démarrage uvicorn sur serveur isolé,
  parcours fonctionnel en 10 étapes **25/25**, `e2e_demo.sh` **12/12**, sonde
  de concurrence **30/30** ;
- **reproductibilité prouvée** : archive livrée extraite, venv frais,
  installation, puis pytest/ruff/mypy rejoués depuis la copie extraite —
  résultats identiques ;
- **livraison propre** : archives dans `software-factory/dist/` (ignoré par
  git) — source `software-factory-v1-e8.zip` intacte, régénérée
  successivement en `software-factory-v1-e8-r2.zip` (révision 2) puis
  `software-factory-v1-e8-r3.zip` (révision 3), chemins machine assainis,
  parasites absents.

## B. Corrections réalisées

### E8.1 — Confinement du filesystem contre liens symboliques et sorties de racine

- **Problème** : les sondes diagnostiques P3/P4/P5 démontraient qu'un lien
  symbolique posé sur `project.yaml`, `.orchestrator/`, `history/`,
  `events.jsonl` ou `<id>.lock` pouvait rediriger lectures/écritures hors de
  la racine ; de plus `os.replace` (rename(2)) **remplace** une entrée lie
  existante au lieu de la refuser, effaçant silencieusement la falsification.
- **Fichiers** : `src/orchestrator/filesystem/project_repository.py`
  (réécriture d'accès).
- **Solution** : tout transit par descripteurs de répertoires ouverts
  `O_RDONLY|O_DIRECTORY|O_NOFOLLOW`, parcours composante par composante depuis la racine via `openat`/`dir_fd` ; ouverture finale `O_NOFOLLOW` ;
  `ELOOP`/`ENOTDIR` → `UnsafePathError`, autres `OSError` → `StorageError` ;
  verrou `<id>.lock` protégé aussi ; `_refuser_manifest_lie()` garde l'anomalie
  visible ; temporaires en `O_CREAT|O_EXCL` ; lecture bornée en flux ; atomicité
  et `flock` conservés (tmp → fsync → `os.replace(dir_fd)` → fsync répertoire) ;
  `save_new` sans check-then-act fallacieux (`mkdir` atomique, `EEXIST` →
  `DuplicateProjectError`).
- **Tests** : `tests/test_security_paths.py` (17 tests) — chaque sonde
  reconvertie en non-régression, cible externe intacte, réponse API 404 sobre
  sans fuite de chemin.

### E8.2 — Projet archivé en lecture seule (matérialisation de D1)

- **Problème** : D1 déclare `archived` terminal mais un projet archivé
  restait modifiable (PATCH, changement de statut).
- **Fichiers** : `services/project_service.py` (garde sous verrou),
  `errors.py` (`ProjectArchivedError`), `api/errors.py` (**409**, code
  `project_archived`), `web/views.py` (clé `edition_possible` calculée côté
  Python), `web/templates/_carte_projet.html`.
- **Solution** : toute modification d'un archivé est refusée avant mutation ;
  restauration toujours interdite (`InvalidTransitionError`) ; règle d'édition
  jamais calculée dans le template.
- **Tests** : `tests/test_archived_readonly.py` (9 tests), dont écran Web 409.

### E8.3 — Chargement de configuration fiable (suppression du fallback silencieux)

- **Problème** : configuration absente ou non reconnue entraînant un repli
  silencieux ; racines relatives ancrées sur le CWD.
- **Fichiers** : `config.py` (`ConfigurationError(RuntimeError)`,
  `FileNotFoundError` si absent, `ValueError` si non-carte, ancrage des
  chemins relatifs sur `REPO_ROOT`), `api/main.py` (plus de bloc de fallback ;
  instantiations du repository wrappées en `ConfigurationError`).
- **Solution** : échec **explicite** du démarrage (arbitrage utilisateur).
- **Tests** : `tests/test_configuration.py` (10 tests), dont preuve par
  subprocess de l'absence de repli.
  - **Complément post-E8 (révision 2, commit `85c3a10`)** : les clés YAML
    inconnues sont désormais refusées à tous les étages de la configuration
    (`extra="forbid"`, doctrine D7) — une frappe comme `storages:` bloque le
    démarrage au lieu d'être ignorée au profit des valeurs par défaut ;
    3 cas de non-régression ajoutés (`tests/test_configuration.py` :
    13 cas collectés).

### E8.4 — Cohérence de l'historique API

- **Problème** : consulter l'historique d'un projet inexistant renvoyait
  200 liste vide, masquant l'erreur.
- **Fichiers** : `services/project_service.py` (`history()` vérifie
  l'existence via le repository avant lecture).
- **Solution** : inexistant → **404** ; existant sans événement → **200 []**.
- **Tests** : `tests/test_history_coherence.py` (5 tests couvrant le tableau
  exigé : avec/sans événements, inexistant, corrompu 422, identifiant
  invalide 404 sobre).

### E8.5 — Journalisation best effort : clarifiée, documentée, testée

- **Décision** (arbitrage utilisateur « recommandation ») : **conserver** la
  journalisation best effort de l'audit.
- **Comportement acté** : ordre manifeste-puis-audit (§6.2/§13 du cahier E8) ;
  incident d'audit jamais bloquant ; WARNING « Traçabilité indisponible… »
  sans chemin absolu ni secret ; historique potentiellement incomplet après
  incident (risque accepté) ; exceptions de programmation propagées
  délibérément (seules `(DomainError, OSError)` sont absorbées).
- **Fichiers** : `README.md` (section « Comportement de journalisation »).
- **Tests** : `tests/test_journalisation_best_effort.py` (8 tests : échecs
  simulés par sujet métier, échec réel par permissions, absence de fuite de
  chemins, cohérence de l'état final, réponse HTTP 201 même audit indispo).

### E8.6 — Intégrité : résilience aux erreurs filesystem

- **Problème** : sonde P7 — `integrity_check` plantait (`PermissionError`)
  sur un répertoire inaccessible, rompant le contrat « n'échoue jamais ».
- **Fichiers** : `project_repository.py` (section intégrité réécrite).
- **Solution** : nouveaux kinds `unreadable_root`, `unreadable_project`,
  `missing_history` ; descente effective dans `.orchestrator/history` ;
  déduplication des anomalies (un lien signalé une seule fois) ; contrôle du
  type du manifeste (`S_ISREG`) ; agrégation systématique, **aucune
  suppression automatique**.
- **Tests** : `tests/test_integrity_resilience.py` (9 tests, dont chmod 000
  sur projet et racine, stabilité du rapport, non-suppression prouvée par
  comparaison avant/après).

### E8.7 — Concurrence : revendication rendue reproductible

- **Problème** : la « sonde de concurrence 30/30 » revendiquée dans
  `docs/acceptation-v1.md` n'était rejouable par personne.
- **Fichiers** : `scripts/concurrency_probe.py` (nouveau, ~220 lignes),
  `tests/test_concurrency.py` (nouveau), `docs/acceptation-v1.md` (ligne
  enrichie).
- **Solution** : deux **vrais processus** OS lancés simultanément, 15 mises à
  jour chacun sur le même projet via la pile applicative réelle
  (`ProjectService`, `ProjectRepository`, `fcntl.flock`) ; vérifie sérialisation
  (manifeste final = dernier écrivant intact), exhaustivité (30/30), un
  événement d'audit JSON valide par opération, intégrité propre ensuite. Codes
  retour : 0 succès, 1 anomalie, 2 environnement inutilisable (skipif si
  `fcntl` indisponible).
- **Preuves** : exécution directe 30/30 (RC=0, ~0,4 s) + rejoué par pytest.

### E8.8 — Nettoyage et livraison reproductible

- **Problèmes** : chemin personnel machine (radical `/Users/…`) dans `ADR-010`
  et `DECISIONS.md` ; parasites locaux (`.DS_Store`, `__pycache__`, egg-info) ;
  lien cassé vers les spécifications renommées dans la matrice d'acceptation ;
  compte de tests codé en dur (« 173 ») ; **nom de fichier accentué**
  `ADR-007-entrées-strictes.md` : `unzip` (Info-ZIP) échoue (code 50,
  indépendamment du locale) et `bsdtar` produit un nom moisi.
- **Solutions** : documents rendus portables ; parasites nettoyés ; lien et
  formulations corrigés ; avertissement tiers httpx/httpx2 documenté ;
  `git mv` vers `ADR-007-entrees-strictes.md` (commit `5876163`, similarité
  100 %, lien d'index mis à jour) — cohérent avec les six autres ADR ASCII ;
  archive construite via `git archive` depuis le commit final.
- **Vérifications** : `unzip` RC=0 avec nom correct ; scan parasites nul ;
  archive source recomptée identique après opérations.

### Correctifs annexes

- Dépréciation applicative traitée : `HTTP_422_UNPROCESSABLE_ENTITY` →
  `HTTP_422_UNPROCESSABLE_CONTENT` (Starlette 1.11) — 13 avertissements pytest
  éliminés.
- Bug de mon script de parcours (charge `{"status":…}` au lieu de
  `{"target":…}`, modèle strict → 422) corrigé pendant la validation ; l'API
  était conforme.

## C. Tests et validations

### Suite pytest (exécutée plusieurs fois, dont juste avant chaque commit ;
chiffres de révision 2 rejoués le 20/12/2026)

| Environnement | Exécutés | Réussis | Échoués | Avertissements |
|---|---:|---:|---:|---:|
| Venv de développement (Python 3.14.9) — état révision 2 | 236 | 236 | 0 | 1 (tiers, voir ci-dessous) |
| Venv frais depuis l'archive régénérée (révision 2) | 236 | 236 | 0 | 1 (idem) |
| Venv de développement — état livraison E8 (19/12) | 233 | 233 | 0 | 1 (idem) |
| Venv frais depuis l'archive E8 (19/12) | 233 | 233 | 0 | 1 (idem) |

Progression : 173 (baseline) → 197 (E8.2/3/4) → 214 (E8.1) → 223 (E8.6) →
231 (E8.5) → 233 (E8.7) → **236** (post-E8, commit `85c3a10` : clés YAML
inconnues refusées). Nouveaux modules : `test_security_paths.py` (17),
`test_archived_readonly.py` (9), `test_configuration.py` (10 fonctions,
13 cas collectés — dont 3 de non-régression ajoutés par `85c3a10`),
`test_history_coherence.py` (5), `test_integrity_resilience.py` (9),
`test_journalisation_best_effort.py` (8), `test_concurrency.py` (2).

### Outils qualité (réellement exécutés)

- `ruff 0.17.8` — `ruff check src tests scripts` : **All checks passed** ;
- `mypy 2.5.0` — `mypy src` : **Success: no issues found in 16 source files**
  (cible `python_version = 3.11`, plugin pydantic) ;
- `pytest 9.2.0` — voir tableau ;
- révalidés le 20/12/2026 (révision 2), sur l'état committé et depuis
  l'archive régénérée : mêmes résultats.

### Validations réelles (hors TestClient)

- **Démarrage uvicorn** sur serveur isolé (configuration dédiée, port 8124,
  `SOFTWARE_FACTORY_CONFIG`) : `/health` 200.
- **Parcours fonctionnel en 10 étapes** (script de parcours, 25 vérifications) :
  créer (201) → lister (200, présent) → consulter (200, `draft`) → changer
  statut `draft→active` (200) → modifier le projet actif (200, description à
  jour) → bloquer (200, `blocked`) → archiver (200, `archived`) → lecture
  seule (PATCH 409 `project_archived`, restauration 409, écran Web 409) →
  historique (200, 5 événements, 4 types) → **redémarrage + persistance**
  (contenu strictement identique, toujours listé, historique intact).
  Résultat : **25 PASS / 0 FAIL**.
- **`scripts/e2e_demo.sh`** rejoué contre le même serveur réel : **12/12**.
- **Sonde de concurrence** en direct : 30/30 mises à jour, 0 anomalie, RC=0.

### Avertissements restants

- **1 avertissement pytest, tiers** : « Using `httpx` with
  `starlette.testclient` is deprecated; install `httpx2` instead. » —
  migration différée, hors périmètre E8 ; documenté dans
  `docs/acceptation-v1.md`. Les dépréciations **applicatives** ont été traitées
  (constant Starlette 422).

### Tests non exécutés / limites d'exécution

- Aucun test sauté lors des runs rapportés (le skipif « chmod ignoré pour
  root » n'est pas déclenché : exécution en utilisateur non-root ; le skipif
  `fcntl` du probe ne s'applique pas sur macOS/Linux).
- La validation a lieu sur **macOS (Darwin)** ; la cible POSIX (Linux) n'a pas
  été rejouée dans cette session — les primitifs utilisés (`dir_fd`,
  `O_NOFOLLOW`, `flock`, `os.replace(src_dir_fd/dst_dir_fd)`) sont standards
  POSIX, mais cette remarque est consignée par honnêteté.

## D. Décisions d'architecture

- **ADR conservés sans modification** : D1 à D10 (registre `DECISIONS.md`,
  détails `docs/adr/`). E8.2 **matérialise D1** (archivé terminal ⇒ lecture
  seule) sans le changer ; E8.5 conserve le fail-open de l'audit conformément
  au cadrage (§6.2/§13 de la mission E8).
- **Aucun nouvel ADR** (arbitrage utilisateur « ADR-011 - Readme + rapport ») :
  le comportement de journalisation est documenté dans le README et ici — la
  série ADR-011…034 créée ultérieurement relève du cadrage V2 (décisions
  D11–D34), hors périmètre E8.
- **Arbitrages utilisateurs appliqués** : E8.5 best effort conservé ; E8.3 échec
  explicite du démarrage ; E8.2 HTTP 409 code `project_archived` ; livraison
  dans `software-factory/dist/` (emplacements externes proposés écartés) ;
  inclusion du renommage des spécifications dans le commit E8.
- **Ambiguïtés tranchées et consignées** :
  - limite résiduelle **TOCTOU** documentée dans le docstring du repository :
    un acteur disposant déjà des droits d'écriture sur le stockage peut
    courir entre nos vérifications ; le confinement protège contre les
    falsifications extérieures, pas contre un attaquant déjà root sur les
    fichiers ;
  - support **POSIX uniquement** (`fcntl`, `dir_fd`) — cohérent avec la cible
    V1, limitation Windows déjà actée ;
  - frontière de `_tracer` : `(DomainError, OSError)` absorbés en WARNING,
    les erreurs de programmation se propagent délibérément ;
  - `read_events` : chaîne interne incomplète → `[]` (parité historique V1) mais
    maillon lié → `UnsafePathError` (un état falsifié doit être visible) ;
  - racine elle-même liée → `StorageError` bruyant (panne d'infrastructure,
    pas de repli silencieux).
- **Propositions** (non engageantes, hors périmètre E8) : verrouiller les
  dépendances (fichier de verrouillage) pour limiter la dérive observée en
  installation fraîche (starlette 1.11.0 → 1.11.1) ; intégrer le script de
  parcours 10 étapes dans `scripts/` comme smoke-test de livraison si souhaité.

## E. Risques résiduels

1. **Audit best effort** : après incident d'écriture, l'historique peut être
   incomplet — risque accepté et documenté (décision utilisateur).
2. **TOCTOU / plateforme** : cf. §D ; mitigation possible future : surveillance
   externalisée des métadonnées de répertoire.
3. **Avertissement tiers httpx/httpx2** : cosmétique, migrera avec Starlette.
4. **Dérive de dépendances** : bornes non plafonnées dans `pyproject.toml` ;
   une installation fraîche au 19/12/2026 donne starlette 1.11.1 (contre
   1.11.0 en venv de développement) — résultats strictement identiques constatés.
   Relevé à nouveau en révision 2 (20/12/2026) : starlette 1.11.2 en
   installation fraîche — 236/236 toujours vert, mêmes outils propres.
5. **Processus résiduel** : un uvicorn antérieur à E8 écoute encore sur le port
   8123 (PID 76077 au moment de la rédaction) — sans impact sur le code livré,
   mais suggestion de le terminer pour éviter toute confusion de validation future.
6. **Archive source** : `software-factory copie.zip` a été modifié par son
   propriétaire le 19/12 à 09:38 (1 775 258 octets, SHA-256 `159a3dd4…8302`) ;
   empreinte relevée telle quelle, fichier **intouché** par ce chantier.
7. **Validation macOS uniquement** cette session (cf. §C).

## F. Livraison

- **Version corrigée** : dépôt `software-factory`, branche `main` — commit de
  clôture de la révision 3 portant la présente révision (voir `git log`) ;
  `src/`, `tests/`, `scripts/`, `configuration/` et `pyproject.toml`
  strictement identiques à l'état validé du commit `85c3a10` (`git diff` vide
  sur ces chemins depuis).
- **Archive livrée (révision 3)** : `software-factory/dist/software-factory-v1-e8-r3.zip`
  - construite par `git archive` depuis le commit de clôture de la révision 3
    sur `main`, préfixe `software-factory/` ;
  - empreinte SHA-256, taille et inventaire relevés après construction et
    consignés **hors archive** (`dist/SHA256SUMS-r3.txt`) — évite
    l'auto-référence rapport/archive ;
  - contenu : 89 fichiers suivis — `src/` (16 modules typés mypy), `tests/`
    (14 modules dont `conftest.py`), `scripts/` (`e2e_demo.sh`,
    `concurrency_probe.py`), `configuration/application.yaml`, `docs/`
    (ADR-001…035 + index, matrice d'acceptation, présent rapport),
    `specifications/` (01, 02, 03 — dont le cadrage V2 en révision 0.20),
    `README.md`, `DECISIONS.md` (D1–D35), `pyproject.toml`, `.gitignore`,
    `projects/` et `logs/` (`.gitkeep` seuls) ;
  - **aucun parasite** (ni `.DS_Store`, `__pycache__`, `.pyc`, egg-info,
    `.venv`, `.git`, caches, données runtime) ; extrait avec `unzip` standard :
    RC=0 ;
  - archives précédentes `software-factory-v1-e8.zip` (source) et
    `software-factory-v1-e8-r2.zip` (révision 2) **intangées** (étape 5, §7 de
    la mission : produire une nouvelle version, ne pas écraser) ;
  - `dist/` est ignoré par git : archives et copie locale du rapport sont des
    artefacts de livraison, pas des contenus commités.
- **Archive source** : archive fournie avec la mission (chemin local personnel,
  volontairement omité pour portabilité — cf. E8.8) — intacte (empreinte §E.6),
  placée hors de portée du chantier.
- **Procédure d'installation** (telle que prouvée en reproductibilité) :

  ```bash
  unzip software-factory-v1-e8-r3.zip && cd software-factory
  python3 -m venv .venv && source .venv/bin/activate
  pip install -e ".[dev]"
  ```

- **Commandes de test** :

  ```bash
  pytest -q                          # 236 attendus, 0 échec
  ruff check src tests scripts       # attendu : All checks passed
  mypy src                           # attendu : no issues (16 fichiers)
  python scripts/concurrency_probe.py   # attendu : 30/30, RC=0
  ```

- **Commande de démarrage** :

  ```bash
  uvicorn orchestrator.api.main:app --reload
  # API + Swagger /docs, UI Web /, point de contrôle /health
  # configuration : configuration/application.yaml ; surcharge :
  # SOFTWARE_FACTORY_CONFIG=/chemin/vers/autre.yaml
  scripts/e2e_demo.sh [URL_BASE]     # démo bout-en-bout (12 vérifications)
  ```

- **Preuve de reproductibilité réalisée le 19/12/2026** : extraction de
  l'archive dans un répertoire temporaire vierge → venv frais Python 3.14.9 →
  `pip install -e ".[dev]"` (fastapi 0.168.3, starlette 1.11.1, pydantic
  2.14.4, pytest 9.2.0, ruff 0.17.8, mypy 2.5.0, httpx 0.29.0, Jinja2 3.1.6,
  PyYAML 6.0.5, uvicorn 0.58.0) → depuis la copie extraite : **233 tests
  passés**, ruff et mypy propres. Répertoire temporaire supprimé après coup.
- **Rejeu de reproductibilité (révision 2, 20/12/2026)** : archive provisoire
  construite depuis `787a712` (dernier commit antérieur à la présente
  révision) extraite dans un répertoire temporaire vierge → venv frais
  Python 3.14.9 → `pip install -e ".[dev]"` (fastapi 0.168.3, starlette
  1.11.2, pydantic 2.14.4, pytest 9.2.0, ruff 0.17.8, mypy 2.5.0, httpx
  0.29.0, Jinja2 3.1.6, PyYAML 6.0.5, uvicorn 0.58.0) → depuis la copie
  extraite : **236 tests passés**, ruff et mypy propres. L'archive provisoire
  et les archives suivantes (r2, r3) ne diffèrent que par de la documentation
  (présent rapport, cadrage V2) : code, tests et configuration strictement
  identiques entre les constructions. Répertoire temporaire supprimé après coup.