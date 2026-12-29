"""Memory Models par projet (E11-F09) — socle registre, lot 9.1.

Paquet de la couche de connaissance DÉRIVÉE et vérifiable : chaque projet géré
dispose de deux mémoires indépendantes (conception, développement) constituées
depuis des corpus figés, conformes aux décisions E11-D34…E11-D45 et à la
conception technique adoptée le 2026-12-29
(``docs/conception-technique-e11-f09.md``).

Doctrine transversale :
- les documents, le code, les tests et les historiques restent les SEULES
  sources de vérité ; la mémoire les représente, jamais ne les remplace
  (E11-D37) ;
- isolation inter-projets stricte : aucune résolution croisée (E11-D34/D36) ;
- intégrité §11 héritée : liens symboliques refusés, anomalies affichées
  jamais corrigées en silence, fraîcheur honnête ;
- aucun engagement technologique modèle avant le spike comparatif obligatoire
  (E11-D45) — ce paquet ne livre que le socle : règles de corpus, scanner de
  secrets, instantanés immuables, manifestes/empreintes, candidats, journal
  auditable, pointeur actif atomique, résolution confinée.

Modules :
- ``corpus`` : règles versionnées, collecte, détection de secrets, instantanés ;
- ``registre`` : emplacements, candidates, journal, intégrité, pointeur,
  résolution confinée.
"""
