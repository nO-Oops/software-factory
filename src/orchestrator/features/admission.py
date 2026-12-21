"""Admission dans ``ready`` (§4.2) — verdicts recalculés, jamais stockés (D27).

Avant d'admettre une fonctionnalité dans ``ready``, Software Factory vérifie :

- une **description** (présente, non vide après suppression des espaces) ;
- des **critères d'acceptation** (liste non vide) ;
- un **nom de dossier valide** (§4.1, D28) — et l'absence de jumeau : deux dossiers
  équivalents ne sont pas admis tant qu'une disposition humaine n'est pas intervenue.

Un dossier dont la description ou les critères sont absents, vides ou illisibles, ou
dont le fichier comporte une clé inconnue (§9.4, décision D7), n'est pas admis : il
n'est pas électible (§5.2) et attend une disposition humaine (quatre voies de remède,
§4.2). Le verdict est **recalculé à chaque tick** du scanner (E10.4) ; aucun état
supplémentaire n'est stocké, conformément au contrat du §9.4 (doctrine D27 : le
calculé-non-stocké). Les motifs sont formulés pour la journalisation (§12, catégorie
« Refus et motifs ») et l'interface (§13).

Ce module fournit la logique pure (évaluations sans effet de bord) et l'évaluation
complète d'un dossier présenté en ``ready`` (lecture seule) ; le câblage au scanner
périodique et la consignation des constats persistants (D31) relèvent d'E10.4.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from orchestrator.features.contract import FeatureYaml, decharger
from orchestrator.features.names import motif_invalidite

#: Nom du fichier descriptif au contrat clos (§9.1, §9.4).
FICHIER_CONTRAT = "feature.yaml"


@dataclass(frozen=True)
class VerdictAdmission:
    """Verdict d'admission recalculé (§4.2) — admis ou motifs de refus."""

    admis: bool
    motifs: tuple[str, ...] = ()


def evaluer_admission(
    nom_dossier: str,
    document: FeatureYaml | None,
    motif_lecture: str | None = None,
    *,
    est_jumeau: bool = False,
) -> VerdictAdmission:
    """Évaluation pure (§4.2) — nom, document parsé ou échec de lecture constaté.

    - ``document`` : contrat §9.4 déjà parsé, ou ``None`` si absent ;
    - ``motif_lecture`` : renseigné quand le fichier est illisible ou non conforme
      (YAML invalide, clé inconnue D7) — il prime sur le contenu ;
    - ``est_jumeau`` : le nom est équivalent (NFC + casse) à celui d'un autre dossier
      du même répertoire (§4.1) — détecté au niveau répertoire par le scanner (E10.4),
      transmis ici en drapeau ; les deux dossiers ne sont pas admis tant qu'une
      disposition humaine n'est pas intervenue.
    """
    motifs: list[str] = []

    motif_nom = motif_invalidite(nom_dossier)
    if motif_nom is not None:
        motifs.append(f"nom de dossier invalide : {motif_nom}")

    if est_jumeau:
        motifs.append(
            "nom équivalent à celui d'un autre dossier du même répertoire — "
            "disposition humaine requise (§4.1)"
        )

    if motif_lecture is not None:
        motifs.append(f"fichier descriptif illisible ou non conforme : {motif_lecture}")
    elif document is None:
        motifs.append(f"{FICHIER_CONTRAT} absent")
    else:
        if not (document.description and document.description.strip()):
            motifs.append("description absente ou vide")
        if not document.criteres_acceptation:  # None ou liste vide — §4.2 « absents, vides »
            motifs.append("critères d'acceptation absents ou vides")

    return VerdictAdmission(admis=not motifs, motifs=tuple(motifs))


def evaluer_dossier_ready(dossier: Path) -> VerdictAdmission:
    """Évaluation complète d'un dossier présenté en ``ready`` — lecture seule.

    Enchaîne les contrôles du §4.2 sur le filesystem : nom (§4.1), présence et
    lisibilité du ``feature.yaml``, contrat clos (§9.4, D7), description et critères
    non vides. La détection des jumeaux (au niveau du répertoire) relève de l'appelant
    (§4.1, scanner E10.4) ; ce helper évalue le dossier isolé.
    """
    nom = dossier.name
    chemin = dossier / FICHIER_CONTRAT
    document: FeatureYaml | None = None
    motif_lecture: str | None = None

    if chemin.is_file():
        try:
            texte = chemin.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            motif_lecture = "illisible"
        else:
            try:
                document = decharger(texte)
            except yaml.YAMLError:
                motif_lecture = "YAML invalide"
            except ValidationError as exc:
                erreurs = exc.errors()
                premier = erreurs[0].get("msg", "invalide") if erreurs else "invalide"
                motif_lecture = f"contrat §9.4 non respecté ({premier})"

    return evaluer_admission(nom, document, motif_lecture)
