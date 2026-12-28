"""E11-F06 — Catalogue et administration des Recipes (tests Tier 1).

Couvre : inventaire honnête du stock atelier (résolution D42 réutilisée, espace
réservé ADR-073 ignoré, liens symboliques écartés §11.3), fiche détaillée avec
manifeste haché (CA-1/CA-2), cycle de vie clos des candidates par rejeu du flux
append-only ``_publications.jsonl`` (ADR-070/ADR-073) — dépôt, contrôles
automatiques (structurels + oracles injectés), validation/refus humains explicites
(CA-3/CA-4), publication write-once, indisponibilité/remise à disposition tracées
(D19/CA-6), exclusion au point de lancement (garde ``run_recipe``), tolérance aux
flux corrompus — et les écrans web (liste, fiche, dépôt multipart, actions).

Déterminisme : aucun binaire Goose invoqué (validateurs injectés), aucun serveur
Temporal, configuration temporaire via ``SOFTWARE_FACTORY_CONFIG``.
"""

from __future__ import annotations

import io
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from orchestrator.api.main import create_app
from orchestrator.pilote import catalogue as cat

RECIPE_VALIDE = "title: Demo\ninstructions: Faire quelque chose.\nsub_recipes: []\n"


def _valide(dossier: Path) -> str:
    return "valide"


def _invalide(dossier: Path) -> str:
    return "invalide : schéma inconnu"


def _oracle_absent(dossier: Path) -> str:
    return "indisponible"


def _stock_publie(tmp_path: Path, nom: str = "recette-demo", libelle: str = "v1") -> Path:
    stock = tmp_path / "stock"
    dossier = stock / nom / libelle
    dossier.mkdir(parents=True)
    (dossier / "recipe.yaml").write_text(RECIPE_VALIDE, encoding="utf-8")
    return stock


# -- Inventaire ------------------------------------------------------------------------------


def test_inventaire_stock_absent_etat_honnete(tmp_path: Path) -> None:
    """Un stock absent n'est pas une anomalie (il peut précéder sa première
    publication) — listes vides, motif nul, aucune exception."""
    inventaire = cat.inventorier(tmp_path / "introuvable")

    assert inventaire.bundles == () and inventaire.candidats == ()
    assert inventaire.motif is None and inventaire.anomalies == ()


def test_inventaire_version_ancienne_au_flux(tmp_path: Path) -> None:
    stock = _stock_publie(tmp_path)

    inventaire = cat.inventorier(stock)

    version = inventaire.bundles[0].versions[0]
    assert version.bundle == "recette-demo" and version.libelle == "v1"
    assert version.disponible is True
    assert "antérieure au flux" in version.statut_affiche  # le disque fait foi, le flux est muet
    assert version.titre == "Demo"
    assert version.empreinte is not None and len(version.empreinte) == 64
    assert version.nombre_fichiers == 1


def test_inventaire_ignor_espace_reserve_adr073(tmp_path: Path) -> None:
    """Le flux ``_publications.jsonl`` et le répertoire ``_candidats/`` vivent à la
    racine du stock (ADR-073) — ils ne doivent jamais produire d'anomalies d'agencement."""
    stock = _stock_publie(tmp_path)
    (stock / cat.FLUX_PUBLICATIONS).write_text("", encoding="utf-8")
    candidat = stock / cat.SOUS_CANDIDATS / "abcdef"
    candidat.mkdir(parents=True)
    (candidat / "recipe.yaml").write_text(RECIPE_VALIDE, encoding="utf-8")

    inventaire = cat.inventorier(stock)

    assert inventaire.anomalies == ()
    assert [b.nom for b in inventaire.bundles] == ["recette-demo"]


def test_inventaire_anomalie_agencement_affichee(tmp_path: Path) -> None:
    """Un fichier hors agencement reste affiché honnêtement (jamais corrigé en silence)."""
    stock = _stock_publie(tmp_path)
    (stock / "note.txt").write_text("hors sujet\n", encoding="utf-8")

    inventaire = cat.inventorier(stock)

    assert any("hors agencement" in a for a in inventaire.anomalies)


