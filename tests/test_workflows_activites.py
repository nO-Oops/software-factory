"""Jalon E10.5 — activité MoveFolder : primitive partagée avec le lanceur
(``deplacer_fonctionnalite``), idempotence « déjà en place → no-op » (correctif §5.1 :
le mouvement synchrone du lanceur et la phase 1 du workflow ne doivent jamais entrer en
conflit — D40) et gel D41 à l'entrée dans ``analysis``.

Appel direct de la fonction ``@activity.defn`` (callable simple hors contexte Temporal)
— sans serveur ; le câblage réel est testé dans ``test_temporal_integration.py``."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from orchestrator.config import FactorySettings, ProjetInscrit, Settings
from orchestrator.features.contract import FeatureYaml, serialiser
from orchestrator.features.positions import Position
from orchestrator.workflows import activites


@pytest.fixture()
def projet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Settings]:
    racine = tmp_path / "demo"
    for position in Position:
        (racine / str(position)).mkdir(parents=True)
    dossier = racine / "ready" / "f"
    dossier.mkdir()
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    reglages = Settings(
        factory=FactorySettings(projets={"demo": ProjetInscrit(root=racine)})
    )
    # Les activités relisent la configuration à chaque appel (§3.5/D20) — injection
    # déterministe ici ; le chemin réel (SOFTWARE_FACTORY_CONFIG) est exercé en intégration.
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    return racine, reglages


def _journal(racine: Path) -> list[dict[str, Any]]:
    chemin = racine / ".orchestrator" / "journal" / "events.jsonl"
    if not chemin.exists():
        return []
    lignes = chemin.read_text(encoding="utf-8").splitlines()
    return [json.loads(ligne) for ligne in lignes if ligne.strip()]


def test_move_folder_deja_en_place_est_un_noop(projet: tuple[Path, Settings]) -> None:
    # Correctif §5.1 — le lanceur a déjà déplacé synchrone avant l'ouverture : la phase 1
    # du workflow retrouve le dossier en place ; pas de refus, pas de trace fantôme (D24 :
    # aucun mouvement sans trace — ici il n'y a plus de mouvement à tracer).
    racine, _ = projet
    (racine / "ready" / "f").rename(racine / "analysis" / "f")  # déjà à la cible

    resultat = asyncio.run(activites.move_folder("demo", "f", Position.ANALYSIS.value))

    assert resultat == {"source": "analysis", "cible": "analysis"}
    assert _journal(racine) == []  # no-op — aucune trace, aucun gel rejoué
    assert (racine / "analysis" / "f" / "feature.yaml").is_file()  # dossier intact


def test_move_folder_mouvement_nominal_avec_gel(projet: tuple[Path, Settings]) -> None:
    # Chemin nominal — journal d'abord (D24), gel D41 à l'entrée dans analysis,
    # rename atomique sous verrou (primitives §9.3).
    racine, _ = projet

    resultat = asyncio.run(activites.move_folder("demo", "f", Position.ANALYSIS.value))

    assert resultat == {"source": "ready", "cible": "analysis"}
    assert (racine / "analysis" / "f").is_dir() and not (racine / "ready" / "f").exists()
    deplacements = [e for e in _journal(racine) if e["categorie"] == "Déplacements de dossiers"]
    assert [(e["donnees"]["source"], e["donnees"]["cible"]) for e in deplacements] == [
        ("ready", "analysis")
    ]  # journal d'abord (D24) — premier événement écrit
    gels = [
        e for e in _journal(racine)
        if e["categorie"] == "Transitions" and "fige" in e.get("donnees", {})
    ]
    assert len(gels) == 1  # D41 — photographie des exigences gelée
    assert gels[0]["donnees"]["fige"] == {"description": "d", "criteres_acceptation": ["c"]}


def test_move_folder_sans_gel_hors_analysis(projet: tuple[Path, Settings]) -> None:
    # Le gel D41 ne concerne que l'entrée dans analysis (§4.3) — mouvement direct
    # vers une autre étape : trace du déplacement seule.
    racine, _ = projet
    (racine / "ready" / "f").rename(racine / "specifications" / "f")  # en place à specifications

    resultat = asyncio.run(activites.move_folder("demo", "f", Position.ARCHITECTURE.value))

    assert resultat == {"source": "specifications", "cible": "architecture"}
    gels = [e for e in _journal(racine) if "fige" in e.get("donnees", {})]
    assert gels == []  # aucun gel hors analysis (D41)
