import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from app.schemas.review import FileReviewRequest, ReviewFinding
from app.services.ai_provider import AIReviewProvider
from app.services.review_service import review_file
from app.static_analysis.bandit_scanner import BanditScanner
from app.static_analysis.base import (
    BoundedCommandResult,
    ScanResult,
    StaticScanner,
    build_safe_subprocess_env,
    run_bounded_subprocess,
)
from app.static_analysis.scanner_service import run_static_analysis
from app.static_analysis.semgrep_scanner import SemgrepScanner


def _completed(
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
    output_limit_exceeded: bool = False,
) -> BoundedCommandResult:
    return BoundedCommandResult(
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        output_limit_exceeded=output_limit_exceeded,
    )


class _FakeScanner(StaticScanner):
    def __init__(self, tool_name: str, result: ScanResult) -> None:
        self._name = tool_name
        self._result = result

    @property
    def name(self) -> str:
        return self._name

    def scan(self, source_code: str, file_path: str, language: str) -> ScanResult:
        return self._result


class _StubAIProvider(AIReviewProvider):
    def __init__(self, payload: dict) -> None:
        self._payload = json.dumps(payload)

    def generate_review(self, system_instruction: str, user_prompt: str) -> str:
        return self._payload


class TestSafeSubprocessEnv(unittest.TestCase):
    def test_excludes_application_secrets(self) -> None:
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "secret-gemini", "GITHUB_TOKEN": "secret-gh"},
            clear=False,
        ):
            safe_env = build_safe_subprocess_env()
        self.assertNotIn("GEMINI_API_KEY", safe_env)
        self.assertNotIn("GITHUB_TOKEN", safe_env)
        self.assertEqual(safe_env.get("SEMGREP_SEND_METRICS"), "off")

    def test_run_bounded_subprocess_terminates_excessive_output(self) -> None:
        cmd = [sys.executable, "-c", "print('A' * 50000)"]
        result = run_bounded_subprocess(
            cmd,
            timeout=5.0,
            max_output_bytes=1024,
            env=build_safe_subprocess_env(),
        )
        self.assertTrue(result.output_limit_exceeded)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_run_bounded_subprocess_terminates_excessive_stderr(self) -> None:
        cmd = [sys.executable, "-c", "import sys; sys.stderr.write('E' * 50000)"]
        result = run_bounded_subprocess(
            cmd,
            timeout=5.0,
            max_output_bytes=1024,
            env=build_safe_subprocess_env(),
        )
        self.assertTrue(result.output_limit_exceeded)
        self.assertEqual(result.stderr, "")

    def test_run_bounded_subprocess_enforces_combined_output_limit(self) -> None:
        cmd = [
            sys.executable,
            "-c",
            "import sys; sys.stdout.write('A' * 700); sys.stderr.write('B' * 700)",
        ]
        result = run_bounded_subprocess(
            cmd,
            timeout=5.0,
            max_output_bytes=1024,
            env=build_safe_subprocess_env(),
        )
        self.assertTrue(result.output_limit_exceeded)

    def test_run_bounded_subprocess_normal_execution_and_temp_cleanup(self) -> None:
        import tempfile

        before = set(Path(tempfile.gettempdir()).glob("pr_sentinel_io_*"))
        cmd = [
            sys.executable,
            "-c",
            "import sys; sys.stdout.write('ok'); sys.stderr.write('warn')",
        ]
        result = run_bounded_subprocess(
            cmd,
            timeout=5.0,
            max_output_bytes=1024,
            env=build_safe_subprocess_env(),
        )
        after = set(Path(tempfile.gettempdir()).glob("pr_sentinel_io_*"))

        self.assertFalse(result.output_limit_exceeded)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "ok")
        self.assertEqual(result.stderr, "warn")
        self.assertEqual(after - before, set())

    def test_run_bounded_subprocess_timeout(self) -> None:
        cmd = [sys.executable, "-c", "import time; time.sleep(5)"]
        with self.assertRaises(subprocess.TimeoutExpired):
            run_bounded_subprocess(
                cmd,
                timeout=0.3,
                max_output_bytes=1024,
                env=build_safe_subprocess_env(),
            )


