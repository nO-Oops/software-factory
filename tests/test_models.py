"""Tests unitaires des modèles Pydantic et de la machine à états (jalon E1).

Couvre au minimum les rejections exigées par le cahier des charges §5.3 :
identifiant invalide, nom vide, statut inconnu, transition interdite.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from itertools import product
from typing import Any

import pytest
from pydantic import ValidationError

from orchestrator.errors import InvalidTransitionError
from orchestrator.models.project import (
    MAX_DESCRIPTION_LENGTH,
    MAX_ID_LENGTH,
    MAX_METADATA_KEYS,
    MAX_METADATA_LIST_ITEMS,
    MAX_METADATA_STRING_LENGTH,
    Project,
    ProjectCreate,
    ProjectEvent,
    ProjectEventType,
    ProjectStatus,
    ProjectSummary,
    ProjectUpdate,
    StatusChangeRequest,
    assert_transition_allowed,
    can_transition,
)

DATE_FIXE = datetime(2026, 12, 18, 10, 0, 0, tzinfo=UTC)

IDS_VALIDES = ["project-alpha", "p1", "a", "a-b-c", "2026-release", "x" * MAX_ID_LENGTH]

IDS_INVALIDES = [
    "",                      # vide
    "Alpha",                 # majuscules
    "alpha beta",            # espace
    "-prefixe",              # tiret initial
    "suffixe-",              # tiret final
    "double--tiret",         # tirets consécutifs
    "../echappe",            # traversée de répertoire
    "imbrique/chemin",       # segment de chemin
    "point.interdit",        # point
    "soulignement_interdit", # underscore
    "ünïcode",               # accents
    "x" * (MAX_ID_LENGTH + 1),  # trop long
    ".",                     # ponctuation seule
    "..",                    # remontée de répertoire
    "-",                     # tiret seul
]

TRANSITIONS_AUTORISEES = {
    (ProjectStatus.DRAFT, ProjectStatus.ACTIVE),
    (ProjectStatus.DRAFT, ProjectStatus.ARCHIVED),
    (ProjectStatus.ACTIVE, ProjectStatus.BLOCKED),
    (ProjectStatus.ACTIVE, ProjectStatus.ARCHIVED),
    (ProjectStatus.BLOCKED, ProjectStatus.ACTIVE),
    (ProjectStatus.BLOCKED, ProjectStatus.ARCHIVED),
}

TOUS_STATUTS = list(ProjectStatus)


# ---------------------------------------------------------------------------
# Identifiants
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("identifiant", IDS_VALIDES)
def test_identifiants_valides_acceptes(identifiant: str) -> None:
    projet = ProjectCreate(id=identifiant, name="Projet X")
    assert projet.id == identifiant


@pytest.mark.parametrize("identifiant", IDS_INVALIDES)
def test_identifiants_invalides_rejetes(identifiant: str) -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(id=identifiant, name="Projet X")


# ---------------------------------------------------------------------------
# Nom et description
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("nom", ["", "   ", "\t\n"])
def test_noms_vides_rejetes(nom: str) -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(id="projet-x", name=nom)


def test_nom_normalise_sans_espaces_superflus() -> None:
    projet = ProjectCreate(id="projet-x", name="  Bonsoir  ")
    assert projet.name == "Bonsoir"


def test_description_trop_longue_rejetee() -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(id="projet-x", name="X", description="d" * (MAX_DESCRIPTION_LENGTH + 1))


def test_description_facultative_par_defaut_none() -> None:
    projet = ProjectCreate(id="projet-x", name="X")
    assert projet.description is None


# ---------------------------------------------------------------------------
# Statuts et machine à états
# ---------------------------------------------------------------------------


def test_statut_inconnu_rejete() -> None:
    with pytest.raises(ValidationError):
        Project(
            id="projet-x",
            name="X",
            created_at=DATE_FIXE,
            updated_at=DATE_FIXE,
            status="pause",  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        StatusChangeRequest(target="explose")  # type: ignore[arg-type]


def test_statut_initial_est_brouillon() -> None:
    projet = ProjectCreate(id="projet-x", name="X")
    assert projet.model_dump(exclude_unset=True) == {"id": "projet-x", "name": "X"}
    construit = Project(id="projet-x", name="X", created_at=DATE_FIXE, updated_at=DATE_FIXE)
    assert construit.status is ProjectStatus.DRAFT


@pytest.mark.parametrize(("source", "cible"), list(product(TOUS_STATUTS, TOUS_STATUTS)))
def test_matrice_de_transitions_complete(source: ProjectStatus, cible: ProjectStatus) -> None:
    attendue = (source, cible) in TRANSITIONS_AUTORISEES
    assert can_transition(source, cible) is attendue
    if attendue:
        assert_transition_allowed(source, cible)  # ne doit pas lever
    else:
        with pytest.raises(InvalidTransitionError):
            assert_transition_allowed(source, cible)


def test_archive_est_terminal_en_v1() -> None:
    """Décision D1 : aucune sortie possible depuis « archived »."""
    for cible in TOUS_STATUTS:
        assert not can_transition(ProjectStatus.ARCHIVED, cible)


def test_auto_transition_interdite() -> None:
    for statut in TOUS_STATUTS:
        assert not can_transition(statut, statut)


# ---------------------------------------------------------------------------
# Métadonnées (décision D9)
# ---------------------------------------------------------------------------


METADONNEES_VALIDES: dict[str, Any] = {"owner": "admin", "tags": ["demonstration", "v1"]}


def test_metadonnees_valides_acceptees() -> None:
    projet = ProjectCreate(id="projet-x", name="X", metadata=dict(METADONNEES_VALIDES))
    assert projet.metadata == METADONNEES_VALIDES


@pytest.mark.parametrize(
    "metadonnees",
    [
        {"cle": 1},                    # entier
        {"cle": True},                 # booléen
        {"cle": {"imbriquee": 1}},     # objet imbriqué
        {"cle": [["liste"]]},          # liste de listes
        {"cle": ["ok", 2]},            # mélange dans la liste
    ],
)
def test_formes_de_metadonnees_refusees(metadonnees: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(id="projet-x", name="X", metadata=metadonnees)


@pytest.mark.parametrize("cle", ["espace interdit", "9commence-par-chiffre", "", "barre/slash"])
def test_cles_de_metadonnees_invalides(cle: str) -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(id="projet-x", name="X", metadata={cle: "valeur"})


def test_trop_de_cles_de_metadonnees_refuse() -> None:
    surcharge = {f"cle-{i}": "v" for i in range(MAX_METADATA_KEYS + 1)}
    with pytest.raises(ValidationError):
        ProjectCreate(id="projet-x", name="X", metadata=surcharge)


def test_chaine_de_metadonnee_trop_longue_refusee() -> None:
    valeur_trop_longue = "x" * (MAX_METADATA_STRING_LENGTH + 1)
    with pytest.raises(ValidationError):
        ProjectCreate(id="projet-x", name="X", metadata={"cle": valeur_trop_longue})


def test_liste_de_metadonnees_trop_longue_refusee() -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(
            id="projet-x",
            name="X",
            metadata={"tags": ["t"] * (MAX_METADATA_LIST_ITEMS + 1)},
        )


# ---------------------------------------------------------------------------
# Champs inconnus (décision D7)
# ---------------------------------------------------------------------------


def test_champ_inconnu_refuse_a_la_creation() -> None:
    with pytest.raises(ValidationError):
        ProjectCreate(id="projet-x", name="X", status="draft")  # type: ignore[call-arg]


def test_champ_inconnu_refuse_sur_le_modele_complet() -> None:
    with pytest.raises(ValidationError):
        Project(
            id="projet-x",
            name="X",
            created_at=DATE_FIXE,
            updated_at=DATE_FIXE,
            bogus=1,  # type: ignore[call-arg]
        )


# ---------------------------------------------------------------------------
# Mise à jour partielle (PATCH)
# ---------------------------------------------------------------------------


def test_mise_a_jour_vide_refusee() -> None:
    with pytest.raises(ValidationError):
        ProjectUpdate()


def test_mise_a_jour_description_seule() -> None:
    mise_a_jour = ProjectUpdate(description="Nouvelle description")
    assert set(mise_a_jour.model_fields_set) == {"description"}


def test_effacement_explicite_de_la_description_permis() -> None:
    mise_a_jour = ProjectUpdate(description=None)
    assert "description" in mise_a_jour.model_fields_set
    assert mise_a_jour.description is None


def test_nom_null_refuse() -> None:
    with pytest.raises(ValidationError):
        ProjectUpdate(name=None)


def test_nom_blanc_refuse() -> None:
    with pytest.raises(ValidationError):
        ProjectUpdate(name="   ")


def test_remplacement_complet_des_metadonnees_permis() -> None:
    mise_a_jour = ProjectUpdate(metadata={"owner": "alice"})
    assert mise_a_jour.metadata == {"owner": "alice"}


# ---------------------------------------------------------------------------
# Événements d'audit (§13)
# ---------------------------------------------------------------------------


def test_evenement_hasard_defaut_system() -> None:
    evenement = ProjectEvent(
        project_id="projet-x",
        type=ProjectEventType.PROJECT_CREATED,
        summary="Projet créé",
    )
    uuid.UUID(evenement.event_id)  # lève si ce n'est pas un UUID valide
    assert evenement.actor == "system"
    assert evenement.occurred_at.tzinfo is not None


@pytest.mark.parametrize("texte", ["", "   "])
def test_resume_devenement_obligatoire(texte: str) -> None:
    with pytest.raises(ValidationError):
        ProjectEvent(project_id="projet-x", type=ProjectEventType.PROJECT_UPDATED, summary=texte)


# ---------------------------------------------------------------------------
# Horodatages UTC et sérialisation
# ---------------------------------------------------------------------------


def test_dates_naives_interpreees_comme_utc() -> None:
    projet = Project(
        id="projet-x",
        name="X",
        created_at=datetime(2026, 1, 1, 8, 30),
        updated_at=datetime(2026, 1, 2, 9, 0),
    )
    assert projet.created_at == datetime(2026, 1, 1, 8, 30, tzinfo=UTC)


def test_serialisation_iso8601_avec_suffixe_z() -> None:
    projet = Project(id="projet-x", name="X", created_at=DATE_FIXE, updated_at=DATE_FIXE)
    dump = projet.model_dump(mode="json")
    assert dump["created_at"] == "2026-12-18T10:00:00Z"
    assert dump["updated_at"] == "2026-12-18T10:00:00Z"


def test_aller_retour_json_persistance() -> None:
    """Cycle YAML/JSON simulé : dump → chargement → égalité (prérequis E2)."""
    projet = Project(
        id="projet-alpha", name="Project Alpha", created_at=DATE_FIXE, updated_at=DATE_FIXE
    )
    recharge = Project.model_validate(json.loads(projet.model_dump_json()))
    assert recharge == projet


def test_resume_projets_sans_details_internes() -> None:
    projet = Project(id="projet-x", name="X", created_at=DATE_FIXE, updated_at=DATE_FIXE)
    resume = ProjectSummary.model_validate(projet.model_dump(mode="json"))
    dump = resume.model_dump(mode="json")
    assert set(dump) == {"id", "name", "status", "updated_at"}
    assert dump["status"] == "draft"
