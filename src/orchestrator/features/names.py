"""Noms de dossiers de fonctionnalités (§4.1) — validité, forme canonique, jumeaux.

Règles de la spécification 03 §4.1 et décision D28 :

- liste blanche : lettres latines accents compris, chiffres, espaces, tirets et
  soulignés ; sont interdits les caractères de contrôle, la barre oblique, le
  point en toute position, les espaces et tirets en bordure, le vide après
  suppression des espaces, tout nom dépassant 100 points de code et les noms
  réservés par les systèmes d'exploitation (CON, PRN, AUX, NUL, COM1–COM9,
  LPT1–LPT9) ;
- toute comparaison d'égalité ou d'unicité s'effectue sur la forme canonique NFC
  avec repli déterministe de la casse ; les octets physiques d'un dossier ne sont
  jamais réécrits (« on canonlise pour comparer, pas pour muter », le renommage
  restant interdit) ;
- l'unicité est appréciée au sein du projet ; les couples de jumeaux sont exposés
  et les deux dossiers ne sont pas admis tant qu'une disposition humaine n'est pas
  intervenue — aucun départage automatique n'est prévu.

La borne de 100 points de code s'exprime en caractères (décision D41) :
``len(NFC(nom)) ≤ 100`` ; aucune traduction en octets n'est imposée (les limites
filesystem demeurent des limites OS, documentées).

Note d'implémentation : la whitelist « lettres latines » est matérialisée par des
plages Unicode curées couvrant les blocs latins majeurs (Latin-1 Supplement,
Extended-A/B/C et Additional) ; la validité est appréciée sur la forme NFC — les
accents NFD sont composés avant contrôle, de sorte qu'un nom déposé en NFD reste
valide (les formes distinctes mais canoniquement égales sont des jumeaux, pas des
noms invalides).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable

#: Borne §4.1 — 100 points de code de la forme NFC (décision D41).
MAX_POINTS_CODE = 100

#: Noms réservés par les systèmes d'exploitation (§4.1) — comparaison ignore la
#: casse (doctrine Windows : CON, PRN, AUX, NUL, COM1–COM9, LPT1–LPT9).
NOMS_RESERVES: frozenset[str] = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)

#: Plages Unicode matérialisant « lettres latines, accents compris » (§4.1).
_RANGES_LATINS: tuple[tuple[int, int], ...] = (
    (0x0041, 0x005A),  # A–Z
    (0x0061, 0x007A),  # a–z
    (0x00C0, 0x00D6),  # À–Ö (Latin-1 Supplement ; × U+00D7 exclu)
    (0x00D8, 0x00F6),  # Ø–ö (÷ U+00F7 exclu)
    (0x00F8, 0x00FF),  # ø–ÿ
    (0x0100, 0x017F),  # Latin Extended-A (æ, œ, Ł…)
    (0x0180, 0x024F),  # Latin Extended-B
    (0x1E00, 0x1EFF),  # Latin Extended Additional
    (0x2C60, 0x2C7F),  # Latin Extended-C
)

_CARACTERES_STRUCTURELS: frozenset[str] = frozenset({" ", "-", "_"})


def canonique(nom: str) -> str:
    """Forme canonique NFC — pour comparer, jamais pour muter les octets (§4.1)."""
    return unicodedata.normalize("NFC", nom)


def repli_casse(nom: str) -> str:
    """Clé d'unicité déterministe (§4.1, D28) : forme NFC + repli de casse."""
    return canonique(nom).casefold()


def _caractere_autorise(caractere: str) -> bool:
    """Liste blanche §4.1 : structurels, chiffres décimaux, lettres latines."""
    if caractere in _CARACTERES_STRUCTURELS:
        return True
    if unicodedata.category(caractere) == "Nd":  # chiffres décimaux
        return True
    point = ord(caractere)
    return any(debut <= point <= fin for debut, fin in _RANGES_LATINS)


def motif_invalidite(nom: str) -> str | None:
    """§4.1 — retourne le premier motif d'invalidité, ou ``None`` si le nom est valide.

    Les contrôles s'appliquent dans un ordre déterministe (vide → caractères →
    bordures → longueur → réservés) ; les motifs sont formulés pour la journalisation
    (§12, catégorie « Refus et motifs ») sans jamais contenir d'octets ambigus :
    un caractère interdit est signalé par son point de code.
    """
    if not nom.strip(" "):
        return "vide après suppression des espaces"
    forme = canonique(nom)  # validité appréciée sur la forme NFC (§4.1, D28)
    for caractere in forme:
        if not _caractere_autorise(caractere):
            return f"caractère interdit (U+{ord(caractere):04X})"
    if nom[0] in " -" or nom[-1] in " -":
        return "espace ou tiret en bordure"
    if len(forme) > MAX_POINTS_CODE:
        return f"dépasse {MAX_POINTS_CODE} points de code"
    if repli_casse(nom) in NOMS_RESERVES:
        return "nom réservé par les systèmes d'exploitation"
    return None


def est_jumeau(nom_a: str, nom_b: str) -> bool:
    """§4.1 — deux noms physiques distincts équivalents en NFC + repli de casse."""
    return nom_a != nom_b and repli_casse(nom_a) == repli_casse(nom_b)


def detecter_jumeaux(noms: Iterable[str]) -> list[tuple[str, ...]]:
    """§4.1 « Collisions et jumeaux » — groupes de noms physiques équivalents.

    Deux dossiers d'un même répertoire ne peuvent porter des noms strictement
    identiques ; l'attention porte sur les équivalences : formes Unicode distinctes
    mais canoniquement égales (NFC contre NFD) ou casse différente. Chaque groupe
    de deux noms physiques distincts ou plus est un couple (ou amas) de jumeaux :
    les dossiers concernés ne sont pas admis tant qu'une disposition humaine n'est
    pas intervenue — annulation (§4.5) ou suppression de l'un des deux, aucun
    départage automatique. Les groupes sont retournés triés (ordre déterministe
    pour la journalisation et l'interface).
    """
    groupes: dict[str, set[str]] = {}
    for nom in noms:
        groupes.setdefault(repli_casse(nom), set()).add(nom)
    return sorted(tuple(sorted(groupe)) for groupe in groupes.values() if len(groupe) > 1)
