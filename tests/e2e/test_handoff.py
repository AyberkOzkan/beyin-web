# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import threading
from typing import Any
from unittest.mock import patch

from beyin_web.vault.records import make_rid
from tests.e2e.support import PageTestCase


class HandoffTests(PageTestCase):
    beyin = False

    def project_page(self) -> None:
        self.open("#/projeler/atlas")
        self.wait_for('.projects-page[aria-busy="false"] .handoff-button')

    def task_page(self) -> None:
        rid = make_rid("tasks/atlas-a3.md")
        self.open(f"#/not/{rid}")
        self.wait_for(".reader-task")
        self.wait_for(".handoff-button")

    def assert_fallback(self, title: str) -> None:
        field = self.wait_for(".handoff-fallback")
        value = field.get_attribute("value")
        self.assertIn(title, value)
        self.assertLessEqual(len(value), 4000)
        self.assertEqual(self.text('.handoff [role="status"]'), self.messages["handoff.fallback"])
        self.assertTrue(self.driver.execute_script("return arguments[0].readOnly", field))
        self.assertTrue(self.driver.execute_script("return document.activeElement === arguments[0]", field))
        self.assertEqual(self.driver.execute_script(
            "return arguments[0].selectionEnd - arguments[0].selectionStart", field), len(value))
        self.assertNotIn("obsidian://", value)
        self.assert_no_overflow()
        self.assert_clean_text()

    def test_project_clipboard_unavailable_shows_selected_fallback(self) -> None:
        self.project_page()
        button = self.wait_for(".projects-detail-heading .handoff-button")
        self.assertEqual(button.text, self.messages["handoff.button"])
        self.assertEqual(button.find_element("css selector", "use").get_attribute("href"), "#bot")
        self.driver.execute_script(
            "Object.defineProperty(navigator, 'clipboard', {configurable: true, value: undefined})")
        button.click()
        self.assert_fallback("## Beyin: atlas projesi")
        value = self.wait_for(".handoff-fallback").get_attribute("value")
        self.assertIn("[active] Atlas A3", value)
        self.assertIn("kaynaklar: notes/atlas.md", value)
        self.assertEqual(self.all("#projects-list .handoff-button"), [])

    def test_task_clipboard_rejected_shows_selected_fallback_above_fields(self) -> None:
        self.task_page()
        self.assertTrue(self.driver.execute_script("""
            const task = document.querySelector('.reader-task');
            return task.previousElementSibling.classList.contains('handoff');
        """))
        self.driver.execute_script("""
            Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
              writeText: async () => {throw new Error('clipboard_permission_denied');}
            }});
        """)
        self.wait_for(".handoff-button").click()
        self.assert_fallback("## Beyin: Atlas A3: Örnekleri doğrula görevi")
        self.assertIn("Kontrol listesi: 2/4", self.wait_for(".handoff-fallback").get_attribute("value"))

    def test_project_and_task_clipboard_stub_success_status_and_icon_reset(self) -> None:
        for page, title in [(self.project_page, "## Beyin: atlas projesi"),
                            (self.task_page, "## Beyin: Atlas A3: Örnekleri doğrula görevi")]:
            with self.subTest(title=title):
                page()
                self.driver.execute_script("""
                    Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
                      writeText: async text => {window.__handoffText = text;}
                    }});
                """)
                self.wait_for(".handoff-button").click()
                self.wait_until(lambda driver: self.text('.handoff [role="status"]') == self.messages["handoff.copied"])
                self.assertIn(title, self.driver.execute_script("return window.__handoffText"))
                self.assertEqual(self.wait_for(".handoff-button").find_element("css selector", "use").get_attribute("href"), "#check")
                self.assertFalse(self.all(".handoff-fallback")[0].is_displayed())
                self.wait_until(lambda driver: self.wait_for(".handoff-button").find_element("css selector", "use").get_attribute("href") == "#bot")
                self.assert_no_overflow()
                self.assert_clean_text()

    def test_leaving_page_clears_success_timer_and_ignores_pending_copy(self) -> None:
        self.project_page()
        self.driver.execute_script("""
            const schedule = window.setTimeout, cancel = window.clearTimeout;
            window.__cancelledHandoffTimers = [];
            window.setTimeout = (callback, delay, ...args) => {
              const timer = schedule(callback, delay, ...args);
              if (delay === 2000) window.__handoffTimer = timer;
              return timer;
            };
            window.clearTimeout = timer => {window.__cancelledHandoffTimers.push(timer); cancel(timer);};
            Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
              writeText: async () => {}
            }});
        """)
        self.wait_for(".handoff-button").click()
        self.wait_until(lambda driver: driver.execute_script("return Boolean(window.__handoffTimer)"))
        self.wait_for("#projects-tasks a").click()
        self.wait_for(".reader-task")
        self.assertTrue(self.driver.execute_script(
            "return __cancelledHandoffTimers.includes(__handoffTimer)"))
        self.driver.execute_script("""
            window.__oldHandoff = document.querySelector('.handoff');
            Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {
              writeText: () => new Promise(resolve => {window.__finishHandoff = resolve;})
            }});
        """)
        self.wait_for(".handoff-button").click()
        self.wait_until(lambda driver: driver.execute_script("return Boolean(window.__finishHandoff)"))
        self.wait_for('.reader-metadata a[href="#/projeler/atlas"]').click()
        self.wait_for("#projects-detail-title")
        self.driver.execute_async_script("""
            const done = arguments[arguments.length - 1];
            __finishHandoff();
            queueMicrotask(() => queueMicrotask(done));
        """)
        self.assertEqual(self.driver.execute_script(
            "return __oldHandoff.querySelector('[role=status]').textContent"), "")
        self.assertEqual(self.driver.execute_script(
            "return __oldHandoff.querySelector('use').getAttribute('href')"), "#bot")
        self.assert_no_overflow()

    def test_knowledge_note_has_no_handoff_button(self) -> None:
        rid = self.golden("project")["knowledge"][0]["rid"]
        self.open(f"#/not/{rid}")
        self.wait_for(".record-reader .reader-body")
        self.assertEqual(self.all(".handoff-button, .handoff-fallback"), [])
        self.assert_no_overflow()
        self.assert_clean_text()

    def test_project_loading_and_error_have_no_handoff_button(self) -> None:
        entered = threading.Event()
        release = threading.Event()
        original = self.server.api._build

        def hold_project(path: str, *args: Any) -> Any:
            if path == "projects/atlas":
                entered.set()
                release.wait(timeout=10)
                raise RuntimeError("synthetic_failure")
            return original(path, *args)

        with patch.object(self.server.api, "_build", side_effect=hold_project):
            try:
                self.open("#/projeler/atlas")
                self.wait_until(lambda driver: entered.is_set())
                self.assertEqual(self.all(".handoff-button"), [])
            finally:
                release.set()
            self.wait_for('.projects-middle [role="alert"]')
            self.assertEqual(self.all(".handoff-button"), [])
            errors = self.console_errors()
            self.assertTrue(errors)
            self.assertTrue(all("500" in entry["message"] and "/api/v1/projects/atlas" in entry["message"]
                                for entry in errors), errors)
        self.wait_for('.projects-middle [role="alert"] button').click()
        self.wait_for(".projects-detail-heading .handoff-button")
        self.assert_no_overflow()
        self.assert_clean_text()
