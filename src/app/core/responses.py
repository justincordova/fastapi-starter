"""The response envelope shared by every endpoint."""

from http import HTTPStatus
from typing import Any, Literal

from fastapi.responses import JSONResponse
from pydantic import BaseModel


class DataResponse[T](BaseModel):
    success: Literal[True] = True
    data: T


class ListResponse[T](BaseModel):
    success: Literal[True] = True
    data: list[T]
    count: int
    """Every matching row, not just this page."""


class MessageResponse(BaseModel):
    success: Literal[True] = True
    message: str


class ErrorDetail(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ErrorResponse(BaseModel):
    success: Literal[False] = False
    error: str
    message: str
    details: list[ErrorDetail] | None = None


def error_response(
    status: int,
    message: str,
    *,
    error: str | None = None,
    details: list[ErrorDetail] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """`error` defaults to the standard phrase for the status, such as "Not Found"."""
    body = ErrorResponse(error=error or HTTPStatus(status).phrase, message=message, details=details)
    return JSONResponse(body.model_dump(exclude_none=True), status_code=status, headers=headers)


def error_docs(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Document error statuses in OpenAPI: `responses=error_docs(404, 409)`."""
    return {
        status: {"model": ErrorResponse, "description": HTTPStatus(status).phrase}
        for status in statuses
    }
