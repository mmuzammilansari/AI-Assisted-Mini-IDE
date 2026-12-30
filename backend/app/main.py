"""FastAPI application: compiler and AI endpoints for the PEGASUS IDE."""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import ai
from app.compiler.service import compile_source, run_source
from app.schemas import CompileRequest, CompileResponse, RunRequest, RunResponse

# Optional settings such as GROQ_API_KEY. Real environment variables win over the file.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

logger = logging.getLogger("pegasus")
# Vite moves to another port when 5173 is busy; list such origins here, comma-separated.
ALLOWED_ORIGINS = os.environ.get("PEGASUS_ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")

app = FastAPI(title="PEGASUS compiler", version="1.0.0")


@app.middleware("http")
async def hide_internal_errors(request: Request, call_next):
    """Log unexpected failures here; the browser only learns that something went wrong."""
    try:
        return await call_next(request)
    except Exception:
        logger.exception("Unhandled error in %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "Internal backend error"}, status_code=500)


# Added last so it is outermost: error responses need CORS headers too.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    errors = [
        {"field": ".".join(str(part) for part in item["loc"] if part != "body") or "body", "message": item["msg"]}
        for item in error.errors()
    ]
    detail = "; ".join(f"{item['field']}: {item['message']}" for item in errors)
    return JSONResponse({"detail": f"Invalid request - {detail}", "errors": errors}, status_code=400)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "pegasus-compiler"}


# Plain `def` endpoints run in a worker thread, so a long run does not block the server.
@app.post("/api/compile", response_model=CompileResponse)
def compile_endpoint(request: CompileRequest) -> CompileResponse:
    return compile_source(request.source, request.source_language)


@app.post("/api/run", response_model=RunResponse)
def run_endpoint(request: RunRequest) -> RunResponse:
    return run_source(request.source, request.stdin, request.source_language, request.trace)


app.include_router(ai.router)
