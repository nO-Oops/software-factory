# ADR-014 — L'entrée dans `ready` est exclusivement manuelle

- **Date** : 2026-12-19
- **Statut** : accepté (décision D14, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Note de clôture** (2026-12-20) : le sort des dossiers partiellement déposés dans `ready` a été spécifié depuis au §4.2 (décision D27) ; corps inchangé, la spécification fait foi.

## Contexte

Le cadrage fonctionnel V2 (`specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md`) encadre le passage vers `ready` en deux endroits : le §3.2 fait de son entrée « une décision explicite de l'utilisateur », tandis que le §4.2 autorise « un dépôt direct dans `ready` », sous réserve des mêmes contrôles d'admission (description et critères d'acceptation). La frontière entre acte humain et acte automatisé pour cette transition n'était pas tranchée : rien, dans le cadrage, n'interdisait explicitement qu'un composant du système (scanner, workflow Temporal) promeuve automatiquement une fonctionnalité conforme depuis `backlog` vers `ready`. C'est la tension T4 identifiée lors de l'analyse critique du cadrage.

## Décision

Arbitrage utilisateur : **le dépôt de la fonctionnalité dans `ready` est réalisé manuellement ; aucune action automatique n'est prévue pour placer une fonctionnalité dans le dossier `ready`.**

En conséquence :

- tout placement dans `ready` émane d'un acte humain — dépôt manuel du dossier ou décision exprimée via l'interface Software Factory ;
- aucun composant automatisé (scanner, workflows Temporal, échéancier) ne prend l'initiative du passage `backlog → ready` ;
- les §§ 3.2 et 4.2 se lisent dès lors comme complémentaires : la « décision explicite » du §3.2 se matérialise par l'acte manuel, et le dépôt direct du §4.2 en est l'une des formes, soumise aux mêmes contrôles d'admission.

## Conséquences

- Le scanner (détecteur pur, cf. ADR-012) n'émet jamais d'intention de mouvement vers `ready` ; il constate les dépôts déjà effectués et vérifie les conditions d'admission (§10).
- Les contrôles d'admission (présence d'une description et de critères d'acceptation) s'appliquent quel que soit le mode de dépôt ; les informations restent modifiables tant que l'analyse n'a pas commencé (§4.2).
- Pour la transition `backlog → ready`, l'initiative demeure humaine : le geste physique est soit un dépôt manuel du dossier, soit une opération déclenchée depuis l'interface Software Factory. Le principe 5 (« les dossiers sont déplacés entre les étapes du workflow par la Software Factory ») continue de gouverner les transitions situées en aval de `ready`.
- Le sort d'un dossier déposé dans `ready` sans satisfaire les contrôles d'admission relève du point §14.13 (gestion des dossiers partiellement déposés dans `ready`), qui reste à spécifier ; cet arbitrage ne le tranche pas.
- Les dépôts et décisions humains concernant `ready` relèvent de la conservation des journaux (§12 : « décisions humaines »).