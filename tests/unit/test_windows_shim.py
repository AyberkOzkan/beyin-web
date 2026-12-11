# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import json
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from beyin_web.bridge import windows_shim


class WindowsShimTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.bridge = self.directory / "fake_bridge.py"
        self.bridge.write_text(
            "import json, sys\n"
            "payload = json.load(sys.stdin)\n"
            "print(json.dumps({'argv': sys.argv[1:], 'payload': payload, "
            "'hookSpecificOutput': {'additionalContext': payload.get('context', '')}}))\n", encoding="utf-8")
        self.arguments = ["--vault", str(self.directory / "vault with space"), "--harness", "claude", "--event", "SessionStart"]

    def invoke(self, payload: dict | str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(Path(windows_shim.__file__).resolve()), "--python", sys.executable,
             "--bridge", str(self.bridge), "--distro", "Ubuntu", "--", *self.arguments],
            input=json.dumps(payload) if isinstance(payload, dict) else payload,
            encoding="utf-8", capture_output=True, timeout=40, check=False,
        )

    def test_payload_paths_and_passthrough_arguments(self) -> None:
        payload = {"cwd": r"C:\Users\deniz\projects\atlas", "nested": {
            "path": r"\\wsl.localhost\Ubuntu\home\deniz", "file_path": r"C:\x\file",
            "project_dir": r"C:\x", "tool_cwd": r"C:\x", "command": r"C:\unchanged",
            "session_id": r"C:\unchanged"}, "items": [{"path": r"\\wsl$\Ubuntu\tmp\file"}]}
        result = self.invoke(payload)
        self.assertEqual(result.returncode, 0)
        output = json.loads(result.stdout)
        self.assertEqual(output["argv"], self.arguments)
        translated = output["payload"]
        self.assertEqual(translated["cwd"], "/mnt/c/Users/deniz/projects/atlas")
        self.assertEqual(translated["nested"]["path"], "/home/deniz")
        self.assertEqual(translated["nested"]["file_path"], "/mnt/c/x/file")
        self.assertEqual(translated["nested"]["project_dir"], "/mnt/c/x")
        self.assertEqual(translated["nested"]["command"], payload["nested"]["command"])
        self.assertEqual(translated["nested"]["session_id"], payload["nested"]["session_id"])
        self.assertEqual(translated["items"][0]["path"], "/tmp/file")

    def test_context_prefix_and_note(self) -> None:
        command = shlex.join([sys.executable, f"{self.arguments[1]}/beyin.py"])
        output = json.loads(self.invoke({"context": command + " doctor"}).stdout)
        context = output["hookSpecificOutput"]["additionalContext"]
        self.assertIn("wsl.exe -d Ubuntu --exec " + command + " doctor", context)
        self.assertTrue(context.endswith(windows_shim.NOTE))

    def test_disk_spelling(self) -> None:
        project = self.directory / "MixedCase" / "Atlas"
        project.mkdir(parents=True)
        output = json.loads(self.invoke({"cwd": str(project.parent / "atlas")}).stdout)
        self.assertEqual(output["payload"]["cwd"], str(project))

    def test_fail_open(self) -> None:
        self.bridge.write_text("print('{broken')\n", encoding="utf-8")
        for payload in ({"path": "private"}, "{invalid", " " * (1024 * 1024 + 1)):
            result = self.invoke(payload)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(json.loads(result.stdout), {})
            self.assertNotIn("private", result.stderr)

    def test_timeout_fail_open(self) -> None:
        self.bridge.write_text("import time\ntime.sleep(31)\n", encoding="utf-8")
        result = self.invoke({"path": "private"})
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {})
        self.assertEqual(result.stderr, "")
