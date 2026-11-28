# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

from datetime import datetime, timezone

from beyin_web.backup import create_backup
from tests.e2e.support import PageTestCase


class BackupTests(PageTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.backup_dir = self.vault.parent / "test-backups"
        self.restart_server()

    def test_written_trigger_shows_the_last_backup_age_and_opens_the_popover(self) -> None:
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        trigger = self.wait_for(".vault-trigger")
        self.assertEqual(trigger.tag_name, "button")
        self.assertEqual(trigger.text, "Yedekler")
        trigger.click()
        self.wait_for("#vault-switcher-popover:popover-open")
        self.wait_until(lambda driver: self.text(".vault-backup-age") == self.messages["backup.last.none"])
        self.assertEqual(trigger.get_attribute("aria-expanded"), "true")
        trigger.click()
        create_backup(self.vault, self.backup_dir, now=datetime.now(timezone.utc), beyin_version=None)
        self.driver.execute_script("document.dispatchEvent(new CustomEvent('beyin:changed'))")
        self.wait_until(lambda driver: trigger.text == "Yedekler · bugün")
        self.assertIn("·", trigger.text)
        trigger.click()
        self.wait_for("#vault-switcher-popover:popover-open")
        self.assertEqual(trigger.get_attribute("aria-expanded"), "true")
        self.assertEqual(self.console_errors(), [])

    def test_main_server_creates_a_backup_and_refreshes_the_switcher(self) -> None:
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        card_height = self.wait_for("#vault-status").rect["height"]
        self.wait_for(".vault-trigger").click()
        self.wait_for(".vault-popover:popover-open")
        self.assertEqual(self.wait_for("#vault-status").rect["height"], card_height)
        self.wait_until(lambda driver: self.text(".vault-backup-age") == self.messages["backup.last.none"])
        banner = self.driver.find_element("id", "backup-banner")
        self.assertFalse(banner.is_displayed())
        self.assertFalse(self.driver.execute_script("return document.getElementById('shell').classList.contains('backup-view')"))
        home = self.wait_for('.vault-switch button[aria-current="true"]')
        self.assertEqual(home.text, self.messages["backup.switch.here"])
        self.assertFalse(home.is_enabled())
        self.assertEqual(self.backup_dir.parent, self.vault.parent)
        self.assertNotEqual(self.backup_dir, self.vault)
        self.wait_for(".vault-backup-button").click()
        self.wait_until(lambda driver: self.text(".vault-backup-result") == self.messages["backup.done"], timeout=15)
        self.assertEqual(len(list(self.backup_dir.glob("*.zip"))), 1)
        self.wait_until(lambda driver: len(self.all(".vault-switch button")) == 2)
        self.assertIn(self.vault.name, self.all(".vault-switch button")[1].text)
        self.assertEqual(self.text(".vault-backup-age"), self.messages["backup.last.today"])
        self.assertEqual(self.wait_for("#vault-status").rect["height"], card_height)
        toolbar_fits = self.driver.execute_script("""
            const button = document.querySelector('.vault-backup-button').getBoundingClientRect();
            const age = document.querySelector('.vault-backup-age').getBoundingClientRect();
            return age.left >= button.right && age.top >= button.top && age.bottom <= button.bottom;
        """)
        self.assertTrue(toolbar_fits)
        self.assertEqual(self.console_errors(), [])
        self.assert_clean_text("#vault-status")

    def test_three_compact_rows_and_all_backups_do_not_resize_the_card(self) -> None:
        from selenium.webdriver.common.keys import Keys

        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        card_height = self.wait_for("#vault-status").rect["height"]
        items = [
            {"id": f"{index:012x}", "vault_name": f"Backup {index}", "file": f"backup-{index}.zip",
             "created_at": f"2026-11-{27 - index:02d}T18:05:00+03:00"}
            for index in range(7)
        ]
        self.driver.execute_script("""
            const items = arguments[0], originalFetch = window.fetch;
            window.fetch = (input, options) => {
                if (new URL(input, location.href).pathname === '/api/v1/backups' &&
                    (!options?.method || options.method === 'GET')) {
                    return Promise.resolve(new Response(JSON.stringify({dir: '', items, last: items[0].created_at}),
                        {status: 200, headers: {'Content-Type': 'application/json'}}));
                }
                return originalFetch(input, options);
            };
            document.dispatchEvent(new CustomEvent('beyin:changed'));
        """, items)
        self.wait_until(lambda driver: len(self.all(".vault-switch-row")) == 8)
        trigger = self.wait_for(".vault-trigger")
        self.assertEqual(trigger.get_attribute("aria-expanded"), "false")
        trigger.click()
        self.wait_for(".vault-popover:popover-open")
        visible = [button for button in self.all(".vault-switch button") if button.is_displayed()]
        self.assertEqual(len(visible), 4)
        for button in visible:
            self.assertLessEqual(button.rect["height"], 28)
        more = self.wait_for(".vault-all-backups summary")
        self.assertEqual(more.text, self.messages["backup.switch.all"])
        more.click()
        self.wait_until(lambda driver: all(button.is_displayed() for button in self.all(".vault-switch button")))
        self.assertEqual(len(self.all(".vault-switch button")), 8)
        self.assertIn("Backup 6", self.all(".vault-switch button")[-1].text)
        self.assertEqual(self.wait_for("#vault-status").rect["height"], card_height)
        more.send_keys(Keys.ESCAPE)
        self.wait_until(lambda driver: trigger.get_attribute("aria-expanded") == "false")
        self.assertEqual(self.wait_for("#vault-status").rect["height"], card_height)
        self.assertEqual(self.console_errors(), [])


class BackupViewTests(PageTestCase):
    read_only = True
    backup_view = {
        "label": "İş Beyin",
        "created_at": "2026-11-20T18:05:00+03:00",
        "home": "http://127.0.0.1:1/",
    }

    def test_viewing_banner_switcher_title_and_single_screen_home(self) -> None:
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        banner = self.wait_for("#backup-banner")
        self.assertTrue(banner.is_displayed())
        self.assertIn("İş Beyin", banner.text)
        self.assertEqual(len(self.all(".shell.backup-view")), 1)
        self.assertEqual(self.text(".vault-name strong"), "İş Beyin")
        card_height = self.wait_for("#vault-status").rect["height"]
        trigger = self.wait_for(".vault-trigger")
        trigger.click()
        self.wait_for(".vault-popover:popover-open")
        self.assertEqual(self.wait_for("#vault-status").rect["height"], card_height)
        self.assertTrue(self.wait_for(".vault-view-date").is_displayed())
        self.assertEqual(self.all(".vault-backup-button"), [])
        self.wait_until(lambda driver: driver.title.startswith("Yedek · "))
        home = self.wait_for(".vault-switch button")
        self.assertTrue(home.is_enabled())
        self.assertIsNone(home.get_dom_attribute("aria-current"))
        trigger.click()
        self.wait_until(lambda driver: trigger.get_attribute("aria-expanded") == "false")
        self.assert_no_overflow((1024, 1280, 1440))
        self.driver.set_window_size(1440, 900)
        self.wait_for("#home-week svg, #home-week .home-empty")
        bottom = self.driver.execute_script(
            "return document.querySelector('.home-page').getBoundingClientRect().bottom + scrollY"
            " + parseFloat(getComputedStyle(document.getElementById('main')).paddingBottom)")
        self.assertLessEqual(bottom, 941)
        self.assertLessEqual(banner.rect["height"], 44)
        self.driver.execute_script("location.hash = '#/projeler'")
        self.wait_for("#main h1")
        self.wait_until(lambda driver: driver.title.startswith("Yedek · "))
        self.assertEqual(self.console_errors(), [])
        self.assert_clean_text()

class FirstRunBackupTests(PageTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.backup_dir = self.vault.parent / "first-run-backups"
        create_backup(self.vault, self.backup_dir,
                      now=datetime(2026, 11, 28, tzinfo=timezone.utc), beyin_version=None)
        self.restart_server()
        self.marker = self.server.settings.config_dir / "first-run"
        self.marker.parent.mkdir(parents=True, exist_ok=True)
        self.marker.touch()

    def test_dismiss_persists_and_focus_stays_inside(self) -> None:
        from selenium.webdriver.common.keys import Keys

        self.open()
        self.wait_for(".first-run-dialog[open]")
        self.assertFalse(self.wait_for(".first-run-proceed").is_enabled())
        self.assertTrue(self.driver.execute_script(
            "return document.querySelector('.first-run-dialog').contains(document.activeElement)"))
        for _ in range(6):
            self.driver.switch_to.active_element.send_keys(Keys.TAB)
            self.assertTrue(self.driver.execute_script(
                "return document.querySelector('.first-run-dialog').contains(document.activeElement)"))
        self.assert_no_overflow((1024, 1440))
        self.wait_for(".first-run-later").click()
        self.wait_until(lambda driver: not self.all(".first-run-dialog[open]"))
        self.assertFalse(self.marker.exists())
        self.driver.refresh()
        self.wait_for('.home-page[aria-busy="false"]')
        self.assertEqual(self.all(".first-run-dialog[open]"), [])
        self.assertEqual(self.console_errors(), [])

    def test_restore_shows_success_and_creates_new_vault(self) -> None:
        self.open()
        self.wait_for(".first-run-dialog[open]")
        self.wait_for('.first-run-choice[data-choice="open"]').click()
        self.wait_for('.first-run-choice[data-choice="restore"]').click()
        self.assertEqual(self.wait_for('.first-run-choice[data-choice="open"]').get_attribute("aria-pressed"), "false")
        self.assertTrue(self.wait_for(".first-run-proceed").is_enabled())
        self.wait_for(".first-run-proceed").click()
        self.wait_for(".first-run-success:not([hidden])")
        destination = self.vault.with_name(f"{self.vault.name} (yedekten)")
        self.assertTrue(destination.is_dir())
        self.assertFalse((destination / ".beyin-web-backup").exists())
        self.assertIn(destination.name, self.text(".first-run-success"))
        self.assertFalse(self.marker.exists())
        self.assert_no_overflow((1024, 1440))
        self.wait_for(".first-run-done").click()
        self.wait_until(lambda driver: not self.all(".first-run-dialog[open]"))
        self.assertEqual(self.console_errors(), [])

    def test_without_marker_no_dialog_is_shown(self) -> None:
        self.marker.unlink()
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        self.assertEqual(self.all(".first-run-dialog[open]"), [])
        self.assertEqual(self.console_errors(), [])

    def test_escape_dismisses_the_first_run(self) -> None:
        from selenium.webdriver.common.keys import Keys

        self.open()
        self.wait_for(".first-run-dialog[open]")
        self.driver.switch_to.active_element.send_keys(Keys.ESCAPE)
        self.wait_until(lambda driver: not self.all(".first-run-dialog[open]"))
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.console_errors(), [])
