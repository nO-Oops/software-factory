# Registre des décisions — Software Factory

Document vivant : toute modification actée du cahier des charges doit y être consignée.
Chaque décision dispose d'un ADR détaillé (contexte, conséquences) dans
[`docs/adr/`](docs/adr/) ; les deux documents évoluent ensemble.

Les décisions D1 à D10 portent sur la V1 ; les décisions D11 et suivantes
portent sur la V2 (cadrage fonctionnel E10).

## Décisions V1

| Date | Décision | Statut | Conséquences |
|------|----------|--------|--------------|
| 2026-12-18 | **D1** — Restauration depuis `archived` | HORS V1 | `archived` est un état terminal ; table de transitions figée, extension future possible sans rupture. |
| 2026-12-18 | **D2** — Stockage plat `projects/<project_id>/` | ACTÉ | Le statut vit uniquement dans `project.yaml` ; l'archivage ne déplace pas le répertoire. Source de vérité unique. |
| 2026-12-18 | **D3** — Frontend | **HTMX** (révision de la proposition React/TS) | Templates serveur Jinja2 + `htmx.min.js` servi statiquement (vendorisé, pas de CDN ni de chaîne Node). L'API JSON reste le contrat principal ; l'UI consomme des fragments HTML. Jalon E6 adapté en conséquence. |
| 2026-12-18 | **D4** — Temporal | ABSENT du code V1 | Aucun dossier `workflows/activities/workers` créé. La frontière de modules (`api → services → filesystem`) permet de le brancher plus tard sans refactor. |
| 2026-12-18 | **D5** — Authentification | AUCUNE en V1 | Bind par défaut `127.0.0.1`, acteur des événements = `system`. À traiter avant toute exposition réseau. |
| 2026-12-18 | **D6** — Identifiant projet | FOURNI par le client | Slug validé `^[a-z0-9]+(?:-[a-z0-9]+)*$`, ≤ 64 caractères. Immuables après création. |
| 2026-12-18 | **D7** — Champs YAML inconnus | REFUSÉS (`extra="forbid"`) | Rigueur maximale ; toute migration de schéma devra prévoir une étape d'assouplissement. |
| 2026-12-18 | **D8** — `/status` vs `/archive` | DEUX endpoints, UNE règle | `/archive` est une façade appelant la même transition validée par le service. |
| 2026-12-18 | **D9** — Métadonnées | Forme contrôlée | Carte plate `str → str \| list[str]`, ≤ 32 clés, valeurs ≤ 500 caractères, listes ≤ 32 éléments. Pas de structures imbriquées, pas de secrets. |
| 2026-12-18 | **D10** — Emplacement du dépôt | Répertoire `software-factory/` avec dépôt git dédié (emplacement local libre) | Dépôt neuf ; `software-production-platform/` (hors périmètre V1) n'est pas importé, seulement inspirant. |

## Décisions V2 (cadrage E10)

