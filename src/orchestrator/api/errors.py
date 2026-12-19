"""Traduction centralisée des erreurs métier en réponses HTTP (jalon E4).

Aucune traceback ni chemin filesystem interne ne quitte ce module : les
messages présentés aux clients sont fixes ou dérivés d'erreurs métier dont la
construction exclut déjà tout chemin interne (§12 du cahier des charges).
Les exceptions imprévues sont journalisées côté serveur avec leur contexte
complet, mais répondent par un message générique (scénario d'acceptation 14).
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from orchestrator.errors import (
    CorruptProjectDataError,
    DomainError,
    DuplicateProjectError,
    InvalidTransitionError,
    ProjectArchivedError,
    ProjectNotFoundError,
    StorageError,
    UnsafePathError,
)

logger = logging.getLogger(__name__)

_MESSAGE_INTERNE = "Erreur interne du serveur."


def _payload(code: str, message: str, details: object | None = None) -> dict[str, object]:
    """Forme uniforme des réponses d'erreur : ``{"error": {code, message, details?}}``."""
    erreur: dict[str, object] = {"code": code, "message": message}
    if details is not None:
        erreur["details"] = details
    return {"error": erreur}


def register_error_handlers(app: FastAPI) -> None:
    """Attache à l'application les gestionnaires traduisant le domaine en HTTP."""

    @app.exception_handler(ProjectNotFoundError)
    async def _introuvable(request: Request, exc: ProjectNotFoundError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=_payload("not_found", str(exc)),
        )

    @app.exception_handler(UnsafePathError)
    async def _chemin_dangereux(request: Request, exc: UnsafePathError) -> JSONResponse:
        # Identifiant ou chemin refusé : 404 sobre, sans détailler la raison.
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=_payload("not_found", "Ressource introuvable."),
        )

    @app.exception_handler(DuplicateProjectError)
    async def _doublon(request: Request, exc: DuplicateProjectError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=_payload("conflict", str(exc)),
        )

    @app.exception_handler(InvalidTransitionError)
    async def _transition(request: Request, exc: InvalidTransitionError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=_payload(
                "invalid_transition",
                str(exc),
                details={"source": exc.source, "target": exc.target},
            ),
        )

    @app.exception_handler(ProjectArchivedError)
    async def _projet_archive(request: Request, exc: ProjectArchivedError) -> JSONResponse:
        # E8.2 : un projet archivé est en lecture seule (D1) ; conflit d'état.
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content=_payload(
                "project_archived",
                str(exc),
                details={"project_id": exc.project_id},
            ),
        )

    @app.exception_handler(CorruptProjectDataError)
    async def _donnees_corrompues(
        request: Request, exc: CorruptProjectDataError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=_payload("corrupt_data", str(exc)),
        )

    @app.exception_handler(StorageError)
    async def _stockage(request: Request, exc: StorageError) -> JSONResponse:
        logger.warning("Indisponibilité de stockage sur %s : %s", request.url.path, exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_payload("storage_error", "Stockage momentanément indisponible."),
        )

    @app.exception_handler(DomainError)
    async def _metier(request: Request, exc: DomainError) -> JSONResponse:
        # Défensif : toute erreur métier oubliée ci-dessus reste générique.
        logger.warning("Erreur métier non mappée sur %s : %r", request.url.path, exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_payload("business_error", _MESSAGE_INTERNE),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Détails assainis : emplacement et message uniquement, jamais l'entrée brute.
        details_validation = [
            {
                "champ": ".".join(str(piece) for piece in erreur["loc"][1:]) or "(corps)",
                "message": str(erreur.get("msg", "valeur invalide")),
            }
            for erreur in exc.errors()
        ]
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=_payload("validation_error", "Requête invalide.", details=details_validation),
        )

    @app.exception_handler(Exception)
    async def _imprevu(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Exception non gérée sur %s %s", request.method, request.url.path, exc_info=exc
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_payload("internal_error", _MESSAGE_INTERNE),
        )
