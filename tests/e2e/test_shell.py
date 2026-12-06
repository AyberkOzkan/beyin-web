# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import threading
from dataclasses import replace

from beyin_web import __version__
from beyin_web.http.server import create_server
from beyin_web.domain.obsidian import obsidian_uri, obsidian_vault_uri
from beyin_web.vault.records import make_rid
from tests.e2e.support import BrowserTestCase, PageTestCase


class ObsidianShellTests(PageTestCase):
    def test_topbar_targets_vault_record_and_selected_knowledge_note(self) -> None:
        self.open()
        link = self.wait_for(".topbar-actions .obsidian-link")
        self.assertEqual(link.text, self.messages["shell.openObsidian"])
        self.assertEqual(link.get_dom_attribute("href"), obsidian_vault_uri(str(self.vault)))
        self.assertEqual(link.get_attribute("aria-label"), self.messages["shell.openVaultObsidian"])
        path = "notes/atlas.md"
        self.driver.execute_script("location.hash = arguments[0]", "#/not/" + make_rid(path))
        self.wait_for(".record-reader")
        self.wait_until(lambda driver: link.get_dom_attribute("href") == obsidian_uri(str(self.vault), path))
        self.assertEqual(link.get_attribute("aria-label"), self.messages["shell.openRecordObsidian"])
        self.driver.execute_script("location.hash = '#/'")
        self.wait_for('.home-page[aria-busy="false"]')
        self.wait_until(lambda driver: link.get_dom_attribute("href") == obsidian_vault_uri(str(self.vault)))
        path = "knowledge/concepts/kavram-bir.md"
        self.driver.execute_script("location.hash = arguments[0]", "#/bilgi/" + make_rid(path))
        self.wait_for('.record-reader[data-rid="' + make_rid(path) + '"]')
        self.wait_until(lambda driver: link.get_dom_attribute("href") == obsidian_uri(str(self.vault), path))
        self.assertEqual(link.get_attribute("aria-label"), self.messages["shell.openRecordObsidian"])
        self.driver.set_window_size(1024, 941)
        self.wait_until(lambda driver: driver.execute_script("return window.innerWidth <= 1024"))
        self.assertEqual(self.driver.execute_script("""
            const bar = document.querySelector('#topbar');
            return bar.scrollWidth <= bar.clientWidth &&
              [...bar.querySelectorAll('a, button, input')].every(node => {
                const rect = node.getBoundingClientRect(), parent = bar.getBoundingClientRect();
                return rect.left >= parent.left && rect.right <= parent.right;
              });
        """), True)
        self.assertFalse(self.wait_for(".obsidian-link").find_element("css selector", ".obsidian-link-text").is_displayed())
        self.assert_clean_text()
        self.assert_no_overflow((1024,))

    def test_topbar_rejects_invalid_or_missing_record_addresses(self) -> None:
        self.open()
        self.wait_for(".obsidian-link")
        for uri in ("", "https://example.org", "javascript:alert(1)"):
            self.driver.execute_script(
                "document.dispatchEvent(new CustomEvent('beyin:record', {detail: {obsidianUri: arguments[0]}}))", uri)
            self.wait_until(lambda driver: not self.all(".obsidian-link"))
        self.driver.execute_script(
            "document.dispatchEvent(new CustomEvent('beyin:record', {detail: {obsidianUri: null}}))")
        self.assertEqual(self.wait_for(".obsidian-link").get_dom_attribute("href"), obsidian_vault_uri(str(self.vault)))


