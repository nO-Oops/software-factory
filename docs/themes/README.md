# Maquettes de thèmes — écran « Usine »

Ce dossier contient trois maquettes statiques (HTML autonome, CSS Tailwind inclus) de
l'écran « Usine à projets », dans trois propositions de thème :

| Fichier | Thème |
|---|---|
| `contraste-pur-usine.html` | Contraste pur |
| `nuit-electrique-usine.html` | Nuit électrique |
| `pop-retro-usine.html` | Pop rétro |

## Statut

- **Maquettes de conception, non intégrées** : l'application ne sert qu'un seul thème (la
  palette de `src/orchestrator/web/static/app.css` et les jetons Tailwind compilés dans
  `static/tailwind.css`) ; aucun gabarit, route ou test ne référence ce dossier.
- Elles sont conservées comme référence de design pour un éventuel chantier « thèmes »
  (décision d'intégration non prise) et ne font pas partie de la livraison fonctionnelle.
- Les déclinaisons « écran projet » (`*-projet.html`) initialement présentes ne
  contenaient qu'une réponse d'erreur 404 (22 octets) : elles ont été supprimées le
  2026-12-27.
- Chaque fichier est autonome (aucune ressource externe : CSS compilé inclus) : il suffit
  de l'ouvrir dans un navigateur.