def test_inventaire_version_lien_symbolique_ecartee(tmp_path: Path) -> None:
    """§11.3 — une version liée par lien symbolique n'est ni suivie ni inventoriée."""
    stock = _stock_publie(tmp_path)
    ailleurs = tmp_path / "ailleurs"
    ailleurs.mkdir()
    (ailleurs / "recipe.yaml").write_text(RECIPE_VALIDE, encoding="utf-8")
    (stock / "recette-demo" / "v-lien").symlink_to(ailleurs, target_is_directory=True)

    inventaire = cat.inventorier(stock)

    assert [v.libelle for v in inventaire.bundles[0].versions] == ["v1"]
    assert cat.detail_version(stock, "recette-demo", "v-lien") is None


# -- Fiche détaillée --------------------------------------------------------------------------


def test_detail_version_manifeste_et_metadonnees(tmp_path: Path) -> None:
    import hashlib

    stock = _stock_publie(tmp_path)
    (stock / "recette-demo" / "v1" / "specifications").mkdir()
    cadre = stock / "recette-demo" / "v1" / "specifications" / "cadre.md"
    cadre.write_text("# Cadre\n", encoding="utf-8")

    detail = cat.detail_version(stock, "recette-demo", "v1")

    assert detail is not None
    assert detail.titre == "Demo"
    assert detail.instructions_extrait == "Faire quelque chose."
    chemins = {f.chemin for f in detail.fichiers}
    assert chemins == {"recipe.yaml", "specifications/cadre.md"}
    attendu = hashlib.sha256(RECIPE_VALIDE.encode("utf-8")).hexdigest()
    ligne = next(f for f in detail.fichiers if f.chemin == "recipe.yaml")
    assert ligne.sha256 == attendu and ligne.octets == len(RECIPE_VALIDE.encode("utf-8"))
    assert detail.empreinte is not None and len(detail.empreinte) == 64
    assert detail.historique == ()  # flux muet — antérieure à E11


@pytest.mark.parametrize(
    "bundle, libelle",
    [("INVA LIDE!", "v1"), ("recette-demo", "../etc"), ("?',", "v1")],
)
def test_detail_identifiants_invalides_retournent_none(
    tmp_path: Path, bundle: str, libelle: str
) -> None:
    stock = _stock_publie(tmp_path)
    assert cat.detail_version(stock, bundle, libelle) is None


def test_detail_version_inconnue_none(tmp_path: Path) -> None:
    stock = _stock_publie(tmp_path)
    assert cat.detail_version(stock, "recette-demo", "v9") is None


# -- Dépôt et contrôles automatiques -----------------------------------------------------------


def test_depot_succes_statut_et_emplacement(tmp_path: Path) -> None:
    """Dépôt valide → candidate écrite sous ``_candidats/``, événements ``deposee``
    puis ``controles_reussis``, libellé auto attribué par bundle, RIEN au stock publié."""
    stock = _stock_publie(tmp_path)

    resultat = cat.deposer_candidate(
        stock, "recette-suite", "", {"recipe.yaml": RECIPE_VALIDE}, validateur=_valide
    )

    assert resultat.deposee is True
    assert resultat.libelle == "v1"  # premier « vN » libre DU BUNDLE déposé (ici naissant)
    assert resultat.statut == "controles_reussis"
    assert resultat.validation == "valide"
    assert (stock / cat.SOUS_CANDIDATS / str(resultat.candidate_id) / "recipe.yaml").exists()
    assert not (stock / "recette-suite").exists()  # aucune publication sans validation humaine
    evenements, motif = cat.lire_flux(stock)
    assert motif is None
    assert [e.statut for e in evenements] == ["deposee", "controles_reussis"]
    assert all(e.candidate_id == resultat.candidate_id for e in evenements)


