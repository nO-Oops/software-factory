"""Tests Tier 1 du socle registre des Memory Models (E11-F09, lot 9.1).

Herméticité totale : aucun serveur, aucun modèle, aucun réseau — uniquement des
dépôts temporaires et des racines mémoires temporaires. Couverture conforme aux
critères proposés REC-031…REC-040 (conception F09 §7) : ensemble clos des
types, corpus séparés et inspectables, instantané immuable lié à son
manifeste, changement postérieur sans effet sur l'instantané, blocage des
secrets sans effet de bord, journal append-only auditable, intégrité par rejeu
des empreintes (anomalies affichées jamais réparées), pointeur actif atomique,
résolution confinée inter-projets (E11-D36), racine mémoires hors dépôt (Q3).
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import stat
from pathlib import Path

import pytest
import yaml

from orchestrator.config import REPO_ROOT, load_settings
from orchestrator.errors import CorruptProjectDataError, StorageError, UnsafePathError
from orchestrator.memoire import corpus, registre

# ---------------------------------------------------------------------------
# Harnais — dépôts factices et règles explicites
# ---------------------------------------------------------------------------


def _regles() -> corpus.ReglesCorpus:
    """Règles de test explicites (le fichier embarqué est testé à part)."""
    return corpus.ReglesCorpus(
        version=1,
        conception=corpus.CorpusRegles(
            inclusions=["specifications/**/*.md", "docs/**/*.md"]
        ),
        developpement=corpus.CorpusRegles(
            inclusions=["src/**/*.py", "tests/**/*.py"],
            exclusions=["**/vendor/**"],
        ),
        denylist=["*.pem", "*.key", "secrets*", ".env*"],
        motifs_secret=[corpus.MotifSecret(id="aws", motif=r"AKIA[0-9A-Z]{16}")],
    )


def _depot(tmp: Path) -> Path:
    """Dépôt factice avec contenus utiles et bruits (indésirables, secrets nets)."""
    depot = tmp / "depot"
    (depot / "specifications" / "sous").mkdir(parents=True)
    (depot / "docs" / "adr").mkdir(parents=True)
    (depot / "src" / "orchestrateur").mkdir(parents=True)
    (depot / "src" / "vendor").mkdir(parents=True)
    (depot / "tests").mkdir(parents=True)
    (depot / "specifications" / "cahier.md").write_text("# Cahier\nrègle A\n", encoding="utf-8")
    (depot / "specifications" / "sous" / "detail.md").write_text("# Détail\n", encoding="utf-8")
    (depot / "docs" / "adr" / "ADR-001.md").write_text("# ADR-001\n", encoding="utf-8")
    (depot / "src" / "orchestrateur" / "noyau.py").write_text("VALEUR = 1\n", encoding="utf-8")
    (depot / "src" / "vendor" / "cache.py").write_text("BRUIT = True\n", encoding="utf-8")
    (depot / "src" / "secrets.py").write_text("TOKEN_NET = 1\n", encoding="utf-8")
    (depot / "src" / ".env").write_text("NETCONTENU=1\n", encoding="utf-8")
    (depot / "tests" / "test_noyau.py").write_text(
        "def test():\n    assert True\n", encoding="utf-8"
    )
    # Bruits à exclure : virtualenv, caches, clés, store système
    (depot / ".venv" / "lib").mkdir(parents=True)
    (depot / ".venv" / "lib" / "bruit.py").write_text("BRUIT = True\n", encoding="utf-8")
    (depot / "__pycache__").mkdir()
    (depot / "__pycache__" / "x.pyc").write_bytes(b"\x00\x01")
    (depot / ".DS_Store").write_bytes(b"\x00")
    return depot


def _instantane(
    racine: Path, depot: Path, type_memoire: str = "conception"
) -> corpus.InstantaneCree:
    """Instantané de convenance pour le projet « demo » du dépôt de test."""
    return corpus.creer_instantane(
        racine, depot, _regles(), slug="demo", type_memoire=type_memoire
    )


@pytest.fixture
def racines(tmp_path: Path) -> tuple[Path, Path]:
    """(dépot factice, racine mémoires temporaire) — tout est isolé."""
    depot = _depot(tmp_path)
    return depot, tmp_path / "memoires"


# ---------------------------------------------------------------------------
# Règles de constitution des corpus
# ---------------------------------------------------------------------------


def test_regles_embarquees_chargent_et_compilent() -> None:
    """Le fichier versionné du dépôt est valide : types clos, motifs uniques,
    expressions régulières compilées au chargement."""
    regles = corpus.charger_regles()
    assert regles.version >= 1
    assert regles.conception.inclusions and regles.developpement.inclusions
    identifiants = [motif.id for motif in regles.motifs_secret]
    assert len(identifiants) == len(set(identifiants))
    assert len(identifiants) >= 7
    assert "*.pem" in regles.denylist


def test_types_de_memoires_ensemble_ferme() -> None:
    """E11-D35 : exactement deux types — tout autre refusé franchement."""
    assert corpus.TYPES_MEMOIRES == ("conception", "developpement")
    with pytest.raises(corpus.ErreurMemoire):
        corpus.verifier_type("memoire")
    with pytest.raises(corpus.ErreurMemoire):
        _regles().regles_pour("")


def test_regles_cles_inconnues_refusees(tmp_path: Path) -> None:
    """Doctrine D7 : une frappe comme « concpetion: » bloque le chargement."""
    errone = tmp_path / "regles.yaml"
    donnees_invalides = {"version": 1, "concpetion": {"inclusions": []},
                         "developpement": {"inclusions": []}}
    errone.write_text(yaml.safe_dump(donnees_invalides), encoding="utf-8")
    with pytest.raises(ValueError, match="règles de corpus invalides"):
        corpus.charger_regles(errone)


def test_expression_reguliere_invalide_refusee(tmp_path: Path) -> None:
    """Une regexp cassée bloque AU CHARGEMENT, jamais à la première détection."""
    invalide = tmp_path / "regles.yaml"
    donnees = {
        "version": 1,
        "conception": {"inclusions": []},
        "developpement": {"inclusions": []},
        "motifs_secret": [{"id": "cassee", "motif": "AKIA[0-9A-Z{16"}],
    }
    invalide.write_text(yaml.safe_dump(donnees), encoding="utf-8")
    with pytest.raises(ValueError, match="expression régulière invalide"):
        corpus.charger_regles(invalide)


def test_identifiant_motif_duplicate_refuse(tmp_path: Path) -> None:
    invalide = tmp_path / "regles.yaml"
    donnees = {
        "version": 1,
        "conception": {"inclusions": []},
        "developpement": {"inclusions": []},
        "motifs_secret": [
            {"id": "doublon", "motif": "a+"},
            {"id": "doublon", "motif": "b+"},
        ],
    }
    invalide.write_text(yaml.safe_dump(donnees), encoding="utf-8")
    with pytest.raises(ValueError, match="dupliqué"):
        corpus.charger_regles(invalide)


def test_fichier_regles_absent_signale_franchement(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="introuvable"):
        corpus.charger_regles(tmp_path / "absent.yaml")


# ---------------------------------------------------------------------------
# Collecte des sources
# ---------------------------------------------------------------------------


def test_collecte_conception_selectionne_les_markdown_utiles(racines) -> None:
    depot, _ = racines
    sources = corpus.collecter_sources(depot, _regles(), type_memoire="conception")
    relatifs = {s.chemin_relatif for s in sources}
    assert relatifs == {
        "specifications/cahier.md",
        "specifications/sous/detail.md",
        "docs/adr/ADR-001.md",
    }
    assert all(s.taille > 0 for s in sources)


def test_collecte_developpement_exclusions_et_denylist(racines) -> None:
    depot, _ = racines
    sources = corpus.collecter_sources(depot, _regles(), type_memoire="developpement")
    relatifs = {s.chemin_relatif for s in sources}
    assert relatifs == {"src/orchestrateur/noyau.py", "tests/test_noyau.py"}
    # exclusion « **/vendor/** », denylist « secrets* » et « .env* », bruits divers
    assert "src/vendor/cache.py" not in relatifs
    assert "src/secrets.py" not in relatifs
    assert "src/.env" not in relatifs
    assert ".venv/lib/bruit.py" not in relatifs


def test_collecte_lien_symbolique_refuse(racines) -> None:
    """§11.3 : un maillon lié est refusé, jamais suivi silencieusement."""
    depot, _ = racines
    leur = depot / "specifications" / "leur.md"
    leur.symlink_to(depot / "docs" / "adr" / "ADR-001.md")
    with pytest.raises(UnsafePathError, match="lien symbolique"):
        corpus.collecter_sources(depot, _regles(), type_memoire="conception")


def test_collecte_deterministe_et_dedoublonnee(racines) -> None:
    depot, _ = racines
    chevauchantes = _regles().model_copy(update={"developpement": corpus.CorpusRegles(
        inclusions=["src/**/*.py", "src/orchestrateur/*.py"],
    )})
    sources = corpus.collecter_sources(depot, chevauchantes, type_memoire="developpement")
    relatifs = [s.chemin_relatif for s in sources]
    assert relatifs.count("src/orchestrateur/noyau.py") == 1  # dédupliqué
    premiere = corpus.collecter_sources(depot, _regles(), type_memoire="conception")
    seconde = corpus.collecter_sources(depot, _regles(), type_memoire="conception")
    assert premiere == seconde  # tri par chemin relatif, stabilité garantie


def test_depot_sans_correspondance_corpus_legevement_vide(racines, tmp_path: Path) -> None:
    """Un dépôt existant mais sans fichier correspondant : corpus légitimement
    vide — distinct d'une source illisible (qui lève, §11)."""
    vide = tmp_path / "vide"
    vide.mkdir()
    assert corpus.collecter_sources(vide, _regles(), type_memoire="conception") == []


