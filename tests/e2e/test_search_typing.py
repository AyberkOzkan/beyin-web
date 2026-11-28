# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

from urllib.parse import parse_qs

from tests.e2e.support import PageTestCase


class SearchTypingTests(PageTestCase):
    """The query box must survive the debounced address updates while the user types."""

    def type_slowly(self, text: str, pause: float, selector: str = "#search-query") -> None:
        from selenium.webdriver import ActionChains

        self.wait_for(selector)
        actions = ActionChains(self.driver)
        for character in text:
            actions.send_keys(character).pause(pause)
        actions.perform()

    def check_typing(self, start: str, text: str, pause: float) -> None:
        self.open(start)
        box = self.wait_for("#search-query")
        box.click()
        self.driver.execute_script("arguments[0].dataset.probe = 'kept'", box)
        self.type_slowly(text, pause)
        self.wait_until(lambda driver: parse_qs(self.hash().partition("?")[2]).get("q") == [text])
        box = self.wait_for("#search-query")
        self.assertEqual(box.get_attribute("data-probe"), "kept", "query box was rebuilt while typing")
        self.assertEqual(box.get_attribute("value"), text)
        caret = self.driver.execute_script("return arguments[0].selectionStart", box)
        self.assertEqual(caret, len(text))
        self.assertEqual(self.console_errors(), [])

    def test_ascii_with_pauses(self) -> None:
        self.check_typing("#/arama", "atlas plan", 0.3)

    def test_turkish_letters_and_spaces_with_pauses(self) -> None:
        self.check_typing("#/arama", "şimdi ığdır çözüm", 0.3)

    def test_turkish_fast(self) -> None:
        self.check_typing("#/arama", "şimdi ığdır çözüm", 0.05)

    def test_from_global_search(self) -> None:
        self.open("#/")
        from selenium.webdriver.common.keys import Keys
        top = self.wait_for("#global-search")
        top.click()
        self.wait_for(".quick-jump[open]")
        field = self.wait_for(".quick-jump input")
        field.send_keys("atlas")
        row = self.wait_for('.quick-jump-row[data-kind="search"]')
        self.assertEqual(row.text, self.messages["quickJump.search"].format(query="atlas"))
        row.click()
        self.wait_for("#search-query")
        box = self.wait_for("#search-query")
        self.driver.execute_script("arguments[0].dataset.probe = 'kept'", box)
        box.send_keys(Keys.END)
        self.type_slowly(" ölçüm yap", 0.3)
        self.wait_until(lambda driver: parse_qs(self.hash().partition("?")[2]).get("q") == ["atlas ölçüm yap"])
        box = self.wait_for("#search-query")
        self.assertEqual(box.get_attribute("data-probe"), "kept")
        self.assertEqual(box.get_attribute("value"), "atlas ölçüm yap")
        self.assertEqual(self.driver.execute_script("return arguments[0].selectionStart", box), len("atlas ölçüm yap"))

    def test_quick_jump_input_survives_typing_and_result_updates(self) -> None:
        from selenium.webdriver.common.keys import Keys

        self.open("#/")
        self.wait_for("#global-search").click()
        self.wait_for(".quick-jump[open]")
        selector = ".quick-jump input"
        field = self.wait_for(selector)
        for query, pause in [("atlas plan", 0.3), ("şimdi ığdır çözüm", 0.3), ("şimdi ığdır çözüm", 0.05)]:
            with self.subTest(query=query, pause=pause):
                field.send_keys(Keys.CONTROL, "a", Keys.NULL, Keys.BACKSPACE)
                self.driver.execute_script("arguments[0].dataset.probe = 'kept'", field)
                self.type_slowly(query, pause, selector)
                self.wait_until(lambda driver: self.text('.quick-jump-row[data-kind="search"]')
                                == self.messages["quickJump.search"].format(query=query))
                current = self.wait_for(selector)
                self.assertEqual(current.get_attribute("data-probe"), "kept")
                self.assertEqual(current.get_attribute("value"), query)
                self.assertEqual(self.driver.switch_to.active_element, current)
                self.assertEqual(self.driver.execute_script("return arguments[0].selectionStart", current), len(query))
        self.assertEqual(self.console_errors(), [])