def test_depot_controle_structurel_echoue_oracle_non_invoque(tmp_path: Path) -> None:
    """Un YAML invalide échoue au contrôle structurel — l'oracle n'est pas invoqué
    (coût nul d'abord), statut ``controles_echoues``, candidate conservée."""
    stock = _stock_publie(tmp_path)
    appelee = False

    def espion(dossier: Path) -> str:
        nonlocal appelee
        appelee = True
        return "valide"

    resultat = cat.deposer_candidate(
        stock, "recette-cassee", "v1", {"recipe.yaml": "[pas uncarte\n"}, validateur=espion
    )

    assert resultat.deposee is True
    assert resultat.statut == "controles_echoues"
    assert "structurel" in (resultat.motif or "")
    assert appelee is False


def test_depot_oracle_invalide_bloque_la_publication(tmp_path: Path) -> None:
    """CA-3 — un contrôle automatique échoué interdit la publication."""
    stock = _stock_publie(tmp_path)

    depot = cat.deposer_candidate(
        stock, "recette-oraculaire", "v1", {"recipe.yaml": RECIPE_VALIDE}, validateur=_invalide
    )
    assert depot.statut == "controles_echoues"
    approbation = cat.approuver_candidate(stock, str(depot.candidate_id))
    assert approbation.ok is False and "contrôles" in (approbation.motif or "")
    publication = cat.publier_candidate(
        stock, str(depot.candidate_id), repertoire_logs=tmp_path / "logs"
    )
    assert publication.ok is False  # jamais publiée sans contrôles réussis + validation


def test_depot_oracle_absent_mention_explicite(tmp_path: Path) -> None:
    """D38 pt 4 — binaire absent : la candidate progresse avec mention EXPLICITE
    « indisponible », jamais un silence trompeur."""
    stock = _stock_publie(tmp_path)

    resultat = cat.deposer_candidate(
        stock, "recette-sans-oracle", "v1", {"recipe.yaml": RECIPE_VALIDE},
        validateur=_oracle_absent,
    )

    assert resultat.statut == "controles_reussis"
    assert resultat.validation == "indisponible"


@pytest.mark.parametrize(
    "bundle, fichiers, attente",
    [
        ("BUNDLE INVALIDE!", {"recipe.yaml": RECIPE_VALIDE}, "bundle invalide"),
        ("ok", {"autre.yaml": RECIPE_VALIDE}, "point d'entrée"),
        ("ok", {"recipe.yaml": RECIPE_VALIDE, "../pirate.yaml": "x"}, "chemin refusé"),
        ("ok", {"recipe.yaml": RECIPE_VALIDE, "/absolu.yaml": "x"}, "chemin refusé"),
    ],
)
def test_depot_gardes_refus_avant_ecriture(
    tmp_path: Path, bundle: str, fichiers: dict[str, str], attente: str
) -> None:
    """Garde-fous miroir de ``publier_recipe`` — refus honnêtes, rien n'est écrit."""
    stock = _stock_publie(tmp_path)

    resultat = cat.deposer_candidate(stock, bundle, "v9", fichiers, validateur=_valide)

    assert resultat.deposee is False
    assert attente in (resultat.motif or "")
    assert not (stock / cat.SOUS_CANDIDATS).exists()


def test_depot_version_deja_publiee_refuse_tot(tmp_path: Path) -> None:
    """Write-once anticipé — déposer sur une version publiée existante est refusé tôt."""
    stock = _stock_publie(tmp_path)

    resultat = cat.deposer_candidate(
        stock, "recette-demo", "v1", {"recipe.yaml": RECIPE_VALIDE}, validateur=_valide
    )

    assert resultat.deposee is False and "existe déjà" in (resultat.motif or "")


# -- Cycle de vie complet (ADR-070) ------------------------------------------------------------


def _depoter_validee(stock: Path, tmp_path: Path, nom: str = "recette-suite") -> str:
    depot = cat.deposer_candidate(
        stock, nom, "", {"recipe.yaml": RECIPE_VALIDE}, validateur=_valide
    )
    assert depot.deposee and depot.statut == "controles_reussis"
    assert cat.approuver_candidate(stock, str(depot.candidate_id)).ok is True
    return str(depot.candidate_id)


