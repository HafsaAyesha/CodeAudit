"""Translate business errors and request validation errors into HTTP responses."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.business.exceptions import BusinessError, ErrorKind

STATUS = {
    ErrorKind.BAD_REQUEST: 400,
    ErrorKind.UNAUTHENTICATED: 401,
    ErrorKind.NOT_FOUND: 404,
    ErrorKind.CONFLICT: 409,
    ErrorKind.GONE: 410,
    ErrorKind.INVALID: 422,
    ErrorKind.LOCKED: 423,
    ErrorKind.UPSTREAM_ERROR: 502,
    ErrorKind.UNAVAILABLE: 503,
    ErrorKind.UPSTREAM_TIMEOUT: 504,
}


async def business_error_handler(_: Request, exc: BusinessError) -> JSONResponse:
    return JSONResponse(status_code=STATUS[exc.kind], content={"detail": exc.detail})


def _field_name(loc: tuple) -> str:
    parts = [str(p) for p in loc if p not in ("body", "query", "path")]
    return parts[0] if parts else ""


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Return field-level messages the forms can show inline (E1.2, E2.2)."""
    fields: dict[str, str] = {}
    for err in exc.errors():
        msg = str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
        name = _field_name(tuple(err.get("loc", ())))
        if not name and "match" in msg:
            name = "confirm_password"
        if err.get("type") == "value_error" and "email" in name:
            msg = "Please enter a valid email address."
        fields.setdefault(name or "form", msg)
    return JSONResponse(
        status_code=422,
        content={
            "detail": {
                "code": "validation_error",
                "message": "Please correct the highlighted fields.",
                "fields": fields,
            }
        },
    )


def register(app: FastAPI) -> None:
    app.add_exception_handler(BusinessError, business_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
