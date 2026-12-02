"""Multi-stage verification, live web grounding, sandbox check, and diagnostic engine."""

from __future__ import annotations

import ast
from datetime import date
import math
import operator
import os
import re
import subprocess
import sys
from typing import Any, Callable, TypeVar
import urllib.parse

from dotenv import load_dotenv
from duckduckgo_search import DDGS
from google import genai
from google.genai import types
from pydantic import BaseModel
import requests

from schemas import (
    AuditExecutionResult,
    AuditReport,
    ClaimCheck,
    ClaimExtraction,
    SandboxCheck,
    WebEvidence,
)

load_dotenv()

MODEL_NAME = "gemini-2.5-flash"
MAX_WEB_RESULTS = 4
SEARCH_TIMEOUT_SECONDS = 10
PYTHON_SANDBOX_TIMEOUT_SECONDS = 3

TModel = TypeVar("TModel", bound=BaseModel)

_SAFE_BINOPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_SAFE_UNARYOPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_MATH_FUNCS: dict[str, Callable[..., float]] = {
    "abs": abs,
    "round": round,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
}

_BLOCKED_MODULES = {
    "os",
    "sys",
    "subprocess",
    "socket",
    "http",
    "urllib",
    "requests",
    "httpx",
    "pathlib",
    "shutil",
    "ctypes",
    "importlib",
    "builtins",
    "pty",
    "threading",
    "multiprocessing",
    "pickle",
    "tempfile",
}

_BLOCKED_CALLS = {
    "open",
    "exec",
    "eval",
    "compile",
    "__import__",
    "input",
    "breakpoint",
    "globals",
    "locals",
    "vars",
    "getattr",
    "setattr",
    "delattr",
}

_PYTHON_BLOCK_RE = re.compile(
    r"```(?:python|py)\s*\n(.*?)```",
    re.DOTALL | re.IGNORECASE,
)

_NUM_TOKEN = r"\d+(?:,\d{3})*(?:\.\d+)?"
_LHS_PART = rf"(?:\(\s*)*{_NUM_TOKEN}(?:\s*\))*"
_EQUATION_RE = re.compile(
    rf"(?<![A-Za-z0-9_.])"
    rf"({_LHS_PART}(?:\s*[+\-*/×÷−^%]\s*{_LHS_PART})+)"
    rf"\s*(?:=|≈)\s*"
    rf"(-?\s*{_NUM_TOKEN})"
    rf"(?![A-Za-z0-9_])"
)


def resolve_api_key(api_key: str | None = None) -> str:
    """Resolve the Gemini API key from the argument or environment variables."""
    load_dotenv()
    candidate = (api_key or os.getenv("GEMINI_API_KEY") or "").strip()
    if not candidate or candidate == "your_gemini_api_key_here":
        raise ValueError(
            "GEMINI_API_KEY is missing. Set it in your .env file or enter it in the sidebar."
        )
    return candidate


def _generate_structured(
    client: genai.Client,
    prompt: str,
    response_schema: type[TModel],
    system_instruction: str,
    temperature: float = 0.1,
) -> TModel:
    """Call Gemini with Pydantic structured output enforcement."""
    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
            response_mime_type="application/json",
            response_schema=response_schema,
        ),
    )

    if getattr(response, "parsed", None) is not None and isinstance(
        response.parsed, response_schema
    ):
        return response.parsed

    raw_text = (getattr(response, "text", None) or "").strip()
    if not raw_text:
        raise RuntimeError("Gemini returned an empty response for structured output.")
    return response_schema.model_validate_json(raw_text)


def _fallback_claims(question: str, answer: str) -> ClaimExtraction:
    """Split an answer into sentences when LLM claim extraction fails."""
    sentences = [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+|\n+", answer.strip())
        if len(part.strip()) > 12
    ]
    claims = sentences[:8] if sentences else ([answer.strip()] if answer.strip() else [])
    queries = [question.strip()[:160]] if question.strip() else []
    return ClaimExtraction(claims=claims, search_queries=queries)


