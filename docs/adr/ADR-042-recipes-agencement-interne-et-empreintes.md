# ADR-042 — Recipes : agencement interne du dossier `recipes/` et empreintes SHA-256

- **Date** : 2026-12-21
- **Statut** : proposé (décision D42, conception technique E10 — P0.a ; en attente de validation du propriétaire)

## Contexte

La décision D37 (arbitrage C2 du plan, ADR-036) a fixé l'emplacement des Recipes — dossier `recipes/` à la racine de chaque projet géré, non partagé entre projets — l'immuabilité write-once et la référence `<chemin-relatif-au-projet>@<libellé-de-version>#<sha256>` consignée telle quelle aux journaux (§6.2, D29). Elle a toutefois diffré à la conception technique (point 7 de l'ADR-037) « l'agencement interne du dossier (organisation, libellés de version, registre éventuel) ». La spécification diffré elle-même au §6.2 (renvoi de D29) « la résolution des références, la vérification d'empreinte et la politique de sélection fine ». Le spike G2 validera le contrat d'invocation sur le CLI réel ; la structure doit exister avant lui pour que le PoC exercise l'agencement définitif.

## Décision

1. **Agencement** : `recipes/<nom-du-bundle>/<libellé-de-version>/` — chaque version publiée est un dossier autonome contenant `recipe.yaml` (point d'entrée du bundle, par convention) et les Subrecipes accompagnantes dans le même dossier (D37 point 4 : « embarquements compris »).
2. **Pas de registre distinct** : l'agencement en dossiers **est** le registre — lister les bundles et libellés égaux à les résoudre (doctrine du calculé-non-stocké, esprit D27). Le « registre éventuel » évoqué au plan est écarté : un index stocké serait une vérité concurrente du filesystem (principe 2).
3. **Noms** : nom de bundle = slug machine `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$` (pas d'espace ni d'accent — chemin manipulé en ligne de commande) ; libellé de version = `^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$` (points autorisés pour un libellé de type semver — espace de noms distinct des noms de fonctionnalités, la liste blanche du §4.1 ne s'y applique pas).
4. **Sélection (§6.1)** : la configuration mappe explicitement chaque étape à `bundle@libellé` (section `factory.workflow.recipes`, surchargeable par projet — §3.4) ; la résolution produit la référence complète `<chemin-relatif-au-projet>@<libellé>#<sha256>`. Aucune découverte automatique, aucune sélection laissée à la décision autonome de Goose (§6.1) — c'est la politique de sélection fine retenue : explicite, déclarative, épinglée.
5. **Publication write-once** : création exclusive des dossiers et fichiers (refus si `<bundle>/<libellé>` existe déjà — aucune réécriture possible, une correction produit une nouvelle version) ; écriture atomique fichier par fichier (temporaire + `rename`) ; la publication est tracée aux journaux du projet (« Modifications de configuration », nature « publication de recipe » — ensemble des catégories inchangé).
6. **Empreinte du bundle** : pour chaque fichier, SHA-256 des octets ; manifeste canonique — lignes `chemin-relatif-POSIX:sha256hex` triées par octets, encodage UTF-8 ; **empreinte du bundle = SHA-256 du manifeste**, 64 caractères hexadécimaux non tronqués (lisibilité forensique, pas de débat de troncature). L'empreinte est calculée à la publication (D37 point 3) et consignée dans la référence.
7. **Revérification à chaque lancement** : l'empreinte est recalculée depuis les fichiers avant tout lancement ; toute divergence → **lancement refusé** (D37 point 3), tracé aux journaux en erreur technique, aucun mouvement de dossier — l'étape n'est pas entamée.
8. **Subrecipes** : couvertes transitivement par l'empreinte du bundle (« embarquements compris », D29 satisfait structurellement) ; leur versionnement individuel reste interne à Goose (principe 10 du §2).

## Conséquences

- Soldes clos : agencement interne diffré par D37 point 7 ; résolution des références, vérification d'empreinte et politique de sélection fine diffrées par le §6.2 (D29).
- Jalons E10.1 (reconnaissance du dossier `recipes/`), E10.7 (revérification au lancement) et E10.10 (publication via l'interface d'administration, portée enrichie de D37 point 8) s'appuient sur ce cadre ; le spike G2 exercera l'invocation `goose run --recipe <chemin-absolu>` sur cet agencement.
- La contrainte de nom (slug machine) évite les pièges de quoting en CLI ; les Recipes restent des actifs éditorialisés irremplaçables du projet (classe de durabilité motivant l'emplacement racine, ADR-037).
- Aucune catégorie de journal neuve ; la référence est consignée telle quelle (D29/D35), sans structure supplémentaire dans `feature.yaml` (liste close, D23).