class TestBanditScanner(unittest.TestCase):
    def test_skips_non_python_language(self) -> None:
        result = BanditScanner().scan("const x = 1;", "app.js", "javascript")
        self.assertEqual(result.status, "skipped")
        self.assertEqual(result.findings, [])

    @patch("app.static_analysis.bandit_scanner.run_bounded_subprocess")
    def test_valid_python_scan_and_mapping(self, mock_run) -> None:
        bandit_json = json.dumps(
            {
                "results": [
                    {
                        "test_id": "B605",
                        "test_name": "start_process_with_a_shell",
                        "issue_severity": "HIGH",
                        "issue_confidence": "HIGH",
                        "issue_text": "Starting a process with a shell: Seems safe, but may be changed in the future.",
                        "line_number": 2,
                        "filename": "<stdin>",
                        "more_info": "https://bandit.readthedocs.io/en/latest/plugins/b605.html",
                    }
                ]
            }
        )
        mock_run.return_value = _completed(returncode=1, stdout=bandit_json)

        code = "import os\nos.system(user_cmd)\n"
        result = BanditScanner().scan(code, "runner.py", "python")

        self.assertEqual(result.status, "completed")
        self.assertEqual(len(result.findings), 1)
        finding = result.findings[0]
        self.assertEqual(finding.source, "bandit")
        self.assertEqual(finding.file_path, "runner.py")
        self.assertEqual(finding.severity, "high")
        self.assertEqual(finding.confidence, "high")
        self.assertEqual(finding.line_number, 2)
        self.assertEqual(finding.evidence, "os.system(user_cmd)")
        _, kwargs = mock_run.call_args
        self.assertEqual(kwargs.get("input_text"), code)

    @patch("app.static_analysis.bandit_scanner.run_bounded_subprocess")
    def test_output_limit_exceeded(self, mock_run) -> None:
        mock_run.return_value = _completed(returncode=1, output_limit_exceeded=True)
        result = BanditScanner().scan("x = 1\n", "a.py", "python")
        self.assertEqual(result.status, "failed")
        self.assertIn("size limit", result.message or "")

    @patch("app.static_analysis.bandit_scanner.run_bounded_subprocess")
    def test_empty_findings(self, mock_run) -> None:
        mock_run.return_value = _completed(returncode=0, stdout=json.dumps({"results": []}))
        result = BanditScanner().scan("x = 1\n", "ok.py", "python")
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.findings, [])

    @patch("app.static_analysis.bandit_scanner.run_bounded_subprocess")
    def test_invalid_json(self, mock_run) -> None:
        mock_run.return_value = _completed(returncode=1, stdout="{not-json")
        result = BanditScanner().scan("x = 1\n", "a.py", "python")
        self.assertEqual(result.status, "failed")

    @patch("app.static_analysis.bandit_scanner.run_bounded_subprocess")
    def test_missing_installation(self, mock_run) -> None:
        mock_run.side_effect = FileNotFoundError("not found")
        result = BanditScanner().scan("x = 1\n", "a.py", "python")
        self.assertEqual(result.status, "unavailable")

    @patch("app.static_analysis.bandit_scanner.run_bounded_subprocess")
    def test_no_module_named_bandit(self, mock_run) -> None:
        mock_run.return_value = _completed(returncode=1, stderr="No module named bandit")
        result = BanditScanner().scan("x = 1\n", "a.py", "python")
        self.assertEqual(result.status, "unavailable")

    @patch("app.static_analysis.bandit_scanner.run_bounded_subprocess")
    def test_timeout(self, mock_run) -> None:
        mock_run.side_effect = subprocess.TimeoutExpired(cmd=["bandit"], timeout=15)
        result = BanditScanner().scan("x = 1\n", "a.py", "python")
        self.assertEqual(result.status, "timed_out")

    @patch("app.static_analysis.bandit_scanner.run_bounded_subprocess")
    def test_unexpected_exit_code(self, mock_run) -> None:
        mock_run.return_value = _completed(returncode=2, stderr="error")
        result = BanditScanner().scan("x = 1\n", "a.py", "python")
        self.assertEqual(result.status, "failed")