def extract_claims(
    client: genai.Client,
    question: str,
    answer: str,
) -> tuple[ClaimExtraction, list[str]]:
    """Stage 1: Break ChatGPT's response into atomic testable claims and search queries."""
    warnings: list[str] = []
    system_instruction = (
        "You are a precision fact-decomposition assistant. Break an AI answer into "
        "short, standalone, testable factual or logical claims. Also produce up to 3 "
        "concise web search queries needed to verify those claims."
    )
    prompt = (
        f"Current Date: {date.today().isoformat()}\n\n"
        f"Original Question:\n{question}\n\n"
        f"ChatGPT Answer:\n{answer}\n\n"
        "Extract up to 8 atomic, verifiable claims and up to 3 targeted search queries."
    )

    try:
        extraction = _generate_structured(
            client=client,
            prompt=prompt,
            response_schema=ClaimExtraction,
            system_instruction=system_instruction,
            temperature=0.1,
        )
        cleaned_claims = [c.strip() for c in extraction.claims if c.strip()]
        cleaned_queries = [q.strip() for q in extraction.search_queries if q.strip()]
        if not cleaned_claims:
            fallback = _fallback_claims(question, answer)
            return fallback, warnings
        return ClaimExtraction(
            claims=cleaned_claims[:10],
            search_queries=cleaned_queries[:3],
        ), warnings
    except Exception as exc:
        warnings.append(
            f"Stage 1 claim extraction fell back to sentence splitting ({type(exc).__name__})."
        )
        return _fallback_claims(question, answer), warnings


def _build_search_queries(question: str, extraction: ClaimExtraction) -> list[str]:
    """Build a deduplicated list of concise search queries from claims and question."""
    candidates: list[str] = []
    candidates.extend(extraction.search_queries)
    if question.strip():
        candidates.append(question.strip()[:160])
    if not extraction.search_queries and extraction.claims:
        candidates.append(extraction.claims[0][:160])

    seen: set[str] = set()
    unique_queries: list[str] = []
    for query in candidates:
        normalized = re.sub(r"\s+", " ", query).strip()
        key = normalized.lower()
        if normalized and key not in seen:
            seen.add(key)
            unique_queries.append(normalized)
    return unique_queries[:3]


def _gather_wikipedia_evidence(
    queries: list[str],
    max_results: int,
    seen_urls: set[str],
) -> list[WebEvidence]:
    """Fallback live grounding via public Wikipedia Search + REST Summary APIs."""
    results: list[WebEvidence] = []
    headers = {"User-Agent": "AIAnswerAuditor/1.0"}

    for query in queries:
        if len(results) >= max_results:
            break
        try:
            search_resp = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "format": "json",
                    "srlimit": max_results,
                },
                headers=headers,
                timeout=SEARCH_TIMEOUT_SECONDS,
            )
            if not search_resp.ok:
                continue
            hits = search_resp.json().get("query", {}).get("search", [])
        except Exception:
            continue

        for hit in hits:
            if len(results) >= max_results:
                break
            title = (hit.get("title") or "").strip()
            if not title:
                continue
            slug = urllib.parse.quote(title.replace(" ", "_"))
            url = f"https://en.wikipedia.org/wiki/{slug}"
            snippet = re.sub(r"<[^>]+>", "", hit.get("snippet") or "").strip()

            try:
                summary_resp = requests.get(
                    f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}",
                    headers=headers,
                    timeout=SEARCH_TIMEOUT_SECONDS,
                )
                if summary_resp.ok:
                    data = summary_resp.json()
                    url = (
                        data.get("content_urls", {})
                        .get("desktop", {})
                        .get("page", "")
                        or url
                    )
                    snippet = (data.get("extract") or snippet).strip()
            except Exception:
                pass

            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            results.append(
                WebEvidence(
                    title=f"{title} — Wikipedia",
                    url=url,
                    snippet=snippet or "No summary available.",
                    query=query,
                )
            )
    return results


