# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import threading
from typing import Any

from beyin_web.config import Settings
from beyin_web.http.server import create_server
from beyin_web.runtime.beyin_cli import BeyinRuntime
from beyin_web.vault.scan import MarkdownSource
from tests.e2e.support import PageTestCase


class OfflineTests(PageTestCase):
    beyin = False
    token_enabled = False
    offline_port = 0

    def restart_server(self) -> None:
        # Keep the page and origin intact while replacing only its server.
        self.stop_page_server()
        self.settings = Settings(vault=self.vault, port=self.offline_port,
                                 token_enabled=self.token_enabled, token="offline_test_token")
        self.source = MarkdownSource(self.vault, min_interval=0)
        self.runtime = BeyinRuntime(self.vault, enabled=False)
        server = create_server(self.settings, self.source, self.runtime)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.server = server
        self.offline_port = server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.offline_port}"

        def stop() -> None:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

        self._stop_page_server = stop

    def open_ready(self) -> None:
        if self.token_enabled:
            self.driver.get(self.base_url + "/?t=offline_test_token")
            self.wait_for("#shell:not([hidden])")
            self.wait_for("#main h1")
        else:
            self.open()
        self.wait_until(lambda _: self.driver.execute_script(
            "return performance.getEntriesByName(location.origin + '/static/img/hero-palace-03.svg')"
            ".some(entry => entry.initiatorType === 'fetch' && entry.responseEnd > 0)"), timeout=15)

    def lose_connection(self) -> None:
        self.stop_page_server()
        self.wait_for('#offline-screen[data-state="lost"]', timeout=15)

    def click_button(self, text: str) -> None:
        def click(_: Any) -> bool:
            for button in self.all("button"):
                if button.is_displayed() and button.text.strip() == text:
                    button.click()
                    return True
            return False

        self.wait_until(click)

    def console_errors(self) -> list[dict[str, Any]]:
        errors = []
        network_errors = ("net::ERR_CONNECTION_REFUSED", "net::ERR_CONNECTION_RESET",
                          "net::ERR_EMPTY_RESPONSE", "net::ERR_FAILED", "net::ERR_ABORTED",
                          "net::ERR_INTERNET_DISCONNECTED")
        for entry in self.driver.get_log("browser"):
            message = entry["message"]
            csp = any(term in message.lower() for term in ("content security policy", "content-security-policy", "violates"))
            if csp:
                errors.append(entry)
            elif entry["level"] == "SEVERE":
                if any(term in message for term in network_errors):
                    continue
                # With the server down, the service worker's update check cannot fetch /sw.js.
                if entry.get("source") == "network" and "error occurred when fetching the script" in message:
                    continue
                if "/api/v1/pulse" in message and "401" in message:
                    continue
                errors.append(entry)
        return errors

    def test_lost_screen_keeps_art_and_expands_reasons(self) -> None:
        self.open_ready()
        self.lose_connection()
        self.assertTrue(self.driver.execute_script("return document.getElementById('shell').hidden"))
        self.assertEqual(self.text("#offline-screen h1"), self.messages["offline.lost.title"])
        self.wait_until(lambda _: self.driver.execute_script(
            "const art = document.querySelector('img.offline-art'); return art.naturalWidth > 0 && art.src.startsWith('data:')"))
        self.assertFalse(self.driver.execute_script("return document.querySelector('.offline-why').open"))
        self.wait_for(".offline-why summary").click()
        self.assertEqual(len(self.all(".offline-why li")), 3)
        self.assertTrue(all(item.is_displayed() for item in self.all(".offline-why li")))
        self.assertEqual(self.console_errors(), [])

    def test_same_session_resumes_and_navigation_works(self) -> None:
        self.open_ready()
        self.lose_connection()
        self.restart_server()
        self.wait_for("#shell:not([hidden])", timeout=15)
        self.assertEqual(self.all("#offline-screen"), [])
        self.wait_for("#main h1")
        previous = self.text("#main h1")
        self.wait_for('.nav-link[data-page="projects"]').click()
        self.wait_until(lambda _: self.text("#main h1") != previous)
        self.assertEqual(self.text("#main h1"), self.messages["page.projects.title"])

    def test_restarted_authenticated_session_shows_back_instead_of_login(self) -> None:
        self.token_enabled = True
        self.restart_server()
        self.open_ready()
        self.lose_connection()
        self.restart_server()
        self.wait_for('#offline-screen[data-state="back"]', timeout=15)
        self.assertEqual(self.text("#offline-screen h1"), self.messages["offline.back.title"])
        self.assertEqual(self.all("#login-screen"), [])
        self.assertEqual(self.all(".offline-retry-button"), [])

    def test_settings_shutdown_shows_stopped_without_retry(self) -> None:
        self.open_ready()
        self.wait_for(".settings-button").click()
        self.click_button(self.messages["settings.stop.button"])
        self.click_button(self.messages["settings.stop.yes"])
        self.wait_for('#offline-screen[data-state="stopped"]', timeout=15)
        self.assertEqual(self.text("#offline-screen h1"), self.messages["offline.stopped.title"])
        self.assertEqual(self.all(".offline-retry-button, .offline-why"), [])
        self.assertTrue(self.driver.execute_script("return document.getElementById('shell').hidden"))

    def test_refresh_offline_uses_cached_screen_and_fonts(self) -> None:
        self.open_ready()
        self.driver.set_script_timeout(45)
        self.assertTrue(self.driver.execute_async_script(
            "const done = arguments[0]; navigator.serviceWorker.ready.then(reg => done(Boolean(reg.active)));"))
        if not self.driver.execute_script("return Boolean(navigator.serviceWorker.controller)"):
            self.driver.refresh()
        self.wait_until(lambda _: self.driver.execute_script("return Boolean(navigator.serviceWorker.controller)"), timeout=15)
        self.stop_page_server()
        self.driver.refresh()
        self.wait_for('#offline-screen[data-state="lost"]', timeout=15)
        self.assertEqual(self.text("#offline-screen h1"), self.messages["offline.lost.title"])
        self.wait_until(lambda _: self.driver.execute_script(
            "return document.fonts.check('16px \"Source Serif 4\"')"), timeout=15)
        self.wait_until(lambda _: self.driver.execute_script("return document.querySelector('img.offline-art').naturalWidth > 0"))
        self.assertTrue(self.driver.execute_script("return Boolean(document.querySelector('.icon-sprite #refresh-cw'))"))
        self.assertEqual(self.console_errors(), [])
