# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from tests.e2e.support import PageTestCase


class BridgePageFixture(PageTestCase):
    beyin = True

    def setUp(self) -> None:
        self.bridge_temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.bridge_temp.cleanup)
        self.bridge_directory = Path(self.bridge_temp.name).resolve()
        self.bridge_project = self.bridge_directory / "project"
        self.bridge_project.mkdir()
        self.bridge_profile = self.bridge_directory / "windows-profile"
        self.bridge_profile.mkdir()
        environment = patch.dict(os.environ, {
            "CLAUDE_CONFIG_DIR": str(self.bridge_directory / "claude"),
            "CODEX_HOME": str(self.bridge_directory / "codex"),
        })
        environment.start()
        self.addCleanup(environment.stop)
        host = patch("beyin_web.bridge.windows_environment", return_value={
            "available": True, "distro": "Ubuntu", "profile": self.bridge_profile, "system_root": "C:\\Windows",
        })
        host.start()
        self.addCleanup(host.stop)
        super().setUp()

    def open_bridges(self) -> None:
        self.open("#/")
        self.wait_for('button[aria-label="Ayarlar"], button[title="Ayarlar"], .settings-button').click()
        self.wait_for("button.settings-bridge-open").click()
        self.wait_for("dialog#bridge-dialog[open]")


class BridgesE2ETests(BridgePageFixture):
    def test_preview_install_and_inline_root_error(self) -> None:
        self.open_bridges()
        self.assertEqual(len(self.all("#bridge-dialog .bridge-side")), 2)
        selector = '.bridge-row[data-side="wsl"][data-harness="claude"]'
        self.wait_for(selector + " .bridge-edit").click()
        root = self.wait_for(selector + " .bridge-roots input")
        root.send_keys(str(self.bridge_project))
        self.wait_for(selector + " .bridge-preview").click()
        self.wait_for(selector + " .bridge-counts")
        self.assertTrue(self.text(selector + " .bridge-config"))
        self.wait_for(selector + " .bridge-install").click()
        self.wait_until(lambda _driver: "Kurulu: 1 klasör" in self.text(selector + " .bridge-status"))
        self.assertEqual(self.console_errors(), [])
        self.wait_for(selector + " .bridge-edit").click()
        root = self.wait_for(selector + " .bridge-roots input")
        root.clear()
        root.send_keys(str(self.vault))
        self.wait_for(selector + " .bridge-preview").click()
        self.wait_until(lambda _driver: bool(self.text(selector + " .bridge-roots small[role=alert]")))
        self.assertIn("Vault", self.text(selector + " .bridge-roots small[role=alert]"))
        errors = self.console_errors()
        self.assertEqual(len(errors), 1, errors)
        self.assertEqual(errors[0].get("source"), "network")
        self.assertIn(self.base_url + "/api/v1/bridges/preview", errors[0]["message"])
        self.assertIn("status of 400", errors[0]["message"])
        self.assert_no_overflow()
        self.assert_clean_text()


class ReadOnlyBridgesE2ETests(BridgePageFixture):
    read_only = True

    def test_manage_button_is_absent(self) -> None:
        self.open("#/")
        self.wait_for('button[aria-label="Ayarlar"], button[title="Ayarlar"], .settings-button').click()
        self.wait_for('.settings-bridge-control[aria-busy="false"]')
        self.assertEqual(self.all("button.settings-bridge-open"), [])
        self.assertIn("Salt okunur", self.text("#settings-bridge + p + div"))
