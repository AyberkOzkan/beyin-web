# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import os
from unittest.mock import patch

from tests.e2e.support import PageTestCase


class MemoryCompactTests(PageTestCase):
    def setUp(self) -> None:
        super().setUp()
        environment = patch.dict(os.environ, {"FAKE_MEMORY_OVER_LIMIT": "1", "FAKE_COMPACT_MODE": "planned"})
        environment.start()
        self.addCleanup(environment.stop)
        self.restart_server()

    def open_limits(self) -> None:
        self.open("#/")
        notice = self.wait_for("a.memory-limit-notice")
        self.assertEqual(notice.get_attribute("aria-label"), self.messages["memory.limit.notice"])
        self.assertIn("Last-Session.md", notice.get_attribute("title"))
        notice.click()
        self.wait_until(lambda driver: "bolum=sinir" in self.hash())
        self.wait_for('#memory-sinir:not([hidden]) .memory-compact-preview')
        self.assertIn("1", self.text('.memory-tabs [data-tab="sinir"]'))
        self.assertEqual(len(self.all("#memory-sinir .health-file")), 2)

    def preview(self) -> None:
        self.wait_for("button.memory-compact-preview").click()
        self.wait_for('#memory-compact-dialog[open][aria-busy="false"]')

    def test_topbar_preview_confirmation_and_close_refresh(self) -> None:
        self.open_limits()
        self.preview()
        row = self.wait_for('.memory-compact-file[data-status="planned"]')
        for value in ("7", "9809", "2687", "3000"):
            self.assertIn(value, row.text)
        self.assertEqual(self.all(".memory-compact-agent"), [])
        self.assertEqual(self.text(".memory-compact-confirm"), self.messages["memory.compact.confirm"])
        self.wait_for(".memory-compact-confirm").click()
        done = self.wait_for('.memory-compact-file[data-status="compacted"]')
        self.assertIn(self.messages["memory.compact.done"].replace("{before}", "9809").replace("{after}", "2687"), done.text)
        self.driver.execute_script("""
            window.compactRefreshes = {memory: 0, pulse: 0};
            const original = window.fetch;
            window.fetch = (...args) => {
                const url = String(args[0]);
                if (url.endsWith('/api/v1/memory')) window.compactRefreshes.memory++;
                if (url.endsWith('/api/v1/pulse')) window.compactRefreshes.pulse++;
                return original(...args);
            };
        """)
        self.wait_for(".memory-compact-cancel").click()
        self.wait_until(lambda driver: not self.all("#memory-compact-dialog[open]"))
        self.wait_until(lambda driver: driver.execute_script("return window.compactRefreshes.memory > 0 && window.compactRefreshes.pulse > 0"))
        self.assert_no_overflow()
        self.assert_clean_text()

    def test_needs_rewrite_offers_backup_and_copyable_agent_text(self) -> None:
        with patch.dict(os.environ, {"FAKE_COMPACT_MODE": "needs_rewrite"}):
            self.restart_server()
            self.open_limits()
            self.preview()
            self.assertEqual(self.text(".memory-compact-confirm"), self.messages["memory.compact.confirmBackup"])
            self.assertIn(self.messages["memory.compact.needsRewrite"], self.text(".memory-compact-file"))
            self.wait_for(".memory-compact-confirm").click()
            area = self.wait_for("textarea.memory-compact-agent")
            self.assertTrue(area.get_attribute("readonly"))
            expected = self.messages["memory.compact.agentText"].replace("{file}", "Last-Session.md").replace("{chars}", "9809").replace("{limit}", "3000")
            self.assertEqual(area.get_attribute("value"), expected)
            self.driver.execute_script("""
                Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
                    writeText: text => { window.compactCopied = text; return Promise.resolve(); }
                }});
            """)
            self.wait_for(".memory-compact-copy").click()
            self.wait_until(lambda driver: driver.execute_script("return Boolean(window.compactCopied)"))
            self.assertEqual(self.driver.execute_script("return window.compactCopied"), expected)

    def test_conflict_offers_another_preview(self) -> None:
        self.open_limits()
        self.preview()
        with patch.dict(os.environ, {"FAKE_COMPACT_MODE": "conflict"}):
            self.wait_for(".memory-compact-confirm").click()
            self.wait_for("button.memory-compact-again")
            self.assertIn(self.messages["memory.compact.stale"], self.text("#memory-compact-dialog"))
        self.wait_for(".memory-compact-again").click()
        self.wait_for('.memory-compact-file[data-status="planned"]')
        self.assertTrue(self.wait_for(".memory-compact-confirm").is_enabled())


class ReadOnlyMemoryCompactTests(PageTestCase):
    read_only = True

    def test_warning_is_visible_but_preview_is_unavailable(self) -> None:
        with patch.dict(os.environ, {"FAKE_MEMORY_OVER_LIMIT": "1"}):
            self.restart_server()
            self.open("#/hafiza?bolum=sinir")
            self.wait_for('.memory-page[aria-busy="false"]')
            self.assertTrue(self.wait_for("a.memory-limit-notice").is_displayed())
            self.assertEqual(self.all("button.memory-compact-preview"), [])
            self.assertIn(self.messages["memory.limit.unavailable"], self.text("#memory-sinir"))
            self.assert_no_overflow()
