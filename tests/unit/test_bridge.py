# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import base64
import copy
import json
import os
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from beyin_web.bridge import Bridges, windows_environment
from beyin_web.bridge.roots import RootError, check_root, check_roots, to_windows, to_wsl
from beyin_web.bridge.status import SHIM, BridgeError, decoded_command, fingerprint, read_config, status
from beyin_web.bridge.windows import install, merge_hooks, powershell_quote, uninstall, windows_preview, write_config
from beyin_web.runtime.beyin_cli import BeyinRuntime, RuntimeUnavailable


def hook(command: str, **extra: object) -> dict:
    return {"type": "command", "command": command, **extra}


class BridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.vault = self.directory / "vault"
        self.vault.mkdir()
        self.project = self.directory / "project"
        self.project.mkdir()
        self.config = self.directory / "settings.json"
        self.bridge = self.vault / ".claude/scripts/beyin_v3_bridge.py"

    def assert_root_error(self, text: str, code: str, side: str = "wsl", **kwargs: object) -> None:
        with self.assertRaisesRegex(ValueError, "^" + code + "$"):
            check_root(text, side, vault=self.vault, **kwargs)

    def test_roots(self) -> None:
        self.assertEqual(check_root(str(self.project), "wsl", vault=self.vault), self.project)
        self.assert_root_error("relative", "root_relative")
        self.assert_root_error("x\n", "root_invalid")
        self.assert_root_error("a" * 4097, "root_invalid")
        self.assert_root_error(str(self.directory / "missing"), "root_missing")
        file = self.directory / "file"
        file.write_text("x", encoding="utf-8")
        self.assert_root_error(str(file), "root_not_directory")
        self.assert_root_error(str(self.directory.anchor), "root_too_broad")
        self.assert_root_error(str(Path.home()), "root_too_broad")
        self.assert_root_error(str(self.project), "root_too_broad", windows_profile=self.project)
        self.assert_root_error(str(self.vault), "root_vault")
        child = self.vault / "child"
        child.mkdir()
        self.assert_root_error(str(child), "root_vault")
        self.assert_root_error(str(self.directory), "root_vault")
        if os.name != "nt":
            self.assert_root_error(str(self.project), "root_not_windows", "windows")
        self.assertEqual(check_roots([str(self.project)] * 2, "wsl", vault=self.vault), [self.project])
        with self.assertRaises(RootError) as error:
            check_roots([str(self.project)] * 17, "wsl", vault=self.vault)
        self.assertEqual(error.exception.reason, "root_too_many")

    @unittest.skipIf(os.name == "nt", "POSIX root policy")
    def test_posix_broad_roots(self) -> None:
        for text in ("/mnt", "/home", "/mnt/c"):
            with self.subTest(text=text), patch.object(Path, "resolve", lambda path, **kwargs: path), patch.object(Path, "is_dir", return_value=True):
                self.assert_root_error(text, "root_too_broad")

    def test_symlink(self) -> None:
        link = self.directory / "link"
        try:
            link.symlink_to(self.project, target_is_directory=True)
        except OSError:
            self.skipTest("Symlinks unavailable")
        self.assert_root_error(str(link), "root_symlink")

    def test_windows_paths(self) -> None:
        self.assertEqual(to_wsl(r"C:\Users\deniz\projects"), "/mnt/c/Users/deniz/projects")
        self.assertEqual(to_windows("/mnt/c/Users/deniz/projects"), r"C:\Users\deniz\projects")
        if os.name != "nt":
            with patch.object(Path, "resolve", lambda path, **kwargs: path), patch.object(Path, "is_dir", return_value=True):
                self.assertEqual(str(check_root(r"C:\Users\deniz\projects", "windows", vault=self.vault)), "/mnt/c/Users/deniz/projects")

    def test_host_detection_and_settings_overrides(self) -> None:
        self.addCleanup(windows_environment.cache_clear)
        windows_environment.cache_clear()
        with patch.dict(os.environ, {"WSL_DISTRO_NAME": ""}):
            self.assertEqual(windows_environment(), {"available": False, "reason": "not_wsl"})
        windows_environment.cache_clear()
        with patch.dict(os.environ, {"WSL_DISTRO_NAME": "Ubuntu"}), patch.object(Path, "exists", return_value=False):
            self.assertEqual(windows_environment(), {"available": False, "reason": "no_interop"})
        bridges = Bridges(BeyinRuntime(self.vault))
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.project), "CODEX_HOME": str(self.directory)}):
            self.assertEqual(bridges.config_path("wsl", "claude"), self.project / "settings.json")
            self.assertEqual(bridges.config_path("wsl", "codex"), self.directory / "hooks.json")

    def preview(self) -> dict:
        command = shlex.join(["/usr/bin/python3", str(self.bridge), "--vault", str(self.vault), "--harness", "claude",
                              "--project-root", str(self.project), "--event", "SessionStart", "--event", "Stop"])
        return {"hooks": {"SessionStart": [{"matcher": "Edit|Write", "hooks": [hook(command, timeout=5)]}]}}

    def windows_hooks(self) -> dict:
        return windows_preview(self.preview(), self.vault, "Ubuntu", "C:\\Windows")

    def test_powershell_quote_and_guard(self) -> None:
        self.assertEqual(powershell_quote("a'b‘c’d‚e‛"), "'a''b‘‘c’’d‚‚e‛‛'")
        for text in ("a\nb", "a\rb", "a\0b"):
            with self.assertRaises(BridgeError):
                powershell_quote(text)
        generated = self.windows_hooks()["hooks"]["SessionStart"][0]
        command = generated["hooks"][0]["command"]
        script = decoded_command(command)
        self.assertIn("'--list' '--running' '--quiet'", script)
        guard = "if ($up -notcontains 'Ubuntu') { '{}'; exit 0 }"
        self.assertIn(guard, script)
        self.assertLess(script.index(guard), script.index("'wsl.exe' '-d'") if "'wsl.exe' '-d'" in script else script.index("/wsl.exe' '-d'"))
        self.assertIn("'--' '--vault'", script)
        self.assertLess(script.index("'--project-root'"), script.index("'--event'"))
        self.assertEqual(generated["matcher"], "Edit|Write")
        self.assertEqual(generated["hooks"][0]["timeout"], 10)
        bad = self.preview()
        bad["hooks"]["SessionStart"][0]["hooks"][0]["command"] = "/usr/bin/python3 /wrong.py"
        with self.assertRaises(BridgeError):
            windows_preview(bad, self.vault, "Ubuntu", "C:/Windows")

    def test_merge_preserves_values_and_order(self) -> None:
        first = hook('"C:/tools/other-hook.exe" SessionStart', timeout=19)
        last = hook("other-command", arbitrary={"text": "same"})
        old = hook("python /custom/windows-claude-wsl-bridge.py --vault x")
        data = {"permissions": {"allow": ["Read"]}, "hooks": {
            "SessionStart": [{"matcher": "*", "hooks": [first, old, last]}],
            "Gone": [{"hooks": [old]}], "Empty": [],
        }}
        original = copy.deepcopy(data)
        merged, removed, kept, added = merge_hooks(data, self.windows_hooks())
        self.assertEqual((removed, kept, added), (2, 2, 1))
        self.assertEqual(merged["hooks"]["SessionStart"][0], {"matcher": "*", "hooks": [first, last]})
        self.assertNotIn("Gone", merged["hooks"])
        self.assertEqual(merged["hooks"]["Empty"], [])
        self.assertEqual(merged["permissions"], data["permissions"])
        self.assertEqual(data, original)

    def test_status_posix_and_encoded(self) -> None:
        for side, data, kind in (("wsl", self.preview(), "beyin"), ("windows", self.windows_hooks(), "beyin-web")):
            with self.subTest(side=side):
                report = status(self.config, side, self.vault, data)
                self.assertTrue(report["installed"])
                self.assertTrue(report["vault_matches"])
                self.assertEqual(report["kind"], kind)
                self.assertEqual(report["roots"], [to_windows(self.project) if side == "windows" else str(self.project)])
        script = "& 'python' '/custom/wsl-bridge.py' '--vault' '" + str(self.vault).replace("'", "''") + "' '--project-root' '/mnt/c/Users/deniz/project'"
        command = "powershell -EncodedCommand " + base64.b64encode(script.encode("utf-16le")).decode()
        report = status(self.config, "windows", self.vault, {"hooks": {"Stop": [{"hooks": [hook(command)]}]}})
        self.assertEqual(report["roots"], [r"C:\Users\deniz\project"])
        self.assertEqual(report["kind"], "other")

    def test_install_backup_retention_and_uninstall_ownership(self) -> None:
        other = hook("python /custom/wsl-bridge.py --vault x")
        self.config.write_text(json.dumps({"keep": 12, "hooks": {"Stop": [{"hooks": [other]}]}}), encoding="utf-8")
        with self.assertRaisesRegex(BridgeError, "bridge_existing"):
            install(self.config, self.vault, self.windows_hooks(), fingerprint(self.config), False)
        install(self.config, self.vault, self.windows_hooks(), fingerprint(self.config), True)
        for _ in range(4):
            write_config(self.config, read_config(self.config), fingerprint(self.config))
        self.assertEqual(len(list(self.directory.glob("settings.json.beyin-web-*.bak"))), 3)
        data = read_config(self.config)
        data["hooks"]["Stop"] = [{"hooks": [other]}]
        write_config(self.config, data, fingerprint(self.config))
        result = uninstall(self.config, self.vault)
        self.assertEqual(result["kind"], "other")
        self.assertEqual(read_config(self.config)["hooks"]["Stop"][0]["hooks"], [other])
        self.assertEqual(read_config(self.config)["keep"], 12)
        with self.assertRaisesRegex(BridgeError, "bridge_not_installed"):
            uninstall(self.config, self.vault)

    def test_changed_config_and_invalid_config(self) -> None:
        self.config.write_text("{}", encoding="utf-8")
        before = fingerprint(self.config)
        self.config.write_text('{"changed": true}', encoding="utf-8")
        with self.assertRaisesRegex(BridgeError, "bridge_config_changed"):
            write_config(self.config, {}, before)
        self.assertTrue(read_config(self.config)["changed"])
        for invalid in ("[]", "{", '{"hooks": []}', '{"hooks": {"Stop": [42]}}'):
            self.config.write_text(invalid, encoding="utf-8")
            with self.assertRaisesRegex(BridgeError, "bridge_config_invalid"):
                read_config(self.config)

    def test_changes_during_write_are_refused(self) -> None:
        self.config.write_text("{}", encoding="utf-8")
        before = fingerprint(self.config)
        real_dump = json.dump

        def dump(*args: object, **kwargs: object) -> None:
            self.config.write_text('{"concurrent": true}', encoding="utf-8")
            real_dump(*args, **kwargs)

        with patch("beyin_web.bridge.windows.json.dump", side_effect=dump):
            with self.assertRaisesRegex(BridgeError, "bridge_config_changed"):
                write_config(self.config, {"new": True}, before)
        self.assertEqual(read_config(self.config), {"concurrent": True})
        self.assertEqual(list(self.directory.glob(".beyin-web-*.tmp")), [])

    def test_runtime_argument_allowlist_and_stderr(self) -> None:
        runtime = BeyinRuntime(self.vault, script=Path(__file__))
        for args in (["--harness", "antigravity", "--uninstall"], ["--harness", "claude", "--replace", "--install"],
                     ["--harness", "codex", "--event", "Stop", "--uninstall"], ["--harness", "claude", "--print-config", "--install"]):
            with self.assertRaises(ValueError):
                runtime._run("bridge", args)
        marker = {"cached": True}
        runtime._doctor_result, runtime._doctor_at = marker, 42
        for stderr, code in (("private path owned by another vault", "bridge_other_vault"),
                             ("mixed ownership; preserved", "bridge_unidentified"),
                             ("Project roots must exist", "root_missing"), ("secret", "bridge_failed")):
            with patch("beyin_web.runtime.beyin_cli.subprocess.run") as run:
                run.return_value.returncode = 1
                run.return_value.stderr = stderr
                with self.assertRaises(RuntimeUnavailable) as error:
                    runtime.bridge_install("claude", [self.project])
                self.assertEqual(error.exception.code, code)
        self.assertIs(runtime._doctor_result, marker)
        self.assertEqual(runtime._doctor_at, 42)
