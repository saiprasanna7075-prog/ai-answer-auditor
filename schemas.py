"""Pydantic schemas for the AI Answer Auditor verification pipeline."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


ClaimStatus = Literal["Supported", "Contradicted", "Unverified"]
VerdictType = Literal["CORRECT", "PARTIALLY INCORRECT", "INCORRECT"]
ErrorCategoryType = Literal[
    "None",
    "Factual Hallucination",
    "Outdated Training Data",
    "Math / Logic Drift",
    "Context Misinterpretation",
]


class ClaimCheck(BaseModel):
    """Verification outcome for a single atomic claim extracted from the answer."""

    claim: str = Field(
        ...,
        description="A concise, standalone factual or logical claim from the answer.",
    )
    status: ClaimStatus = Field(
        ...,
        description="Whether live evidence and checks support, contradict, or cannot verify the claim.",
    )
    correction: str = Field(
        ...,
        description=(
            "If Contradicted or Unverified, state the accurate correction or gap; "
            "if Supported, write 'Accurate — no correction needed.'."
        ),
    )


class AuditReport(BaseModel):
    """Structured final audit report returned by the Cross-Model Independent Judge."""

    verdict: VerdictType = Field(
        ...,
        description="Overall verification verdict for the ChatGPT answer.",
    )
    accuracy_score: int = Field(
        ...,
        ge=0,
        le=100,
        description="Estimated factual and logical accuracy score from 0 to 100.",
    )
    claim_breakdown: list[ClaimCheck] = Field(
        default_factory=list,
        description="Claim-by-claim verification breakdown.",
    )
    error_category: ErrorCategoryType = Field(
        ...,
        description="Primary failure mode category, or 'None' if the answer is accurate.",
    )
    why_it_happened: str = Field(
        ...,
        description=(
            "Beginner-friendly technical explanation of why ChatGPT made this error "
            "(or why its answer succeeded)."
        ),
    )
    fixed_answer: str = Field(
        ...,
        description="Complete, rewritten, factually accurate version of the answer.",
    )
    improved_prompt: str = Field(
        ...,
        description="A better prompt the user can copy into ChatGPT to prevent this mistake.",
    )
    sources: list[str] = Field(
        default_factory=list,
        description="Verified source URLs used during fact-checking.",
    )


class ClaimExtraction(BaseModel):
    """Intermediate Stage 1 output: atomic claims and targeted search queries."""

    claims: list[str] = Field(
        default_factory=list,
        description="Individual, testable factual or logical claims extracted from the answer.",
    )
    search_queries: list[str] = Field(
        default_factory=list,
        description="Up to 3 concise web search queries to fact-check the question and claims.",
    )


class WebEvidence(BaseModel):
    """A single web search result gathered during Stage 2 live grounding."""

    title: str = Field(..., description="Webpage title.")
    url: str = Field(..., description="Source URL.")
    snippet: str = Field(..., description="Search result text snippet.")
    query: str = Field(..., description="Search query that produced this result.")


class SandboxCheck(BaseModel):
    """Result of a deterministic math or Python code check from Stage 2."""

    check_type: Literal["math", "python"] = Field(
        ...,
        description="Whether this check evaluated a mathematical expression or Python snippet.",
    )
    expression_or_code: str = Field(
        ...,
        description="The expression, equation, or Python snippet inspected.",
    )
    passed: bool = Field(
        ...,
        description="True if the computation or code executed cleanly and matched claimed output.",
    )
    detail: str = Field(
        ...,
        description="Observed calculation result, execution output, or detected discrepancy.",
    )


class AuditExecutionResult(BaseModel):
    """Complete execution bundle returned by the 4-stage pipeline for UI rendering."""

    report: AuditReport
    extracted_claims: list[str] = Field(default_factory=list)
    web_evidence: list[WebEvidence] = Field(default_factory=list)
    sandbox_checks: list[SandboxCheck] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