# ---------------------------------------------------------------------------
# Scanner de secrets (ARB-F09-08)
# ---------------------------------------------------------------------------


def test_scanner_detecte_les_motifs_avec_lignes_exactes(tmp_path: Path) -> None:
    regles = corpus.charger_regles()
    piege = tmp_path / "piege.py"
    piege.write_text(
        "NETTOYEE = 1\n"
        "CLE = \"AKIAIOSFODNN7EXAMPLE\"\n"
        "motdepasse = ValideSecrete123\n",
        encoding="utf-8",
    )
    detections = corpus.scanner_fichier(piege, "piege.py", regles)
    couples = {(d.chemin_relatif, d.numero_ligne, d.id_motif) for d in detections}
    assert ("piege.py", 2, "cle-acces-aws") in couples
    assert ("piege.py", 3, "mot-de-passe-en-clair") in couples


def test_detection_ne_reproduit_jamais_la_valeur(tmp_path: Path) -> None:
    """Le rapport porte où et quel motif — jamais le secret lui-même."""
    regles = corpus.charger_regles()
    piege = tmp_path / "piege.py"
    secret = "AKIAIOSFODNN7EXAMPLE"
    piege.write_text(f"CLE = \"{secret}\"\n", encoding="utf-8")
    source = corpus.SourceCorpus("piege.py", piege.stat().st_size)
    detections = corpus.scanner_corpus(tmp_path, [source], regles)
    rejoue = json.dumps([dataclasses.asdict(d) for d in detections], ensure_ascii=False)
    assert detections
    assert secret not in rejoue