def test_cycle_complet_depot_validation_publication(tmp_path: Path) -> None:
    """Chaîne complète : déposée → contrôles réussis → validée → publiée ; la version
    apparaît au stock avec son empreinte, le flux porte l'historique clos."""
    stock = _stock_publie(tmp_path)
    logs = tmp_path / "logs-globaux"

    cid = _depoter_validee(stock, tmp_path)
    publication = cat.publier_candidate(
        stock, cid, repertoire_logs=logs, validateur=_valide
    )

    assert publication.ok is True and publication.statut == "publiee"
    assert (stock / "recette-suite" / "v1" / "recipe.yaml").exists()
    assert logs.joinpath("config-changes.jsonl").exists()  # traçage global D46/ADR-046
    inventaire = cat.inventorier(stock)
    noms = {(b.nom, v.libelle) for b in inventaire.bundles for v in b.versions}
    assert ("recette-suite", "v1") in noms
    detail = cat.detail_version(stock, "recette-suite", "v1")
    assert detail is not None
    statuts = [e.statut for e in detail.historique]
    assert statuts.count("publiee") == 1  # événement de version porté par la publication


def test_publication_sans_validation_refusee_ca4(tmp_path: Path) -> None:
    """CA-4 — sans approbation humaine explicite, aucune candidate n'est publiée."""
    stock = _stock_publie(tmp_path)
    depot = cat.deposer_candidate(
        stock, "recette-suite", "", {"recipe.yaml": RECIPE_VALIDE}, validateur=_valide
    )

    publication = cat.publier_candidate(
        stock, str(depot.candidate_id), repertoire_logs=tmp_path / "logs", validateur=_valide
    )

    assert publication.ok is False and "validation humaine" in (publication.motif or "")
    assert not (stock / "recette-suite").exists()


def test_refus_humain_conserve_la_candidate_consultable(tmp_path: Path) -> None:
    stock = _stock_publie(tmp_path)
    depot = cat.deposer_candidate(
        stock, "recette-refusee", "", {"recipe.yaml": RECIPE_VALIDE}, validateur=_valide
    )

    refus = cat.refuser_candidate(stock, str(depot.candidate_id), "trop fragile")

    assert refus.ok is True and refus.statut == "refusee"
    assert not (stock / "recette-refusee").exists()  # jamais publiée
    assert (stock / cat.SOUS_CANDIDATS / str(depot.candidate_id) / "recipe.yaml").exists()
    assert cat.inventorier(stock).candidats == ()  # terminée — sortie de la file d'attente
    second = cat.refuser_candidate(stock, str(depot.candidate_id))
    assert second.ok is False  # pas de double refus


def test_actions_sur_candidates_inconnues_refus_honnetes(tmp_path: Path) -> None:
    stock = _stock_publie(tmp_path)
    for action in (
        lambda: cat.approuver_candidate(stock, "inexistante"),
        lambda: cat.refuser_candidate(stock, "inexistante"),
        lambda: cat.publier_candidate(stock, "inexistante", repertoire_logs=tmp_path / "l"),
    ):
        resultat = action()
        assert resultat.ok is False and "inconnue" in (resultat.motif or "")


# -- Disponibilité (D19/CA-6) ------------------------------------------------------------------


def test_indisponibilite_cycle_complet_tracer_et_reversible(tmp_path: Path) -> None:
    stock = _stock_publie(tmp_path)

    assert cat.sonder_disponibilite(stock, "recette-demo", "v1") is True
    marque = cat.marquer_indisponible(stock, "recette-demo", "v1")
    assert marque.ok is True
    assert cat.sonder_disponibilite(stock, "recette-demo", "v1") is False
    assert (stock / "recette-demo" / "v1" / "recipe.yaml").exists()  # jamais supprimée
    deja = cat.marquer_indisponible(stock, "recette-demo", "v1")
    assert deja.ok is False and "déjà indisponible" in (deja.motif or "")
    remise = cat.remettre_disponible(stock, "recette-demo", "v1")
    assert remise.ok is True
    assert cat.sonder_disponibilite(stock, "recette-demo", "v1") is True
    inventaire = cat.inventorier(stock)
    assert "remis à disposition" in inventaire.bundles[0].versions[0].statut_affiche


