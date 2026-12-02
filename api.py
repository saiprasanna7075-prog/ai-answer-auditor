"""FastAPI backend exposing the 4-stage AI Answer Auditor for the browser extension."""

from __future__ import annotations

import os
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from schemas import AuditExecutionResult
from verifier import audit_answer

load_dotenv()

app = FastAPI(
    title="AI Answer Auditor API",
    version="1.0.0",
    description="Real-time fact-checking, sandbox verification, and diagnosis API for chatbots.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class AuditRequest(BaseModel):
    """Payload sent by the browser extension or external clients."""

    question: str = Field(..., min_length=1, description="The user prompt asked to the chatbot.")
    answer: str = Field(..., min_length=1, description="The chatbot response to verify.")
    chatbot: str = Field(default="Unknown", description="Detected chatbot platform name.")
    page_url: str = Field(default="", description="Source page URL.")
    api_key: Optional[str] = Field(
        default=None,
        description="Optional Gemini API key override if not set in .env.",
    )


class HealthResponse(BaseModel):
    """Backend readiness and environment key status."""

    status: str
    has_env_key: bool
    mode: str


def _has_valid_env_key() -> bool:
    load_dotenv()
    env_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    return bool(env_key and env_key != "your_gemini_api_key_here")


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Return service health and whether GEMINI_API_KEY is configured in .env."""
    has_key = _has_valid_env_key()
    return HealthResponse(
        status="ok",
        has_env_key=has_key,
        mode="gemini" if has_key else "local_fallback",
    )


@app.post("/api/audit", response_model=AuditExecutionResult)
async def run_audit(
    payload: AuditRequest,
    x_gemini_api_key: Optional[str] = Header(default=None),
) -> AuditExecutionResult:
    """Verify a chatbot answer against live web search and math/Python sandbox checks."""
    resolved_key = (x_gemini_api_key or payload.api_key or "").strip() or None
    try:
        return await run_in_threadpool(
            audit_answer,
            payload.question,
            payload.answer,
            resolved_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Verification engine error ({type(exc).__name__}): {exc}",
        ) from exc
