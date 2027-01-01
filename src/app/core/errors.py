import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm.exc import StaleDataError
from starlette.exceptions import HTTPException

from app.core.responses import ErrorDetail, error_response

logger = structlog.stdlib.get_logger(__name__)


class AppError(Exception):
    """An expected problem with a message that is safe to show the client."""

    status_code = 400


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
    return error_response(exc.status_code, str(exc))


async def handle_http_error(_: Request, exc: HTTPException) -> JSONResponse:
    headers = dict(exc.headers) if exc.headers else None
    if exc.status_code == 404 and exc.detail == "Not Found":
        message = "The requested endpoint does not exist"
        return error_response(404, message, error="Route not found", headers=headers)
    # FastAPI allows any JSON value as the detail.
    return error_response(exc.status_code, str(exc.detail), headers=headers)


async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    # Leaves out the rejected input, which can hold passwords.
    details = [
        ErrorDetail(loc=list(error["loc"]), msg=error["msg"], type=error["type"])
        for error in exc.errors()
    ]
    return error_response(
        422, "Request validation failed", error="Validation Error", details=details
    )


async def handle_rejected_value(_: Request, exc: DataError) -> JSONResponse:
    logger.warning("Database rejected a value", error=type(exc.orig).__name__)
    return error_response(400, "One of the values can't be stored")


async def handle_stale_row(_: Request, exc: StaleDataError) -> JSONResponse:
    """The row was deleted between loading it and saving it."""
    logger.warning("Row changed during the request", error=str(exc))
    return error_response(409, "This was changed by another request, please try again")


async def handle_database_unavailable(_: Request, exc: Exception) -> JSONResponse:
    logger.error("Database unavailable", exc_info=exc)
    return error_response(503, "The database is unavailable, please try again later")


def register_error_handlers(app: FastAPI) -> None:
    """Unexpected exceptions are handled by `RequestGuardMiddleware`."""
    app.exception_handler(AppError)(handle_app_error)
    app.exception_handler(HTTPException)(handle_http_error)
    app.exception_handler(RequestValidationError)(handle_validation_error)
    app.exception_handler(DataError)(handle_rejected_value)
    app.exception_handler(StaleDataError)(handle_stale_row)
    for error in (OperationalError, InterfaceError, PoolTimeoutError):
        app.exception_handler(error)(handle_database_unavailable)
