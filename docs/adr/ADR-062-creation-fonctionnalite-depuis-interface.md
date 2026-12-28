# ADR-062 — Création d'une fonctionnalité depuis l'interface : formulaire explicite, garde-fous en amont, dépôt tracé

- **Date** : 2026-12-28
- **Statut** : accepté (décision D62 ; issu de l'audit correctif E10 — point DOC-02 : l'interface
  annonçait la création sans la proposer, la voie est implémentée — option A arbitrée par le
  propriétaire le 2026-12-28 ; précise §4.1/§12/§13 et complète ADR-028 et ADR-060)
- **Complète** : ADR-028 (validité et collisions des noms), ADR-047 (limite connue de la
  publication sans formulaire navigateur — inchangée), ADR-060 (collision d'identité entre
  positions) — corps inchangés, conformément à la convention du dépôt

## Contexte

Le §4.1 énonce deux voies d'arrivée dans le workflow : le **dépôt manuel** d'un dossier dans
`backlog` **ou** la **création depuis l'interface** Software Factory ; le §3.6 reprend cette
alternative pour l'entrée `backlog` (« l'arrivée dans le workflow n'est pas un arc »). L'audit
correctif E10 (DOC-02) a constaté que l'interface de l'usine (`web/usine.py`) couvrait les
décisions humaines, l'administration des projets, la publication des Recipes et les mouvements
`backlog → ready`, mais qu'aucune route de création de fonctionnalité n'existait : la seconde
voie annoncée par la spécification n'était pas tenue, la création se faisait exclusivement par
dépôt manuel.

## Décision

1. **Voie implémentée.** La création depuis l'interface est **réellement disponible** ; le
   dépôt manuel reste une voie parallèle inchangée (§4.1).
2. **Formulaire explicite** (D3 — zéro JavaScript) sur l'écran projet :
   `POST /usine/{slug}/fonctionnalites`, champs `nom` (obligatoire) et `description`
   (facultative) ; réponse 303 avec bandeau porté par l'écran projet — l'action ne fait jamais
   quitter la fiche (§12).
3. **Primitive contrôlée** — `features/creation.py::creer_fonctionnalite(racine, nom, *,
   description=None)` : le dossier `states/backlog/<nom>` est créé par la Software Factory
   elle-même (§9.3 — les mutations de dossiers lui appartiennent), sous **verrou projet**,
   confinement §11.3, `mkdir` **exclusif** (aucun écrasement possible), refus des liens
   symboliques sur `states/backlog` et sur les répertoires de position (jamais suivis).
4. **Garde-fous en amont** (§4.1), appréciés **avant toute écriture et toute trace** :
   - **nom valide** — `names.motif_invalidite` (D28 : liste blanche, bordures, 100 points de
     code, noms réservés) ; un nom invalide est refusé avec son motif ;
   - **unicité au sein du projet** appréciée sur la forme canonique NFC avec repli de casse
     (D28) sur l'**index global nom → positions** (D60) : toute entrée de n'importe laquelle
     des douze positions — dossier, fichier ou lien — dont le nom est identique ou équivalent
     fait refuser la création ; aucune création ne vient aggraver une collision d'identité
     existante ;
   - **destination libre** — le `mkdir` exclusif tranche la course résiduelle ;
   - **description conforme** au contrat clos §9.4 (borne de longueur) — refus sinon.
   Aucun départage, aucun renommage, aucun écrasement (§4.1).
5. **Description facultative et contrat §9.4.** Renseignée (non vide après suppression des
   espaces de bord), elle est écrite dans `states/backlog/<nom>/feature.yaml` par écriture
   atomique (temporaire + `fsync` + `os.replace`, §11.3) au format canonique D41 à quatre
   clés : `description` renseignée, `criteres_acceptation: null`, nulités du §9.4 respectées
   (invariants vérifiés pour la position `backlog`). Vide, le dossier est **nu** — aucun
   fichier descriptif n'est obligatoire en `backlog` (§4.1). L'admission §4.2 reste recalculée
   au tick suivant : une description seule ne rend pas le dossier éligible (critères
   d'acceptation requis).
6. **Trace.** La création est journalisée dans la catégorie existante **« Déplacements de
   dossiers »** (§12, aucune catégorie neuve — D31) avec `source: null`, `cible: "backlog"`
   et `creation: true` (convention de la source nulle de la reconstruction §11.2). Ordre
   retenu : **dossier d'abord, trace ensuite** — la création n'est pas un mouvement (D24
   vise « tout mouvement de dossier ») ; un dossier sans trace est strictement équivalent à un
   dépôt manuel légitime (§4.1), tandis qu'une trace sans dossier ferait émettre au tick
   suivant une reconstruction fantôme (§11.2). L'événement rend l'identité connue du journal :
   une suppression ultérieure du dossier suit le régime du §11.2 (investigation, constat
   `dossier-manquant:<nom>`, intention `reconstruction` vers `backlog`).
7. **Ni signal, ni intention.** La création n'ouvre aucun workflow et n'écrit rien dans
   `.orchestrator/intents/pending/` ; le passage à `ready` demeure une décision explicite
   distincte (`vers-ready`, D14).
8. **Spécification** : révision 0.39 — §4.1 (paragraphe « Création depuis l'interface »),
   §12 (trace de création dans la catégorie « Déplacements de dossiers ») et §13
   (responsabilités de l'interface).
9. **Hors périmètre** : la complétion de `feature.yaml` d'une fonctionnalité existante depuis
   l'interface (formulaire d'édition d'une fonctionnalité) n'est pas introduite ici — le §4.2
   nomme les voies de remède sans imposer de formulaire ; la limite « publication sans
   formulaire navigateur » (D47) reste inchangée.

## Conséquences

- **Positif** : la seconde voie annoncée par le §4.1 existe réellement ; les garde-fous sont
  appréciés en amont (nom, unicité NFC + casse sur tout le projet, symlinks, verrou) — rien
  n'est écrit ni tracé en cas de refus ; l'interface reste sans JavaScript ni état
  supplémentaire ; aucune catégorie de journal, aucun contrat §9.4, aucun graphe ni activité
  nouveaux ; la création est traçable et reconstruisible (§11.2).
- **Négatif / ruptures** : un nom saisi avec des espaces, un point, un tiret en bordure ou un
  doublon de casse est refusé explicitement (attendu : la règle §4.1 est plus stricte que le
  dépôt manuel, qui tolère puis constate) ; une création interrompue entre le `mkdir` et la
  trace laisse un dossier nu en `backlog` (dépôt manuel légitime, jamais une trace orpheline) ;
  une suppression ultérieure d'une fonctionnalité créée depuis l'interface est reconstruite
  automatiquement (§11.2) en `backlog` avec un `feature.yaml` vide — la description saisie à
  la création n'est pas dans le journal (pré-gel, §11.2).
- **Neutre** : le mode factice, les workflows, le scanner et la traçabilité D24 des
  mouvements existants sont inchangés.
- **Hors périmètre** : P1-07/P1-08 déjà clos (ADR-060/ADR-061) ; édition d'une fonctionnalité
  depuis l'interface ; publication des Recipes avec formulaire navigateur (D47).
- **Traces** : `DECISIONS.md` (D62), spécification 03 rév. 0.39, `CHANGELOG.md` 0.2.0,
  `README.md`, `docs/conception-technique-e10.md` (§6.2, §7.3, §13, §14, §16), tests
  `tests/test_features_creation.py`, `tests/test_web_usine.py`,
  `tests/test_scanner_balayage.py`.
