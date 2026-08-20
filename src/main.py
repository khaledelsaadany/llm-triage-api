"""
App entrypoint. Run with:
    uvicorn src.main:app --reload
"""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .routes.triage import router as triage_router

app = FastAPI(title="LLM Triage API")


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Turn FastAPI's default 422 into a 400 naming the offending field,
    before any model call has happened."""
    errors = exc.errors()
    first = errors[0] if errors else {}
    field = ".".join(str(part) for part in first.get("loc", []) if part != "body")
    return JSONResponse(
        status_code=400,
        content={
            "error": "invalid_input",
            "field": field or "unknown",
            "message": first.get("msg", "Invalid input"),
        },
    )


app.include_router(triage_router)


@app.get("/health")
def health():
    return {"status": "ok"}
