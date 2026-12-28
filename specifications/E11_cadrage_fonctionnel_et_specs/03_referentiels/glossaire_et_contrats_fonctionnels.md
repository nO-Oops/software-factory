# Glossaire et contrats fonctionnels E11

| Terme | Définition |
|---|---|
| Position métier | Position déterminée par l'emplacement du dossier sous `states/` ; filesystem autoritaire. |
| État d'orchestration | État technique du workflow Temporal ; ne remplace pas la position métier. |
| Run / exécution | Une invocation de Recipe identifiée par un `run_id`. |
| Snapshot qualité | Copie immuable des contrôles et paramètres applicables au lancement d'une étape. |
| Preuve | Résultat vérifiable associé à un contrôle : sortie de commande, rapport, hash, référence de fichier ou décision humaine. |
| Alerte | Signal opérationnel historisé, actif ou résolu, avec gravité et références. |
| Diagnostic | Observation de santé ou de cohérence sans modification d'état métier. |
| Réconciliation | Comparaison des sources suivie éventuellement de corrections explicitement approuvées. |
| Recipe candidate | Version déposée mais non encore publiée/disponible. Le workflow exact de statuts reste à concevoir. |
| Version publiée | Version write-once, identifiée par son bundle, son libellé et son hash. |
| Donnée périmée | Dernière valeur valide conservée mais dont la fraîcheur ne peut plus être garantie. |
| Contrôle obligatoire | Contrôle dont l'échec ou l'absence d'exécution interdit la progression. |

## Contrat de statut qualité minimal

Les états fonctionnels retenus sont `passed`, `failed`, `not_run`, `awaiting_human` et `not_applicable`. Les libellés techniques définitifs et le schéma sérialisé sont à arrêter en conception. `not_applicable` n'est admis que si le référentiel l'autorise et qu'une justification est enregistrée.

## Contrat de santé minimal

Une vérification doit au minimum distinguer :
- sain : test de disponibilité réussi ;
- dégradé : disponible mais fonctionnement partiel ou avertissement ;
- indisponible : échec explicite de connexion ou de service ;
- inconnu : impossible de conclure.

Une vérification non exécutée ou échouée ne doit jamais être interprétée comme saine.
