# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path

from beyin_web.backup import create_backup, extracted_dir, list_backups
from beyin_web import backup_crypto
from tests.e2e.support import PageTestCase


def assert_expected_failures(case: PageTestCase, endpoint: str, statuses: list[int]) -> None:
    """A locked backup answers 400 password_required, then 422 for a wrong password; the browser logs both."""
    errors = case.console_errors()
    case.assertEqual([entry.get("source") for entry in errors], ["network"] * len(statuses), errors)
    for entry, status in zip(errors, statuses):
        case.assertIn(endpoint + " - Failed to load resource", entry["message"])
        case.assertIn(f"status of {status} ", entry["message"])


class BackupTests(PageTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(temporary.cleanup)
        cls.download_directory = Path(temporary.name)
        cls.edge_preferences = {
            "download.default_directory": str(cls.download_directory),
            "download.prompt_for_download": False,
        }
        super().setUpClass()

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

    def test_download_confirmation_focus_and_zip_bytes(self) -> None:
        from selenium.webdriver.common.keys import Keys

        for _ in range(2):
            create_backup(self.vault, self.backup_dir, now=datetime.now(timezone.utc), beyin_version=None)
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        card_height = self.wait_for("#vault-status").rect["height"]
        self.wait_for(".vault-trigger").click()
        self.wait_for(".vault-popover:popover-open")
        self.wait_until(lambda driver: len(self.all(".vault-download-button")) == 2)
        self.assertEqual(self.all(".vault-switch-row:first-child .vault-download-button"), [])
        opener = self.all(".vault-download-button")[0]
        row = opener.find_element("xpath", "..")
        label = row.find_element("css selector", "button:first-child span").text
        self.assertEqual(opener.get_attribute("aria-label"), self.messages["backup.download.label"].replace("{label}", label))
        self.assertEqual(opener.get_attribute("title"), opener.get_attribute("aria-label"))
        location = self.driver.current_url
        before = set(self.download_directory.glob("*.zip"))
        for close in ("cancel", "escape"):
            opener.click()
            self.wait_for("#backup-download-dialog[open]")
            cancel = self.wait_for(".backup-download-cancel")
            self.assertEqual(self.driver.switch_to.active_element, cancel)
            self.assertEqual(self.text("#backup-download-body"), self.messages["backup.download.body"].replace("{label}", label))
            if close == "cancel":
                cancel.click()
            else:
                cancel.send_keys(Keys.ESCAPE)
            self.wait_until(lambda driver: not self.all("#backup-download-dialog[open]"))
            self.wait_until(lambda driver: driver.switch_to.active_element == opener)
            self.assertEqual(set(self.download_directory.glob("*.zip")), before)
        opener.click()
        self.wait_for("#backup-download-dialog[open]")
        self.wait_for(".backup-download-confirm").click()
        self.wait_until(lambda driver: not self.all("#backup-download-dialog[open]"))
        self.wait_until(lambda driver: self.text(".vault-backup-result") == self.messages["backup.download.started"].replace("{label}", label))
        self.assertEqual(self.wait_for(".vault-backup-result").get_attribute("role"), "status")
        self.wait_until(lambda driver: driver.switch_to.active_element == opener)
        self.wait_until(lambda driver: bool(set(self.download_directory.glob("*.zip")) - before), timeout=10)
        downloaded, = set(self.download_directory.glob("*.zip")) - before
        expected = self.backup_dir / downloaded.name
        self.wait_until(lambda driver: downloaded.stat().st_size == expected.stat().st_size, timeout=10)
        self.assertEqual(downloaded.read_bytes(), expected.read_bytes())
        self.assertEqual(self.driver.current_url, location)
        self.assertEqual(self.wait_for("#vault-status").rect["height"], card_height)
        self.assertEqual(self.console_errors(), [])

    def test_download_error_keeps_dialog_open_and_buttons_enabled(self) -> None:
        self.backup_dir.mkdir()
        (self.backup_dir / "unverified.zip").write_bytes(b"legacy")
        item, = list_backups(self.backup_dir)
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        self.wait_for(".vault-trigger").click()
        self.wait_for(".vault-popover:popover-open")
        self.wait_for(".vault-download-button").click()
        self.wait_for("#backup-download-dialog[open]")
        self.wait_for(".backup-download-confirm").click()
        self.wait_until(lambda driver: self.text('#backup-download-dialog small[role="alert"]') == self.messages["backup.error.backup_unverified"])
        self.assertTrue(self.wait_for("#backup-download-dialog[open]").is_displayed())
        self.assertTrue(self.wait_for(".backup-download-cancel").is_enabled())
        self.assertTrue(self.wait_for(".backup-download-confirm").is_enabled())
        self.wait_for(".backup-download-cancel").click()
        errors = self.console_errors()
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].get("source"), "network")
        self.assertEqual(errors[0]["message"],
                         f"{self.base_url}/api/v1/backups/{item.id}/download - "
                         "Failed to load resource: the server responded with a status of 409 (Conflict)")

    def test_sync_warning_is_inside_popover_and_preserves_card_height(self) -> None:
        self.backup_dir = self.vault.parent / "Dropbox" / "backups"
        self.restart_server()
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        height = self.wait_for("#vault-status").rect["height"]
        self.wait_for(".vault-trigger").click()
        self.wait_for(".vault-popover:popover-open")
        warning = self.wait_for(".vault-backup-actions > .vault-backup-sync:not([hidden])")
        self.assertEqual(warning.get_attribute("role"), "note")
        self.assertEqual(warning.text, self.messages["backup.sync"].replace("{service}", "Dropbox"))
        self.assertEqual(self.wait_for("#vault-status").rect["height"], height)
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
        self.wait_for("#backup-create-dialog[open]")
        self.wait_for(".backup-create-confirm").click()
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
        self.assertEqual(len(self.all(".vault-download-button")), 7)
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


    def test_create_dialog_without_encryption_and_private_exclusion(self) -> None:
        with patch.object(backup_crypto, "available", return_value=False):
            self.open()
            self.wait_for('.home-page[aria-busy="false"]')
            self.wait_for(".vault-trigger").click()
            self.wait_for(".vault-popover:popover-open")
            self.wait_for(".vault-backup-button").click()
            self.wait_for("#backup-create-dialog[open]")
            self.assertEqual(self.all("#backup-create-dialog #backup-encrypt"), [])
            self.assertTrue(self.wait_for(".backup-create-no-encryption").is_displayed())
            self.wait_for("#backup-exclude-private").click()
            self.wait_for(".backup-create-confirm").click()
            self.wait_until(lambda driver: self.text(".vault-backup-result") == self.messages["backup.done"])
            self.assertTrue(list_backups(self.backup_dir)[0].private_excluded)
            self.assertEqual(self.console_errors(), [])

    @unittest.skipUnless(backup_crypto.available(), "optional cryptography is unavailable")
    def test_password_validation_lock_row_and_open_with_password(self) -> None:
        from selenium.webdriver.common.keys import Keys

        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        card_height = self.wait_for("#vault-status").rect["height"]
        self.wait_for(".vault-trigger").click()
        self.wait_for(".vault-popover:popover-open")
        self.wait_for(".vault-backup-button").click()
        self.wait_for("#backup-create-dialog[open]")
        self.wait_for("#backup-encrypt").click()
        password = self.wait_for("#backup-password")
        repeat = self.wait_for("#backup-password-repeat")
        password.send_keys("short")
        repeat.send_keys("short")
        self.wait_for(".backup-create-confirm").click()
        self.assertEqual(self.text("#backup-create-dialog small[role=alert]"), self.messages["backup.create.passwordShort"])
        password.clear()
        password.send_keys("portable password")
        self.wait_for(".backup-create-confirm").click()
        self.assertEqual(self.text("#backup-create-dialog small[role=alert]"), self.messages["backup.create.passwordMismatch"])
        repeat.clear()
        repeat.send_keys("portable password")
        self.wait_for(".backup-create-cancel").click()
        self.wait_until(lambda driver: not self.all("#backup-create-dialog[open]"))
        # The close event clears the fields and reopens the switcher a task later.
        self.wait_until(lambda driver: password.get_attribute("value") == repeat.get_attribute("value") == "")
        self.wait_for(".vault-popover:popover-open")
        self.wait_for(".vault-backup-button").click()
        self.wait_for("#backup-encrypt").click()
        password.send_keys("portable password")
        repeat.send_keys("portable password")
        self.wait_for(".backup-create-confirm").click()
        self.wait_until(lambda driver: self.text(".vault-backup-result") == self.messages["backup.done"], timeout=20)
        self.assertEqual(password.get_attribute("value"), "")
        self.assertEqual(repeat.get_attribute("value"), "")
        self.assertEqual(self.wait_for("#vault-status").rect["height"], card_height)
        self.wait_for(".vault-popover:popover-open")
        row = self.wait_for('.vault-switch-row > button[aria-label*="' + self.messages["backup.encrypted"] + '"]')
        self.assertTrue(row.find_elements("css selector", 'use[href$="lock"]'))
        row.click()
        self.wait_for("#backup-password-dialog[open]")
        field = self.wait_for('#backup-password-dialog input[type="password"]')
        field.send_keys("wrong password")
        self.wait_for(".backup-password-confirm").click()
        self.wait_until(lambda driver: self.text("#backup-password-dialog [role=alert]") == self.messages["backup.error.backup_password"])
        self.assertEqual(self.driver.switch_to.active_element, field)
        self.driver.execute_script("window.closedPasswordField = arguments[0]", field)
        field.send_keys(Keys.ESCAPE)
        self.wait_until(lambda driver: not self.all("#backup-password-dialog[open]"))
        self.assertEqual(self.driver.execute_script("return window.closedPasswordField.value"), "")
        assert_expected_failures(self, "/open", [400, 422])
        self.wait_for(".vault-popover:popover-open")
        self.wait_until(lambda driver: driver.switch_to.active_element == row)
        row.click()
        self.wait_for("#backup-password-dialog[open]")
        self.wait_for('#backup-password-dialog input[type="password"]').send_keys("portable password")
        previous = self.driver.current_url
        self.wait_for(".backup-password-confirm").click()
        self.wait_until(lambda driver: driver.current_url != previous, timeout=20)
        self.wait_for("#backup-banner")
        assert_expected_failures(self, "/open", [400])
        copy = extracted_dir(list_backups(self.backup_dir)[0].id)
        self.assertTrue(copy.is_dir())
        stopped = self.driver.execute_async_script("""
            const done = arguments[0];
            import('/static/js/api.js').then(api => api.post('/api/v1/shutdown'))
                .then(() => done(true), () => done(false));
        """)
        self.assertTrue(stopped)
        # The viewer of a password-locked backup removes its plain-text copy when it stops.
        self.wait_until(lambda driver: not copy.exists(), timeout=15)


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
        self.assertEqual(self.all(".vault-download-button"), [])
        self.assertEqual(self.all(".vault-popover .vault-backup-sync"), [])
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
        self.assertEqual(self.all(".vault-download-button"), [])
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
        self.assertEqual(len(self.all(".vault-download-button")), 3)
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

    @unittest.skipUnless(backup_crypto.available(), "optional cryptography is unavailable")
    def test_restore_of_a_locked_backup_asks_for_the_password(self) -> None:
        for path in self.backup_dir.iterdir():
            path.unlink()
        create_backup(self.vault, self.backup_dir, now=datetime(2026, 11, 29, tzinfo=timezone.utc),
                      beyin_version=None, password="portable password")
        self.restart_server()
        self.marker = self.server.settings.config_dir / "first-run"
        self.marker.parent.mkdir(parents=True, exist_ok=True)
        self.marker.touch()
        self.open()
        self.wait_for(".first-run-dialog[open]")
        self.wait_for('.first-run-choice[data-choice="restore"]').click()
        self.wait_for(".first-run-proceed").click()
        self.wait_for("#backup-password-dialog[open]")
        self.assertEqual(self.text(".backup-password-confirm"), self.messages["backup.password.restore"])
        field = self.wait_for('#backup-password-dialog input[type="password"]')
        field.send_keys("wrong password")
        self.wait_for(".backup-password-confirm").click()
        self.wait_until(lambda driver: self.text("#backup-password-dialog [role=alert]")
                        == self.messages["backup.error.backup_password"])
        self.assertIsNotNone(self.driver.find_element("css selector", ".first-run-error").get_attribute("hidden"))
        assert_expected_failures(self, "/restore", [400, 422])
        field.clear()
        field.send_keys("portable password")
        self.wait_for(".backup-password-confirm").click()
        self.wait_for(".first-run-success:not([hidden])", timeout=20)
        self.assertEqual(self.all("#backup-password-dialog"), [])
        destination = self.vault.with_name(f"{self.vault.name} (yedekten)")
        self.assertTrue((destination / "notes").is_dir())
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
