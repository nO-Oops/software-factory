# ADR-065 — Intervalle d'actualisation de l'interface E11 : valeur initiale et bornes

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

Les décisions E11-D05/D06 imposent une actualisation automatique périodique globale
(toutes vues, un seul intervalle) plus un bouton d'actualisation manuelle sans effet
métier ; le cadrage (§6.4, §17) proposait 10 s « non confirmé » et exige un intervalle
« configurable et borné ». L'intervalle est indépendant de l'intervalle de scan E10
(ADR-026 — 60 s, plancher 5 s, inchangé). L'interface est un monolithe serveur
Jinja2/HTMX mono-utilisateur local (ADR-003) : le polling déclaratif HTMX
(`hx-trigger="every …"`) suffit, aucun canal temps réel n'est requis.

## Décision

1. Valeur initiale de l'intervalle d'actualisation UI : **10 secondes**.
2. Bornes strictes **[2 .. 300] secondes**, validées au chargement (doctrine D7 —
   toute valeur hors bornes bloque le démarrage, jamais de repli silencieux).
3. Un seul intervalle global pour toutes les vues E11 (D06) ; indépendant du scan E10.
4. Le bouton manuel ne déclenche que des lectures (D05) ; il ne déclenche ni Goose,
   ni scan, ni transition métier.
5. Application immédiate après enregistrement (E11-D27) : la valeur rendue aux
   requêtes suivantes est la nouvelle (relecture à chaque requête, patron §10/D26).

## Conséquences

- Recette REC-005 couverte (actualisation sans action métier) ; charge de polling
  bornée par les deux extrémités ; réversible par simple configuration (console F08).
- Alternatives écartées : 5 s (charge inutilement vive pour un mono-poste), 30 s
  (détection visuellement lente), WebSocket/SSE (complexité injustifiée, romprait le
  zéro-JS déclaratif).
