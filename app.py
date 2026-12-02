"""Streamlit web interface for the AI Answer Auditor application."""

from __future__ import annotations

import html
import os
from typing import TypedDict

from dotenv import load_dotenv
import streamlit as st

from schemas import AuditExecutionResult
from verifier import audit_answer

load_dotenv()


class SampleCase(TypedDict):
    """Pre-built demo case for instant testing in the UI."""

    label: str
    question: str
    answer: str


SAMPLE_CASES: dict[str, SampleCase] = {
    "Select a sample test case...": {
        "label": "None",
        "question": "",
        "answer": "",
    },
    "1. Factual Hallucination (Wrong Author & Math Drift)": {
        "label": "Factual Hallucination",
        "question": (
            "Who wrote the novel '1984', in what year was it first published, "
            "and if a reader reads 24 pages per day for 17 days, how many pages do they finish?"
        ),
        "answer": (
            "The dystopian novel '1984' was written by Aldous Huxley and first published "
            "in 1952. If a reader finishes 24 pages per day for 17 days, 24 * 17 = 418 pages."
        ),
    },
    "2. Outdated Training Data (Python Latest Release)": {
        "label": "Outdated Training Data",
        "question": "What is the latest stable major release series of Python right now (2026)?",
        "answer": (
            "As of my latest information, Python 3.11 is the newest stable release of Python, "
            "and Python 3.12 has not yet been released."
        ),
    },
    "3. Correct Answer (Verified Fact + Calculation)": {
        "label": "Correct Answer",
        "question": (
            "What is the capital of Japan, and what is 15 * 12?"
        ),
        "answer": (
            "The capital of Japan is Tokyo. Regarding the calculation, 15 * 12 = 180."
        ),
    },
}

VERDICT_STYLES: dict[str, dict[str, str]] = {
    "CORRECT": {
        "bg": "#ecfdf3",
        "border": "#16a34a",
        "text": "#14532d",
        "icon": "✅",
        "label": "CORRECT",
        "accent": "#16a34a",
    },
    "PARTIALLY INCORRECT": {
        "bg": "#fefce8",
        "border": "#ca8a04",
        "text": "#713f12",
        "icon": "⚠️",
        "label": "PARTIALLY INCORRECT",
        "accent": "#ca8a04",
    },
    "INCORRECT": {
        "bg": "#fef2f2",
        "border": "#dc2626",
        "text": "#7f1d1d",
        "icon": "❌",
        "label": "INCORRECT",
        "accent": "#dc2626",
    },
}

STATUS_BADGE: dict[str, str] = {
    "Supported": "🟢 Supported",
    "Contradicted": "🔴 Contradicted",
    "Unverified": "🟡 Unverified",
}


