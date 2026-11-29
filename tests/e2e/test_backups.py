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

    def test_five_backups_disable_create_and_upload_and_show_limit(self) -> None:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        for index in range(5):
            (self.backup_dir / f"legacy-{index}.zip").write_bytes(b"legacy")
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        self.wait_for(".vault-trigger").click()
        self.wait_for(".vault-popover:popover-open")
        self.wait_until(lambda driver: len(self.all(".vault-switch-row")) == 6)
        self.assertFalse(self.wait_for(".vault-backup-button").is_enabled())
        self.assertFalse(self.wait_for(".vault-upload-button").is_enabled())
        self.assertEqual(self.text("small.vault-backup-limit"), self.messages["backup.limit"])
        self.assertEqual(self.console_errors(), [])

    def test_upload_from_file_input_adds_a_row_and_success_message(self) -> None:
        source = self.vault.parent / "desktop"
        item = create_backup(self.vault, source, now=datetime.now(timezone.utc), beyin_version=None)
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        self.wait_for(".vault-trigger").click()
        self.wait_for(".vault-popover:popover-open")
        self.wait_until(lambda driver: len(self.all(".vault-switch-row")) == 1)
        self.driver.find_element("css selector", '.vault-backup-actions input[type="file"]').send_keys(str((source / item.file).resolve()))
        self.wait_until(lambda driver: len(self.all(".vault-switch-row")) == 2, timeout=15)
        self.wait_until(lambda driver: self.text(".vault-backup-result").startswith(self.messages["backup.uploaded"].split("{label}")[0]))
        self.assertEqual(len(list(self.backup_dir.glob("*.zip"))), 1)
        self.assertTrue(self.wait_for(".vault-upload-button").is_enabled())
        self.assertEqual(self.console_errors(), [])

    def test_delete_requires_three_backups_confirmation_and_returns_focus(self) -> None:
        from selenium.webdriver.common.keys import Keys

        def click(element) -> None:
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'})", element)
            element.click()

        for _ in range(2):
            create_backup(self.vault, self.backup_dir, now=datetime.now(timezone.utc), beyin_version=None)
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        click(self.wait_for(".vault-trigger"))
        self.wait_for(".vault-popover:popover-open")
        self.wait_until(lambda driver: len(self.all(".vault-switch-row")) == 3)
        minimum = self.messages["backup.delete.minimum"]
        before = set(self.backup_dir.glob("*.zip"))
        self.driver.execute_script("""
            window.backupDeleteRequests = 0;
            const originalFetch = window.fetch;
            window.fetch = (input, options) => {
                if (new URL(input, location.href).pathname.endsWith('/delete') && options?.method === 'POST') {
                    window.backupDeleteRequests++;
                }
                return originalFetch(input, options);
            };
        """)
        buttons = self.all(".vault-delete-button")
        self.assertEqual(len(buttons), 2)
        disabled_color = buttons[0].value_of_css_property("color")
        for button in buttons:
            self.assertEqual(button.get_attribute("aria-disabled"), "true")
            self.assertIsNone(button.get_dom_attribute("disabled"))
            self.assertEqual(button.get_attribute("title"), minimum)
            self.assertEqual(button.get_attribute("aria-label"), minimum)
            self.assertEqual(button.value_of_css_property("cursor"), "not-allowed")
            click(button)
            self.assertEqual(self.driver.switch_to.active_element, button)
            button.send_keys(Keys.ENTER)
            button.send_keys(Keys.SPACE)
            self.assertEqual(self.all("#backup-delete-dialog[open]"), [])
        self.assertEqual(set(self.backup_dir.glob("*.zip")), before)
        self.assertEqual(self.driver.execute_script("return window.backupDeleteRequests"), 0)
        create_backup(self.vault, self.backup_dir, now=datetime.now(timezone.utc), beyin_version=None)
        self.driver.execute_script("document.dispatchEvent(new CustomEvent('beyin:changed'))")
        self.wait_until(lambda driver: len(self.all(".vault-delete-button")) == 3)
        self.assertTrue(all(button.get_attribute("aria-disabled") == "false" for button in self.all(".vault-delete-button")))
        # Faded by colour, not opacity (contrast.test.mjs forbids opacity); enabled buttons use the muted ink.
        self.assertTrue(all(button.value_of_css_property("color") != disabled_color
                            for button in self.all(".vault-delete-button")))
        self.assertTrue(all(button.get_attribute("title") != minimum for button in self.all(".vault-delete-button")))
        before = set(self.backup_dir.glob("*.zip"))
        opener = self.all(".vault-delete-button")[0]
        click(opener)
        self.wait_for("#backup-delete-dialog[open]")
        cancel = self.wait_for(".backup-delete-cancel")
        self.assertEqual(self.driver.switch_to.active_element, cancel)
        cancel.send_keys(Keys.ESCAPE)
        self.wait_until(lambda driver: not self.all("#backup-delete-dialog[open]"))
        self.wait_until(lambda driver: driver.switch_to.active_element == opener)
        self.assertEqual(set(self.backup_dir.glob("*.zip")), before)
        click(opener)
        self.wait_for("#backup-delete-dialog[open]")
        click(self.wait_for(".backup-delete-cancel"))
        self.wait_until(lambda driver: not self.all("#backup-delete-dialog[open]"))
        self.wait_until(lambda driver: driver.switch_to.active_element == opener)
        self.assertEqual(set(self.backup_dir.glob("*.zip")), before)
        click(opener)
        self.wait_for("#backup-delete-dialog[open]")
        click(self.wait_for(".backup-delete-confirm"))
        self.wait_until(lambda driver: not self.all("#backup-delete-dialog[open]"))
        self.wait_until(lambda driver: len(self.all(".vault-switch-row")) == 3)
        self.assertEqual(len(set(self.backup_dir.glob("*.zip"))), 2)
        self.assertEqual(len(before - set(self.backup_dir.glob("*.zip"))), 1)
        buttons = self.all(".vault-delete-button")
        self.assertEqual(len(buttons), 2)
        for button in buttons:
            self.assertEqual(button.get_attribute("aria-disabled"), "true")
            self.assertEqual(button.get_attribute("title"), minimum)
            self.assertEqual(button.get_attribute("aria-label"), minimum)
            self.assertIsNone(button.get_dom_attribute("disabled"))
        self.assertEqual(self.driver.execute_script("return window.backupDeleteRequests"), 1)
        self.assertEqual(self.driver.switch_to.active_element, self.wait_for(".vault-trigger"))
        self.assertEqual(self.driver.find_element("css selector", ".vault-backup-result").get_attribute("textContent"), self.messages["backup.deleted"])
        self.assertEqual(self.console_errors(), [])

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
        self.wait_until(lambda driver: len(self.all(".vault-switch-row > button:first-child")) == 2)
        self.assertIn(self.vault.name, self.all(".vault-switch-row > button:first-child")[1].text)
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
        self.assertEqual(len(self.all(".vault-delete-button")), 7)
        trigger = self.wait_for(".vault-trigger")
        self.assertEqual(trigger.get_attribute("aria-expanded"), "false")
        trigger.click()
        self.wait_for(".vault-popover:popover-open")
        visible = [button for button in self.all(".vault-switch-row > button:first-child") if button.is_displayed()]
        self.assertEqual(len(visible), 4)
        for button in visible:
            self.assertLessEqual(button.rect["height"], 28)
        more = self.wait_for(".vault-all-backups summary")
        self.assertEqual(more.text, self.messages["backup.switch.all"])
        more.click()
        self.wait_until(lambda driver: all(button.is_displayed() for button in self.all(".vault-switch-row > button:first-child")))
        self.assertEqual(len(self.all(".vault-switch-row > button:first-child")), 8)
        self.assertIn("Backup 6", self.all(".vault-switch-row > button:first-child")[-1].text)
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

    def test_view_with_three_backups_has_no_upload_or_delete_controls(self) -> None:
        self.backup_dir = self.vault.parent / "view-backups"
        self.backup_dir.mkdir()
        for index in range(3):
            (self.backup_dir / f"old-{index}.zip").write_bytes(b"legacy")
        self.restart_server()
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        self.wait_for(".vault-trigger").click()
        self.wait_for(".vault-popover:popover-open")
        self.wait_until(lambda driver: len(self.all(".vault-switch-row")) == 4)
        self.assertEqual(self.all(".vault-upload-button"), [])
        self.assertEqual(self.all(".vault-delete-button"), [])
        self.assertEqual(self.console_errors(), [])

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
        self.assertEqual(self.all(".vault-upload-button"), [])
        self.assertEqual(self.all(".vault-delete-button"), [])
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

class ReadOnlyBackupTests(PageTestCase):
    read_only = True

    def test_read_only_has_no_upload_or_delete_controls(self) -> None:
        self.backup_dir = self.vault.parent / "read-only-backups"
        self.backup_dir.mkdir()
        for index in range(3):
            (self.backup_dir / f"old-{index}.zip").write_bytes(b"legacy")
        self.restart_server()
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        self.wait_for(".vault-trigger").click()
        self.wait_for(".vault-popover:popover-open")
        self.wait_until(lambda driver: len(self.all(".vault-switch-row")) == 4)
        self.assertEqual(self.all(".vault-upload-button"), [])
        self.assertEqual(self.all(".vault-delete-button"), [])
        self.assertTrue(self.wait_for(".vault-backup-button").is_enabled())
        self.assertEqual(self.console_errors(), [])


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
