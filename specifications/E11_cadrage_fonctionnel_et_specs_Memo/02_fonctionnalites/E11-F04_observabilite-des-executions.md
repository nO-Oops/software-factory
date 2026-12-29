# E11-F04 — Observabilité des exécutions

**Identifiant de lot :** `observabilite-des-executions`  
**Statut :** spécification fonctionnelle détaillée — à valider  
**Cible :** E11

## 1. Finalité

Fournir une fiche d'exécution consultable et explicable, depuis la sélection de Recipe jusqu'aux résultats.

## 2. Dépendances et prérequis

Runs E10, journal JSONL, contexte validation D50, logs Goose, livrables filesystem.

## 3. Parcours utilisateurs

1. Je consulte un run depuis l'activité d'un projet ou une fonctionnalité.
2. Je vois la Recipe exacte, son hash, les paramètres et critères épinglés.
3. Je lis d'abord une synthèse compréhensible puis peux ouvrir les logs techniques.
4. Je peux consulter une fiche même si les logs détaillés ont été purgés.

## 4. Règles de gestion

- Le run_id est la clé de consultation.
- Les champs affichés sont liés aux traces persistées ; aucune donnée manquante n'est inventée.
- Les logs sont en lecture seule.
- La synthèse met en avant démarrage, fin, transitions, erreurs, contrôles et décisions.
- Historique métier durable ; logs techniques à durée limitée configurable.
- Après purge, afficher explicitement logs expirés/indisponibles.

## 5. Critères d'acceptation

1. [ ] La fiche expose projet, fonctionnalité, étape, run_id, Recipe/version/hash et dates.
2. [ ] Le contexte de validation épinglé est consultable.
3. [ ] La synthèse correspond aux événements enregistrés.
4. [ ] Les logs détaillés peuvent être consultés lorsqu'ils existent.
5. [ ] Une purge de logs ne supprime pas la fiche ni les résultats métier.
6. [ ] Les données illisibles sont signalées sans produire une fausse synthèse.

## 6. Scénarios de test minimum

1. Run réussi, échoué, interrompu, bloqué, sans fin durable.
2. Recipe version immuable et empreinte divergente.
3. Logs absents, purgés, volumineux ou partiellement corrompus.

## 7. Limites et points à préciser

- Respecter les décisions E11 D01–D33 et les invariants E10 cités dans le cahier de cadrage.
- Ne pas ajouter de base de données métier, d'authentification, de recherche transversale ou d'export.
- Les contrats de données, routes et composants techniques exacts sont à définir dans la conception technique avant implémentation.
- Tout comportement non spécifié doit être soumis à arbitrage ; ne pas inventer une règle métier.
