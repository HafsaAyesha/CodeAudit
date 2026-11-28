from fastapi import HTTPException


class ApiError(HTTPException):
    """HTTP error with a machine-readable code alongside a user-facing message.

    Response body: {"detail": {"code": "...", "message": "...", "fields": {...}}}
    """

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        fields: dict[str, str] | None = None,
        **extra: object,
    ) -> None:
        detail: dict[str, object] = {"code": code, "message": message, **extra}
        if fields:
            detail["fields"] = fields
        super().__init__(status_code=status_code, detail=detail)