| Date | Décision | Statut | Conséquences |
|------|----------|--------|--------------|
| 2026-12-19 | **D11** — Représentation physique du blocage | ACTÉ | Pas d'armoire `blocked` : la fonctionnalité reste dans le dossier de son étape courante ; drapeau dans `feature.yaml` + marqueur latéral. Précédence : « le drapeau suspend, la position localise ». Même principe pour la représentation physique de l'annulation (§14.4 du cadrage V2). |
| 2026-12-19 | **D12** — Scanner / Temporal : rôle de chacun | ACTÉ | Le scanner est un détecteur pur qui émet des intentions ; Temporal est le seul lanceur : un workflow par fonctionnalité, identifié par l'identifiant de la fonctionnalité (sémantique exactement-fois native). Résout une partie des §14.7 et §14.8 du cadrage V2. |
| 2026-12-19 | **D13** — Workflow configurable : graphe de transitions | ACTÉ | La configuration porte un graphe (nœuds = étapes activées, arcs = transitions permises) plutôt qu'une liste ordonnée. Fusionne les §14.1, §14.2 et §14.3 du cadrage V2 en une seule décision de modélisation. |
| 2026-12-19 | **D14** — Entrée dans `ready` : exclusivement manuelle | ACTÉ | Le dépôt d'une fonctionnalité dans `ready` est manuel ; aucune action automatique n'y place de fonctionnalité. Ni le scanner ni Temporal n'initient `backlog → ready` ; les contrôles d'admission (description, critères d'acceptation) s'appliquent quel que soit le mode de dépôt. Lève la tension T4 entre §3.2 et §4.2 du cadrage V2. |
| 2026-12-19 | **D15** — Configurations : traçabilité sans réversibilité | ACTÉ | Le journal des modifications de configuration est append-only (date, auteur, nature, diff avant/après) ; aucune ancienne configuration n'est restaurable, pas de retour arrière. §3.5 et §12 du cadrage V2 deviennent complémentaires : le journal est une preuve, pas un magasin de versions. Ne tranche pas la question de l'« auteur » (T6). |
| 2026-12-19 | **D16** — Aucune authentification, aucune identité enregistrée (V2) | ACTÉ | Prolonge la posture V1 (D5) à la V2 : pas d'authentification, aucun enregistrement d'identité d'acteur. Spécifications V2 révisées en 0.2 en ce sens (§3.5 : journal limité à la date et à la nature, champ « auteur » retiré). Ajuste D15/ADR-015 (amendé en partie). Tranche la tension T6. |
| 2026-12-19 | **D17** — Livraison : suppression de l'état `done` | ACTÉ | Le déplacement vers `completed` constitue la livraison (§9.2 : position = état métier) ; aucun état persistant supplémentaire. Ordre inversé : déplacement d'abord, clôture du workflow Temporal ensuite (si le déplacement échoue, le workflow vit et la reprise technique §8 s'applique). Entrée « Livraisons » ajoutée au journal (§12). Doctrine complétée depuis D11 : le drapeau compense l'absence de position, il ne doublonne jamais une position existante. Spécifications révisées en 0.3. Débloque §14.5 (P0). Tranche la tension T7. |
| 2026-12-19 | **D18** — Graphe des transitions autorisées (§3.6) | ACTÉ | Table des arcs validée : entrées (`backlog`, `ready`), arcs d'exécution automates (`ready → … → test`, embranchements `test → delivery` / `test → correction`, retour obligatoire `correction → test`), verrou humain `delivery → completed` (D17), décision manuelle `backlog → ready` (D14) ; six interdictions explicites ; graphe effectif = sous-graphe induit par les étapes activées ; `blocked` = surcouche de suspension (D11), aucun arc ; boucle `test ↔ correction` laissée volontairement sans borne pour le moment (position provisoire, C1 en attente). Spécifications révisées en 0.4 (§3.6 créé, point 1 du §14 résolu). |
| 2026-12-19 | **D19** — Politique de reprise par position (§8.4) | ACTÉ | Échec fonctionnel hors `test` → `blocked` systématiquement (aucune relance automatique) ; seule exception le chemin désigné `test → correction → test` (§3.3). Scanner = canal de détection unique de la reprise (tick suivant, intention émise selon D12 ; latence bornée par l'intervalle de scan, §14.12 ouvert). Granularité étape entière (Recipe rejouée, livrables remplacés §8.3). Aucun compteur (§8.2). Nuance §5.3 intégrée : la file du projet ne reprend qu'après achèvement du parcours de la fonctionnalité jadis bloquée. Spécifications révisées en 0.5 (§8.4 créé, point 3 du §14 résolu). |
| 2026-12-19 | **D20** — Application automatique des configurations, sans gestion de révision (pour le moment) | ACTÉ | Toute modification de configuration s'applique automatiquement et immédiatement, sans approbation humaine (§3.5 confirmé) ; Recipes en cours terminent normalement, seule la dernière configuration effective s'applique. Aucune gestion de révision pour le moment : ni versions restaurables, ni retour arrière (position provisoire, reconsidérable via un futur ADR) ; le journal D15 demeure (date, nature, différence avant/après, sans identité — D16) : tracer ≠ gérer des révisions. Courses scanner↔Temporal prévenues par D12 (intentions uniquement, exactement-fois natif par identifiant de workflow) et §10 (idempotence) ; décision prise à la consommation de l'intention. Journal du §3.5 aligné sur D15 (différence ajoutée). Spécifications révisées en 0.6 (point 9 du §14 résolu). |

## Notes techniques annexes

- Dates toujours stockées en UTC ISO-8601 avec suffixe `Z` (sérialisation), tolérance à l'ingestion pour les dates naïves (interprétées comme UTC).
- Historique : fichier JSONL append-only `projects/<id>/.orchestrator/history/events.jsonl`, écriture best-effort (l'audit ne doit jamais corrompre l'état courant).
- Verrouillage concurrent : `fcntl.flock` par projet (cible macOS/Linux ; limitation Windows documentée).
- Cibles de qualité : `pytest` (unitaires + intégration + API), `ruff`, `mypy` sur `src/`.