def test_corpus_propre_traverse_sans_detection(tmp_path: Path) -> None:
    regles = corpus.charger_regles()
    propre = tmp_path / "propre.py"
    propre.write_text("def calcul(a, b):\n    return a + b\n", encoding="utf-8")
    assert corpus.scanner_fichier(propre, "propre.py", regles) == []


def test_instantane_bloque_par_secret_sans_effet_de_bord(racines) -> None:
    """Toute détection bloque AVANT copie : aucun instantané partiel ne naît."""
    depot, racine = racines
    (depot / "specifications" / "cahier.md").write_text(
        "# Cahier\nnettoyé\nKEY = \"AKIAIOSFODNN7EXAMPLE\"\n", encoding="utf-8"
    )
    with pytest.raises(corpus.ErreurMemoire, match="aucune copie effectuée"):
        _instantane(racine, depot)
    dossier_snapshots = racine / "demo" / "conception" / "snapshots"
    restes = list(dossier_snapshots.glob("*")) if dossier_snapshots.exists() else []
    assert restes == []


# ---------------------------------------------------------------------------
# Instantanés immuables (E11-D41/D42, REC-033/034)
# ---------------------------------------------------------------------------


def test_instantane_manifeste_conforme_reverifiable(racines) -> None:
    """Le manifeste recoupe indépendamment : tailles, empreintes pièce à pièce,
    empreinte globale recalculée depuis zéro."""
    import hashlib

    depot, racine = racines
    cree = _instantane(racine, depot)
    manifeste = corpus.lire_manifeste(cree.dossier)
    assert manifeste["type_memoire"] == "conception"
    assert manifeste["slug"] == "demo"
    concatene = hashlib.sha256()
    for entree in manifeste["sources"]:
        chemin = cree.dossier / entree["chemin_relatif"]
        assert chemin.is_file()
        assert entree["taille"] == chemin.stat().st_size
        brut = chemin.read_bytes()
        assert entree["sha256"] == hashlib.sha256(brut).hexdigest()
        ligne_manifeste = f"{entree['chemin_relatif']}:{entree['taille']}:{entree['sha256']}\n"
        concatene.update(ligne_manifeste.encode())
    assert manifeste["empreinte_globale"] == concatene.hexdigest()
    assert cree.identifiant == f"inst-{manifeste['empreinte_globale'][:16]}"


