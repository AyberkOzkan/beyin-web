# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""App-window settings and per-launch browser-tab overrides."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from beyin_web.__main__ import main, parse_args
from beyin_web.config import Settings, load_settings
from tests.support import make_vault


class AppWindowSettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.vault = make_vault(self.root)
        self.directory = self.root / "config"
        self.directory.mkdir()

    def write_config(self, config: dict[str, object]) -> None:
        (self.directory / "config.json").write_text(json.dumps(config), encoding="utf-8")

    def test_only_literal_false_disables_app_window(self) -> None:
        self.assertIs(Settings(self.vault).app_window, True)
        for config, expected in (
            ({}, True), ({"app_window": True}, True), ({"app_window": False}, False),
            ({"app_window": 0}, True), ({"app_window": None}, True), ({"app_window": "false"}, True),
        ):
            with self.subTest(config=config):
                self.write_config(config)
                settings = load_settings(self.vault, self.directory, token_enabled=False)
                self.assertIs(settings.app_window, expected)

    def test_browser_tab_override_reaches_both_opening_paths(self) -> None:
        for reuse in (False, True):
            for configured, browser_tab, expected in ((True, False, True), (False, False, False), (True, True, False)):
                with self.subTest(reuse=reuse, configured=configured, browser_tab=browser_tab):
                    self.write_config({"app_window": configured})
                    server = Mock(server_address=("127.0.0.1", 7373))
                    args = ["--vault", str(self.vault), "--no-token", "--no-beyin", "--open", "--reuse"]
                    if browser_tab:
                        args.append("--browser-tab")
                    with patch("beyin_web.__main__.config_directory", return_value=self.directory), \
                            patch("beyin_web.__main__.find_running", return_value=7373 if reuse else None), \
                            patch("beyin_web.__main__.bind_server", return_value=server) as bind, \
                            patch("beyin_web.__main__.running_state.write_running"), \
                            patch("beyin_web.__main__.serve"), \
                            patch("beyin_web.__main__.open_address") as opened, \
                            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(main(args), 0)
                    opened.assert_called_once_with("http://127.0.0.1:7373/", expected)
                    if not reuse:
                        self.assertIs(bind.call_args.args[0].app_window, expected)
                    self.assertIs(load_settings(self.vault, self.directory, token_enabled=False).app_window, configured)

    def test_browser_tab_help_in_both_languages(self) -> None:
        for language, help_text in (
            ("tr", "Uygulama penceresi yerine tarayıcı sekmesinde aç"),
            ("en", "Open in a browser tab instead of an app window"),
        ):
            with self.subTest(language=language):
                output = io.StringIO()
                with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as exited:
                    parse_args(["--lang", language, "--help"])
                self.assertEqual(exited.exception.code, 0)
                self.assertIn("--browser-tab", output.getvalue())
                self.assertIn(help_text, " ".join(output.getvalue().split()))
