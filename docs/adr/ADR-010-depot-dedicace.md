# ADR-010 — Dépôt dédié dans `software-factory/`

- **Date** : 2026-12-18
- **Statut** : accepté (décision D10, consolidée par l'utilisateur)

## Contexte

Le répertoire `~/Projects` abrite plusieurs projets voisins. Un dépôt git avait
été créé accidentellement à la racine parente (`~/Projects/.git`, conservé sur
demande de l'utilisateur). Le périmètre V1 doit rester strictement cantonné à
`software-factory/`.

## Décision

Travail exclusivement réalisé dans le répertoire `software-factory/`
(emplacement local libre : le chemin absolu varie d'une machine à l'autre),
qui possède son **propre dépôt git initialisé par l'utilisateur**.
`software-production-platform/` n'est qu'une source d'inspiration : rien n'y
est importé ni modifié.

## Conséquences

- Historique git propre, limité à la Software Factory V1.
- Les données d'exécution ne sont jamais versionnées : `.gitignore` exclut
  `projects/*` et `logs/*` (fichiers `.gitkeep` conservés), plus `.venv/`,
  caches d'outillage et `.DS_Store`.
- Le dépôt parent reste hors sujet : aucune commande git n'y est exécutée.