class ScrollingShellTests(PageTestCase):
    def setUp(self) -> None:
        super().setUp()
        path = "knowledge/concepts/kavram-bir.md"
        (self.vault / path).write_text(
            "# Uzun bilgi\n\n" + "\n\n".join(f"Bilgi paragrafı {index}. " * 12 for index in range(150)),
            encoding="utf-8",
        )
        self.restart_server()
        self.open("#/bilgi/" + make_rid(path))
        self.wait_for(".record-reader")
        self.wait_until(lambda driver: driver.execute_script("return document.documentElement.scrollHeight > 4 * innerHeight"))

    def test_topbar_stays_at_the_top_and_above_the_page(self) -> None:
        self.driver.execute_script("window.scrollTo(0, 2000)")
        self.wait_until(lambda driver: driver.execute_script("return scrollY >= 1999"))
        top, covered = self.driver.execute_script("""
            const bar = document.getElementById('topbar'), rect = bar.getBoundingClientRect();
            return [rect.top, bar.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2))];
        """)
        self.assertAlmostEqual(top, 0, delta=1)
        self.assertTrue(covered)
        self.assertEqual(self.console_errors(), [])

    def test_back_to_top_visibility_scrolling_and_focus(self) -> None:
        button = self.driver.find_element("id", "back-to-top")
        self.assertFalse(button.is_displayed())
        self.assertIsNotNone(button.get_dom_attribute("hidden"))
        self.driver.execute_script("window.scrollTo(0, 2 * innerHeight)")
        self.wait_until(lambda driver: button.is_displayed())
        self.assertEqual(button.get_attribute("aria-label"), self.messages["shell.backToTop"])
        button.click()
        self.wait_until(lambda driver: driver.execute_script("return scrollY === 0") and not button.is_displayed(), timeout=2)
        self.assertEqual(self.driver.switch_to.active_element.get_attribute("id"), "main")
        self.assertIsNotNone(button.get_dom_attribute("hidden"))
        self.assertEqual(self.console_errors(), [])

    def test_restored_control_focus_clears_the_sticky_topbar(self) -> None:
        self.driver.execute_script("""
            const button = document.createElement('button');
            button.id = 'focus-scroll-target';
            button.textContent = 'Focus target';
            document.querySelector('.record-reader').prepend(button);
            button.scrollIntoView({block: 'start'});
            window.scrollBy(0, button.getBoundingClientRect().top - 21);
        """)
        self.assertAlmostEqual(self.driver.execute_script(
            "return document.getElementById('focus-scroll-target').getBoundingClientRect().top"), 21, delta=1)
        self.driver.execute_script("document.getElementById('focus-scroll-target').focus({preventScroll: true})")
        self.wait_until(lambda driver: driver.execute_script("""
            const button = document.getElementById('focus-scroll-target'), rect = button.getBoundingClientRect();
            const bar = document.getElementById('topbar').getBoundingClientRect();
            return rect.top >= bar.bottom && button.contains(document.elementFromPoint(
                rect.left + rect.width / 2, rect.top + rect.height / 2));
        """))
        self.assertEqual(self.console_errors(), [])


