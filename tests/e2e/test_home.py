# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import base64
import json
import os
import shutil
import tempfile
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

from beyin_web.config import Settings
from beyin_web.http.server import create_server
from beyin_web.runtime.beyin_cli import BeyinRuntime
from beyin_web.vault.scan import MarkdownSource
from scripts.update_golden import NOW, TZ
from tests.e2e.support import BrowserTestCase, PageTestCase
from tests.support import FIXTURES, make_vault


class HomeTests(BrowserTestCase):
    def setUp(self) -> None:
        super().setUp()
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.vault = make_vault(self.root)
        self.static_dir = self.root / "static"
        shutil.copytree(Path(__file__).resolve().parents[2] / "beyin_web" / "static", self.static_dir)
        self.settings = Settings(self.vault, port=0, token_enabled=False, display_name="Deniz", static_dir=self.static_dir)
        self.source = MarkdownSource(self.vault, min_interval=0)
        self.runtime = BeyinRuntime(self.vault, enabled=False)
        self.start_home_server()
        self.golden = json.loads((FIXTURES / "golden" / "home.json").read_text(encoding="utf-8"))
        self.messages = json.loads((self.static_dir / "i18n" / "tr.json").read_text(encoding="utf-8"))
        self.driver.set_window_size(1672, 941)

    def start_home_server(self) -> None:
        self.server = create_server(self.settings, self.source, self.runtime)
        self.server.api.clock = lambda: NOW
        self.server.api.tz = TZ
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        server, thread = self.server, self.thread

        def stop() -> None:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

        self.addCleanup(stop)

    def filled(self) -> None:
        self.wait_for('.home-page[aria-busy="false"] #home-counts .home-counter')

    def wait_until(self, condition: Any) -> Any:
        from selenium.webdriver.support.ui import WebDriverWait
        return WebDriverWait(self.driver, 5).until(condition)

    def test_all_sections_show_golden_values_and_vault_name(self) -> None:
        self.open()
        self.filled()
        words = self.text("#main").split()
        self.assertNotIn("null", words)
        self.assertNotIn("undefined", words)
        expected = {
            "greeting": self.golden["greeting"]["display_name"],
            "last_session": self.golden["last_session"]["next_step"],
            "recent": self.golden["recent"][0]["title"],
            "projects": self.golden["projects"][0]["name"],
            "threads": self.golden["threads"][0]["title"],
            "tasks": self.golden["tasks"][0]["title"],
            "week": str(self.golden["week"]["changed"]),
            "upcoming": self.golden["upcoming"][0]["record"]["title"],
        }
        for key, value in expected.items():
            with self.subTest(section=key):
                self.assertIn(value, self.text(f"#home-{key}"))
        for key, count in self.golden["counts"].items():
            self.assertEqual(self.text(f'[data-counter="{key}"] .home-number'), str(count["total"]))
        self.assertIn(self.golden["last_session"]["label"], self.text("#home-last_session"))
        self.assertEqual(self.text("#vault-status .vault-name strong"), self.vault.name)
        self.assertEqual(len(self.driver.find_elements("css selector", ".home-chart rect")), 7)
        self.assertEqual(self.driver.find_elements("css selector", "[style], style"), [])

    def test_note_project_and_memory_links(self) -> None:
        cases = [("#home-recent .home-row", "#/not/" + self.golden["recent"][0]["rid"]),
                 ("#home-projects .home-row", "#/projeler/" + self.golden["projects"][0]["name"]),
                 ("#home-last_session .home-session-link", "#/hafiza?bolum=oturum"),
                 ("#home-threads .home-row", "#/hafiza?bolum=konular")]
        for selector, route in cases:
            self.open()
            self.filled()
            self.wait_for(selector).click()
            self.wait_until(lambda driver: driver.current_url.endswith(route))
        for selector, route in [("#home-recent .home-all", "#/bilgi"),
                                ("#home-projects .home-all", "#/projeler"),
                                ("#home-threads .home-all", "#/hafiza?bolum=konular"),
                                ("#home-tasks .home-footer-link", "#/projeler")]:
            self.open()
            self.filled()
            self.assertTrue(self.wait_for(selector).get_attribute("href").endswith(route))

    def test_missing_companion_keeps_empty_sections(self) -> None:
        shutil.rmtree(self.vault / "🔮 850-Companion")
        self.open()
        self.filled()
        for key in ("last_session", "threads"):
            self.assertIn(self.messages[f"home.{key}.empty"], self.text(f"#home-{key}"))
        self.assertIn(self.golden["tasks"][0]["title"], self.text("#home-tasks"))

    def test_error_and_retry(self) -> None:
        with patch.object(self.server.api, "_home", side_effect=RuntimeError("synthetic_failure")):
            self.open()
            retry = self.wait_for(".home-feedback [role=alert] button")
            self.assertEqual(retry.text, self.messages["action.retry"])
            self.assertIn(self.messages["home.error"], self.text(".home-feedback"))
            errors = self.console_errors()
            self.assertTrue(errors)
            self.assertTrue(all("500" in entry["message"] and "/api/v1/home" in entry["message"] for entry in errors), errors)
        retry.click()
        self.filled()
        self.assertEqual(self.driver.find_elements("css selector", ".home-feedback [role=alert]"), [])

    def test_layout_has_no_horizontal_overflow(self) -> None:
        self.open()
        self.filled()
        for width in (1280, 1672):
            self.driver.set_window_size(width, 941)
            self.wait_until(lambda driver: driver.execute_script(
                "return matchMedia('(max-width: 1399px)').matches") == (width == 1280))
            self.wait_until(lambda driver: driver.execute_script("return document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
            columns = self.driver.execute_script("return getComputedStyle(document.querySelector('.home-middle')).gridTemplateColumns.split(' ').length")
            self.assertEqual(columns, 2 if width == 1280 else 3)

    def test_whole_page_fits_one_screen_at_the_mockup_size(self) -> None:
        self.open()
        self.filled()
        self.wait_for("#home-week svg, #home-week .home-empty")
        # Headless Edge takes its window chrome out of the 941px, so the page is measured against the mockup's height.
        bottom = self.driver.execute_script(
            "return document.querySelector('.home-page').getBoundingClientRect().bottom + scrollY"
            " + parseFloat(getComputedStyle(document.getElementById('main')).paddingBottom)")
        self.assertLessEqual(bottom, 941)

    def test_filling_the_page_does_not_move_what_is_on_screen(self) -> None:
        # On a real vault the page jumped about 100 px when the data arrived (layout shift 0.23): the summary row
        # grew from its skeleton and the last session's heading moved into its link.
        original = self.server.api._home
        release = threading.Event()
        self.addCleanup(release.set)

        def held_home(*args: Any) -> dict[str, object]:
            release.wait(10)
            data = original(*args)
            # A real handoff card is longer than the fixture's (measured: a 63-character label, a 100-character
            # next step); with the fixture's few words the row would barely grow and the check would prove nothing.
            data["last_session"] = {**data["last_session"],
                                    "label": "atlas: harita katmanları ve dışa aktarma birlikte gözden geçirildi",
                                    "next_step": "Dışa aktarma düğmesini yeni katman seçicisine bağla, sonra iki örnek "
                                                 "haritayla baştan sona dene ve sonucu yaz."}
            return data

        with patch.object(self.server.api, "_home", side_effect=held_home):
            # Not open(): it waits for the page heading, which only comes with the data.
            self.driver.get(self.base_url + "/#/")
            heading = self.wait_for("#home-last_session .home-body > .card-title")
            self.wait_for("#home-counts .skeleton")
            before = heading.rect["y"]
            self.driver.execute_script("""window.__shift = 0; window.__moved = [];
              new PerformanceObserver(list => { for (const entry of list.getEntries()) if (!entry.hadRecentInput) {
                window.__shift += entry.value;
                for (const s of entry.sources) window.__moved.push(`${s.node?.id || s.node?.className || s.node?.nodeName}: `
                  + `${Math.round(s.previousRect.y)}+${Math.round(s.previousRect.height)} -> `
                  + `${Math.round(s.currentRect.y)}+${Math.round(s.currentRect.height)}`);
              } }).observe({type: 'layout-shift'});""")
            release.set()
            self.filled()
            self.driver.execute_async_script(
                "const done = arguments[0]; requestAnimationFrame(() => requestAnimationFrame(() => done()));")
        # Measured here: 0.006 with the reserved height, 0.060 without it (the middle row moves 127 px; on a real
        # vault, with fuller lists on screen, the same move scored 0.23).
        self.assertLess(self.driver.execute_script("return window.__shift"), 0.03,
                        self.driver.execute_script("return window.__moved"))
        self.assertEqual(self.wait_for("#home-last_session .home-session-link .card-title").rect["y"], before)

    def test_drawing_appears_when_present_at_server_start(self) -> None:
        images = self.static_dir / "img"
        shutil.rmtree(images)
        images.mkdir()
        pixel = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGP4DwQACfsD/fteaysAAAAASUVORK5CYII=")
        (images / "hero-palace.png").write_bytes(pixel)
        (images / "sidebar-tree.png").write_bytes(pixel)
        self.start_home_server()
        self.open()
        self.filled()
        for selector, name in (("#home-greeting img", "hero-palace"), ("#sidebar-art img", "sidebar-tree")):
            picture = self.wait_for(selector)
            self.wait_until(lambda driver: driver.execute_script("return arguments[0].complete && arguments[0].naturalWidth > 0", picture))
            self.assertTrue(picture.get_attribute("src").endswith(f"/static/img/{name}.png"))

    def test_no_upcoming_expands_tasks_and_other_empty_sections_remain(self) -> None:
        original = self.server.api._home

        def empty_home(*args: Any) -> dict[str, object]:
            data = original(*args)
            for key in ("recent", "projects", "tasks", "threads", "upcoming"):
                data[key] = []
            data["last_session"] = None
            data["counts"] = {key: {"total": 0, "last_7_days": 0} for key in self.golden["counts"]}
            data["week"] = {"days": {key: 0 for key in self.golden["week"]["days"]}, "receipts": 0, "changed": 0}
            return data

        with patch.object(self.server.api, "_home", side_effect=empty_home):
            self.open()
            self.wait_for('.home-page[aria-busy="false"] #home-tasks .home-empty')
            self.assertEqual(self.driver.find_elements("css selector", "#home-upcoming"), [])
            self.assertTrue(self.driver.find_elements("css selector", ".home-bottom.home-no-upcoming"))
            for key in ("counts", "last_session", "recent", "projects", "threads", "tasks", "week"):
                self.assertIn(self.messages[f"home.{key}.empty"], self.text(f"#home-{key}"))

    def test_changed_event_updates_sections_and_preserves_scroll(self) -> None:
        self.driver.set_window_size(1672, 600)
        self.open()
        self.filled()
        self.driver.execute_script("""
            window.scrollTo(0, 150);
            window.homeBefore = { tasks: document.querySelector('#home-tasks .home-row'),
              recent: document.querySelector('#home-recent .home-row'), scroll: window.scrollY };
        """)
        note = self.vault / "notes" / "new.md"
        note.write_text("# Synthetic fresh note\n", encoding="utf-8")
        os.utime(note, (NOW.timestamp(), NOW.timestamp()))
        self.driver.execute_script("document.dispatchEvent(new CustomEvent('beyin:changed'))")
        self.wait_until(lambda driver: "Synthetic fresh note" in driver.find_element("id", "home-recent").text)
        self.assertTrue(self.driver.execute_script("return homeBefore.tasks === document.querySelector('#home-tasks .home-row')"))
        self.assertFalse(self.driver.execute_script("return homeBefore.recent === document.querySelector('#home-recent .home-row')"))
        self.assertEqual(self.driver.execute_script("return window.scrollY"), self.driver.execute_script("return homeBefore.scroll"))
        self.driver.execute_script("location.hash = '/bilgi'")
        # Read the heading in one script call: the page is being replaced while we look at it.
        self.wait_until(lambda driver: driver.execute_script(
            "return document.querySelector('#main h1')?.textContent") == self.messages["page.knowledge.title"])
        self.driver.execute_script("document.dispatchEvent(new CustomEvent('beyin:changed'))")
        self.assertEqual(self.driver.find_elements("css selector", ".home-page"), [])


class HomeSinceTests(PageTestCase):
    beyin = False
    display_name = "Deniz"

    def filled(self) -> None:
        self.wait_for('.home-page[aria-busy="false"] #home-counts .home-counter')

    def expand_since(self) -> None:
        toggle = self.wait_for(".home-since-toggle")
        self.assertEqual(toggle.get_attribute("aria-expanded"), "false")
        self.assertEqual(toggle.text, self.messages["home.since.show"])
        toggle.click()
        self.assertEqual(toggle.get_attribute("aria-expanded"), "true")
        self.assertEqual(toggle.text, self.messages["home.since.hide"])
        self.wait_for(".home-since-columns")

    def open_since(self, at: str) -> None:
        # Set the previous visit while Home's departure listeners are not installed.
        self.open("#/bilgi")
        self.driver.execute_script("""
            localStorage.setItem('beyin-web.home.lastVisit', arguments[0]);
            sessionStorage.removeItem('beyin-web.home.since');
        """, at)
        self.open()
        self.filled()

    def test_first_visit_has_no_since_line(self) -> None:
        self.open()
        self.filled()
        self.assertEqual(self.driver.execute_script("return document.querySelector('.home-page .card').id"), "home-counts")
        self.assertEqual(self.all(".home-since, .home-since-columns, #home-since"), [])
        self.assertEqual(self.driver.execute_script("return sessionStorage.getItem('beyin-web.home.since')"), "none")
        self.assertTrue(self.driver.execute_script("return Number.isFinite(Date.parse(localStorage.getItem('beyin-web.home.lastVisit')))"))
        self.assert_clean_text()
        self.assert_no_overflow((1024, 1280, 1672))

    def test_previous_visit_populates_lists_and_keeps_same_session_window(self) -> None:
        at = (NOW - timedelta(days=2)).isoformat()
        self.open_since(at)
        # The receipt in this window names the Çınar note only; the changed task stays without one.
        self.assertEqual(self.text(".home-since > span"),
                         "Son bakıştan beri: 1 iş geldi, 2 not değişti (1 tanesi habersiz)")
        self.assertTrue(self.all(".home-welcome p.home-since"))
        self.assertFalse(self.all(".home-since-columns")[0].is_displayed())
        self.expand_since()
        self.assertEqual(len(self.all(".home-since-receipts .home-row")), 1)
        self.assertEqual(len(self.all(".home-since-changed .home-row")), 2)
        self.assertIn(self.golden("home")["recent"][0]["title"], self.text(".home-since-changed"))
        self.assertTrue(self.wait_for(".home-since-receipts .home-row").get_attribute("href").endswith("#/gunlukler/2026-01-12"))
        self.assertTrue(self.wait_for(".home-since-changed .home-row").get_attribute("href").endswith(
            "#/not/" + self.golden("home")["recent"][0]["rid"]))
        self.assertTrue(self.all(".home-since-changed .badge"))
        self.assertIn("1", self.text(".home-since-receipts .home-since-total"))
        self.assertIn("2", self.text(".home-since-changed .home-since-total"))
        self.driver.execute_script("location.hash = '/bilgi'")
        self.wait_for(".knowledge-page")
        self.driver.execute_script("location.hash = '/'")
        self.filled()
        self.assertEqual(len(self.all(".home-since-changed .home-row")), 2)
        self.assertEqual(self.wait_for(".home-since-toggle").get_attribute("aria-expanded"), "false")
        self.assertEqual(self.driver.execute_script("return sessionStorage.getItem('beyin-web.home.since')"), at)
        self.assert_clean_text()
        self.expand_since()
        self.driver.set_window_size(1024, 941)
        self.assertEqual(self.driver.execute_script(
            "return getComputedStyle(document.querySelector('.home-since-columns')).gridTemplateColumns.split(' ').length"), 1)
        self.assert_no_overflow((1024, 1280, 1672))

    def prepare_since_mentions(self, silent: bool) -> None:
        note = self.vault / "notes/atlas.md"
        note.write_text(note.read_text(encoding="utf-8") + "\nUpdated.\n", encoding="utf-8")
        os.utime(note, (NOW.timestamp(), NOW.timestamp()))
        receipt = self.vault / "receipts/since-mention.md"
        receipt.write_text(f'---\nkind: receipt\ncreated_at: "{NOW.isoformat()}"\n'
                           'refs: ["notes/atlas.md"]\n---\nMentioned work.\n', encoding="utf-8")
        if silent:
            note = self.vault / "notes/since-silent.md"
            note.write_text("# Silent change\n", encoding="utf-8")
            os.utime(note, (NOW.timestamp(), NOW.timestamp()))

    def test_unreceipted_column_links_to_the_note_and_fits_narrow_screens(self) -> None:
        self.prepare_since_mentions(silent=True)
        self.open_since((NOW - timedelta(minutes=15)).isoformat())
        self.assertEqual(self.text(".home-since > span"),
                         "Son bakıştan beri: 1 iş geldi, 2 not değişti (1 tanesi habersiz)")
        self.expand_since()
        self.assertEqual(len(self.all(".home-since-column")), 3)
        self.assertEqual(self.text("#home-since-unreceipted-title"), self.messages["home.since.unreceipted"])
        self.assertEqual(self.text(".home-since-unreceipted .home-since-hint"),
                         self.messages["home.since.unreceipted.hint"])
        self.assertEqual(len(self.all(".home-since-unreceipted .home-row")), 1)
        link = self.wait_for(".home-since-unreceipted .home-row")
        changed = next(row for row in self.all(".home-since-changed .home-row") if "Silent change" in row.text)
        target = link.get_attribute("href")
        self.assertEqual(target, changed.get_attribute("href"))
        self.assertIn("#/not/", target)
        self.assertIn("Silent change", link.text)
        self.assertIn("1", self.text(".home-since-unreceipted .home-since-total"))
        self.assertTrue(self.all(".home-since-unreceipted .badge"))
        self.driver.set_window_size(1672, 941)
        self.assertEqual(self.driver.execute_script(
            "return getComputedStyle(document.querySelector('.home-since-columns')).gridTemplateColumns.split(' ').length"), 3)
        self.driver.set_window_size(1024, 941)
        self.assertEqual(self.driver.execute_script(
            "return getComputedStyle(document.querySelector('.home-since-columns')).gridTemplateColumns.split(' ').length"), 1)
        self.assert_clean_text()
        self.assert_no_overflow((1024, 1280, 1672))
        link.click()
        self.wait_until(lambda driver: driver.current_url == target)
        self.assertEqual([entry for entry in self.driver.get_log("browser") if entry["level"] == "SEVERE"], [])

    def test_unreceipted_column_is_absent_when_all_changes_are_mentioned(self) -> None:
        self.prepare_since_mentions(silent=False)
        self.open_since((NOW - timedelta(minutes=15)).isoformat())
        self.assertEqual(self.text(".home-since > span"), "Son bakıştan beri: 1 iş geldi, 1 not değişti")
        self.expand_since()
        self.assertEqual(len(self.all(".home-since-column")), 2)
        self.assertEqual(self.all(".home-since-unreceipted"), [])
        self.assert_clean_text()
        self.assert_no_overflow((1024, 1280, 1672))
        self.assertEqual([entry for entry in self.driver.get_log("browser") if entry["level"] == "SEVERE"], [])

    def test_changed_event_refreshes_lists_and_preserves_expansion_and_since(self) -> None:
        at = (NOW - timedelta(days=2)).isoformat()
        self.open_since(at)
        self.expand_since()
        note = self.vault / "notes/since-refresh.md"
        note.write_text("# Since refresh\n", encoding="utf-8")
        os.utime(note, (NOW.timestamp(), NOW.timestamp()))
        receipt = self.vault / "receipts/since-refresh.md"
        receipt.write_text(f'---\nkind: receipt\ncreated_at: "{NOW.isoformat()}"\n---\nFresh work. More detail.\n', encoding="utf-8")
        self.driver.execute_script("document.dispatchEvent(new CustomEvent('beyin:changed'))")
        self.wait_until(lambda driver: "Since refresh" in driver.find_element("css selector", ".home-since-changed").text)
        self.wait_until(lambda driver: "Fresh work." in driver.find_element("css selector", ".home-since-receipts").text)
        self.assertNotIn("More detail.", self.text(".home-since-receipts"))
        self.assertEqual(len(self.all(".home-since-receipts .home-row")), 2)
        self.assertEqual(len(self.all(".home-since-changed .home-row")), 3)
        self.assertEqual(self.driver.execute_script("return sessionStorage.getItem('beyin-web.home.since')"), at)
        self.assertEqual(self.wait_for(".home-since-toggle").get_attribute("aria-expanded"), "true")
        self.wait_for(".home-since-toggle").click()
        self.assertEqual(self.wait_for(".home-since-toggle").get_attribute("aria-expanded"), "false")
        self.assertFalse(self.all(".home-since-columns")[0].is_displayed())
        note.write_text("# Another since refresh\n", encoding="utf-8")
        os.utime(note, (NOW.timestamp(), NOW.timestamp()))
        self.driver.execute_script("document.dispatchEvent(new CustomEvent('beyin:changed'))")
        self.wait_until(lambda driver: "Another since refresh" in driver.find_element("css selector", ".home-since-changed").get_attribute("textContent"))
        self.assertEqual(self.wait_for(".home-since-toggle").get_attribute("aria-expanded"), "false")
        self.assertFalse(self.all(".home-since-columns")[0].is_displayed())

    def test_clamped_and_empty_windows(self) -> None:
        self.open_since((NOW - timedelta(days=90)).isoformat())
        self.assertTrue(self.text(".home-since > span").startswith("Son 30 günde: "))
        self.expand_since()
        self.assertTrue(self.all(".home-since-receipts .home-row"))
        self.open_since((NOW + timedelta(days=1)).isoformat())
        self.assertEqual(self.text(".home-since"), self.messages["home.since.empty"])
        self.assertEqual(self.all(".home-since button, .home-since .icon, .home-since-columns"), [])

    def test_summary_omits_zero_parts(self) -> None:
        receipt = self.vault / "receipts/since-only.md"
        timestamp = NOW - timedelta(seconds=30)
        receipt.write_text(f'---\nkind: receipt\ncreated_at: "{timestamp.isoformat()}"\n---\nIncoming work.\n', encoding="utf-8")
        self.open_since((NOW - timedelta(minutes=1)).isoformat())
        self.assertEqual(self.text(".home-since > span"), "Son bakıştan beri: 1 iş geldi")
        note = self.vault / "notes/since-only.md"
        note.write_text("# Only a note\n", encoding="utf-8")
        os.utime(note, (NOW.timestamp(), NOW.timestamp()))
        self.open_since((NOW - timedelta(seconds=20)).isoformat())
        self.assertEqual(self.text(".home-since > span"), "Son bakıştan beri: 1 not değişti (1 tanesi habersiz)")

    def test_collapsed_summary_keeps_page_on_one_screen(self) -> None:
        self.open()
        self.filled()
        self.wait_until(lambda driver: driver.execute_script("return document.fonts.status") == "loaded")
        before = self.driver.execute_script("""
            return ['.home-welcome', '.home-welcome-aside', '.home-welcome .illustration', '.home-welcome blockquote'].map(selector => {
                const bounds = document.querySelector(selector)?.getBoundingClientRect();
                return bounds ? [bounds.x, bounds.y, bounds.height] : null;
            });
        """)
        self.driver.execute_script("""
            sessionStorage.setItem('beyin-web.home.since', arguments[0]);
            location.hash = '/bilgi';
        """, (NOW - timedelta(days=2)).isoformat())
        self.wait_for(".knowledge-page")
        self.driver.execute_script("location.hash = '/'")
        self.filled()
        after = self.driver.execute_script("""
            return ['.home-welcome', '.home-welcome-aside', '.home-welcome .illustration', '.home-welcome blockquote'].map(selector => {
                const bounds = document.querySelector(selector)?.getBoundingClientRect();
                return bounds ? [bounds.x, bounds.y, bounds.height] : null;
            });
        """)
        self.assertLessEqual(after[0][2] - before[0][2], 28)
        self.assertEqual(after[1:], before[1:])
        for width in (1440, 1672):
            self.driver.set_window_size(width, 941)
            self.assertEqual(self.wait_for(".home-since-toggle").get_attribute("aria-expanded"), "false")
            self.assertFalse(self.all(".home-since-columns")[0].is_displayed())
            self.assertLessEqual(self.wait_for(".home-since").rect["height"], 28)
            # The quote changes with the browser's date; every one of them must fit, not just today's.
            for quote in self.messages["home.quotes"]:
                bottom = self.driver.execute_script(
                    "document.querySelector('.home-welcome blockquote').textContent = arguments[0];"
                    "return document.querySelector('.home-page').getBoundingClientRect().bottom + scrollY"
                    " + parseFloat(getComputedStyle(document.getElementById('main')).paddingBottom)", quote)
                self.assertLessEqual(bottom, 941, f"page does not fit at {width}px with quote {quote!r}")
        self.assert_no_overflow((1024, 1440, 1672))

    def test_each_column_limits_rows_and_shows_remaining_total(self) -> None:
        at = NOW - timedelta(minutes=15)
        for index in range(12):
            note = self.vault / f"notes/since-{index}.md"
            note.write_text(f"# Since change {index}\n", encoding="utf-8")
            os.utime(note, (NOW.timestamp(), NOW.timestamp()))
            receipt = self.vault / f"receipts/since-{index}.md"
            receipt.write_text(f'---\nkind: receipt\ncreated_at: "{NOW.isoformat()}"\n---\nWork {index}.\n', encoding="utf-8")
        self.open_since(at.isoformat())
        self.expand_since()
        for key in ("receipts", "changed"):
            self.assertEqual(len(self.all(f".home-since-{key} .home-row")), 10)
            self.assertEqual(self.text(f".home-since-{key} .home-since-total"),
                             self.messages["home.since.total"].replace("{count}", "12"))
            self.assertEqual(self.text(f".home-since-{key} .home-since-more"),
                             self.messages["home.since.more"].replace("{count}", "2"))
        self.assert_no_overflow((1024, 1280, 1672))

    def test_departure_marks_visit_and_destroy_removes_listeners(self) -> None:
        self.open()
        self.filled()
        for event in ("pagehide", "visibilitychange"):
            marked = self.driver.execute_script("""
                localStorage.setItem('beyin-web.home.lastVisit', 'sentinel');
                if (arguments[0] === 'pagehide') window.dispatchEvent(new Event('pagehide'));
                else {
                    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
                    document.dispatchEvent(new Event('visibilitychange'));
                    delete document.hidden;
                }
                return localStorage.getItem('beyin-web.home.lastVisit');
            """, event)
            self.assertNotEqual(marked, "sentinel")
        self.driver.execute_script("location.hash = '/bilgi'")
        self.wait_for(".knowledge-page")
        value = self.driver.execute_script("""
            localStorage.setItem('beyin-web.home.lastVisit', 'sentinel');
            window.dispatchEvent(new Event('pagehide'));
            Object.defineProperty(document, 'hidden', { configurable: true, value: true });
            document.dispatchEvent(new Event('visibilitychange'));
            delete document.hidden;
            return localStorage.getItem('beyin-web.home.lastVisit');
        """)
        self.assertEqual(value, "sentinel")

    def test_blocked_storage_still_renders_home(self) -> None:
        self.open("#/bilgi")
        self.driver.execute_script("""
            for (const key of ['localStorage', 'sessionStorage']) {
                Object.defineProperty(window, key, { configurable: true, get() { throw new Error('blocked storage'); } });
            }
            location.hash = '/';
        """)
        self.filled()
        self.assertEqual(self.all(".home-since, .home-since-columns"), [])
        self.assertTrue(self.all("#home-counts .home-counter"))