def _inject_custom_css() -> None:
    """Apply clean dashboard styling for banners, gauges, badges, and cards."""
    st.markdown(
        """
        <style>
            .auditor-card {
                border-radius: 12px;
                padding: 1rem 1.2rem;
                border: 1px solid rgba(128, 128, 128, 0.25);
                background-color: rgba(128, 128, 128, 0.05);
                height: 100%;
            }
            .verdict-banner {
                border-radius: 12px;
                padding: 1.1rem 1.25rem;
                border-left: 6px solid;
                margin-bottom: 0.5rem;
            }
            .verdict-title {
                font-size: 1.35rem;
                font-weight: 700;
                margin: 0;
                line-height: 1.3;
            }
            .verdict-sub {
                font-size: 0.9rem;
                margin-top: 0.25rem;
                opacity: 0.9;
            }
            .category-badge {
                display: inline-block;
                padding: 0.45rem 0.85rem;
                border-radius: 999px;
                font-weight: 600;
                font-size: 0.9rem;
                border: 1px solid rgba(128, 128, 128, 0.35);
                background-color: rgba(128, 128, 128, 0.1);
                margin-top: 0.35rem;
            }
            .gauge-wrap {
                width: 100%;
                background: rgba(128, 128, 128, 0.2);
                border-radius: 999px;
                height: 10px;
                overflow: hidden;
                margin-top: 0.45rem;
            }
            .gauge-fill {
                height: 100%;
                border-radius: 999px;
                transition: width 0.3s ease;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _init_session_state() -> None:
    """Initialize Streamlit session state keys safely."""
    st.session_state.setdefault("question_input", "")
    st.session_state.setdefault("answer_input", "")
    st.session_state.setdefault("audited_question", "")
    st.session_state.setdefault("audited_answer", "")
    st.session_state.setdefault("audit_result", None)
    st.session_state.setdefault("selected_sample", "Select a sample test case...")


def _on_sample_change() -> None:
    """Populate question and answer inputs when a sample test case is chosen."""
    choice = st.session_state.get("selected_sample", "Select a sample test case...")
    sample = SAMPLE_CASES.get(choice)
    if sample and sample["label"] != "None":
        st.session_state["question_input"] = sample["question"]
        st.session_state["answer_input"] = sample["answer"]
        st.session_state["audit_result"] = None


def _render_sidebar() -> str:
    """Render sidebar controls and return the resolved Gemini API key."""
    with st.sidebar:
        st.header("⚙️ Configuration")

        env_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        has_env_key = bool(env_key and env_key != "your_gemini_api_key_here")

        api_key = env_key if has_env_key else ""
        if has_env_key:
            st.success("`GEMINI_API_KEY` loaded from `.env`.", icon="🔑")
            with st.expander("Override API Key (Optional)"):
                override_key = st.text_input(
                    "Custom GEMINI_API_KEY",
                    type="password",
                    key="sidebar_override_key",
                    placeholder="Leave blank to use .env key",
                )
                if override_key.strip():
                    api_key = override_key.strip()
        else:
            st.info(
                "No `GEMINI_API_KEY` in `.env` — **Free Local Mode** is active "
                "(Live Web + Math/Python Sandbox). Add a key below anytime for Gemini 2.5 Flash."
            )
            api_key = st.text_input(
                "Optional GEMINI_API_KEY",
                type="password",
                key="sidebar_api_key",
                help="Get a free API key from Google AI Studio for full Gemini 2.5 Flash reasoning.",
            ).strip()

        st.divider()
        st.subheader("🧪 Sample Test Cases")
        st.selectbox(
            "Load Sample Test Case",
            options=list(SAMPLE_CASES.keys()),
            key="selected_sample",
            on_change=_on_sample_change,
            help="Load a pre-built example to test the 4-stage verification pipeline immediately.",
        )

        st.divider()
        st.subheader("🧭 How It Works")
        st.markdown(
            """
            1. **Atomic Claim Extraction:** Breaks ChatGPT's response into testable statements.
            2. **Live Web Grounding & Sandbox:** Fetches top 4 DuckDuckGo results and checks math/Python snippets deterministically.
            3. **Cross-Model Judge:** `gemini-2.5-flash` cross-checks claims against live evidence.
            4. **Diagnosis & Fix:** Explains *why* the error happened, rewrites a verified answer, and suggests a better prompt.
            """
        )

    return api_key


def _render_top_metrics(result: AuditExecutionResult) -> None:
    """Render the Verdict Banner, Accuracy Score gauge, and Error Category badge."""
    report = result.report
    style = VERDICT_STYLES.get(report.verdict, VERDICT_STYLES["INCORRECT"])
    score = max(0, min(100, int(report.accuracy_score)))

    col_verdict, col_score, col_category = st.columns([2.1, 1.1, 1.3], gap="medium")

    with col_verdict:
        st.markdown(
            f"""
            <div class="verdict-banner" style="background:{style['bg']}; border-left-color:{style['border']}; color:{style['text']};">
                <div class="verdict-title">{style['icon']} Verdict: {html.escape(style['label'])}</div>
                <div class="verdict-sub">Audited {len(report.claim_breakdown)} claim(s) using live web evidence & sandbox checks.</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_score:
        st.metric(label="Accuracy Score", value=f"{score} / 100")
        st.markdown(
            f"""
            <div class="gauge-wrap" aria-label="Accuracy score gauge">
                <div class="gauge-fill" style="width:{score}%; background:{style['accent']};"></div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_category:
        st.markdown("**Error Category**")
        st.markdown(
            f'<div class="category-badge">{html.escape(report.error_category)}</div>',
            unsafe_allow_html=True,
        )


def _render_results_tabs(result: AuditExecutionResult) -> None:
    """Render the 3 diagnostic dashboard tabs."""
    report = result.report
    tab_fix, tab_why, tab_sources = st.tabs(
        [
            "🛠️ Fix & Corrected Answer",
            "🔬 Why It Happened (Root-Cause Diagnosis)",
            "🌐 Live Evidence & Sources",
        ]
    )

    with tab_fix:
        left_col, right_col = st.columns(2, gap="large")
        with left_col:
            st.subheader("ChatGPT's Original Answer")
            st.markdown(
                f'<div class="auditor-card">{html.escape(st.session_state["audited_answer"]).replace(chr(10), "<br>")}</div>',
                unsafe_allow_html=True,
            )
        with right_col:
            st.subheader("Verified Fixed Answer")
            st.success(report.fixed_answer)

        st.divider()
        st.subheader("✨ Better Prompt to Ask ChatGPT")
        st.caption("Copy and paste this prompt into ChatGPT to avoid this failure mode next time:")
        st.code(report.improved_prompt, language=None)

    with tab_why:
        st.subheader("Root-Cause Technical Explanation")
        st.info(report.why_it_happened)

        st.subheader("Claim-by-Claim Verification Breakdown")
        if report.claim_breakdown:
            table_rows = [
                {
                    "Claim": item.claim,
                    "Status": STATUS_BADGE.get(item.status, item.status),
                    "Correction / Notes": item.correction,
                }
                for item in report.claim_breakdown
            ]
            st.dataframe(
                table_rows,
                width="stretch",
                hide_index=True,
            )
        else:
            st.caption("No individual claims were returned in the breakdown.")

        if result.sandbox_checks:
            st.subheader("Deterministic Math & Python Sandbox Checks")
            for check in result.sandbox_checks:
                icon = "✅" if check.passed else "❌"
                with st.expander(
                    f"{icon} [{check.check_type.upper()}] {check.expression_or_code[:80]}",
                    expanded=not check.passed,
                ):
                    st.code(
                        check.expression_or_code,
                        language="python" if check.check_type == "python" else None,
                    )
                    if check.passed:
                        st.success(check.detail)
                    else:
                        st.error(check.detail)

    with tab_sources:
        st.subheader("Live Web Search Evidence")
        if result.web_evidence:
            for idx, item in enumerate(result.web_evidence, start=1):
                with st.container(border=True):
                    st.markdown(f"**{idx}. [{item.title}]({item.url})**")
                    st.caption(f"Query: `{item.query}` · URL: {item.url}")
                    st.write(item.snippet)
        else:
            st.warning(
                "No live web results were retrieved during this run (for example due to "
                "network limits or an empty search response). Verification relied on sandbox "
                "checks and independent model reasoning."
            )

        if report.sources:
            st.subheader("Verified Sources Cited in Audit Report")
            for url in report.sources:
                st.markdown(f"- [{url}]({url})")


def main() -> None:
    """Run the Streamlit AI Answer Auditor dashboard."""
    st.set_page_config(
        page_title="AI Answer Auditor",
        page_icon="🔍",
        layout="wide",
    )
    _inject_custom_css()
    _init_session_state()

    api_key = _render_sidebar()

    st.title("🔍 AI Answer Auditor")
    st.markdown(
        "Verify whether a ChatGPT response is **factually and logically accurate**, "
        "understand **why errors happen**, and get an **automated verified fix**."
    )

    in_col1, in_col2 = st.columns(2, gap="large")
    with in_col1:
        st.text_area(
            "Original Question",
            key="question_input",
            height=190,
            placeholder="Paste the exact prompt or question you asked ChatGPT...",
        )
    with in_col2:
        st.text_area(
            "ChatGPT's Answer",
            key="answer_input",
            height=190,
            placeholder="Paste the ChatGPT response you want to audit...",
        )

    verify_clicked = st.button(
        "Audit & Verify Answer",
        type="primary",
        width="stretch",
    )

    if verify_clicked:
        question = st.session_state["question_input"].strip()
        answer = st.session_state["answer_input"].strip()

        if not question or not answer:
            st.error("Please enter both the **Original Question** and **ChatGPT's Answer**.")
        else:
            with st.spinner("Running 4-stage audit (claims, live search, sandbox, judge)..."):
                try:
                    result = audit_answer(
                        question=question,
                        chatgpt_answer=answer,
                        api_key=api_key or None,
                    )
                    st.session_state["audited_question"] = question
                    st.session_state["audited_answer"] = answer
                    st.session_state["audit_result"] = result
                except Exception as exc:
                    st.error(f"Audit failed: {exc}")

    audit_result: AuditExecutionResult | None = st.session_state.get("audit_result")
    if audit_result is not None:
        st.divider()
        for warning in audit_result.warnings:
            st.warning(warning)
        _render_top_metrics(audit_result)
        st.write("")
        _render_results_tabs(audit_result)


if __name__ == "__main__":
    main()
