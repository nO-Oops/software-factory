# ADR-006 — Identifiant fourni par le client

- **Date** : 2026-12-18
- **Statut** : accepté (décision D6)

## Contexte

Il fallait trancher entre identifiants générés côté serveur (UUID, séquence)
et identifiants fournis par le client. Le choix conditionne les URL, les noms
de répertoires et la lisibilité de l'historique.

## Décision

Le client fournit `id` à la création. Validations associées :

- slug strict : `^[a-z0-9]+(?:-[a-z0-9]+)*$`, longueur ≤ 64 caractères ;
- **immuable** après création (aucune route ne le modifie) ;
- collisions refusées par HTTP 409 (`DuplicateProjectError`).

## Conséquences

- Répertoires et URL naturellement lisibles (`projects/project-alpha/`).
- La validation du slug est **rejouée à chaque accès** au filesystem
  (confinement : aucun identifiant malformé ne traverse la racine de
  stockage, cf. `UnsafePathError`).
- Pas de générateur côté serveur : pas d'aléatoire à gérer, tests déterministes.
