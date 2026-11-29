# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from beyin_web.install import install, uninstall
from tests.support import make_vault


def real_install_files() -> list[str]:
    """List application-named entries in real user locations without writing there."""
    folders = [Path.home() / "Desktop"]
    if os.environ.get("APPDATA"):
        folders.append(Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu")
    if os.environ.get("LOCALAPPDATA"):
        folders.append(Path(os.environ["LOCALAPPDATA"]))
    return sorted(str(path) for folder in folders if folder.is_dir() for path in folder.rglob("*")
                  if path.name.casefold().startswith(("beyin-web", "beyin web")))


class InstallSmokeTests(unittest.TestCase):
    def test_installed_server_shortcuts_and_clean_stop(self) -> None:
        if os.environ.get("BEYIN_WEB_RELEASE") != "1":
            self.skipTest("release only")
        if os.name != "nt":
            self.skipTest("Windows installation smoke test")
        before = real_install_files()
        self.addCleanup(lambda: self.assertEqual(real_install_files(), before))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
            root = Path(temporary)
            vault = make_vault(root)
            config, data, icons = root / "config", root / "data", root / "icons"
            folders = [root / "menu", root / "desktop"]
            for folder in folders:
                folder.mkdir()
            environment = {**os.environ, "APPDATA": str(root / "roaming"),
                           "LOCALAPPDATA": str(root / "local"), "XDG_CONFIG_HOME": str(root / "xdg"),
                           "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
            environment.pop("PYTHONPATH", None)
            written = install(vault, config, data_dir=data, shortcut_folders=folders,
                              icon_dir=str(icons), platform="win32", env=environment)
            self.assertEqual(set(written), {str(folder / "Beyin Web.lnk") for folder in folders})
            self.assertTrue(all(Path(path).is_file() for path in written))
            try:
                app = data / "app"
                with tempfile.TemporaryFile() as log:
                    process = subprocess.Popen(
                        [sys.executable, "-m", "beyin_web", "--vault", str(vault), "--port", "0",
                         "--no-token", "--no-beyin", "--idle-exit", "5"],
                        cwd=app, env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
                    try:
                        deadline = time.monotonic() + 20
                        record = None
                        while process.poll() is None and time.monotonic() < deadline:
                            candidates = list((root / "roaming/beyin-web/running").glob("*.json"))
                            if candidates:
                                record = candidates[0]
                                try:
                                    port = int(json.loads(record.read_text(encoding="utf-8"))["port"])
                                    break
                                except (ValueError, KeyError):
                                    pass
                            time.sleep(0.05)
                        else:
                            self.fail("Installed server did not publish its running record")
                        for path in ("/", "/favicon.png", "/api/v1/health"):
                            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                            try:
                                connection.request("GET", path)
                                response = connection.getresponse()
                                body = response.read()
                                self.assertEqual(response.status, 200, path)
                                if path == "/":
                                    self.assertEqual(body, (app / "beyin_web/static/index.html").read_bytes())
                            finally:
                                connection.close()
                        # --idle-exit counts minutes, so the stop the interface offers ends the server instead.
                        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        try:
                            connection.request("POST", "/api/v1/shutdown", body=b"{}", headers={
                                "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json",
                                "X-Beyin-Web": "1"})
                            response = connection.getresponse()
                            response.read()
                            self.assertEqual(response.status, 200)
                        finally:
                            connection.close()
                        try:
                            process.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            self.fail("the installed server did not stop within 15 seconds of /api/v1/shutdown")
                        self.assertEqual(process.returncode, 0)
                        self.assertIsNotNone(record)
                        self.assertFalse(record.exists(), "running record remains after shutdown")
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            process.wait(timeout=10)
            finally:
                removed = uninstall(data_dir=data, shortcut_folders=folders, icon_dir=str(icons),
                                    platform="win32", env=environment)
                self.assertTrue(set(written).issubset(removed))
                self.assertTrue(all(not Path(path).exists() for path in written))