def gather_web_evidence(
    question: str,
    extraction: ClaimExtraction,
    max_results: int = MAX_WEB_RESULTS,
) -> tuple[list[WebEvidence], list[str]]:
    """Stage 2A: Query DuckDuckGo (with Wikipedia fallback) for top live web results."""
    queries = _build_search_queries(question, extraction)
    if not queries:
        return [], ["No search query could be constructed for live web grounding."]

    evidence: list[WebEvidence] = []
    seen_urls: set[str] = set()
    warnings: list[str] = []
    errors: list[str] = []

    ddgs_failed = False
    try:
        with DDGS(timeout=SEARCH_TIMEOUT_SECONDS) as ddgs:
            for query in queries:
                if len(evidence) >= max_results:
                    break
                try:
                    raw_results = list(ddgs.text(query, max_results=max_results))
                except Exception as exc:
                    errors.append(f"'{query}': {type(exc).__name__}: {exc}")
                    continue

                for item in raw_results:
                    if len(evidence) >= max_results:
                        break
                    url = (item.get("href") or item.get("url") or "").strip()
                    title = (item.get("title") or "Untitled Source").strip()
                    snippet = (item.get("body") or item.get("snippet") or "").strip()
                    if not url or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    evidence.append(
                        WebEvidence(
                            title=title,
                            url=url,
                            snippet=snippet or "No snippet provided.",
                            query=query,
                        )
                    )
    except Exception as exc:
        ddgs_failed = True
        warnings.append(
            f"Live DuckDuckGo search failed ({type(exc).__name__}: {exc}). "
            "Proceeding without web grounding."
        )

    if not ddgs_failed and not evidence:
        wiki_results = _gather_wikipedia_evidence(
            queries=queries,
            max_results=max_results,
            seen_urls=seen_urls,
        )
        evidence.extend(wiki_results)
        if evidence and errors:
            errors.clear()
            warnings.append(
                "DuckDuckGo search was rate-limited; grounded claims via live Wikipedia evidence instead."
            )

    if not evidence:
        if errors:
            warnings.append(
                "Live web search encountered errors and returned no results "
                f"({'; '.join(errors[:2])})."
            )
        else:
            warnings.append("Live web search returned no matching results.")
    elif errors:
        warnings.append(
            f"Some web search queries failed ({errors[0]}), using {len(evidence)} retrieved source(s)."
        )

    return evidence, warnings


def _normalize_math_text(expr: str) -> str:
    """Normalize unicode math symbols and thousands separators into Python syntax."""
    cleaned = expr.strip()
    cleaned = re.sub(r"(?<=\d),(?=\d{3}\b)", "", cleaned)
    cleaned = cleaned.replace("×", "*").replace("÷", "/").replace("−", "-")
    cleaned = cleaned.replace("^", "**")
    return cleaned