def test_marques_portees_par_version_seules(tmp_path: Path) -> None:
    """Une marque de disponibilité portée par une candidate ne concerne PAS la
    version homonyme publiée (périmètre ``candidate_id`` nul)."""
    stock = _stock_publie(tmp_path)
    cat.consigner_evenement(stock, bundle="recette-demo", libelle="v1",
                            statut="indisponible", candidate_id="fausse-cle")

    assert cat.sonder_disponibilite(stock, "recette-demo", "v1") is True


def test_sonde_et_marques_refusent_faute_de_preuve_si_flux_corrompu(tmp_path: Path) -> None:
    """Doctrine d'intégrité — un flux illisible rend la disponibilité indéterminée
    (``None``) ; marques et validations sont refusées faute de preuve (§11)."""
    stock = _stock_publie(tmp_path)
    with open(stock / cat.FLUX_PUBLICATIONS, "a", encoding="utf-8") as cours:
        cours.write("{ligne cassee\n")

    assert cat.sonder_disponibilite(stock, "recette-demo", "v1") is None
    assert cat.marquer_indisponible(stock, "recette-demo", "v1").ok is False
    assert cat.approuver_candidate(stock, "quelle").ok is False
    inventaire = cat.inventorier(stock)
    assert any("non rejouable" in a for a in inventaire.anomalies)


def test_extraire_identifiants_formes_valides_et_invalides() -> None:
    assert cat.extraire_identifiants("recette-demo@v1") == ("recette-demo", "v1")
    assert cat.extraire_identifiants("recette-demo@v1#abcd1234") == ("recette-demo", "v1")
    assert cat.extraire_identifiants("sans-arobase") is None
    assert cat.extraire_identifiants("@v1") is None
    assert cat.extraire_identifiants("recette-demo@") is None
    assert cat.extraire_identifiants("ESPACE INTERDIT@v1") is None


# -- Garde au lancement (ADR-070 pt 4) ---------------------------------------------------------


class EspionExecuteur:
    nom = "espion"

    def __init__(self) -> None:
        self.lance: list[str] = []

    def lancer(self, reference: str, dossier: Path, parametres: dict[str, str],
               sur_metadonnees: Any = None) -> str:
        self.lance.append(reference)
        return "handle"

    def surveiller(self, handle: str):
        from orchestrator.executors.contrat import ResultatExecution

        return ResultatExecution(succes=True)

    def arreter(self, handle: str) -> None:
        return None


