# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


class WindowsShimInProcessTests(unittest.TestCase):
    def test_windows_path(self) -> None:
        self.assertEqual(
            windows_shim.windows_path(r"C:\Users\deniz\projects\atlas", "Ubuntu"),
            "/mnt/c/Users/deniz/projects/atlas",
        )
        self.assertEqual(
            windows_shim.windows_path(r"\\wsl.localhost\Ubuntu\home\deniz", "ubuntu"),
            "/home/deniz",
        )
        self.assertEqual(
            windows_shim.windows_path(r"\\wsl$\Debian\home\deniz", "Ubuntu"),
            r"\\wsl$\Debian\home\deniz",
        )
        self.assertEqual(windows_shim.windows_path("plain text", "Ubuntu"), "plain text")

    def test_disk_spelling(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            project = root / "MixedCase" / "Atlas"
            project.mkdir(parents=True)
            wrong_case = root / "mixedcase" / "atlas"
            self.assertEqual(windows_shim.disk_spelling(str(wrong_case)), str(project))
        self.assertEqual(windows_shim.disk_spelling("relative/path"), "relative/path")

    @unittest.skipUnless(os.name == "nt", "only Windows maps /mnt/<drive> back to the drive")
    def test_disk_spelling_maps_mnt_drive_on_windows(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve() / "Atlas"
            project.mkdir()
            text = str(project)
            wsl_spelling = "/mnt/" + text[0].lower() + "/" + text[3:].replace("\\", "/").lower()
            self.assertEqual(windows_shim.disk_spelling(wsl_spelling), text)

    def test_translate_nested_values(self) -> None:
        payload = {
            "cwd": r"C:\Users\deniz\projects\atlas",
            "items": [
                {"path": r"\\wsl.localhost\Ubuntu\home\deniz"},
                {"source_dir": r"C:\Users\deniz\projects"},
            ],
            "nested_cwd": r"C:\Users\deniz\projects\atlas",
            "command": r"C:\Users\deniz\projects\atlas",
            "message": "not a path",
        }
        # The disk is left out: a real C:\Users\deniz on the test machine must not change the result.
        with mock.patch.object(windows_shim, "disk_spelling", side_effect=lambda value: value) as spelling:
            translated = windows_shim.translate(payload, "Ubuntu")
        self.assertEqual(sorted(call.args[0] for call in spelling.call_args_list),
                         ["/mnt/c/Users/deniz/projects/atlas"] * 2)
        self.assertEqual(
            translated,
            {
                "cwd": "/mnt/c/Users/deniz/projects/atlas",
                "items": [
                    {"path": "/home/deniz"},
                    {"source_dir": "/mnt/c/Users/deniz/projects"},
                ],
                "nested_cwd": "/mnt/c/Users/deniz/projects/atlas",
                "command": r"C:\Users\deniz\projects\atlas",
                "message": "not a path",
            },
        )

    def test_run_translates_payload_and_rewrites_context(self) -> None:
        arguments = ["--vault", "/home/deniz/atlas", "--event", "SessionStart"]
        payload = {"cwd": r"C:\Users\deniz\projects\atlas", "items": [{"path": r"C:\data\file"}]}
        bridge_output = {
            "hookSpecificOutput": {
                "additionalContext": "python3 /home/deniz/atlas/beyin.py doctor",
            }
        }
        completed = subprocess.CompletedProcess([], 0, json.dumps(bridge_output), "")
        stdin = mock.Mock(buffer=io.BytesIO(json.dumps(payload).encode("utf-8")))
        with mock.patch.object(
            windows_shim.sys,
            "argv",
            ["windows_shim", "--python", "python3", "--bridge", "bridge.py",
             "--distro", "Ubuntu", "--", *arguments],
        ), mock.patch.object(windows_shim.sys, "stdin", stdin), mock.patch.object(
            windows_shim, "disk_spelling", side_effect=lambda value: value
        ), mock.patch.object(
            windows_shim.subprocess, "run", return_value=completed
        ) as run:
            output = windows_shim.run()

        translated = {
            "cwd": "/mnt/c/Users/deniz/projects/atlas",
            "items": [{"path": "/mnt/c/data/file"}],
        }
        run.assert_called_once_with(
            ["python3", "bridge.py", *arguments],
            input=json.dumps(translated, ensure_ascii=False),
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=30,
            shell=False,
            check=False,
        )
        command = shlex.join(["python3", "/home/deniz/atlas/beyin.py"])
        self.assertEqual(
            output["hookSpecificOutput"]["additionalContext"],
            "wsl.exe -d Ubuntu --exec " + command + " doctor\n\n" + windows_shim.NOTE,
        )

    def test_run_bad_stdin_json_and_nonzero_bridge(self) -> None:
        arguments = ["--vault", "/home/deniz/atlas"]
        argv = [
            "windows_shim", "--python", "python3", "--bridge", "bridge.py",
            "--distro", "Ubuntu", "--", *arguments,
        ]
        with mock.patch.object(windows_shim.sys, "argv", argv), mock.patch.object(
            windows_shim.sys, "stdin", mock.Mock(buffer=io.BytesIO(b"{invalid"))
        ), mock.patch.object(windows_shim.subprocess, "run") as run:
            with self.assertRaises(json.JSONDecodeError):
                windows_shim.run()
            run.assert_not_called()

        completed = subprocess.CompletedProcess([], 7, "", "")
        with mock.patch.object(windows_shim.sys, "argv", argv), mock.patch.object(
            windows_shim.sys, "stdin", mock.Mock(buffer=io.BytesIO(b"{}"))
        ), mock.patch.object(windows_shim.subprocess, "run", return_value=completed):
            self.assertEqual(windows_shim.run(), {})

    def test_main_fails_open_for_bad_json_nonzero_and_missing_arguments(self) -> None:
        valid_argv = [
            "windows_shim", "--python", "python3", "--bridge", "bridge.py",
            "--distro", "Ubuntu", "--", "--vault", "/home/deniz/atlas",
        ]
        cases = [
            (valid_argv, b"{invalid", None),
            (valid_argv, b"{}", subprocess.CompletedProcess([], 7, "", "")),
            (["windows_shim", "--"], b"{}", None),
        ]
        for argv, raw, completed in cases:
            with self.subTest(argv=argv, raw=raw):
                stdout = io.StringIO()
                with mock.patch.object(windows_shim.sys, "argv", argv), mock.patch.object(
                    windows_shim.sys, "stdin", mock.Mock(buffer=io.BytesIO(raw))
                ), mock.patch.object(windows_shim.sys, "stdout", stdout), mock.patch.object(
                    windows_shim.subprocess, "run", return_value=completed
                ) as run:
                    self.assertEqual(windows_shim.main(), 0)
                self.assertEqual(stdout.getvalue(), "{}\n")
                if completed is None:
                    run.assert_not_called()
