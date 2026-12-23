"""Errors and the response envelope. Scoped to this router: no global handlers."""
from typing import Any

from fastapi import HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.exc import DataError, IntegrityError


class QBankError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def not_found(what: str) -> QBankError:
    return QBankError(404, "not_found", f"{what} not found")


def ok(data: Any, meta: dict | None = None) -> dict:
    body = {"success": True, "data": data}
    if meta is not None:
        body["meta"] = meta
    return body


def _error(status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    error = {"code": code, "message": message, "details": details}
    return JSONResponse({"success": False, "error": error}, status_code=status)


class EnvelopeRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handler(request: Request):
            try:
                return await original(request)
            except QBankError as exc:
                return _error(exc.status, exc.code, exc.message, exc.details)
            except RequestValidationError as exc:
                details = [
                    {"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]}
                    for e in exc.errors()
                ]
                return _error(422, "validation_error", "Request validation failed", details)
            except HTTPException as exc:
                return _error(exc.status_code, "http_error", str(exc.detail))
            except IntegrityError:
                return _error(409, "conflict", "The change conflicts with existing data")
            except DataError:
                return _error(422, "validation_error", "A value is out of range")

        return handler