@pytest.fixture
def projet_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Path, Path, EspionExecuteur]]:
    """Projet prêt à lancer ANALYSIS avec ``recette-demo@v1`` mappé au stock."""
    from orchestrator.config import FactorySettings, ProjetInscrit, Settings, WorkflowGlobal
    from orchestrator.features.contract import FeatureYaml, serialiser
    from orchestrator.features.positions import Position
    from orchestrator.workflows import activites

    racine = tmp_path / "demo"
    for position in Position:
        (racine / "states" / str(position)).mkdir(parents=True)
    dossier = racine / "states" / "ready" / "f"
    dossier.mkdir()
    (dossier / "feature.yaml").write_text(
        serialiser(FeatureYaml(description="d", criteres_acceptation=["c"])), encoding="utf-8"
    )
    stock = _stock_publie(tmp_path)
    reglages = Settings(
        factory=FactorySettings(
            projets={"demo": ProjetInscrit(root=racine)},
            workflow=WorkflowGlobal(recipes={Position.ANALYSIS: "recette-demo@v1"}),
        )
    )
    monkeypatch.setattr(activites, "_reglages_factory", lambda: reglages.factory)
    monkeypatch.setattr(activites, "_racine", lambda slug: racine)
    storage = tmp_path / "storage"
    storage.mkdir()
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(
        yaml.safe_dump({
            "storage": {"projects_root": str(storage), "recipes_root": str(stock)},
            "logging": {"root": str(tmp_path / "logs")},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    espion = EspionExecuteur()
    monkeypatch.setattr(activites, "_executeur_en_service", lambda r: espion)
    yield racine, stock, espion


def test_lancement_permis_quand_version_disponible(projet_gate: tuple) -> None:
    import asyncio

    from orchestrator.features.positions import Position
    from orchestrator.workflows import activites

    racine, _, espion = projet_gate
    resultat = asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))

    assert resultat["succes"] is True
    assert espion.lance == ["recette-demo@v1"]
    assert racine.exists()


def test_lancement_refuse_si_version_marquee_indisponible(projet_gate: tuple) -> None:
    """ADR-070 pt 4 — exclusion IMMÉDIATE au point de lancement, motif fonctionnel
    non rechargeable ; l'exécuteur n'est jamais sollicité."""
    import asyncio

    from temporalio.exceptions import ApplicationError

    from orchestrator.features.positions import Position
    from orchestrator.workflows import activites

    _, stock, espion = projet_gate
    assert cat.marquer_indisponible(stock, "recette-demo", "v1").ok is True

    with pytest.raises(ApplicationError) as captation:
        asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))

    assert "indisponible" in str(captation.value)
    assert captation.value.non_retryable is True
    assert espion.lance == []


def test_lancement_refuse_faute_de_preuve_si_flux_illisible(projet_gate: tuple) -> None:
    import asyncio

    from temporalio.exceptions import ApplicationError

    from orchestrator.features.positions import Position
    from orchestrator.workflows import activites

    _, stock, _ = projet_gate
    with open(stock / cat.FLUX_PUBLICATIONS, "a", encoding="utf-8") as cours:
        cours.write("{casse\n")

    with pytest.raises(ApplicationError) as captation:
        asyncio.run(activites.run_recipe("demo", "f", Position.ANALYSIS.value))

    assert "faute de preuve" in str(captation.value)


# -- Écrans web --------------------------------------------------------------------------------


class FauxLanceurMinimal:
    async def signaler(
        self, slug: str, nom: str, signal_name: str, payload: dict[str, str]
    ) -> bool:
        return False

    async def porte_humaine(self, slug: str, nom: str) -> dict[str, str] | None:
        return None

    async def workflows_ouverts(self, slug: str) -> list[str]:
        return []


