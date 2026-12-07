"""The 422 for a request that fails validation: where and why, without the
offending input. FastAPI's own handler echoes the input back, which returns
whatever was sent (a key in a wrong field, a whole payload) and, for input
nested a few thousand levels deep, fails to encode it: a 500 instead of a 422."""

from __future__ import annotations

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


async def validation_error(request: Request, exc: Exception) -> JSONResponse:
    errors = exc.errors() if isinstance(exc, RequestValidationError) else []
    detail = [{"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": str(e.get("type", ""))} for e in errors]
    return JSONResponse({"detail": detail}, status_code=422)