def test_identifiant_adresse_par_contenu_et_deduplication(racines) -> None:
    depot, racine = racines
    premier = _instantane(racine, depot)
    second = _instantane(racine, depot)
    assert premier.identifiant == second.identifiant
    assert second.de_duplique is True
    assert premier.de_duplique is False


def test_immuabilite_face_a_un_changement_posterieur(racines) -> None:
    """REC-034 / E11-D42 : modifier le corpus après l'instantané ne change ni
    l'instantané existant, ni son identifiant — un NOUVEL instantané naît."""
    depot, racine = racines
    avant = _instantane(racine, depot)
    manifeste_avant = (avant.dossier / "manifeste.json").read_bytes()
    contenu_avant = (avant.dossier / "specifications" / "cahier.md").read_text(encoding="utf-8")

    (depot / "specifications" / "cahier.md").write_text(
        "# Cahier\nrègle A amendée\n", encoding="utf-8"
    )
    apres = _instantane(racine, depot)

    assert apres.identifiant != avant.identifiant
    assert (avant.dossier / "manifeste.json").read_bytes() == manifeste_avant
    vieux = avant.dossier / "specifications" / "cahier.md"
    assert vieux.read_text(encoding="utf-8") == contenu_avant


def test_source_illisible_signale_franchement_sans_residus(racines) -> None:
    """§11 : une source illisible n'est jamais un corpus vide silencieux."""
    depot, racine = racines
    piege = depot / "src" / "orchestrateur" / "noyau.py"
    original = stat.S_IMODE(piege.stat().st_mode)
    os.chmod(piege, 0o000)
    try:
        with pytest.raises(StorageError, match="illisible"):
            _instantane(racine, depot, "developpement")
    finally:
        os.chmod(piege, original)
    dossier_snapshots = racine / "demo" / "developpement" / "snapshots"
    restes = list(dossier_snapshots.glob("*")) if dossier_snapshots.exists() else []
    assert restes == []


