# ADR-076 — Accessibilité et navigateurs supportés par l'interface E11

- **Date** : 2026-12-28
- **Statut** : accepté (arbitrages techniques E11 — adoption par le propriétaire de la totalité des recommandations §8 de la conception technique E11, `docs/conception-technique-e11.md`, cadrage E11 v0.1)

## Contexte

Le cadrage (§17) laissait ouverts « critères d'accessibilité et navigateurs supportés » ;
la doctrine D3 (Jinja2/HTMX/Tailwind vendorisés, zéro CDN, zéro JavaScript décoratif —
E11-D33) et le thème sémantique existant (crochets CSS testés, thèmes contraste/nuit)
constituent le socle.

## Décision

1. Navigateurs supportés : **evergreen modernes uniquement** (dernières versions
   Chrome, Firefox, Safari, Edge) — aucun support legacy (IE exclu par nature).
2. HTML sémantique natif : landmarks, titres hiérarchisés, formulaires natifs,
   dialogues natifs pour les confirmations détaillées (progressive enhancement — un
   formulaire complet reste valable sans JavaScript).
3. Navigation clavier complète des formulaires, dialogues et tableaux de consultation.
4. Contrastes et couleurs sémantiques conformes au thème existant (palette verrouillée
   par tests) ; cible WCAG 2.1 AA pour le texte et les indicateurs d'état (les états
   ne reposent jamais sur la couleur seule — texte + forme).
5. Aucune animation décorative (E11-D33) ; adaptations d'écran limitées aux tailles
   prévues par les usages de pilotage (bureau dominateur).

## Conséquences

- Dette d'accessibilité bornée et vérifiable (revues de templates par lot) ;
  réversibilité forte (conventions CSS/HTML évolutives sans rupture de contrat).
