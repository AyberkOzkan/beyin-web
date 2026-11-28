# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Keyboard navigation and failure isolation for quick jump."""

from typing import Any
from urllib.parse import parse_qsl, urlsplit

from tests.e2e.support import PageTestCase


class QuickJumpTests(PageTestCase):
    def toggle_jump(self) -> None:
        from selenium.webdriver import ActionChains
        from selenium.webdriver.common.keys import Keys

        ActionChains(self.driver).key_down(Keys.CONTROL).send_keys("k").key_up(Keys.CONTROL).perform()

    def jump_input(self) -> Any:
        from selenium.webdriver.common.by import By

        return self.driver.find_element(By.CSS_SELECTOR, ".quick-jump input")

    def assert_closed(self) -> None:
        from selenium.webdriver.common.by import By

        self.wait_until(lambda driver: not driver.find_element(By.CSS_SELECTOR, ".quick-jump").get_attribute("open"))

    def assert_browser_clean(self) -> None:
        problems = [entry for entry in self.driver.get_log("browser")
                    if entry["level"] == "SEVERE" or "content security policy" in entry["message"].lower()
                    or "csp" in entry["message"].lower()]
        self.assertFalse(problems, problems)

    def test_projects_records_and_keyboard_navigation(self) -> None:
        from selenium.webdriver.common.keys import Keys

        self.open()
        self.toggle_jump()
        self.wait_for(".quick-jump[open]")
        field = self.jump_input()
        self.assertEqual(self.driver.switch_to.active_element, field)
        field.send_keys("atl")
        self.wait_for('.quick-jump-row[data-kind="project"]')
        self.wait_for('.quick-jump-row[data-kind="note"]')
        self.assertIn("Atlas", self.text('.quick-jump-row[data-kind="project"]'))
        records = self.all('.quick-jump-row[data-kind="note"]')
        self.assertTrue(any("atlas" in row.text.lower() for row in records))
        target = records[0].get_attribute("data-href")
        options = self.all('.quick-jump [role="option"]')
        index = next(i for i, row in enumerate(options) if row.get_attribute("data-href") == target)
        field.send_keys(*([Keys.ARROW_DOWN] * index), Keys.ENTER)
        self.wait_until(lambda driver: self.hash() == target)
        self.assert_closed()
        self.assert_browser_clean()

    def test_escape_focus_toggle_and_page_navigation(self) -> None:
        from selenium.webdriver.common.by import By
        from selenium.webdriver.common.keys import Keys

        self.open()
        opener = self.driver.find_element(By.ID, "global-search")
        self.assertEqual(opener.tag_name, "button")
        self.assertEqual(opener.get_attribute("aria-haspopup"), "dialog")
        shortcut = self.driver.execute_script("return /Mac/i.test(navigator.userAgentData?.platform || navigator.platform) ? '⌘K' : 'Ctrl K'")
        self.assertEqual(self.text("#global-search kbd"), shortcut)
        opener.click()
        self.wait_for(".quick-jump[open]")
        self.assertEqual(self.driver.switch_to.active_element, self.jump_input())
        self.jump_input().send_keys("atlas", Keys.ESCAPE)
        self.assert_closed()
        self.assertEqual(self.driver.switch_to.active_element, opener)
        self.assertEqual(self.jump_input().get_attribute("value"), "")
        self.driver.find_element(By.ID, "main").click()
        from selenium.webdriver import ActionChains

        ActionChains(self.driver).send_keys("/").perform()
        self.wait_for(".quick-jump[open]")
        self.assertEqual(self.driver.switch_to.active_element, self.jump_input())
        self.jump_input().send_keys(Keys.ESCAPE)
        self.assert_closed()
        self.assertEqual(self.driver.switch_to.active_element, opener)
        self.toggle_jump()
        self.wait_for(".quick-jump[open]")
        self.toggle_jump()
        self.assert_closed()
        self.assertEqual(self.driver.switch_to.active_element, opener)
        self.toggle_jump()
        field = self.jump_input()
        field.send_keys("Günl")
        self.wait_for('.quick-jump-row[data-href="#/gunlukler"]')
        field.send_keys(Keys.ENTER)
        self.wait_until(lambda driver: self.hash() == "#/gunlukler")
        self.assert_closed()
        self.assert_browser_clean()

    def test_search_last_row_and_narrow_viewport(self) -> None:
        from selenium.webdriver.common.keys import Keys

        self.open()
        self.driver.set_window_size(390, 800)
        self.toggle_jump()
        self.wait_for(".quick-jump[open]")
        field = self.jump_input()
        self.assertFalse(self.all('.quick-jump-row[data-kind="search"]'))
        field.send_keys("atlas & not")
        self.wait_for('.quick-jump-row[data-kind="search"]')
        options = self.all('.quick-jump [role="option"]')
        self.assertEqual(options[-1].get_attribute("data-kind"), "search")
        self.assertEqual(options[-1].text, self.messages["quickJump.search"].format(query="atlas & not"))
        expected = options[-1].get_attribute("data-href")
        self.assertIn("q=atlas%20%26%20not", expected)
        self.assert_no_overflow()
        self.assertTrue(self.driver.execute_script("const d = document.querySelector('.quick-jump'); const r = d.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && d.scrollWidth <= d.clientWidth;"))
        field.send_keys(Keys.ARROW_UP, Keys.ENTER)

        def search_destination_matches(driver: Any) -> bool:
            actual_url = urlsplit(self.hash().removeprefix("#"))
            expected_url = urlsplit(expected.removeprefix("#"))
            # URLSearchParams may serialise spaces as + instead of %20.
            return (actual_url.path == expected_url.path
                    and sorted(parse_qsl(actual_url.query, keep_blank_values=True))
                    == sorted(parse_qsl(expected_url.query, keep_blank_values=True)))

        self.wait_until(search_destination_matches)
        self.assert_closed()
        self.assert_browser_clean()

    def test_record_search_failure_keeps_pages_and_projects(self) -> None:
        from selenium.webdriver.common.keys import Keys

        self.open()
        self.driver.execute_script("""
            const original = window.fetch;
            window.fetch = (...args) => String(args[0]).includes('/api/v1/search')
                ? Promise.resolve(new Response('{}', {status: 500, headers: {'Content-Type': 'application/json'}}))
                : original(...args);
        """)
        self.toggle_jump()
        self.wait_for('.quick-jump-row[data-kind="project"]')
        field = self.jump_input()
        field.send_keys("pr")
        self.wait_for(".quick-jump-message")
        self.assertTrue(self.all('.quick-jump-row[data-kind="page"]'))
        field.send_keys(Keys.CONTROL, "a", Keys.NULL, "atl")
        self.wait_for(".quick-jump-message")
        self.assertTrue(self.all('.quick-jump-row[data-kind="project"]'))
        self.assertFalse(self.all('.quick-jump-row[data-kind="note"]'))
        field.send_keys(Keys.CONTROL, "a", Keys.NULL, Keys.BACKSPACE)
        self.assertTrue(self.all('.quick-jump-row[data-kind="page"]'))
        self.assertTrue(self.all('.quick-jump-row[data-kind="project"]'))
        self.assert_browser_clean()
