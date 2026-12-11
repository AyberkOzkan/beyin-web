# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from beyin_web.bridge import windows_environment
from beyin_web.bridge.roots import check_root, to_wsl
from beyin_web.http.server import BeyinHTTPServer
from beyin_web.runtime.beyin_cli import BeyinRuntime


class BridgesAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.vault = self.directory / "vault"
        self.vault.mkdir()
        self.project = self.directory / "project"
        self.project.mkdir()
        self.profile = self.directory / "windows-profile"
        self.profile.mkdir()
        self.claude = self.directory / "linux-claude"
        self.codex = self.directory / "linux-codex"
        self.log = self.directory / "calls.jsonl"
        self.environment = patch.dict(os.environ, {
            "CLAUDE_CONFIG_DIR": str(self.claude), "CODEX_HOME": str(self.codex),
            "FAKE_BEYIN_LOG": str(self.log), "FAKE_BEYIN_MODE": "ok", "WSL_DISTRO_NAME": "Ubuntu",
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)
        real_exists, real_run = Path.exists, subprocess.run

        def exists(path: Path) -> bool:
            return True if path.as_posix().endswith("/binfmt_misc/WSLInterop") else real_exists(path)

        def run(arguments: list[str], **kwargs: object) -> subprocess.CompletedProcess:
            if arguments[0].endswith("cmd.exe"):
                self.assertEqual(arguments, ["/mnt/c/Windows/System32/cmd.exe", "/d", "/c", "echo %USERPROFILE%^|%SystemRoot%"])
                self.assertEqual(kwargs["cwd"], "/mnt/c")
                self.assertEqual(kwargs["timeout"], 5)
                self.assertFalse(kwargs["shell"])
                return subprocess.CompletedProcess(arguments, 0, b"C:\\Users\\deniz" + b"|C:\\Windows\r\n", b"")
            return real_run(arguments, **kwargs)

        for mocked in (
            patch.object(Path, "exists", exists), patch("beyin_web.bridge.subprocess.run", side_effect=run),
            patch("beyin_web.bridge.to_wsl", side_effect=lambda text: str(self.profile) if text == r"C:\Users\deniz" else to_wsl(text)),
            patch("beyin_web.bridge.roots.check_root", side_effect=lambda text, side, **kwargs: check_root(text, "wsl", **kwargs)),
            patch("beyin_web.http.api.register_api", return_value=None),
            patch("beyin_web.http.backups.register_backups", return_value=None),
        ):
            mocked.start()
            self.addCleanup(mocked.stop)
        windows_environment.cache_clear()
        self.addCleanup(windows_environment.cache_clear)
        self.settings = SimpleNamespace(token_enabled=True, token="test-token", static_dir=self.directory,
                                        port=0, vault=self.vault, read_only=False, backup_view=None)
        runtime = BeyinRuntime(self.vault, python=sys.executable, script=Path(__file__).resolve().parents[1] / "fixtures/fake_beyin.py")
        self.server = BeyinHTTPServer(self.settings, SimpleNamespace(), runtime)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.port = self.server.server_port
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request("GET", "/?t=test-token")
        response = connection.getresponse()
        self.cookie = "; ".join(value.split(";", 1)[0] for key, value in response.getheaders() if key.lower() == "set-cookie")
        response.read()
        connection.close()

    def stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def request(self, path: str = "", body: dict | None = None, *, key: bool = True) -> tuple[int, dict]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        headers = {"Cookie": self.cookie}
        if key:
            headers["X-Beyin-Web-Key"] = self.server.api_key
        if body is not None:
            headers.update({"Content-Type": "application/json", "X-Beyin-Web": "1", "Origin": f"http://127.0.0.1:{self.port}"})
        connection.request("POST" if body is not None else "GET", "/api/v1/bridges" + path,
                           json.dumps(body) if body is not None else None, headers)
        response = connection.getresponse()
        result = response.status, json.loads(response.read())
        connection.close()
        return result

    def preview(self, side: str = "wsl", harness: str = "claude") -> dict:
        code, result = self.request("/preview", {"side": side, "harness": harness, "roots": [str(self.project)]})
        self.assertEqual(code, 200, result)
        return result

    def install(self, preview: dict, replace: bool = False) -> tuple[int, dict]:
        return self.request("/install", {"token": preview["token"], "replace_existing": replace})

    def test_listing_and_wsl_lifecycle_single_use(self) -> None:
        code, listing = self.request()
        self.assertEqual(code, 200)
        self.assertTrue(listing["wsl"]["available"])
        self.assertTrue(listing["windows"]["available"])
        for side in ("wsl", "windows"):
            self.assertFalse(listing[side]["claude"]["installed"])
            self.assertFalse(listing[side]["codex"]["installed"])
        preview = self.preview()
        self.assertEqual(preview["add"], 5)
        code, installed = self.install(preview)
        self.assertEqual(code, 200, installed)
        self.assertTrue(installed["installed"])
        self.assertEqual(installed["roots"], [str(self.project)])
        self.assertEqual(self.install(preview)[0], 409)
        calls = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        self.assertIn(["bridge", "--harness", "claude", "--project-root", str(self.project), "--print-config"], calls)
        self.assertIn(["bridge", "--harness", "claude", "--project-root", str(self.project), "--install"], calls)
        self.assertFalse(any("--replace" in call for call in calls))
        code, removed = self.request("/uninstall", {"side": "wsl", "harness": "claude"})
        self.assertEqual(code, 200, removed)
        self.assertFalse(removed["installed"])

    def test_windows_preserves_other_tools_and_backs_up(self) -> None:
        target = self.profile / ".claude/settings.json"
        target.parent.mkdir()
        other = {"type": "command", "command": '"C:/tools/other-hook.exe" SessionStart', "timeout": 17}
        original = {"permissions": {"allow": ["Read"]}, "hooks": {"SessionStart": [{"hooks": [other]}]}}
        target.write_text(json.dumps(original), encoding="utf-8")
        preview = self.preview("windows")
        self.assertEqual((preview["keep"], preview["remove"], preview["add"]), (1, 0, 5))
        self.assertNotIn("other-hook.exe", json.dumps(preview))
        code, installed = self.install(preview)
        self.assertEqual(code, 200, installed)
        self.assertEqual(installed["kind"], "beyin-web")
        written = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(written["permissions"], original["permissions"])
        self.assertEqual(written["hooks"]["SessionStart"][0]["hooks"], [other])
        backups = list(target.parent.glob("settings.json.beyin-web-*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8")), original)
        code, removed = self.request("/uninstall", {"side": "windows", "harness": "claude"})
        self.assertEqual(code, 200, removed)
        self.assertFalse(removed["installed"])
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), original)

    def test_changed_file_makes_ticket_stale(self) -> None:
        preview = self.preview("windows")
        target = self.profile / ".claude/settings.json"
        target.parent.mkdir()
        changed = '{"changed": true}'
        target.write_text(changed, encoding="utf-8")
        code, error = self.install(preview)
        self.assertEqual(code, 409)
        self.assertEqual(error["error"]["code"], "bridge_stale")
        self.assertEqual(target.read_text(encoding="utf-8"), changed)

    def test_ticket_capacity_and_expiry(self) -> None:
        first = self.preview()
        for _ in range(4):
            self.preview()
        self.assertEqual(self.install(first)[1]["error"]["code"], "bridge_stale")
        latest = self.preview()
        import time
        now = time.monotonic()
        with patch("beyin_web.http.bridges.time.monotonic", return_value=now + 601):
            self.assertEqual(self.install(latest)[1]["error"]["code"], "bridge_stale")

    def test_backup_view_and_missing_runtime(self) -> None:
        self.settings.backup_view = "synthetic-backup"
        with patch("beyin_web.bridge.subprocess.run") as run:
            code, error = self.request("/uninstall", {"side": "wsl", "harness": "codex"})
            self.assertEqual((code, error["error"]["code"]), (403, "read_only"))
            run.assert_not_called()
        self.settings.backup_view = None
        self.server.runtime.enabled = False
        code, listing = self.request()
        self.assertEqual(code, 200)
        self.assertEqual(listing["wsl"], {"available": False})
        code, error = self.request("/uninstall", {"side": "wsl", "harness": "codex"})
        self.assertEqual((code, error["error"]["code"]), (409, "beyin_unavailable"))

    def test_existing_bridge_requires_explicit_replacement(self) -> None:
        target = self.profile / ".claude/settings.json"
        target.parent.mkdir()
        target.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "python /custom/wsl-bridge.py"}]}]}}), encoding="utf-8")
        preview = self.preview("windows")
        self.assertEqual(self.install(preview)[1]["error"]["code"], "bridge_existing")
        self.assertEqual(self.install(self.preview("windows"), True)[0], 200)

    def test_read_only_blocks_all_writes_before_io(self) -> None:
        self.settings.read_only = True
        with patch("beyin_web.bridge.subprocess.run") as run, patch("beyin_web.bridge.status.read_config") as read, patch("beyin_web.bridge.windows.write_config") as write:
            for path, body in (("/preview", {"side": "wsl", "harness": "claude", "roots": [str(self.project)]}),
                               ("/install", {"token": "unknown", "replace_existing": False}),
                               ("/uninstall", {"side": "windows", "harness": "claude"})):
                code, error = self.request(path, body)
                self.assertEqual((code, error["error"]["code"]), (403, "read_only"))
            run.assert_not_called()
            read.assert_not_called()
            write.assert_not_called()

    def test_auth_and_validation_do_not_echo_paths_or_stderr(self) -> None:
        body = {"side": "wsl", "harness": "claude", "roots": [str(self.vault)]}
        self.assertEqual(self.request("/preview", body, key=False)[0], 401)
        code, error = self.request("/preview", body)
        self.assertEqual(code, 400)
        self.assertEqual(error["error"], {"code": "bad_root", "index": 0, "reason": "root_vault"})
        self.assertNotIn(str(self.vault), json.dumps(error))
        with patch.dict(os.environ, {"FAKE_BRIDGE_ERROR": "Project roots must exist: /private/secret"}):
            code, error = self.request("/preview", {**body, "roots": [str(self.project)]})
        self.assertEqual((code, error["error"]["code"]), (409, "root_missing"))
        self.assertNotIn("secret", json.dumps(error))
        for invalid in ({**body, "extra": True}, {**body, "roots": "path"}, {**body, "harness": "opencode"}):
            self.assertEqual(self.request("/preview", invalid)[0], 400)