class TestSemgrepScanner(unittest.TestCase):
    def test_skips_unsupported_language(self) -> None:
        result = SemgrepScanner(executable="semgrep").scan("SELECT 1;", "q.sql", "sql")
        self.assertEqual(result.status, "skipped")

    @patch("app.static_analysis.semgrep_scanner._find_semgrep_executable", return_value=None)
    def test_missing_executable_reports_unavailable(self, _mock_find) -> None:
        result = SemgrepScanner().scan("eval(x);", "a.js", "javascript")
        self.assertEqual(result.status, "unavailable")

    @patch("app.static_analysis.semgrep_scanner.run_bounded_subprocess")
    def test_valid_scan_mapping_and_temp_cleanup(self, mock_run) -> None:
        captured_target: list[Path] = []

        def fake_run(cmd, **_kwargs):
            captured_target.append(Path(cmd[-1]))
            self.assertIn("--metrics=off", cmd)
            semgrep_json = json.dumps(
                {
                    "results": [
                        {
                            "check_id": "rules.pr-sentinel-js-innerhtml",
                            "path": cmd[-1],
                            "start": {"line": 1},
                            "extra": {
                                "message": "Assigning directly to innerHTML can introduce XSS.",
                                "severity": "WARNING",
                                "metadata": {
                                    "category": "security",
                                    "confidence": "medium",
                                    "suggestion": "Use textContent instead.",
                                },
                            },
                        }
                    ]
                }
            )
            return _completed(returncode=1, stdout=semgrep_json)

        mock_run.side_effect = fake_run

        result = SemgrepScanner(executable="semgrep").scan(
            "el.innerHTML = data;\n",
            "../../evil/name.js",
            "javascript",
        )

        self.assertEqual(result.status, "completed")
        self.assertEqual(len(result.findings), 1)
        finding = result.findings[0]
        self.assertEqual(finding.source, "semgrep")
        self.assertEqual(finding.file_path, "../../evil/name.js")
        self.assertEqual(finding.severity, "medium")
        self.assertEqual(finding.confidence, "medium")
        self.assertEqual(finding.category, "security")
        self.assertEqual(finding.line_number, 1)
        self.assertEqual(finding.evidence, "el.innerHTML = data;")
        self.assertEqual(len(captured_target), 1)
        self.assertFalse(captured_target[0].exists())
        self.assertFalse(captured_target[0].parent.exists())

    @patch("app.static_analysis.semgrep_scanner.run_bounded_subprocess")
    def test_category_fallback_known_rule_and_unknown_rule(self, mock_run) -> None:
        semgrep_json = json.dumps(
            {
                "results": [
                    {
                        "check_id": "rules.pr-sentinel-js-eval",
                        "start": {"line": 1},
                        "extra": {
                            "message": "eval usage.",
                            "severity": "ERROR",
                            "metadata": {},
                        },
                    },
                    {
                        "check_id": "custom.unknown-style-rule",
                        "start": {"line": 2},
                        "extra": {
                            "message": "Unknown category rule.",
                            "severity": "WARNING",
                            "metadata": {"category": "unknown_cat", "confidence": "high"},
                        },
                    },
                ]
            }
        )
        mock_run.return_value = _completed(returncode=1, stdout=semgrep_json)

        result = SemgrepScanner(executable="semgrep").scan(
            "eval(x);\nconst y = 1;\n",
            "app.js",
            "javascript",
        )
        self.assertEqual(len(result.findings), 2)
        # Allowlisted rule ID maps to security
        self.assertEqual(result.findings[0].category, "security")
        # Unknown category falls back conservatively to code_quality + low confidence
        self.assertEqual(result.findings[1].category, "code_quality")
        self.assertEqual(result.findings[1].confidence, "low")

    @patch("app.static_analysis.semgrep_scanner.run_bounded_subprocess")
    def test_output_limit_timeout_and_invalid_json(self, mock_run) -> None:
        mock_run.return_value = _completed(returncode=1, output_limit_exceeded=True)
        self.assertEqual(
            SemgrepScanner(executable="semgrep").scan("eval(x)", "a.js", "javascript").status,
            "failed",
        )
        mock_run.side_effect = subprocess.TimeoutExpired(cmd=["semgrep"], timeout=15)
        self.assertEqual(
            SemgrepScanner(executable="semgrep").scan("eval(x)", "a.js", "javascript").status,
            "timed_out",
        )
        mock_run.side_effect = None
        mock_run.return_value = _completed(returncode=0, stdout="invalid-json")
        self.assertEqual(
            SemgrepScanner(executable="semgrep").scan("eval(x)", "a.js", "javascript").status,
            "failed",
        )


