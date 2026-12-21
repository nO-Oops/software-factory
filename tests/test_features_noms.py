"""Jalon E10.1 — Noms de dossiers de fonctionnalités (spécification 03 §4.1, D28).

Vérifie la liste blanche (§4.1) : lettres latines accents compris, chiffres,
espaces, tirets et soulignés ; interdits les caractères de contrôle, la barre
oblique, le point en toute position, les espaces et tirets en bordure, le vide
après suppression des espaces, au-delà de 100 points de code (borne en caractères
de la forme NFC, D41) et les noms réservés des OS. Toute comparaison d'unicité
s'effectue sur la forme canonique NFC avec repli déterministe de la casse ; les
octets physiques ne sont jamais réécrits.
"""

from __future__ import annotations

import pytest

from orchestrator.features.names import (
    MAX_POINTS_CODE,
    NOMS_RESERVES,
    canonique,
    detecter_jumeaux,
    est_jumeau,
    motif_invalidite,
    repli_casse,
)

# ---------------------------------------------------------------------------
# Noms valides
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "nom",
    [
        "authentification",
        "api v2",  # espaces intérieurs autorisés
        "module-test_1",  # tirets et soulignés intérieurs
        "café-french_interface",  # accents latins (NFC)
        "Æon œuf",  # ligatures latines (Latin Extended-A)
        "a" * MAX_POINTS_CODE,  # borne exacte : 100 points de code
        "_souligne_en_bordure",  # seuls espaces et tirets sont interdits en bordure
    ],
)
def test_noms_valides(nom: str) -> None:
    assert motif_invalidite(nom) is None


# ---------------------------------------------------------------------------
# Interdictions §4.1
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nom", ["", " ", "   "])
def test_vide_apres_suppression_des_espaces(nom: str) -> None:
    assert motif_invalidite(nom) == "vide après suppression des espaces"


@pytest.mark.parametrize(
    ("nom", "attendu"),
    [
        (".cache", "U+002E"),  # point en toute position
        ("a.b", "U+002E"),
        ("dir/slash", "U+002F"),  # barre oblique (hors liste blanche de toute façon)
        ("dir\\slash", "U+005C"),  # barre oblique inverse : hors liste blanche
        ("tab\tinterne", "U+0009"),  # caractère de contrôle
        ("nul\0dedans", "U+0000"),  # caractère de contrôle
        ("feature🚀", "U+1F680"),  # emoji : hors lettres latines
        ("cyrillique тест", "U+0442"),  # hors lettres latines
    ],
)
def test_caracteres_interdits(nom: str, attendu: str) -> None:
    motif = motif_invalidite(nom)
    assert motif is not None and "caractère interdit" in motif and attendu in motif


@pytest.mark.parametrize("nom", [" leading-space", "trailing ", "-tiret-debut", "fin-tiret-"])
def test_bordures(nom: str) -> None:
    motif = motif_invalidite(nom)
    assert motif is not None and "bordure" in motif


def test_longueur_borne_100_points_de_code() -> None:
    assert motif_invalidite("a" * MAX_POINTS_CODE) is None  # exactement 100 : valide
    motif = motif_invalidite("a" * (MAX_POINTS_CODE + 1))
    assert motif is not None and "100 points de code" in motif


@pytest.mark.parametrize(
    "nom", ["CON", "con", "Con", "PRN", "AUX", "NUL", "COM1", "com9", "LPT3", "lpt9"]
)
def test_nomes_reserves_os(nom: str) -> None:
    motif = motif_invalidite(nom)
    assert motif is not None and "réservé" in motif


def test_pseudo_reserve_accepte() -> None:
    # « Console » n'est pas un nom réservé : la comparaison est exacte, en repli de casse.
    assert motif_invalidite("Console") is None


def test_inventaire_noms_reserves() -> None:
    assert frozenset(
        {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)}
        | {f"lpt{i}" for i in range(1, 10)}
    ) == NOMS_RESERVES


# ---------------------------------------------------------------------------
# Forme canonique NFC et repli de casse (§4.1, D28)
# ---------------------------------------------------------------------------


def test_nom_nfd_valide_apres_composition() -> None:
    # « café » en NFD (e + U+0301) : la validité est appréciée sur la forme NFC —
    # les formes distinctes mais canoniquement égales sont des jumeaux, pas des
    # noms invalides.
    nfd = "cafe\u0301"  # café décomposé
    assert motif_invalidite(nfd) is None


def test_canonique_compose_sans_muter() -> None:
    nfd = "cafe\u0301"
    assert canonique(nfd) == "caf\u00e9"  # café précomposé (NFC)
    assert nfd != canonique(nfd)  # les octets physiques ne sont jamais réécrits


def test_repli_casse_deterministe() -> None:
    assert repli_casse("Module-A") == repli_casse("module-a")
    assert repli_casse("CAFÉ") == repli_casse(repli_casse("café"))


@pytest.mark.parametrize(
    ("a", "b"), [("Café", "cafe\u0301"), ("Module-A", "module-a"), ("æon", "ÆON")]
)
def test_est_jumeau(a: str, b: str) -> None:
    assert est_jumeau(a, b)


def test_un_nom_n_est_pas_son_propre_jumeau() -> None:
    assert not est_jumeau("module", "module")


# ---------------------------------------------------------------------------
# Collisions et jumeaux (§4.1) — exposés, aucun départage automatique
# ---------------------------------------------------------------------------


def test_jumeaux_nfc_contre_nfd() -> None:
    assert detecter_jumeaux(["Café", "cafe\u0301"]) == [("Café", "cafe\u0301")]


def test_jumeaux_de_casse() -> None:
    assert detecter_jumeaux(["Module-A", "module-a"]) == [("Module-A", "module-a")]


def test_sans_jumeaux() -> None:
    assert detecter_jumeaux(["alpha", "beta", "gamma"]) == []


def test_groupes_tries_ordre_deterministe() -> None:
    groupes = detecter_jumeaux(["zeta", "Alpha", "alpha", "ZETA"])
    assert groupes == [("Alpha", "alpha"), ("ZETA", "zeta")]  # tri par points de code


def test_amas_de_trois_formes() -> None:
    # NFC, NFD et casse : trois formes physiques d'une même clé d'unicité.
    groupes = detecter_jumeaux(["café", "cafe\u0301", "CAFÉ"])
    assert len(groupes) == 1 and len(groupes[0]) == 3
