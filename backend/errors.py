"""
Centralized API Error Handling (backend/errors.py)
Maps framework and database failures onto the correct HTTP status codes with a
consistent JSON body: {"detail": "...", "errors": [...]} .

- 422 Unprocessable Entity  : request body / query failed Pydantic validation
- 409 Conflict              : database uniqueness / foreign-key constraint violated
"""

import sqlite3
from typing import Any, Dict, List

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def _flatten_validation_errors(exc: RequestValidationError) -> List[Dict[str, Any]]:
    errors = []
    for err in exc.errors():
        location = [str(p) for p in err.get("loc", []) if p not in ("body", "query", "path")]
        errors.append({"field": ".".join(location) or "request", "message": err.get("msg", "Invalid value")})
    return errors


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={"detail": "Validation failed", "errors": _flatten_validation_errors(exc)},
        )

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity_error_handler(request: Request, exc: sqlite3.IntegrityError):
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"detail": "The request conflicts with existing data.", "errors": []},
        )