def _eval_math_node(node: ast.AST) -> float:
    """Safely evaluate a restricted arithmetic AST node."""
    if isinstance(node, ast.Expression):
        return _eval_math_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        if isinstance(node.value, bool):
            raise ValueError("Boolean constants are not supported.")
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARYOPS:
        return _SAFE_UNARYOPS[type(node.op)](_eval_math_node(node.operand))
    if isinstance(node, ast.BinOp):
        left = _eval_math_node(node.left)
        right = _eval_math_node(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > 1000 or abs(left) > 1e6:
                raise ValueError("Exponentiation out of safe bounds.")
            return float(left**right)
        if type(node.op) in _SAFE_BINOPS:
            return float(_SAFE_BINOPS[type(node.op)](left, right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        func = _SAFE_MATH_FUNCS.get(node.func.id)
        if func is not None and not node.keywords:
            args = [_eval_math_node(arg) for arg in node.args]
            return float(func(*args))
    raise ValueError(f"Unsupported expression element: {type(node).__name__}")


def _safe_eval_math(expr: str) -> float:
    """Parse and safely evaluate a mathematical expression string."""
    tree = ast.parse(_normalize_math_text(expr), mode="eval")
    return _eval_math_node(tree)


def _format_number(value: float) -> str:
    """Format a float concisely without trailing .0 for integers."""
    if math.isfinite(value) and value.is_integer():
        return str(int(value))
    return f"{value:.6g}"


def _check_math_expressions(answer: str) -> list[SandboxCheck]:
    """Detect and verify arithmetic equalities stated in prose outside code blocks."""
    prose_only = _PYTHON_BLOCK_RE.sub("", answer)
    checks: list[SandboxCheck] = []
    seen: set[str] = set()

    for match in _EQUATION_RE.finditer(prose_only):
        lhs_raw = match.group(1).strip()
        rhs_raw = match.group(2).strip()
        statement = f"{lhs_raw} = {rhs_raw}"
        if statement in seen:
            continue
        seen.add(statement)

        try:
            lhs_val = _safe_eval_math(lhs_raw)
            rhs_val = _safe_eval_math(rhs_raw)
        except Exception:
            continue

        passed = math.isclose(lhs_val, rhs_val, rel_tol=1e-6, abs_tol=1e-9)
        if passed:
            detail = f"Verified: {_format_number(lhs_val)} == {_format_number(rhs_val)}"
        else:
            detail = (
                f"Arithmetic mismatch: expression evaluates to {_format_number(lhs_val)}, "
                f"but answer states {_format_number(rhs_val)}."
            )
        checks.append(
            SandboxCheck(
                check_type="math",
                expression_or_code=statement,
                passed=passed,
                detail=detail,
            )
        )
        if len(checks) >= 6:
            break

    return checks


def _validate_python_ast(tree: ast.AST) -> str | None:
    """Return a reason string if the AST uses unsafe imports or builtins, else None."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_pkg = alias.name.split(".")[0]
                if root_pkg in _BLOCKED_MODULES:
                    return f"Blocked module import '{root_pkg}'."
        elif isinstance(node, ast.ImportFrom):
            root_pkg = (node.module or "").split(".")[0]
            if root_pkg in _BLOCKED_MODULES:
                return f"Blocked module import '{root_pkg}'."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _BLOCKED_CALLS:
                return f"Blocked builtin call '{node.func.id}()'."
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            return f"Blocked dunder attribute '{node.attr}'."
    return None


def _check_python_snippets(answer: str) -> list[SandboxCheck]:
    """Syntax-check and safely run Python code snippets in an isolated subprocess."""
    checks: list[SandboxCheck] = []
    snippets = _PYTHON_BLOCK_RE.findall(answer)

    for raw_code in snippets[:3]:
        code = raw_code.strip()
        if not code:
            continue

        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            checks.append(
                SandboxCheck(
                    check_type="python",
                    expression_or_code=code,
                    passed=False,
                    detail=f"SyntaxError at line {exc.lineno}: {exc.msg}",
                )
            )
            continue

        blocked_reason = _validate_python_ast(tree)
        if blocked_reason is not None:
            checks.append(
                SandboxCheck(
                    check_type="python",
                    expression_or_code=code,
                    passed=True,
                    detail=(
                        f"Syntax valid; execution skipped by sandbox safety policy ({blocked_reason})."
                    ),
                )
            )
            continue

        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-c", code],
                capture_output=True,
                text=True,
                timeout=PYTHON_SANDBOX_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            checks.append(
                SandboxCheck(
                    check_type="python",
                    expression_or_code=code,
                    passed=False,
                    detail=(
                        f"Execution timed out after {PYTHON_SANDBOX_TIMEOUT_SECONDS}s "
                        "(possible infinite loop)."
                    ),
                )
            )
            continue
        except Exception as exc:
            checks.append(
                SandboxCheck(
                    check_type="python",
                    expression_or_code=code,
                    passed=False,
                    detail=f"Sandbox execution error: {type(exc).__name__}: {exc}",
                )
            )
            continue

        stdout = proc.stdout.strip()
        stderr = proc.stderr.strip()
        if proc.returncode == 0:
            output_preview = stdout[:400] if stdout else "(no stdout)"
            checks.append(
                SandboxCheck(
                    check_type="python",
                    expression_or_code=code,
                    passed=True,
                    detail=f"Executed cleanly (exit 0). Output: {output_preview}",
                )
            )
        else:
            err_preview = stderr[:400] if stderr else f"Exited with code {proc.returncode}"
            checks.append(
                SandboxCheck(
                    check_type="python",
                    expression_or_code=code,
                    passed=False,
                    detail=f"Runtime error (exit {proc.returncode}): {err_preview}",
                )
            )

    return checks


def run_sandbox_checks(answer: str) -> list[SandboxCheck]:
    """Stage 2B: Run deterministic math and Python sandbox verification on the answer."""
    return [*_check_math_expressions(answer), *_check_python_snippets(answer)]


def _format_evidence_block(evidence: list[WebEvidence]) -> str:
    """Format live web results for the Stage 3 judge prompt."""
    if not evidence:
        return "No live web evidence could be retrieved."
    lines: list[str] = []
    for idx, item in enumerate(evidence, start=1):
        lines.append(
            f"[{idx}] Title: {item.title}\n"
            f"    URL: {item.url}\n"
            f"    Snippet: {item.snippet}"
        )
    return "\n\n".join(lines)


def _format_sandbox_block(checks: list[SandboxCheck]) -> str:
    """Format sandbox math/code results for the Stage 3 judge prompt."""
    if not checks:
        return "No mathematical equations or Python code snippets were detected."
    lines: list[str] = []
    for idx, check in enumerate(checks, start=1):
        status_label = "PASSED" if check.passed else "FAILED"
        lines.append(
            f"[{idx}] Type: {check.check_type.upper()} | Status: {status_label}\n"
            f"    Input: {check.expression_or_code}\n"
            f"    Detail: {check.detail}"
        )
    return "\n\n".join(lines)


def _reconcile_sources(
    reported_sources: list[str],
    evidence: list[WebEvidence],
) -> list[str]:
    """Ensure sources only reference verified URLs from gathered live web evidence."""
    valid_urls = [item.url for item in evidence if item.url]
    if not valid_urls:
        return []

    valid_set = set(valid_urls)
    kept = [url for url in reported_sources if url in valid_set]
    return list(dict.fromkeys(kept or valid_urls))


def _judge_and_fix(
    client: genai.Client,
    question: str,
    answer: str,
    extracted_claims: list[str],
    evidence: list[WebEvidence],
    sandbox_checks: list[SandboxCheck],
) -> AuditReport:
    """Stage 3 & 4: Cross-model independent judge, diagnosis, and fix generation."""
    system_instruction = (
        "You are an independent, rigorous AI Answer Auditor. Your job is to evaluate "
        "whether a ChatGPT response is factually and logically accurate using the provided "
        "live web evidence and deterministic math/Python sandbox results.\n\n"
        "Strict rules:\n"
        "- Base factual judgments on the live web evidence, deterministic sandbox results, "
        "and established logic. Never invent source URLs.\n"
        "- For verdict: use 'CORRECT' only when all substantive claims are accurate; "
        "'PARTIALLY INCORRECT' when some claims hold and others are wrong/misleading; "
        "'INCORRECT' when the core answer or primary claims are wrong.\n"
        "- For error_category: use 'None' if verdict is 'CORRECT', otherwise pick the best "
        "match among 'Factual Hallucination', 'Outdated Training Data', 'Math / Logic Drift', "
        "or 'Context Misinterpretation'.\n"
        "- In why_it_happened: give a clear, beginner-friendly technical explanation of why "
        "an LLM produces this behavior (e.g., probabilistic next-token prediction, knowledge "
        "cutoff limits, lack of a built-in calculator/code execution, or misreading constraints).\n"
        "- In fixed_answer: write a complete, clear, factually verified replacement answer.\n"
        "- In improved_prompt: craft a copy-pasteable prompt that prevents this failure mode "
        "(e.g., requesting step-by-step verification, current date grounding, or constraints).\n"
        "- In sources: only list URLs that actually appear in the Live Web Evidence section."
    )

    claims_text = (
        "\n".join(f"- {claim}" for claim in extracted_claims)
        if extracted_claims
        else "- (No standalone claims extracted)"
    )

    prompt = (
        f"Current Date: {date.today().isoformat()}\n\n"
        f"=== ORIGINAL QUESTION ===\n{question}\n\n"
        f"=== CHATGPT ANSWER TO AUDIT ===\n{answer}\n\n"
        f"=== STAGE 1: EXTRACTED ATOMIC CLAIMS ===\n{claims_text}\n\n"
        f"=== STAGE 2A: LIVE WEB EVIDENCE ===\n{_format_evidence_block(evidence)}\n\n"
        f"=== STAGE 2B: DETERMINISTIC SANDBOX CHECKS ===\n{_format_sandbox_block(sandbox_checks)}\n\n"
        "Return the complete AuditReport JSON."
    )

    report = _generate_structured(
        client=client,
        prompt=prompt,
        response_schema=AuditReport,
        system_instruction=system_instruction,
        temperature=0.1,
    )

    reconciled_sources = _reconcile_sources(report.sources, evidence)
    return report.model_copy(update={"sources": reconciled_sources})


def _build_local_queries(question: str, answer: str) -> ClaimExtraction:
    """Extract fallback claims and concise search queries for zero-key local mode."""
    base = _fallback_claims(question, answer)
    stop_words = {
        "who", "what", "when", "where", "why", "how", "the", "and", "for", "was",
        "are", "with", "that", "this", "from", "they", "you", "your", "many",
        "does", "did", "can", "into", "about", "first", "right", "now",
    }
    # Strip arithmetic sub-expressions before extracting search keywords
    no_math_q = _EQUATION_RE.sub(" ", question)
    no_math_q = re.sub(r"\b\d+\s*[+\-*/×÷−^%]\s*\d+\b", " ", no_math_q)
    clean_q = re.sub(r"[^A-Za-z0-9\s']", " ", no_math_q).strip()
    q_words = [w for w in clean_q.split() if len(w) > 2 and w.lower() not in stop_words][:7]

    queries: list[str] = []
    if q_words:
        queries.append(" ".join(q_words))
    for claim in base.claims[:2]:
        if "=" not in claim:
            c_words = [
                w
                for w in re.sub(r"[^A-Za-z0-9\s]", " ", claim).split()
                if len(w) > 2 and w.lower() not in stop_words
            ][:6]
            if c_words:
                queries.append(" ".join(c_words))
    queries.extend(base.search_queries)
    return ClaimExtraction(claims=base.claims, search_queries=list(dict.fromkeys(queries))[:3])


def _best_evidence_sentence(
    claim: str,
    question: str,
    evidence: list[WebEvidence],
) -> str:
    """Return the most relevant sentence from gathered evidence for a claim."""
    stop = {"that", "this", "with", "from", "were", "first", "about", "there", "novel", "published"}
    claim_tokens = set(re.findall(r"[a-z0-9]{3,}", claim.lower())) - stop
    query_tokens = set(re.findall(r"[a-z0-9]{3,}", question.lower())) - stop
    target_tokens = claim_tokens | query_tokens

    best_sent = ""
    best_rank = (-1, -1)
    for idx, item in enumerate(evidence):
        title_tokens = set(re.findall(r"[a-z0-9]{3,}", item.title.lower()))
        title_bonus = len(target_tokens & title_tokens)
        for sent in re.split(r"(?<=[.!?])\s+", item.snippet):
            sent_clean = sent.strip()
            if not sent_clean:
                continue
            sent_tokens = set(re.findall(r"[a-z0-9]{3,}", sent_clean.lower()))
            overlap = len(target_tokens & sent_tokens)
            if overlap < 1 and title_bonus < 1:
                continue
            rank = (overlap * 2 + title_bonus * 3, -idx)
            if rank > best_rank:
                best_rank = rank
                best_sent = sent_clean
    return best_sent


def _local_evidence_judge(
    question: str,
    answer: str,
    extracted_claims: list[str],
    evidence: list[WebEvidence],
    sandbox_checks: list[SandboxCheck],
) -> AuditReport:
    """Deterministic zero-key fallback evaluator using live web evidence and sandbox checks."""
    evidence_blob = " ".join(f"{item.title} {item.snippet}" for item in evidence)
    evidence_lower = evidence_blob.lower()
    question_years = set(re.findall(r"\b(?:1[5-9]\d{2}|20\d{2})\b", question))

    breakdown: list[ClaimCheck] = []
    has_math_or_code_error = any(not c.passed for c in sandbox_checks)
    has_factual_error = False
    has_outdated_cue = bool(
        re.search(
            r"\b(as of my|latest information|not yet been released|newest stable|cutoff)\b",
            answer,
            re.IGNORECASE,
        )
    )

    claims_to_check = extracted_claims or ([answer.strip()] if answer.strip() else [])
    for claim in claims_to_check:
        claim_lower = claim.lower()

        # 1. Match deterministic sandbox checks first
        matched_failed_sandbox = next(
            (
                c
                for c in sandbox_checks
                if not c.passed
                and (
                    c.expression_or_code.split("=")[0].strip() in claim
                    or (c.check_type == "python" and ("```" in claim or "python" in claim_lower))
                )
            ),
            None,
        )
        if matched_failed_sandbox is not None:
            breakdown.append(
                ClaimCheck(
                    claim=claim,
                    status="Contradicted",
                    correction=matched_failed_sandbox.detail,
                )
            )
            continue

        matched_passed_sandbox = next(
            (
                c
                for c in sandbox_checks
                if c.passed and c.expression_or_code.split("=")[0].strip() in claim
            ),
            None,
        )
        if matched_passed_sandbox is not None and "=" in claim and len(claim) < 90:
            breakdown.append(
                ClaimCheck(
                    claim=claim,
                    status="Supported",
                    correction=f"Accurate — {matched_passed_sandbox.detail}",
                )
            )
            continue

        # 2. Cross-check factual claims against live web evidence
        best_sent = _best_evidence_sentence(claim, question, evidence)
        contradiction_reasons: list[str] = []

        if evidence:
            # Check years mentioned in claim that aren't from the question itself
            claim_years = [
                y for y in re.findall(r"\b(?:1[5-9]\d{2}|20\d{2})\b", claim) if y not in question_years
            ]
            for yr in claim_years:
                if yr not in evidence_blob:
                    evidence_years = re.findall(r"\b(?:1[5-9]\d{2}|20\d{2})\b", best_sent or evidence_blob)
                    if evidence_years:
                        contradiction_reasons.append(
                            f"Live evidence cites {evidence_years[0]} rather than {yr}."
                        )

            # Check proper-noun multi-word names (e.g., authors/people)
            names = re.findall(r"\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})+\b", claim)
            for name in names:
                if name not in question and name.lower() not in evidence_lower:
                    if best_sent:
                        contradiction_reasons.append(
                            f"'{name}' is not supported by live evidence ({best_sent})."
                        )

            # Check version/outdated claims (e.g., Python 3.11 / 3.12)
            versions = [float(v) for v in re.findall(r"\b3\.(\d{1,2})\b", claim)]
            ev_versions = [float(v) for v in re.findall(r"\b3\.(\d{1,2})\b", evidence_blob)]
            if versions and ev_versions and max(ev_versions) > max(versions) and has_outdated_cue:
                contradiction_reasons.append(
                    f"Live evidence shows newer version 3.{int(max(ev_versions))} already exists."
                )

        if contradiction_reasons:
            has_factual_error = True
            breakdown.append(
                ClaimCheck(
                    claim=claim,
                    status="Contradicted",
                    correction=" ".join(contradiction_reasons),
                )
            )
            continue

        # Check positive support via salient keyword overlap
        salient = [
            w
            for w in re.findall(r"[a-z0-9]{4,}", claim_lower)
            if w not in {"that", "this", "with", "from", "were", "first", "about", "there"}
        ]
        hits = sum(1 for w in salient if w in evidence_lower)
        if evidence and salient and hits / len(salient) >= 0.45:
            breakdown.append(
                ClaimCheck(
                    claim=claim,
                    status="Supported",
                    correction="Accurate — supported by retrieved live sources.",
                )
            )
        else:
            breakdown.append(
                ClaimCheck(
                    claim=claim,
                    status="Unverified",
                    correction=(
                        best_sent
                        if best_sent
                        else "Could not confirm conclusively without full LLM semantic judge."
                    ),
                )
            )

    # Also surface any failed sandbox checks not tied to a single sentence
    if has_math_or_code_error and not any(b.status == "Contradicted" for b in breakdown):
        for check in sandbox_checks:
            if not check.passed:
                breakdown.append(
                    ClaimCheck(
                        claim=check.expression_or_code,
                        status="Contradicted",
                        correction=check.detail,
                    )
                )

    supported = sum(1 for b in breakdown if b.status == "Supported")
    contradicted = sum(1 for b in breakdown if b.status == "Contradicted")
    total = max(1, len(breakdown))

    if contradicted > 0 and supported == 0:
        verdict = "INCORRECT"
        accuracy_score = 15 if evidence or sandbox_checks else 10
    elif contradicted > 0:
        verdict = "PARTIALLY INCORRECT"
        accuracy_score = max(25, min(80, int(100 * supported / total)))
    elif supported > 0:
        verdict = "CORRECT"
        accuracy_score = 95 if supported < total else 100
    else:
        verdict = "PARTIALLY INCORRECT"
        accuracy_score = 50

    if contradicted == 0 and not has_math_or_code_error:
        error_category = "None"
    elif has_outdated_cue and has_factual_error:
        error_category = "Outdated Training Data"
    elif has_math_or_code_error and not has_factual_error:
        error_category = "Math / Logic Drift"
    elif has_factual_error:
        error_category = "Factual Hallucination"
    else:
        error_category = "Math / Logic Drift"

    why_parts: list[str] = []
    if error_category == "None":
        why_parts.append(
            "The verified claims align with live web evidence and deterministic math/Python checks."
        )
    else:
        if has_factual_error:
            why_parts.append(
                "ChatGPT predicts plausible-sounding words from training patterns rather than checking "
                "a live database, which can cause entity/date mix-ups or outdated facts."
            )
        if has_math_or_code_error:
            why_parts.append(
                "Standard LLM text generation predicts numeric digits token-by-token instead of "
                "using an exact calculator or Python interpreter, causing arithmetic/code drift."
            )
    why_it_happened = " ".join(why_parts)

    fix_lines: list[str] = []
    for item in breakdown:
        if item.status == "Contradicted":
            fix_lines.append(f"- Correction: {item.correction}")
        elif item.status == "Supported":
            fix_lines.append(f"- Confirmed: {item.claim}")
    if not fix_lines and evidence:
        fix_lines.append(f"- Reference summary: {evidence[0].snippet}")
    fixed_answer = "\n".join(fix_lines) if fix_lines else answer

    improved_prompt = (
        f"{question}\n\n"
        "Please verify every factual date, name, and version against current sources, "
        "show step-by-step calculations for any math, and state clearly if anything is uncertain."
    )

    return AuditReport(
        verdict=verdict,
        accuracy_score=accuracy_score,
        claim_breakdown=breakdown,
        error_category=error_category,
        why_it_happened=why_it_happened,
        fixed_answer=fixed_answer,
        improved_prompt=improved_prompt,
        sources=[item.url for item in evidence if item.url],
    )


def audit_answer(
    question: str,
    chatgpt_answer: str,
    api_key: str | None = None,
    allow_local_fallback: bool = True,
) -> AuditExecutionResult:
    """Run the 4-stage AI Answer Auditor pipeline (Gemini 2.5 Flash or Free Local Mode)."""
    clean_question = question.strip()
    clean_answer = chatgpt_answer.strip()
    if not clean_question:
        raise ValueError("Please provide the Original Question before auditing.")
    if not clean_answer:
        raise ValueError("Please provide ChatGPT's Answer before auditing.")

    warnings: list[str] = []
    resolved_key: str | None = None
    try:
        resolved_key = resolve_api_key(api_key)
    except ValueError:
        if not allow_local_fallback:
            raise

    if resolved_key is None:
        warnings.append(
            "Running in Free Local Mode (Live Web Grounding + Deterministic Math/Python Sandbox) "
            "because GEMINI_API_KEY is not set. Add a GEMINI_API_KEY for full Gemini 2.5 Flash reasoning."
        )
        extraction = _build_local_queries(clean_question, clean_answer)
        evidence, search_warnings = gather_web_evidence(clean_question, extraction)
        warnings.extend(search_warnings)
        sandbox_checks = run_sandbox_checks(clean_answer)
        report = _local_evidence_judge(
            question=clean_question,
            answer=clean_answer,
            extracted_claims=extraction.claims,
            evidence=evidence,
            sandbox_checks=sandbox_checks,
        )
        return AuditExecutionResult(
            report=report,
            extracted_claims=extraction.claims,
            web_evidence=evidence,
            sandbox_checks=sandbox_checks,
            warnings=warnings,
        )

    client = genai.Client(api_key=resolved_key)

    # Stage 1: Atomic Claim Extraction
    extraction, stage1_warnings = extract_claims(client, clean_question, clean_answer)
    warnings.extend(stage1_warnings)

    # Stage 2: Live Web Grounding & Sandbox Check
    evidence, search_warnings = gather_web_evidence(clean_question, extraction)
    warnings.extend(search_warnings)
    sandbox_checks = run_sandbox_checks(clean_answer)

    # Stage 3 & 4: Cross-Model Independent Judge + Diagnostic & Fix Generation
    report = _judge_and_fix(
        client=client,
        question=clean_question,
        answer=clean_answer,
        extracted_claims=extraction.claims,
        evidence=evidence,
        sandbox_checks=sandbox_checks,
    )

    return AuditExecutionResult(
        report=report,
        extracted_claims=extraction.claims,
        web_evidence=evidence,
        sandbox_checks=sandbox_checks,
        warnings=warnings,
    )