def test_corpus_vide_documente_honnetement(racines, tmp_path: Path) -> None:
    """Zéro source correspondante : instantané honnête (manifeste à 0 source),
    identifiant stable — jamais confondu avec une indisponibilité."""
    _, racine = racines
    vide = tmp_path / "vide"
    vide.mkdir()
    cree = corpus.creer_instantane(
        racine, vide, _regles(), slug="demo", type_memoire="conception"
    )
    assert cree.nb_sources == 0
    manifeste = corpus.lire_manifeste(cree.dossier)
    assert manifeste["sources"] == []
    second = corpus.creer_instantane(
        racine, vide, _regles(), slug="demo", type_memoire="conception"
    )
    assert second.identifiant == cree.identifiant


def test_manifeste_corrompu_signale_franchement(racines) -> None:
    depot, racine = racines
    cree = _instantane(racine, depot)
    (cree.dossier / "manifeste.json").write_text("{ pas du JSON", encoding="utf-8")
    with pytest.raises(CorruptProjectDataError, match="non conforme"):
        corpus.lire_manifeste(cree.dossier)


# ---------------------------------------------------------------------------
# Registre — emplacements, candidates, journal (REC-032/033/041)
# ---------------------------------------------------------------------------


def test_emplacements_normalises_conformes_a_la_conception(racines) -> None:
    _, racine = racines
    assert registre.chemin_type(racine, "demo", "conception") == racine / "demo" / "conception"
    assert registre.chemin_snapshots(racine, "demo", "developpement").name == "snapshots"
    assert registre.chemin_pointeur_actif(racine, "demo", "conception").name == "actif.json"
    assert registre.chemin_journal(racine, "demo", "conception").name == "journal.jsonl"


def test_slug_et_version_formats_fermes(racines) -> None:
    _, racine = racines
    for mauvais in ("../evil", "Demo", "", "a b", "x" * 200, "-leading"):
        with pytest.raises(ValueError, match="slug"):
            registre.chemin_projet(racine, mauvais)
    for mauvaise in ("v0", "v01", "V1", "v1x", "", "version-1", "../../etc"):
        with pytest.raises(ValueError, match="version"):
            registre.chemin_version(racine, "demo", "conception", mauvaise)
    assert registre.verifier_slug("mon-projet_1.2") == "mon-projet_1.2"
    assert registre.verifier_version("v42") == "v42"


def test_resolution_confinement_inter_projets(racines) -> None:
    """REC-031 / E11-D36 : une mémoire d'un autre projet est structurellement
    injoignable ; traversée de chemin refusée avant tout accès filesystem."""
    depot, racine = racines
    instantane = _instantane(racine, depot)
    dossier_v1 = registre.chemin_version(racine, "demo", "conception", "v1")
    dossier_v1.mkdir(parents=True)
    shutil.copytree(instantane.dossier, dossier_v1, dirs_exist_ok=True)

    resolue = registre.resoudre_version(
        racine, slug="demo", type_memoire="conception", version="v1"
    )
    assert resolue == dossier_v1
    with pytest.raises(StorageError, match="inexistante"):
        registre.resoudre_version(racine, slug="autre", type_memoire="conception", version="v1")
    with pytest.raises(ValueError, match="slug"):
        registre.resoudre_version(racine, slug="../demo", type_memoire="conception", version="v1")


def test_lien_symbolique_de_projet_refuse(racines, tmp_path: Path) -> None:
    _, racine = racines
    ailleurs = tmp_path / "ailleurs"
    ailleurs.mkdir()
    (racine).mkdir(parents=True, exist_ok=True)
    (racine / "demo").symlink_to(ailleurs)
    with pytest.raises(UnsafePathError, match="lien symbolique"):
        registre.chemin_projet(racine, "demo")


def test_candidate_liee_a_son_instantane(racines) -> None:
    depot, racine = racines
    instantane = _instantane(racine, depot)
    candidate = registre.enregistrer_candidate(
        racine, slug="demo", type_memoire="conception", instantane=instantane,
        maintenant="2026-12-29T12:00:00Z",
    )
    reference = json.loads((candidate.dossier / "reference.json").read_text(encoding="utf-8"))
    assert reference["situation"] == "en_construction"
    assert reference["instantane_id"] == instantane.identifiant
    assert reference["empreinte_corpus"] == instantane.empreinte_globale
    assert (candidate.dossier / "modele").is_dir()
    evenements = registre.lire_journal(racine, "demo", "conception")
    assert [e["genre"] for e in evenements] == ["candidate_cree"]
    assert evenements[0]["candidate"] == candidate.identifiant