class TestScannerServiceAndCombinedReview(unittest.TestCase):
    def test_partial_status_when_one_scanner_unavailable(self) -> None:
        bandit_finding = ReviewFinding(
            title="Bandit B605: shell",
            description="Shell call.",
            severity="high",
            confidence="high",
            category="security",
            file_path="a.py",
            line_number=1,
            evidence="os.system(cmd)",
            suggestion="Avoid shell.",
            source="bandit",
        )
        findings, summary = run_static_analysis(
            "os.system(cmd)\n",
            "a.py",
            "python",
            scanners=[
                _FakeScanner(
                    "bandit",
                    ScanResult(tool_name="bandit", status="completed", findings=[bandit_finding]),
                ),
                _FakeScanner(
                    "semgrep",
                    ScanResult(tool_name="semgrep", status="unavailable", message="not installed"),
                ),
            ],
        )
        self.assertEqual(summary.status, "partial")
        self.assertEqual(len(findings), 1)
        self.assertEqual(summary.tools[1].status, "unavailable")

    def test_all_scanners_unavailable(self) -> None:
        findings, summary = run_static_analysis(
            "x = 1\n",
            "a.py",
            "python",
            scanners=[
                _FakeScanner("bandit", ScanResult(tool_name="bandit", status="unavailable")),
                _FakeScanner("semgrep", ScanResult(tool_name="semgrep", status="unavailable")),
            ],
        )
        self.assertEqual(summary.status, "unavailable")
        self.assertEqual(findings, [])

    def test_combined_gemini_bandit_and_semgrep_findings(self) -> None:
        code = "import os\nos.system(cmd)\n"
        bandit_finding = ReviewFinding(
            title="Bandit B605: start process with a shell",
            description="Shell invocation.",
            severity="high",
            confidence="high",
            category="security",
            file_path="run.py",
            line_number=2,
            evidence="os.system(cmd)",
            suggestion="Use subprocess.run with shell=False.",
            source="bandit",
        )
        semgrep_finding = ReviewFinding(
            title="Semgrep: pr sentinel python command injection",
            description="Command injection risk.",
            severity="high",
            confidence="high",
            category="security",
            file_path="run.py",
            line_number=2,
            evidence="os.system(cmd)",
            suggestion="Use argument list.",
            source="semgrep",
        )
        ai_provider = _StubAIProvider(
            {
                "summary": "Potential command injection identified.",
                "overall_status": "needs_attention",
                "findings": [
                    {
                        "title": "Potential command injection",
                        "description": "Unsanitized input reaches os.system.",
                        "severity": "high",
                        "confidence": "high",
                        "category": "security",
                        "file_path": "run.py",
                        "line_number": 2,
                        "evidence": "os.system(cmd)",
                        "suggestion": "Avoid shell execution.",
                    }
                ],
            }
        )

        def runner(_src: str, _path: str, _lang: str):
            return run_static_analysis(
                code,
                "run.py",
                "python",
                scanners=[
                    _FakeScanner(
                        "bandit",
                        ScanResult("bandit", "completed", [bandit_finding]),
                    ),
                    _FakeScanner(
                        "semgrep",
                        ScanResult("semgrep", "completed", [semgrep_finding]),
                    ),
                ],
            )

        response = review_file(
            FileReviewRequest(source_code=code, file_path="run.py", language="python"),
            provider=ai_provider,
            static_analysis_runner=runner,
        )
        self.assertEqual(response.overall_status, "needs_attention")
        self.assertIsNotNone(response.static_analysis)
        assert response.static_analysis is not None
        self.assertEqual(response.static_analysis.status, "completed")
        sources = {f.source for f in response.findings}
        self.assertEqual(sources, {"bandit", "semgrep", "gemini"})


if __name__ == "__main__":
    unittest.main()