class ShellTests(BrowserTestCase):
    def test_navigation(self) -> None:
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        self.open()
        links = self.driver.find_elements(By.CSS_SELECTOR, ".nav-link")
        self.assertEqual([link.text for link in links], ["Ana Sayfa", "Projeler", "Hedefler", "Bilgi", "Günlükler", "Grafik", "Arama", "Hafıza", "Raporlar"])
        for link, route in zip(links, ["#/", "#/projeler", "#/hedefler", "#/bilgi", "#/gunlukler", "#/grafik", "#/arama", "#/hafiza", "#/raporlar"]):
            link.click()
            # A page may move on to its first item (#/bilgi -> #/bilgi/{rid}); the menu entry stays current.
            def arrived(driver: object, route: str = route, link: object = link) -> bool:
                current = "#" + driver.current_url.partition("#")[2]
                inside = current == route or (route != "#/" and current.startswith(route + "/"))
                return inside and link.get_attribute("aria-current") == "page"

            WebDriverWait(self.driver, 5).until(arrived)
            if route == "#/":
                self.wait_for('.home-page[aria-busy="false"]')
            else:
                self.assertEqual(self.text("#main h1"), link.text)

    def test_showcase_markdown_and_resources(self) -> None:
        from selenium.webdriver.common.by import By
        self.open("#/_vitrin")
        self.wait_for("#showcase-markdown table")
        self.wait_for("#showcase-markdown pre code")
        boxes = self.driver.find_elements(By.CSS_SELECTOR, "#showcase-markdown input[type=checkbox]")
        self.assertEqual(len(boxes), 2)
        self.assertTrue(all(not box.is_enabled() for box in boxes))
        self.assertFalse(boxes[0].is_selected())
        self.assertTrue(boxes[1].is_selected())
        self.assertTrue(self.driver.find_elements(By.CSS_SELECTOR, '#showcase-markdown a[href^="#/not/"]'))
        self.assertEqual(self.text(".wikilink-unresolved"), "Eksik not")
        self.assertEqual(self.driver.find_elements(By.CSS_SELECTOR, "#showcase-markdown script, #showcase-markdown img, [style], style"), [])
        self.assertFalse(self.driver.execute_script("return Boolean(window.__markdownExecuted)"))
        resources = self.driver.execute_script("return performance.getEntriesByType('resource').map(entry => entry.name)")
        from urllib.parse import urlsplit
        self.assertTrue(resources)
        self.assertTrue(all(urlsplit(url).hostname == "127.0.0.1" for url in resources), resources)

    def test_fonts_and_icons(self) -> None:
        from selenium.webdriver.support.ui import WebDriverWait
        self.open("#/_vitrin")
        loaded = self.driver.execute_async_script("""
            const done = arguments[arguments.length - 1];
            Promise.all([
              document.fonts.load('16px "EB Garamond"', 'ğ ı İ ş'),
              document.fonts.load('16px "Source Serif 4"', 'ğ ı İ ş')
            ]).then(fonts => done(fonts.every(group => group.length > 0)), () => done(false));
        """)
        self.assertTrue(loaded)
        self.assertTrue(self.driver.execute_script("return document.fonts.check('16px \"EB Garamond\"', 'ğ ı İ ş') && document.fonts.check('16px \"Source Serif 4\"', 'ğ ı İ ş')"))
        self.assertIn("ğ", self.text("#turkish-sample"))
        self.assertIn("Source Serif 4", self.driver.execute_script("return getComputedStyle(document.getElementById('turkish-sample')).fontFamily"))
        WebDriverWait(self.driver, 5).until(lambda driver: driver.execute_script("return Array.from(document.querySelectorAll('use')).some(use => { const box = use.getBBox(); return box.width > 0 && box.height > 0; })"))

    def test_keyboard_and_health_drawer(self) -> None:
        from selenium.webdriver.common.by import By
        from selenium.webdriver.common.keys import Keys
        from selenium.webdriver import ActionChains
        self.open()
        search = self.driver.find_element(By.ID, "global-search")
        ActionChains(self.driver).key_down(Keys.CONTROL).send_keys("k").key_up(Keys.CONTROL).perform()
        self.wait_for(".quick-jump[open]")
        self.assertEqual(self.driver.switch_to.active_element.get_attribute("role"), "combobox")
        ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
        self.driver.find_element(By.ID, "main").click()
        ActionChains(self.driver).send_keys("/").perform()
        self.wait_for(".quick-jump[open]")
        field = self.wait_for(".quick-jump input")
        self.assertEqual(self.driver.switch_to.active_element, field)
        field.send_keys("/")
        self.assertEqual(field.get_attribute("value"), "/")
        field.send_keys(Keys.ESCAPE)
        self.assertEqual(self.driver.switch_to.active_element, search)
        self.driver.find_element(By.ID, "main").click()
        ActionChains(self.driver).send_keys("/").perform()
        self.wait_for(".quick-jump[open]")
        self.assertEqual(self.driver.switch_to.active_element, field)
        field.send_keys(Keys.ESCAPE)
        self.assertEqual(self.driver.switch_to.active_element, search)
        self.driver.execute_script("""
            const originalFetch = window.fetch.bind(window);
            window.fetch = async (...args) => {
                const response = await originalFetch(...args);
                if (!String(args[0]).includes('/api/v1/health')) return response;
                const data = await response.json();
                data.beyin_available = true;
                data.health_summary = { ...data.health_summary, pending_events: 2 };
                return new Response(JSON.stringify(data), { status: response.status, headers: response.headers });
            };
        """)
        self.driver.find_element(By.CSS_SELECTOR, ".local-status").click()
        self.wait_for(".health-drawer[open]")
        self.wait_for(".health-checks .health-entry")
        self.assertEqual(self.text(".health-checks h3"), "Beyin'in denetimleri")
        self.assertIn("Bekleyen olay", self.text(".health-checks"))
        self.assertEqual(self.text(".health-checks dd"), "2")
        ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
        self.assertFalse(self.driver.find_element(By.CSS_SELECTOR, ".health-drawer").get_attribute("open"))

    def test_beyin_update_notice_and_refresh(self) -> None:
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait

        wait = WebDriverWait(self.driver, 15)
        self.driver.set_window_size(1440, 900)
        stamp = self.source.snapshot().root / ".beyin-version"
        stamp.write_text("3.9.0\n", encoding="utf-8")
        self.open()
        self.wait_for("#brand-version")
        # The brand shows beyin-web's own version, never Beyin's.
        wait.until(lambda driver: driver.find_element(By.ID, "brand-version").text == f"v{__version__}")
        self.driver.execute_script("""
            window.beyinChanges = 0;
            window.beyinPulses = 0;
            document.addEventListener("beyin:changed", () => window.beyinChanges++);
            const originalFetch = window.fetch;
            window.fetch = async (...args) => {
                const response = await originalFetch(...args);
                if (String(args[0]).includes("/api/v1/pulse")) window.beyinPulses++;
                return response;
            };
        """)
        stamp.write_text("3.10.0\n", encoding="utf-8")
        notice = self.wait_for("#beyin-update-notice:not([hidden])")
        self.assertIn("3.9.0", notice.text)
        self.assertIn("3.10.0", notice.text)
        self.assertEqual(notice.get_attribute("role"), "status")
        self.assertEqual(self.driver.execute_script("return window.beyinChanges"), 1)
        # The narrowest supported width (the other layout tests use it too); below 1200 px the short text shows.
        self.driver.set_window_size(1024, 844)
        wait.until(lambda _: self.driver.find_element(By.CSS_SELECTOR, ".beyin-update-short").is_displayed())
        dimensions = self.driver.execute_script("""
            const viewport = document.documentElement.clientWidth;
            const topbar = document.getElementById("topbar");
            return {
                viewport,
                pageWidth: document.documentElement.scrollWidth,
                children: [...topbar.children].filter(node => !node.hidden).map(node => {
                    const rect = node.getBoundingClientRect();
                    return {left: rect.left, right: rect.right};
                })
            };
        """)
        self.assertLessEqual(dimensions["pageWidth"], dimensions["viewport"] + 1)
        for bounds in dimensions["children"]:
            self.assertGreaterEqual(bounds["left"], -1)
            self.assertLessEqual(bounds["right"], dimensions["viewport"] + 1)
        self.assertFalse(self.driver.find_element(By.CSS_SELECTOR, ".beyin-update-full").is_displayed())
        notice.find_element(By.CSS_SELECTOR, "button").click()
        wait.until(lambda _: not notice.is_displayed())
        pulses = self.driver.execute_script("return window.beyinPulses")
        wait.until(lambda _: self.driver.execute_script("return window.beyinPulses") > pulses)
        self.assertFalse(notice.is_displayed())
        self.assertEqual(self.driver.execute_script("return window.beyinChanges"), 1)
        self.driver.set_window_size(1440, 900)
        stamp.write_text("3.11.0\n", encoding="utf-8")
        notice = self.wait_for("#beyin-update-notice:not([hidden])")
        self.assertIn("3.10.0", notice.text)
        self.assertIn("3.11.0", notice.text)
        self.assertEqual(self.driver.execute_script("return window.beyinChanges"), 2)
        pulses = self.driver.execute_script("return window.beyinPulses")
        wait.until(lambda _: self.driver.execute_script("return window.beyinPulses") > pulses)
        self.assertEqual(self.driver.execute_script("return window.beyinChanges"), 2)
        console_errors = [entry for entry in self.driver.get_log("browser")
                          if entry["level"] == "SEVERE"
                          or "content security policy" in entry["message"].lower()]
        self.assertEqual(console_errors, [])

    def test_vault_status_uses_pulse(self) -> None:
        self.open()
        records = self.wait_for("#vault-records")
        count = len(self.source.snapshot().records)
        self.assertEqual(records.get_attribute("data-count"), str(count))
        self.assertEqual(records.text, f"{count} kayıt")

    def test_token_entry_and_api_unauthorized(self) -> None:
        from time import monotonic
        from selenium.webdriver.support.ui import WebDriverWait
        token = "e2e_session_secret"
        settings = replace(self.settings, token_enabled=True, token=token)
        server = create_server(settings, self.source, self.server.runtime)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        address = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            self.driver.delete_all_cookies()
            self.driver.get(address + "/")
            self.assertIn("terminalde", self.text("body"))
            self.assertTrue(all("401" in entry["message"] for entry in self.console_errors()))
            self.driver.get(address + "/?t=" + token)
            self.wait_for("#shell:not([hidden])")
            self.wait_for("#vault-records")
            self.assertNotIn(token, self.driver.current_url)
            self.assertNotIn("?t=", self.driver.current_url)
            self.assertNotIn("bw-key", self.driver.current_url)
            self.assertTrue(self.driver.execute_script('return localStorage.getItem("beyin-web-key")'))
            self.assertEqual(self.console_errors(), [])
            self.driver.execute_script('localStorage.removeItem("beyin-web-key")')
            self.driver.refresh()
            WebDriverWait(self.driver, 3).until(lambda driver: (
                driver.find_elements("css selector", "#login-screen")
                or driver.current_url == address + "/login"
            ))
            stable_url = self.driver.current_url
            stable_since = monotonic()

            def login_url_stays_stable(_: object) -> bool:
                self.assertEqual(self.driver.current_url, stable_url)
                return monotonic() - stable_since >= 3

            WebDriverWait(self.driver, 4).until(login_url_stays_stable)
            self.assertIn("terminalde", self.text("body"))
            self.assertTrue(all("401" in entry["message"] for entry in self.console_errors()))
            self.driver.get(address + "/?t=" + token)
            self.wait_for("#shell:not([hidden])")
            self.wait_for("#vault-records")
            self.assertEqual(self.console_errors(), [])
            self.driver.delete_all_cookies()
            self.driver.execute_script("import('/static/js/api.js').then(api => api.get('/api/v1/pulse').catch(() => {}))")
            WebDriverWait(self.driver, 5).until(lambda driver: driver.find_elements("css selector", "#login-screen"))
            self.assertIn("terminalde", self.text("#login-screen"))
            self.assertTrue(all("401" in entry["message"] for entry in self.console_errors()))
        finally:
            self.driver.get("about:blank")
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
