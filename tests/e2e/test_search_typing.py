# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import time

from tests.e2e.support import PageTestCase


class SearchTypingTests(PageTestCase):
    """The query box must survive the debounced address updates while the user types."""

    def type_slowly(self, text: str, pause: float) -> None:
        box = self.wait_for("#search-query")
        for character in text:
            box.send_keys(character)
            time.sleep(pause)

    def check_typing(self, start: str, text: str, pause: float) -> None:
        self.open(start)
        box = self.wait_for("#search-query")
        box.click()
        self.driver.execute_script("arguments[0].dataset.probe = 'kept'", box)
        self.type_slowly(text, pause)
        time.sleep(0.6)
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
        top.send_keys("atlas", Keys.ENTER)
        self.wait_for("#search-query")
        time.sleep(0.4)
        box = self.wait_for("#search-query")
        self.driver.execute_script("arguments[0].dataset.probe = 'kept'", box)
        box.send_keys(Keys.END)
        self.type_slowly(" ölçüm yap", 0.3)
        time.sleep(0.6)
        box = self.wait_for("#search-query")
        self.assertEqual(box.get_attribute("data-probe"), "kept")
        self.assertEqual(box.get_attribute("value"), "atlas ölçüm yap")
