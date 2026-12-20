# ADR-034 — `project.yaml` racine : définition, emplacement et continuité V1

- **Date** : 2026-12-20
- **Statut** : accepté (décision D34, arbitrage utilisateur — cadrage V2/E10, avant implémentation)

## Contexte

La relecture post-E8 du corpus documentaire a relevé que l'arbre du §9.1 de la spécification V2 comporte un `project.yaml` à la racine du projet, sans qu'aucun article n'en définisse le rôle ni le contrat — alors que le `feature.yaml` par fonctionnalité dispose du §9.4 (contrat clos, décision D23). Le sujet avait déjà été soumis au propriétaire par l'ADR-032 (« nom de fichier `project.yaml` partagé avec des sémantiques différentes » entre V1 et V2) ; D33 en avait soldé la question du parcours du dossier conteneur, sans trancher celle du fichier lui-même.

Arbitrage du propriétaire (2026-12-20) : le fichier `project.yaml` sera à la racine du projet, située dans le dossier `projects` ; un exemple a été fourni (`projects/portail-co/`, produit par l'application V1 : manifeste au contrat D2/D6–D9, `README.md` documentaire, espace d'audit `.orchestrator/history/`).

## Décision

1. §9.1 : paragraphe « `project.yaml` racine » ajouté — le fichier siège à la racine du projet et décrit le projet lui-même ; contrat repris du manifeste projet V1 (D2, D6 à D9 : identifiant slug immuable, nom, description, statut, horodatages UTC, métadonnées contrôlées et bornées) ; distinction explicite avec le `feature.yaml` par fonctionnalité (§9.4) ; exemple du propriétaire cité en référence.
2. Continuité V1/V2 : la racine V2 prolonge l'implantation plate D2 (`projects/<id>/` : `project.yaml`, `README.md`, `.orchestrator/`) en y ajoutant l'arborescence de workflow (§3.1) ; le dossier conteneur hébergeant les racines (exemple `projects/`) reste hors périmètre de parcours (D33 inchangé).
3. Évolution éventuelle du schéma du `project.yaml` pour la V2 (champs additionnels) : diffrée à la conception technique ; rien n'est inventé au-delà de l'exemple fourni.
4. Spécification révisée en 0.19 ; ligne D34 au registre (`DECISIONS.md`) ; présent ADR indexé.

## Conséquences

- Point mort du §9.1 soldé : le fichier figurant dans l'arbre est désormais défini et référencé.
- Collision terminologique résiduelle assumée et localisée : « statut `blocked` » (projet, V1 — fiche) versus « position `blocked` » (fonctionnalité, V2 — dossier) ; contextes distincts, aucune règle V1 modifiée (D1 inchangé).
- Lot sobre : aucune topologie changée, aucun arc, aucun contrat §9.4 modifié, aucune catégorie de journaux §12 neuve, aucune interdiction touchée.
- Preuves prévues : relecture croisée ciblée — §9.1 cite le fichier et l'exemple, en-tête en révision 0.19, ligne D34 cohérente entre DECISIONS.md, index ADR et corps du présent ADR — méthodologie E8.7.