def test_candidate_jamais_ecrasee(racines) -> None:
    """E11-D42 : réenregistrer la même candidate (même instantané, même
    horodatage) est un refus franc — jamais un écrasement."""
    depot, racine = racines
    instantane = _instantane(racine, depot)
    registre.enregistrer_candidate(
        racine, slug="demo", type_memoire="conception", instantane=instantane,
        maintenant="2026-12-29T12:00:00Z",
    )
    with pytest.raises(corpus.ErreurMemoire, match="jamais écrasée"):
        registre.enregistrer_candidate(
            racine, slug="demo", type_memoire="conception", instantane=instantane,
            maintenant="2026-12-29T12:00:00Z",
        )


def test_journal_append_only_canonique_et_replay(racines) -> None:
    _, racine = racines
    registre.consigner_evenement(
        racine, slug="demo", type_memoire="conception", genre="instantane_cree",
        instantane="inst-x", maintenant="2026-12-29T12:00:00Z",
    )
    registre.consigner_evenement(
        racine, slug="demo", type_memoire="conception", genre="resolution_refusee",
        motif="franc", maintenant="2026-12-29T12:05:00Z",
    )
    journal = registre.chemin_journal(racine, "demo", "conception")
    lignes = journal.read_text(encoding="utf-8").splitlines()
    assert len(lignes) == 2
    for ligne in lignes:  # sérialisation canonique (esprit ADR-073)
        objet = json.loads(ligne)
        attendu = json.dumps(objet, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        assert ligne == attendu
    rejoue = registre.lire_journal(racine, "demo", "conception")
    assert [e["genre"] for e in rejoue] == ["instantane_cree", "resolution_refusee"]
    with pytest.raises(ValueError, match="ensemble clos"):
        registre.consigner_evenement(
            racine, slug="demo", type_memoire="conception", genre=" Genre inconnu "
        )


def test_journal_corrompu_leve_franchement(racines) -> None:
    """Journal d'audit : une ligne non conforme LÈVE — le silence tromperait."""
    _, racine = racines
    registre.consigner_evenement(
        racine, slug="demo", type_memoire="conception", genre="instantane_cree"
    )
    journal = registre.chemin_journal(racine, "demo", "conception")
    journal.write_text(journal.read_text(encoding="utf-8") + "{ corruption\n", encoding="utf-8")
    with pytest.raises(CorruptProjectDataError, match="ligne 2"):
        registre.lire_journal(racine, "demo", "conception")


def test_genre_inconnu_refuse(racines) -> None:
    _, racine = racines
    with pytest.raises(ValueError, match="genre"):
        registre.consigner_evenement(racine, slug="demo", type_memoire="conception", genre="bruit")


# ---------------------------------------------------------------------------
# Intégrité, pointeur actif, inventaire (REC-040, ARB-F09-05/12)
# ---------------------------------------------------------------------------


def _monter_version_publiee(racine: Path, depot: Path, slug: str, type_: str, version: str) -> Path:
    """Monte mécaniquement une version publiée : copie fidèle de l'instantané."""
    instantane = corpus.creer_instantane(racine, depot, _regles(), slug=slug, type_memoire=type_)
    dossier = registre.chemin_version(racine, slug, type_, version)
    dossier.mkdir(parents=True)
    shutil.copytree(instantane.dossier, dossier, dirs_exist_ok=True)
    return dossier


def test_integrite_confirme_version_saine(racines) -> None:
    depot, racine = racines
    dossier = _monter_version_publiee(racine, depot, "demo", "conception", "v1")
    assert registre.verifier_integrite(dossier) == []


def test_integrite_detecte_altarations_sans_rien_reparer(racines) -> None:
    """REC-040 / §11 : manquant, altéré, inattendu, lié — tous constatés
    franchement ; rien n'est corrigé en silence."""
    depot, racine = racines
    dossier = _monter_version_publiee(racine, depot, "demo", "conception", "v1")
    cible = dossier / "specifications" / "cahier.md"
    cible.write_text("# Cahier\nALTÉRÉ\n", encoding="utf-8")
    (dossier / "docs" / "adr" / "ADR-001.md").unlink()
    (dossier / "intrus.txt").write_text("brick\n", encoding="utf-8")
    motifs = registre.verifier_integrite(dossier)
    assert any("empreinte altérée" in m and "cahier.md" in m for m in motifs)
    assert any("source manquante" in m and "ADR-001.md" in m for m in motifs)
    assert any("fichier inattendu" in m and "intrus.txt" in m for m in motifs)
    # Rien n'a été réparé : l'altération subsiste telle quelle
    assert "ALTÉRÉ" in cible.read_text(encoding="utf-8")


def test_pointeur_actif_ecriture_lecture_atomiques(racines) -> None:
    _, racine = racines
    assert registre.lire_pointeur_actif(racine, "demo", "conception") is None
    registre.ecrire_pointeur_actif(
        racine, slug="demo", type_memoire="conception", version="v1",
        approuve_par="propriétaire", empreinte_corpus="sha256:x",
        publie_le="2026-12-29T12:00:00Z",
    )
    pointeur = registre.lire_pointeur_actif(racine, "demo", "conception")
    assert pointeur is not None
    assert pointeur["version"] == "v1"
    assert pointeur["approuve_par"] == "propriétaire"
    # Corruption franche
    chemin = registre.chemin_pointeur_actif(racine, "demo", "conception")
    chemin.write_text("{ pas JSON", encoding="utf-8")
    with pytest.raises(CorruptProjectDataError):
        registre.lire_pointeur_actif(racine, "demo", "conception")


def test_inventaire_versions_tri_decimal(racines) -> None:
    _, racine = racines
    actifs = registre.chemin_actifs(racine, "demo", "conception")
    for nom in ("v1", "v2", "v10", "pas-une-version"):
        (actifs / nom).mkdir(parents=True)
    (actifs / "v99").symlink_to(actifs / "v1")
    assert registre.inventorier_versions(racine, "demo", "conception") == ["v10", "v2", "v1"]


def test_photographie_registre_factuelle(racines) -> None:
    _, racine = racines
    photo = registre.dumper_registre(racine, "demo")
    assert photo["slug"] == "demo"
    assert set(photo["types"]) == {"conception", "developpement"}
    assert photo["types"]["conception"]["actif"] is None
    assert photo["types"]["conception"]["versions_publiees"] == []


# ---------------------------------------------------------------------------
# Configuration — racine mémoires hors dépôt (arbitrage Q3)
# ---------------------------------------------------------------------------


def test_memories_root_par_defaut_hors_depot(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOFTWARE_FACTORY_CONFIG", raising=False)
    reglages = load_settings()
    racine = reglages.storage.memories_root
    assert racine.is_absolute()
    assert not racine.is_relative_to(REPO_ROOT)  # hors dépôt git — Q3


def test_memories_root_relatif_ancestre_sur_le_depot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    configuration = tmp_path / "config.yaml"
    configuration.write_text(
        yaml.safe_dump({"storage": {"memories_root": "memoires-relatifs"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(configuration))
    reglages = load_settings()
    assert reglages.storage.memories_root == (REPO_ROOT / "memoires-relatifs").resolve()


def test_memories_root_absolu_respecte_tel_que(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    memoires = tmp_path / "memoires-absolues"
    configuration = tmp_path / "config.yaml"
    configuration.write_text(
        yaml.safe_dump({"storage": {"memories_root": str(memoires)}}), encoding="utf-8"
    )
    monkeypatch.setenv("SOFTWARE_FACTORY_CONFIG", str(configuration))
    reglages = load_settings()
    assert reglages.storage.memories_root == memoires
