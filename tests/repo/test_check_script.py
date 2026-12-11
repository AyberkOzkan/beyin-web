# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import argparse
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts.check import (
    Counts, Step, exit_code, markdown_summary, merge_browser_coverage, parse_node,
    main, parse_unittest, run_lint, short_errors, summarise_counts, windows_to_wsl,
)


class CheckOutputTests(unittest.TestCase):
    def test_unittest_passed_and_expected_platform_skip(self) -> None:
        text = """test_one (tests.unit.test_records.RecordsTests.test_one) ... ok
test_posix (tests.install.test_launcher.LauncherTests.test_posix) ... skipped 'POSIX launcher is tested on Linux'
test_release (tests.install.test_install_smoke.InstallSmokeTests.test_release) ... skipped 'release only'

Ran 3 tests in 0.015s
OK (skipped=2)
"""
        counts = parse_unittest(text)["python"]
        self.assertEqual((counts.passed, counts.failed, len(counts.skips)), (1, 0, 2))
        step = summarise_counts("python", counts)
        self.assertEqual(step.status, "passed")
        self.assertIn("1 skipped (other platform)", step.detail)
        self.assertIn("1 skipped (not requested)", step.detail)

    def test_unittest_failure_keeps_name_and_traceback(self) -> None:
        text = """test_broken (tests.unit.test_records.RecordsTests.test_broken) ... FAIL

======================================================================
FAIL: test_broken (tests.unit.test_records.RecordsTests.test_broken)
----------------------------------------------------------------------
Traceback (most recent call last):
AssertionError: expected value

----------------------------------------------------------------------
Ran 1 test in 0.001s
FAILED (failures=1)
"""
        step = summarise_counts("python", parse_unittest(text)["python"])
        self.assertEqual(step.status, "failed")
        self.assertIn("test_broken", step.errors[0])
        self.assertIn("AssertionError", step.errors[0])

    def test_docstrings_and_application_output_between_name_and_verdict(self) -> None:
        text = """test_doc (tests.unit.test_records.RecordsTests.test_doc)
An explanatory docstring. ... ok
test_logs (tests.api.test_server.ServerTests.test_logs) ... server started
ok
Ran 2 tests in 0.1s
OK
"""
        counts = parse_unittest(text)["python"]
        self.assertEqual((counts.passed, counts.failed), (2, 0))

    def test_multiple_subtest_failure_blocks_are_counted(self) -> None:
        block = "\n======================================================================\nFAIL: test_one (tests.repo.test_example.Example.test_one) (item={})\n----------------------------------------------------------------------\nAssertionError: broken\n"
        counts = parse_unittest(block.format(1) + block.format(2) + "\nRan 1 test in 0.1s\nFAILED (failures=2)\n")["python"]
        self.assertEqual(counts.failed, 2)
        self.assertEqual(len(counts.errors), 2)

    def test_e2e_class_skip_is_unavailable_only_when_requested(self) -> None:
        text = """setUpClass (tests.e2e.test_home.HomeTests) ... skipped 'BEYIN_WEB_E2E=0'

Ran 0 tests in 0.001s
OK (skipped=1)
"""
        counts = parse_unittest(text)["e2e"]
        self.assertEqual(summarise_counts("e2e", counts).status, "passed")
        step = summarise_counts("e2e", counts, include_e2e=True)
        self.assertEqual(step.status, "unavailable")
        self.assertIn("BEYIN_WEB_E2E=0", step.detail)
        self.assertIn("webdriver.Edge", step.detail)

    def test_missing_browser_and_setup_error_are_distinct(self) -> None:
        text = """test_good (tests.api.test_server.ServerTests.test_good) ... ok
setUpClass (tests.e2e.test_home.HomeTests) ... skipped 'Local Edge driver unavailable'
setUpClass (tests.e2e.test_pages.PagesTests) ... ERROR

======================================================================
ERROR: setUpClass (tests.e2e.test_pages.PagesTests)
----------------------------------------------------------------------
RuntimeError: local setup failed

----------------------------------------------------------------------
Ran 1 test in 0.01s
FAILED (errors=1, skipped=1)
"""
        parsed = parse_unittest(text)
        self.assertEqual(parsed["python"].passed, 1)
        self.assertEqual(parsed["e2e"].failed, 1)
        self.assertEqual(len(parsed["e2e"].skips), 1)
        self.assertEqual(summarise_counts("e2e", parsed["e2e"], include_e2e=True).status, "failed")

    def test_missing_optional_cryptography_fails_only_in_strict_mode(self) -> None:
        counts = Counts(passed=3, skips=[("tests.unit.test_backup_crypto.CryptoTests", "optional cryptography is unavailable"),
                                         ("tests.e2e.test_backups.BackupTests", "optional cryptography is unavailable")])
        for name in ("python", "e2e"):
            with self.subTest(name=name):
                step = summarise_counts(name, counts, include_e2e=True)
                self.assertEqual(step.status, "passed")
                self.assertIn("2 skipped (optional cryptography not installed)", step.detail)
                self.assertEqual(summarise_counts(name, counts, include_e2e=True, strict=True).status, "unavailable")

    def test_unrecognised_skip_is_missing(self) -> None:
        self.assertEqual(summarise_counts("python", Counts(skips=[("tests.repo.test_privacy.PrivacyTests", "git unavailable")])).status,
                         "unavailable")

    def test_release_only_skip_is_missing_in_release_smoke(self) -> None:
        counts = Counts(skips=[("tests.install.test_install_smoke.InstallSmokeTests.test_run", "release only")])
        self.assertEqual(summarise_counts("python", counts, release=True).status, "unavailable")

    def test_aborted_unittest_is_not_successful(self) -> None:
        self.assertGreater(parse_unittest("Traceback: import failed")["python"].failed, 0)

    def test_node_tap_success_and_skip(self) -> None:
        counts = parse_node("ok 1 - first\n# tests 3\n# pass 2\n# fail 0\n# skipped 1\n")
        self.assertEqual((counts.passed, counts.failed, len(counts.skips)), (2, 0, 1))

    def test_node_spec_failure(self) -> None:
        counts = parse_node("ℹ tests 2\nℹ pass 1\nℹ fail 1\nℹ skipped 0\n✖ failing tests:\ntest at example.mjs:12\nAssertionError: broken\n")
        self.assertEqual((counts.passed, counts.failed), (1, 1))
        self.assertIn("example.mjs:12", counts.errors[0])

    def test_node_tap_failure(self) -> None:
        counts = parse_node("not ok 1 - broken\n  ---\n  error: 'expected'\n  ...\n1..1\n# tests 1\n# pass 0\n# fail 1\n")
        self.assertEqual(counts.failed, 1)
        self.assertIn("broken", counts.errors[0])

    def test_missing_node_summary_is_a_failure(self) -> None:
        self.assertGreater(parse_node("node: bad option").failed, 0)

    def test_exit_code_strict_and_failure_precedence(self) -> None:
        self.assertEqual(exit_code([Step("python")]), 0)
        self.assertEqual(exit_code([Step("tour", "n/a")], strict=True), 0)
        missing = [Step("e2e", "unavailable")]
        self.assertEqual(exit_code(missing), 3)
        self.assertEqual(exit_code(missing, strict=True), 1)
        self.assertEqual(exit_code([*missing, Step("node", "failed")]), 1)

    def test_markdown_summary_contains_same_verdict_and_details(self) -> None:
        text = markdown_summary([Step("python", detail="4 passed | 1 skipped", seconds=102)], "passed")
        self.assertIn("4 passed \\| 1 skipped", text)
        self.assertIn("1m42s", text)
        self.assertTrue(text.endswith("check: passed\n"))

    def test_diagnostics_are_bounded_and_native_stack_is_removed(self) -> None:
        lines = short_errors(["FAIL: one\n    GetHandleVerifier [0x01]\n    msedgedriver!GetHandleVerifier [0x02]\n" + "x" * 500 + "\n" + "error\n" * 200])
        self.assertEqual(len(lines), 160)
        self.assertTrue(all(len(line) <= 400 for line in lines))
        self.assertFalse(any("GetHandleVerifier" in line for line in lines))

    def test_windows_path_conversion(self) -> None:
        self.assertEqual(windows_to_wsl(r"C:\a\b"), "/mnt/c/a/b")
        self.assertEqual(windows_to_wsl("D:/space here/vault"), "/mnt/d/space here/vault")
        for path in ("relative", "/home/user/vault", r"\\server\vault", "C:relative"):
            self.assertIsNone(windows_to_wsl(path))


