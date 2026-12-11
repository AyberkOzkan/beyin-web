# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import http.client
import json
import os
from dataclasses import replace
from unittest.mock import patch

from beyin_web.http.memory import register_memory
from beyin_web.runtime.beyin_cli import BeyinRuntime
from tests.api.test_server import ServerCase
from tests.support import FIXTURES


class MemoryCompactTests(ServerCase):
    token_enabled = True

    def setUp(self) -> None:
        super().setUp()
        self.log = self.root / "compact-arguments.jsonl"
        environment = patch.dict(os.environ, {
            "FAKE_BEYIN_MODE": "ok", "FAKE_BEYIN_LOG": str(self.log),
            "FAKE_COMPACT_MODE": "planned", "FAKE_MEMORY_OVER_LIMIT": "0",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.server.runtime = BeyinRuntime(self.vault, script=FIXTURES / "fake_beyin.py")
        self.compact = register_memory(self.server)

    def headers(self) -> dict[str, str]:
        return {"Origin": f"http://127.0.0.1:{self.server.server_port}",
                "Content-Type": "application/json", "X-Beyin-Web": "1",
                "X-Beyin-Web-Key": self.server.api_key,
                "Cookie": f"bw_session_{self.server.server_port}={self.server.session}"}

    def post(self, suffix: str = "/preview", body: object = None, *, omit: str | None = None) -> tuple[int, dict]:
        headers = self.headers()
        if omit:
            headers.pop(omit)
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            connection.request("POST", "/api/v1/memory/compact" + suffix,
                               body=json.dumps({} if body is None else body), headers=headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()] if self.log.exists() else []

    def preview(self) -> dict:
        status, result = self.post()
        self.assertEqual(status, 200, result)
        return result

    def assert_error(self, response: tuple[int, dict], status: int, code: str) -> None:
        self.assertEqual((response[0], response[1]["error"]["code"]), (status, code))

    def test_preview_redacts_paths_apply_runs_once_and_token_is_consumed(self) -> None:
        preview = self.preview()
        self.assertEqual(preview["status"], "dry_run")
        self.assertEqual(len(preview["token"]), 43)
        self.assertEqual(preview["files"]["Last-Session.md"], {
            "status": "planned", "chars": 9809, "limit": 3000, "chars_after": 2687,
            "moved_entries": 7, "within_limit_after": True, "backup": "planned", "decisions_planned": 2,
        })
        status, result = self.post("", {"token": preview["token"]})
        self.assertEqual(status, 200, result)
        self.assertEqual(result["status"], "compacted")
        self.assertEqual(set(result["files"]["Last-Session.md"]), {
            "status", "chars", "limit", "chars_after", "backup", "decisions_added",
        })
        for response in (preview, result):
            encoded = json.dumps(response, ensure_ascii=False)
            for secret in ("reason", "archive", "directory", str(self.vault), self.vault.as_posix()):
                self.assertNotIn(secret, encoded)
        self.assertEqual(self.calls().count(["companion-compact"]), 1)
        self.assert_error(self.post("", {"token": preview["token"]}), 409, "compact_stale")
        self.assertEqual(self.calls().count(["companion-compact"]), 1)

    def test_changed_file_consumes_token_without_apply(self) -> None:
        for name in ("Last-Session.md", "Threads.md"):
            with self.subTest(name=name):
                token = self.preview()["token"]
                with (self.vault / "🔮 850-Companion" / name).open("a", encoding="utf-8") as stream:
                    stream.write("\nAnother session wrote this line.\n")
                self.assert_error(self.post("", {"token": token}), 409, "compact_stale")
                self.assert_error(self.post("", {"token": token}), 409, "compact_stale")
        self.assertNotIn(["companion-compact"], self.calls())

    def test_write_during_the_dry_run_is_stale(self) -> None:
        # The user approves what the dry run saw; a session writing meanwhile must not be compacted unseen.
        dry_run = self.server.runtime.compact_preview

        def preview_while_another_session_writes() -> dict[str, object]:
            with (self.vault / "🔮 850-Companion" / "Last-Session.md").open("a", encoding="utf-8") as stream:
                stream.write("\nWritten while the dry run was running.\n")
            return dry_run()

        with patch.object(self.server.runtime, "compact_preview", preview_while_another_session_writes):
            token = self.preview()["token"]
        self.assert_error(self.post("", {"token": token}), 409, "compact_stale")
        self.assertNotIn(["companion-compact"], self.calls())

    def test_missing_then_created_file_is_stale(self) -> None:
        path = self.vault / "🔮 850-Companion" / "Threads.md"
        path.unlink()
        token = self.preview()["token"]
        path.write_text("# New threads\n", encoding="utf-8")
        self.assert_error(self.post("", {"token": token}), 409, "compact_stale")
        self.assertNotIn(["companion-compact"], self.calls())

    def test_expired_and_unknown_tokens(self) -> None:
        token = self.preview()["token"]
        hashes, result, _ = self.compact.tokens[token]
        self.compact.tokens[token] = (hashes, result, 0.0)
        self.assert_error(self.post("", {"token": token}), 409, "compact_stale")
        self.assert_error(self.post("", {"token": "unknown"}), 409, "compact_stale")
        self.assertNotIn(["companion-compact"], self.calls())

    def test_only_four_tokens_are_kept(self) -> None:
        tokens = [self.preview()["token"] for _ in range(5)]
        self.assertEqual(len(self.compact.tokens), 4)
        self.assert_error(self.post("", {"token": tokens[0]}), 409, "compact_stale")

    def test_nothing_to_do_and_non_dry_run_status_do_not_apply(self) -> None:
        for mode in ("within_limit", "needs_attention", "conflict"):
            with self.subTest(mode=mode), patch.dict(os.environ, {"FAKE_COMPACT_MODE": mode}):
                token = self.preview()["token"]
                self.assert_error(self.post("", {"token": token}), 409, "compact_nothing")
        self.assertNotIn(["companion-compact"], self.calls())

    def test_needs_rewrite_and_conflict_are_json_results(self) -> None:
        with patch.dict(os.environ, {"FAKE_COMPACT_MODE": "needs_rewrite"}):
            preview = self.preview()
            self.assertEqual(preview["files"]["Last-Session.md"]["status"], "needs_rewrite")
            status, result = self.post("", {"token": preview["token"]})
            self.assertEqual((status, result["status"]), (200, "needs_rewrite"))
            self.assertEqual(result["files"]["Last-Session.md"]["backup"], "written")
        token = self.preview()["token"]
        with patch.dict(os.environ, {"FAKE_COMPACT_MODE": "conflict"}):
            status, result = self.post("", {"token": token})
        self.assertEqual((status, result["status"]), (200, "conflict"))

    def test_apply_invalidates_scan_and_doctor(self) -> None:
        token = self.preview()["token"]
        with patch.object(self.server.source, "invalidate", wraps=self.server.source.invalidate) as invalidate:
            self.assertEqual(self.post("", {"token": token})[0], 200)
        invalidate.assert_called_once_with()
        self.assertIsNone(self.server.runtime._doctor_at)

    def test_read_only_and_backup_view_refuse_both_endpoints_without_cli(self) -> None:
        settings = self.server.settings
        for changes in ({"read_only": True}, {"backup_view": {"label": "Backup"}}):
            self.server.settings = replace(settings, **changes)
            for suffix, body in (("/preview", {}), ("", {"token": "unused"})):
                self.assert_error(self.post(suffix, body), 403, "read_only")
        self.assertEqual(self.calls(), [])

    def test_unavailable_beyin_refuses_both_endpoints(self) -> None:
        self.server.runtime = BeyinRuntime(self.vault, enabled=False)
        for suffix, body in (("/preview", {}), ("", {"token": "unused"})):
            self.assert_error(self.post(suffix, body), 409, "beyin_unavailable")
        self.assertEqual(self.calls(), [])

    def test_write_authentication_and_origin_checks_precede_cli(self) -> None:
        for suffix, body in (("/preview", {}), ("", {"token": "unused"})):
            self.assert_error(self.post(suffix, body, omit="X-Beyin-Web-Key"), 401, "unauthorized")
            self.assert_error(self.post(suffix, body, omit="Origin"), 403, "forbidden_origin")
        self.assertEqual(self.calls(), [])

    def test_body_validation(self) -> None:
        for suffix, body in (("/preview", {"extra": True}), ("", {}), ("", {"token": 7}),
                             ("", {"token": "t", "extra": True})):
            self.assert_error(self.post(suffix, body), 400, "bad_request")
        self.assertEqual(self.calls(), [])

    def test_pulse_over_limit_is_sorted_restricted_and_sensitive_directory_is_hidden(self) -> None:
        with patch.dict(os.environ, {"FAKE_MEMORY_OVER_LIMIT": "1"}):
            report = self.server.runtime.doctor()
        report["companion_hygiene"]["files"]["Threads.md"]["over_limit"] = True
        report["companion_hygiene"]["files"]["Core.md"]["over_limit"] = True
        for directory, expected in (("🔮 850-Companion", ["Last-Session.md", "Threads.md"]),
                                    ("private-memory", []), (None, []), ("../outside", [])):
            report["companion_hygiene"]["directory"] = directory
            with patch.object(self.server.runtime, "doctor", return_value=report):
                status, _, raw = self.request("/api/v1/pulse", headers=self.headers())
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(raw)["memory_over_limit"], expected)
        with patch.object(self.server.runtime, "doctor", return_value=None):
            self.assertEqual(json.loads(self.request("/api/v1/pulse", headers=self.headers())[2])["memory_over_limit"], [])