@pytest.fixture
def usine_catalogue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SimpleNamespace]:
    stock = _stock_publie(tmp_path)
    storage = tmp_path / "storage"
    storage.mkdir()
    chemin_config = tmp_path / "config.yaml"
    chemin_config.write_text(
        yaml.safe_dump({
            "storage": {"projects_root": str(storage), "recipes_root": str(stock)},
            "logging": {"root": str(tmp_path / "logs")},
            "factory": {"scan_interval_s": 60, "projets": {}},
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(chemin_config))
    # Hermétisme Tier 1 — l'oracle Goose réel de la machine hôte ne doit jamais
    # influencer un test : binaire considéré absent (mention explicite D38 pt 4).
    import orchestrator.features.publication as publication_module

    monkeypatch.setattr(publication_module, "_goose", lambda arguments: None)
    app = create_app()
    app.state.usine_lanceur = FauxLanceurMinimal()
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, stock=stock, tmp=tmp_path)


def test_page_catalogue_inventaire_et_navigation(usine_catalogue: SimpleNamespace) -> None:
    corps = usine_catalogue.client.get("/usine/recipes").text

    assert "Catalogue des Recipes" in corps
    assert "recette-demo" in corps and "v1" in corps
    assert "disponible" in corps
    assert 'href="/usine/recipes"' in corps  # lien de navigation présent
    assert "Candidates en attente" in corps


def test_page_fiche_metadonnees_manifeste_historique_muet(usine_catalogue: SimpleNamespace) -> None:
    corps = usine_catalogue.client.get("/usine/recipes/recette-demo/v1").text

    assert "Demo" in corps  # titre réellement disponible (CA-1)
    assert "recipe.yaml" in corps  # manifeste haché (CA-2)
    assert "Antérieure" not in corps  # sanity : pas de texte fantôme
    assert "aucun événement E11" in corps.lower() or "antérieure au flux" in corps


def test_fiche_inconnue_redirige_avec_motif(usine_catalogue: SimpleNamespace) -> None:
    reponse = usine_catalogue.client.get(
        "/usine/recipes/recette-demo/v9", follow_redirects=False
    )

    assert reponse.status_code == 303
    assert reponse.headers["location"].startswith("/usine/recipes?erreur=")


def test_depot_multipart_web_then_chain_complete(usine_catalogue: SimpleNamespace) -> None:
    """Parcours web complet (CA-3/CA-4/CA-5) : dépôt multipart → candidate visible
    avec ses actions → validation → publication → version disponible au catalogue."""
    client = usine_catalogue.client
    reponse = client.post(
        "/usine/recipes/candidats",
        data={"bundle": "recette-web", "libelle": ""},
        files={
            "fichier": ("principal.yaml", io.BytesIO(RECIPE_VALIDE.encode()), "application/yaml")
        },
        follow_redirects=False,
    )
    assert reponse.status_code == 303 and "info=" in reponse.headers["location"]
    assert not (usine_catalogue.stock / "recette-web").exists()  # rien de publié à ce stade

    corps = client.get("/usine/recipes").text
    assert "recette-web@v1" in corps
    assert "Valider (humain)" in corps
    cid = _identifier_candidate(corps)

    reponse = client.post(f"/usine/recipes/candidats/{cid}/approuver", follow_redirects=False)
    assert reponse.status_code == 303
    corps = client.get("/usine/recipes").text
    assert "Publier (write-once)" in corps

    publication = client.post(f"/usine/recipes/candidats/{cid}/publier", follow_redirects=False)
    assert publication.status_code == 303
    assert (usine_catalogue.stock / "recette-web" / "v1" / "recipe.yaml").exists()
    corps = client.get("/usine/recipes").text
    assert "recette-web" in corps and "disponible" in corps


def _identifier_candidate(corps_html: str) -> str:
    """Extrait l'id de candidate depuis la page (attribut d'action des formulaires)."""
    import re

    correspondance = re.search(r'/usine/recipes/candidats/([0-9a-f]{32})/approuver', corps_html)
    assert correspondance is not None, "aucune candidate propositionnable trouvée"
    return correspondance.group(1)


def test_bascule_disponibilite_web_traced_and_visible(usine_catalogue: SimpleNamespace) -> None:
    client = usine_catalogue.client

    marque = client.post(
        "/usine/recipes/recette-demo/v1/disponibilite",
        data={"action": "marquer_indisponible"},
        follow_redirects=False,
    )
    assert marque.status_code == 303
    corps = client.get("/usine/recipes/recette-demo/v1").text
    assert "indisponible" in corps
    assert "Remettre à disposition" in corps

    remise = client.post(
        "/usine/recipes/recette-demo/v1/disponibilite",
        data={"action": "remettre_disponible"},
        follow_redirects=False,
    )
    assert remise.status_code == 303
    corps = client.get("/usine/recipes/recette-demo/v1").text
    assert "Marquer indisponible" in corps


def test_action_inconnue_refusee_honnetement(usine_catalogue: SimpleNamespace) -> None:
    reponse = usine_catalogue.client.post(
        "/usine/recipes/recette-demo/v1/disponibilite",
        data={"action": "detruire"},
        follow_redirects=False,
    )

    assert reponse.status_code == 303
    assert "erreur=" in reponse.headers["location"]
    assert (usine_catalogue.stock / "recette-demo" / "v1" / "recipe.yaml").exists()
