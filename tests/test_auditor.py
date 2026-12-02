"""Automated unit and integration tests for AI Answer Auditor."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import api
from schemas import AuditExecutionResult, AuditReport, ClaimExtraction
from verifier import audit_answer, gather_web_evidence, run_sandbox_checks


class AuditorPipelineTests(unittest.TestCase):
    """Tests for sandbox checks, web grounding fallback, pipeline, API, and extension."""

    def test_math_and_python_sandbox_checks(self) -> None:
        answer = (
            "In 1984. 24 * 17 = 418 and 15 * 12 = 180, plus (12 + 8) / 4 = 5 and 1,250 + 340 = 1,590.\n\n"
            "```python\n"
            "nums = [1, 2, 3]\n"
            "print(sum(nums))\n"
            "```\n\n"
            "```python\n"
            "def broken(:\n"
            "    pass\n"
            "```\n\n"
            "```python\n"
            "import os\n"
            "print(os.getcwd())\n"
            "```"
        )
        checks = run_sandbox_checks(answer)
        math_checks = [c for c in checks if c.check_type == "math"]
        py_checks = [c for c in checks if c.check_type == "python"]

        self.assertEqual(len(math_checks), 4)
        self.assertFalse(math_checks[0].passed)
        self.assertIn("408", math_checks[0].detail)
        self.assertTrue(math_checks[1].passed)
        self.assertTrue(math_checks[2].passed)
        self.assertTrue(math_checks[3].passed)

        self.assertEqual(len(py_checks), 3)
        self.assertTrue(py_checks[0].passed)
        self.assertIn("6", py_checks[0].detail)
        self.assertFalse(py_checks[1].passed)
        self.assertIn("SyntaxError", py_checks[1].detail)
        self.assertTrue(py_checks[2].passed)
        self.assertIn("skipped by sandbox safety policy", py_checks[2].detail)

    def test_ddgs_graceful_timeout_handling(self) -> None:
        extraction = ClaimExtraction(claims=["Test claim"], search_queries=["test query"])
        with patch("verifier.DDGS") as mock_ddgs:
            mock_ddgs.return_value.__enter__.side_effect = TimeoutError("network timeout")
            evidence, warnings = gather_web_evidence("Test question", extraction)
        self.assertEqual(evidence, [])
        self.assertTrue(warnings)
        self.assertIn("TimeoutError", warnings[0])

    def test_full_pipeline_with_mocked_external_services(self) -> None:
        stage1_payload = ClaimExtraction(
            claims=["1984 was written by Aldous Huxley", "24 * 17 = 418"],
            search_queries=["who wrote 1984 novel"],
        )
        stage3_payload = AuditReport(
            verdict="INCORRECT",
            accuracy_score=15,
            claim_breakdown=[
                {
                    "claim": "1984 was written by Aldous Huxley",
                    "status": "Contradicted",
                    "correction": "1984 was written by George Orwell and published in 1949.",
                },
                {
                    "claim": "24 * 17 = 418",
                    "status": "Contradicted",
                    "correction": "24 * 17 = 408.",
                },
            ],
            error_category="Factual Hallucination",
            why_it_happened="Next-token prediction confused dystopian authors and guessed arithmetic.",
            fixed_answer="George Orwell wrote 1984 (published in 1949). Also, 24 * 17 = 408.",
            improved_prompt="Cite publication details and verify arithmetic step-by-step.",
            sources=[
                "https://en.wikipedia.org/wiki/Nineteen_Eighty-Four",
                "https://hallucinated-url.example.com/fake",
            ],
        )

        mock_resp_1 = MagicMock(parsed=stage1_payload, text=stage1_payload.model_dump_json())
        mock_resp_2 = MagicMock(parsed=stage3_payload, text=stage3_payload.model_dump_json())

        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = [mock_resp_1, mock_resp_2]

        fake_ddg_results = [
            {
                "title": "Nineteen Eighty-Four - Wikipedia",
                "href": "https://en.wikipedia.org/wiki/Nineteen_Eighty-Four",
                "body": "Nineteen Eighty-Four is a dystopian novel by George Orwell published in 1949.",
            }
        ]

        with (
            patch("verifier.genai.Client", return_value=mock_client),
            patch("verifier.DDGS") as mock_ddgs,
        ):
            mock_ddgs.return_value.__enter__.return_value.text.return_value = fake_ddg_results
            result = audit_answer(
                question="Who wrote 1984 and what is 24 * 17?",
                chatgpt_answer="Aldous Huxley wrote 1984. 24 * 17 = 418.",
                api_key="dummy-key-for-test",
            )

        self.assertIsInstance(result, AuditExecutionResult)
        self.assertEqual(result.report.verdict, "INCORRECT")
        self.assertEqual(result.report.accuracy_score, 15)
        self.assertEqual(
            result.report.sources,
            ["https://en.wikipedia.org/wiki/Nineteen_Eighty-Four"],
        )
        self.assertTrue(
            any(c.check_type == "math" and not c.passed for c in result.sandbox_checks)
        )
        self.assertEqual(len(result.web_evidence), 1)

    def test_zero_key_local_fallback_mode(self) -> None:
        fake_ddg_results = [
            {
                "title": "Nineteen Eighty-Four - Wikipedia",
                "href": "https://en.wikipedia.org/wiki/Nineteen_Eighty-Four",
                "body": "Nineteen Eighty-Four is a dystopian novel by George Orwell published in 1949.",
            }
        ]
        with (
            patch("verifier.resolve_api_key", side_effect=ValueError("missing")),
            patch("verifier.DDGS") as mock_ddgs,
        ):
            mock_ddgs.return_value.__enter__.return_value.text.return_value = fake_ddg_results
            result = audit_answer(
                question="Who wrote 1984 and what is 24 * 17?",
                chatgpt_answer="Aldous Huxley wrote 1984 in 1952. Also 24 * 17 = 418.",
            )
        self.assertEqual(result.report.verdict, "INCORRECT")
        self.assertTrue(any("Free Local Mode" in w for w in result.warnings))
        self.assertTrue(any(c.status == "Contradicted" for c in result.report.claim_breakdown))
        self.assertTrue(any(c.check_type == "math" and not c.passed for c in result.sandbox_checks))

    def test_fastapi_endpoints(self) -> None:
        client = TestClient(api.app)
        health_resp = client.get("/health")
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.json()["status"], "ok")

        with patch("api.audit_answer", side_effect=ValueError("Missing Question")):
            bad_req_resp = client.post(
                "/api/audit",
                json={"question": "What is 2+2?", "answer": "5", "chatbot": "ChatGPT"},
            )
            self.assertEqual(bad_req_resp.status_code, 400)

        fake = AuditExecutionResult(
            report=AuditReport(
                verdict="INCORRECT",
                accuracy_score=0,
                claim_breakdown=[
                    {"claim": "2+2=5", "status": "Contradicted", "correction": "2+2=4"}
                ],
                error_category="Math / Logic Drift",
                why_it_happened="Arithmetic drift.",
                fixed_answer="2 + 2 = 4.",
                improved_prompt="Verify arithmetic step-by-step.",
                sources=[],
            )
        )
        with patch("api.audit_answer", return_value=fake):
            ok_resp = client.post(
                "/api/audit",
                json={"question": "What is 2+2?", "answer": "5", "chatbot": "Claude"},
                headers={"X-Gemini-Api-Key": "dummy-key"},
            )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.json()["report"]["verdict"], "INCORRECT")

    def test_extension_manifest_and_assets_exist(self) -> None:
        ext_dir = Path(__file__).resolve().parent.parent / "extension"
        manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        for rel_path in (
            "background.js",
            "adapters.js",
            "content.js",
            "popup.html",
            "popup.js",
            "icons/icon16.png",
            "icons/icon48.png",
            "icons/icon128.png",
        ):
            self.assertTrue((ext_dir / rel_path).is_file(), f"Missing extension asset: {rel_path}")


if __name__ == "__main__":
    unittest.main()