class LintTests(unittest.TestCase):
    entries = (
        "node_modules/eslint/bin/eslint.js",
        "node_modules/stylelint/bin/stylelint.mjs",
        "node_modules/html-validate/bin/html-validate.mjs",
    )

    def setUp(self) -> None:
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        for entry in self.entries:
            path = self.root / entry
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.enterContext(patch("scripts.check.ROOT", self.root))
        self.node = self.enterContext(patch("scripts.check.shutil.which", return_value="node"))
        self.enterContext(patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": ""}))
        self.reports = [
            [{"filePath": "beyin_web/static/js/main.js", "messages": []}],
            [{"source": "beyin_web/static/css/pages/home.css", "warnings": [],
              "parseErrors": [], "invalidOptionWarnings": []}],
            [{"filePath": "beyin_web/static/index.html", "messages": []}],
        ]
        self.process = self.enterContext(patch("scripts.check.subprocess.run"))
        self.args = argparse.Namespace(strict=False, verbose=False)

    def prepare_reports(self, codes: tuple[int, int, int] = (0, 0, 0)) -> None:
        self.process.side_effect = [
            subprocess.CompletedProcess([], code, stdout=json.dumps(report))
            for report, code in zip(self.reports, codes)
        ]

    def test_missing_tools_are_optional_unless_strict(self) -> None:
        for entry in self.entries:
            with self.subTest(entry=entry):
                path = self.root / entry
                path.unlink()
                for strict in (False, True):
                    self.args.strict = strict
                    step = run_lint(self.args, {})
                    self.assertEqual(step.status, "unavailable" if strict else "n/a")
                    self.assertEqual(step.detail, "araçlar kurulu değil: npm ci")
                    self.assertEqual(exit_code([step], strict), 1 if strict else 0)
                    with redirect_stdout(io.StringIO()) as output:
                        code = main(["quick", "--only", "lint"] + (["--strict"] if strict else []))
                    self.assertEqual(code, 1 if strict else 0)
                    self.assertIn("lint  ", output.getvalue())
                path.touch()
        self.process.assert_not_called()

    def test_missing_node_is_optional_unless_strict(self) -> None:
        self.node.return_value = None
        for strict in (False, True):
            self.args.strict = strict
            step = run_lint(self.args, {})
            self.assertEqual(step.status, "unavailable" if strict else "n/a")
            self.assertEqual(exit_code([step], strict), 1 if strict else 0)
        self.process.assert_not_called()

    def test_missing_node_modules_does_not_start_tools(self) -> None:
        with patch("scripts.check.Path.is_dir", return_value=False):
            self.assertEqual(run_lint(self.args, {}).status, "n/a")
        self.process.assert_not_called()

    def test_clean_reports_pass_and_use_local_entry_points(self) -> None:
        self.prepare_reports()
        step = run_lint(self.args, {})
        self.assertEqual(step.status, "passed")
        self.assertEqual(step.detail, "eslint 0  stylelint 0  html-validate 0")
        self.assertEqual(step.errors, [])
        commands = [call.args[0] for call in self.process.call_args_list]
        self.assertEqual(commands, [
            ["node", self.entries[0], "beyin_web/static", "--format", "json"],
            ["node", self.entries[1], "beyin_web/static/**/*.css", "--formatter", "json"],
            ["node", self.entries[2], "beyin_web/static", "--ext", ".html", "--formatter", "json"],
        ])
        self.assertTrue(all(call.kwargs["cwd"] == self.root for call in self.process.call_args_list))

    def test_each_tool_finding_fails_with_file_line_and_rule(self) -> None:
        for index, (field, diagnostic, expected) in enumerate((
            ("messages", {"line": 8, "ruleId": "no-unused-vars", "message": "Unused import"},
             "beyin_web/static/js/main.js:8 no-unused-vars Unused import"),
            ("warnings", {"line": 15, "rule": "no-duplicate-selectors", "text": "Duplicate selector"},
             "beyin_web/static/css/pages/home.css:15 no-duplicate-selectors Duplicate selector"),
            ("messages", {"line": 28, "ruleId": "wcag/h30", "message": "Missing link text"},
             "beyin_web/static/index.html:28 wcag/h30 Missing link text"),
        )):
            with self.subTest(tool=index):
                self.reports[index][0][field] = [diagnostic]
                codes = tuple(1 if i == index else 0 for i in range(3))
                self.prepare_reports(codes)
                step = run_lint(self.args, {})
                self.assertEqual(step.status, "failed")
                self.assertIn(expected, step.errors)
                self.assertEqual(exit_code([step]), 1)
                self.reports[index][0][field] = []

    def test_crash_or_invalid_report_fails_and_keeps_diagnostics(self) -> None:
        for output in ("Error: checker crashed\ntrace line", "{}", '[{"messages": []}]'):
            with self.subTest(output=output):
                self.prepare_reports()
                self.process.side_effect = [
                    subprocess.CompletedProcess([], 2, stdout=output),
                    subprocess.CompletedProcess([], 0, stdout=json.dumps(self.reports[1])),
                    subprocess.CompletedProcess([], 0, stdout=json.dumps(self.reports[2])),
                ]
                step = run_lint(self.args, {})
                self.assertEqual(step.status, "failed")
                self.assertIn(output, "\n".join(short_errors(step.errors)))
                self.assertIn("eslint error", step.detail)

    def test_nonzero_exit_without_findings_fails(self) -> None:
        self.prepare_reports((0, 2, 0))
        step = run_lint(self.args, {})
        self.assertEqual(step.status, "failed")
        self.assertIn("stylelint: exited with code 2 without findings", "\n".join(step.errors))

    def test_lint_runs_after_node_at_every_level(self) -> None:
        for level in ("quick", "full", "release"):
            with self.subTest(level=level):
                order: list[str] = []
                with (
                    patch("scripts.check.run_python", return_value=[]),
                    patch("scripts.check.run_node", side_effect=lambda *_: order.append("node") or Step("node")),
                    patch("scripts.check.run_lint", side_effect=lambda *_: order.append("lint") or Step("lint")),
                    patch("scripts.check.run_wsl", return_value=Step("wsl")),
                    patch("scripts.check.run_real_tour", return_value=Step("tour")),
                    patch("scripts.check.run_privacy", return_value=Step("privacy")),
                    redirect_stdout(io.StringIO()),
                ):
                    self.assertEqual(main([level]), 0)
                self.assertEqual(order, ["node", "lint"])
        self.process.assert_not_called()

    def test_no_node_skips_lint_even_when_selected(self) -> None:
        for only in ([], ["--only", "lint"]):
            with patch("scripts.check.run_python", return_value=[]), redirect_stdout(io.StringIO()):
                self.assertEqual(main(["quick", "--no-node", *only]), 0)
        self.process.assert_not_called()


class BrowserCoverageTests(unittest.TestCase):
    def test_innermost_ranges_and_union_across_navigations(self) -> None:
        first = {"result": [{"url": "http://127.0.0.1/static/js/__coverage_probe__.js?v=1", "functions": [
            {"functionName": "", "ranges": [{"startOffset": 0, "endOffset": 100, "count": 1}]},
            {"functionName": "outer", "ranges": [
                {"startOffset": 10, "endOffset": 90, "count": 1},
                {"startOffset": 20, "endOffset": 80, "count": 0},
                {"startOffset": 30, "endOffset": 40, "count": 1}]},
            {"functionName": "never", "ranges": [{"startOffset": 50, "endOffset": 60, "count": 0}]}
        ]}]}
        result = merge_browser_coverage([first])[0]
        self.assertEqual((result["size"], result["covered"], result["percent"]), (100, 50, 50))
        self.assertEqual(result["unexecuted"], ["never"])
        second = {"result": [{"url": "http://127.0.0.1/static/js/__coverage_probe__.js?v=2", "functions": [
            {"functionName": "", "ranges": [{"startOffset": 0, "endOffset": 100, "count": 0}]},
            {"functionName": "outer", "ranges": [{"startOffset": 20, "endOffset": 30, "count": 1}]},
            {"functionName": "never", "ranges": [{"startOffset": 50, "endOffset": 60, "count": 1}]}
        ]}]}
        result = merge_browser_coverage([first, second])[0]
        self.assertEqual(result["covered"], 70)
        self.assertEqual(result["unexecuted"], [])

    def test_scripts_outside_static_js_are_excluded(self) -> None:
        self.assertEqual(merge_browser_coverage([{"result": [{"url": "about:blank", "functions": []}]}]), [])

    def test_adjacent_disjoint_and_empty_ranges(self) -> None:
        result = merge_browser_coverage([{"result": [{"url": "/static/js/__empty_probe__.js", "functions": []}]}])[0]
        self.assertEqual((result["size"], result["covered"], result["percent"]), (0, 0, 0))

    def test_utf16_ranges_are_converted_to_utf8_bytes(self) -> None:
        path = "/static/js/__unicode_probe__.js"
        samples = [{"result": [{"url": path, "functions": [
            {"functionName": "", "ranges": [{"startOffset": 0, "endOffset": 5, "count": 1}]},
            {"functionName": "unused", "ranges": [{"startOffset": 1, "endOffset": 3, "count": 0}]}
        ]}]}]
        result = merge_browser_coverage(samples, {path: "a😀çb"})[0]
        self.assertEqual(result["size"], 8)
        self.assertEqual(result["covered"], 4)

    def test_same_named_functions_keep_separate_execution_counts(self) -> None:
        result = merge_browser_coverage([{"result": [{"url": "/static/js/__names_probe__.js", "functions": [
            {"functionName": "load", "ranges": [{"startOffset": 0, "endOffset": 10, "count": 1}]},
            {"functionName": "load", "ranges": [{"startOffset": 10, "endOffset": 20, "count": 0}]}
        ]}]}])[0]
        self.assertEqual(result["unexecuted"], ["load@10"])
