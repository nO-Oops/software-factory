# ADR-007 — Entrées strictes (`extra="forbid"`)

- **Date** : 2026-12-18
- **Statut** : accepté (décision D7)

## Contexte

Les payloads JSON et les manifestes YAML peuvent contenir des champs inconnus
(frappe de clavier, anciens formats, tentatives de schéma divergent). Il
fallait choisir entre tolérance silencieuse et rigueur.

## Décision

Tous les modèles d'**entrée** interdisent les champs inconnus
(`ConfigDict(extra="forbid")`) : `ProjectCreate`, `ProjectUpdate`,
`StatusChangeRequest`, et le modèle complet `Project` relu du disque.

Exception documentée : `ProjectSummary`, projection de **sortie**, tolère les
attributs supplémentaires (`extra="ignore"`, `from_attributes=True`).

## Conséquences

- Les coquilles remontent immédiatement en HTTP 422 plutôt que d'être
  perdues silencieusement.
- Un manifeste corrompu ou d'un autre schéma est rejeté proprement
  (`CorruptProjectDataError` → 422) et signalé par `/integrity`.
- Toute migration de schéma devra prévoir une étape d'assouplissement
  explicite (lecture tolérante puis resérialisation stricte).
