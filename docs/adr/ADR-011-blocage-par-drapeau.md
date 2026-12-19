# ADR-011 — Une fonctionnalité bloquée reste physiquement dans son étape, signalée par un drapeau

- **Date** : 2026-12-19
- **Statut** : accepté (décision D11, arbitrage utilisateur — cadrage V2/E10, avant implémentation)
- **Remplacé par** : ADR-021 (décision D21) — `blocked` est devenu nœud du graphe et position du workflow ; la doctrine du drapeau est retirée de la spécification (révision 0.7). Corps inchangé, conformément à la convention du dépôt.

## Contexte

Le cadrage fonctionnel V2 (`specifications/03-Software_Factory_V2_cahier_cadrage_fonctionnel.md`) fait de la position physique le vecteur de l'état métier (§9.2) et décrit un comportement complet du blocage : suspension de l'exécution, gel du projet, intervention puis reprise explicites depuis l'interface (§5.3, §7.3, §8.2). Le statut `blocked` n'a en revanche pas de domicile physique : le catalogue d'étapes du §9.1 ne comporte aucune armoire « blocked », et ce manque ne figure parmi les points restant à spécifier du §14.

Le §8.2 pose déjà que « le dossier reste à sa position dans le workflow jusqu'à ce que la reprise soit autorisée » ; il reste muet sur la manière de signaler cet état. Deux options s'offraient : créer une armoire physique dédiée, ou conserver la position et signaler le blocage par un drapeau.

## Décision

Retenir l'option « drapeau » :

- une fonctionnalité bloquée **conserve sa position physique**, dans le répertoire de l'étape courante ;
- son fichier `feature.yaml` porte un **drapeau de blocage** ;
- un **marqueur latéral** l'accompagne dans le dossier d'étape courant ;
- règle de précédence : **« le drapeau suspend, la position localise »** — le drapeau interdit toute progression, la position indique où reprendre.

Ce choix préserve le §9.2 : le drapeau n'est pas une vérité concurrente de la position, c'est un signal de suspension ; la position reste seule référente pour l'étape.

Le même principe s'applique à la **représentation physique de l'annulation** d'une fonctionnalité (§14.4) : conservation de la position et signalisation par drapeau. La gestion complète de l'annulation reste à spécifier.

## Conséquences

- Le catalogue d'étapes du §9.1 reste inchangé : aucune armoire « blocked » à créer, ni à nettoyer lors de la reprise.
- Débloquer une fonctionnalité revient à retirer le drapeau et le marqueur ; la reprise se déroule depuis l'étape conservée, conformément au §5.3 (autorisation explicite depuis l'interface).
- Tant qu'un drapeau est levé dans un projet, le projet cesse de sélectionner de nouvelles fonctionnalités (§5.3) ; le sélecteur doit ignorer les fonctionnalités drappées.
- Tout lanceur (cf. ADR-012) doit vérifier le drapeau avant tout lancement ou toute transition.
- Le marqueur latéral doit être déclaré comme entrée légitime par les contrôles d'intégrité hérités de la V1+E8 (E8.6), sous peine d'être signalé à tort comme anomalie.
- L'écriture du drapeau et la pose/retrait du marqueur relèvent des primitifs d'écriture sécurisés et atomiques éprouvés en E8.1 (`dir_fd`, `O_NOFOLLOW`, écriture atomique).
- La structure exacte de `feature.yaml` (champ du drapeau) reste soumise au §14.5.