# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any

from beyin_web.config import Settings
from beyin_web.http.server import create_server
from beyin_web.runtime.beyin_cli import BeyinRuntime
from beyin_web.vault.scan import MarkdownSource
from tests.support import FIXTURES, make_vault

# The CI runner's Windows Server reports reduced motion and an English locale; this machine
# reports neither. Tests pin both so the graph drifts and fallbacks pick Turkish everywhere.
MOTION_ALLOWED = {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]}
BROWSER_LOCALE = "tr-TR"


def cached_edge_driver() -> str | None:
    configured = os.environ.get("SE_EDGEDRIVER")
    if configured and Path(configured).is_file():
        return configured
    installed = shutil.which("msedgedriver")
    if installed:
        return installed
    suffix = ".exe" if os.name == "nt" else ""
    cache = Path.home() / ".cache" / "selenium" / "msedgedriver"
    candidates = sorted(cache.glob(f"**/msedgedriver{suffix}"))
    return str(candidates[-1]) if candidates else None


class BrowserTestCase(unittest.TestCase):
    driver: Any
    base_url: str
    source: MarkdownSource

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        if os.environ.get("BEYIN_WEB_E2E") == "0":
            raise unittest.SkipTest("BEYIN_WEB_E2E=0")
        try:
            from selenium import webdriver
            from selenium.webdriver.edge.service import Service
        except ImportError as error:
            raise unittest.SkipTest(f"Selenium unavailable: {error}") from error
        executable = cached_edge_driver()
        if executable is None:
            raise unittest.SkipTest("Local Edge driver unavailable; network downloads are disabled")
        options = webdriver.EdgeOptions()
        if os.environ.get("BEYIN_WEB_E2E_SHOW") != "1":
            options.add_argument("--headless=new")
        options.add_argument("--window-size=1672,941")
        options.add_argument("--disable-background-networking")
        options.add_argument("--disable-component-update")
        options.add_argument("--no-first-run")
        options.add_argument(f"--lang={BROWSER_LOCALE}")
        options.add_experimental_option("prefs", {
            "intl.accept_languages": f"{BROWSER_LOCALE},tr", **getattr(cls, "edge_preferences", {}),
        })
        options.set_capability("goog:loggingPrefs", {"browser": "ALL"})
        try:
            cls.driver = webdriver.Edge(service=Service(executable_path=executable), options=options)
            cls.addClassCleanup(cls.driver.quit)
            cls.driver.set_window_size(1672, 941)
            cls.driver.execute_script("return document.readyState")
        except Exception as error:
            raise unittest.SkipTest(f"Edge could not start: {error}") from error
        cls.driver.execute_cdp_cmd("Emulation.setEmulatedMedia", MOTION_ALLOWED)
        cls._coverage_folder = os.environ.get("BEYIN_WEB_JS_COVERAGE")
        cls._coverage_samples: list[dict[str, Any]] = []
        if cls._coverage_folder:
            cls.driver.execute_cdp_cmd("Profiler.enable", {})
            cls.driver.execute_cdp_cmd("Profiler.startPreciseCoverage", {"callCount": True, "detailed": True})
            cls.addClassCleanup(cls.save_coverage)
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(temporary.cleanup)
        vault = make_vault(Path(temporary.name))
        cls.source = MarkdownSource(vault)
        cls.settings = Settings(vault=vault, port=0, token_enabled=False)
        runtime = BeyinRuntime(vault, script=FIXTURES / "fake_beyin.py")
        cls.server = create_server(cls.settings, cls.source, runtime)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.stop_server)
        cls.base_url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def collect_coverage(cls) -> None:
        if cls._coverage_folder:
            payload = cls.driver.execute_cdp_cmd("Profiler.takePreciseCoverage", {})
            cls._coverage_samples.extend(s for s in payload.get("result", []) if "/static/js/" in s.get("url", ""))

    @classmethod
    def save_coverage(cls) -> None:
        cls.collect_coverage()
        folder = Path(cls._coverage_folder)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{cls.__module__}.{cls.__name__}.json").write_text(
            json.dumps({"result": cls._coverage_samples}, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def stop_server(cls) -> None:
        cls.server.shutdown()
        cls.thread.join(timeout=5)
        cls.server.server_close()

    def setUp(self) -> None:
        super().setUp()
        # The page left by the previous test may still be polling a server that has stopped;
        # leave it and drop whatever it logged, so each test only answers for its own console.
        self.driver.get("about:blank")
        self.driver.get_log("browser")

    def open(self, hash: str = "#/") -> None:
        self.driver.get(self.base_url + "/" + hash)
        self.wait_for("#shell:not([hidden])")
        self.wait_for("#main h1")

    def wait_for(self, css: str, timeout: float = 5) -> Any:
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support import expected_conditions as conditions
        from selenium.webdriver.support.ui import WebDriverWait
        return WebDriverWait(self.driver, timeout).until(conditions.visibility_of_element_located((By.CSS_SELECTOR, css)))

    def text(self, css: str, timeout: float = 5) -> str:
        from selenium.common.exceptions import NoSuchElementException, StaleElementReferenceException
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait

        # Find and read in one retried step: a page that redraws between the two would otherwise
        # hand back a stale element (seen in CI on #/projeler and #/bilgi).
        # The text travels in a one-item tuple so that an empty heading ("") still ends the wait.
        def read(driver: Any) -> tuple[str] | bool:
            element = driver.find_element(By.CSS_SELECTOR, css)
            return (str(element.text),) if element.is_displayed() else False

        ignored = [NoSuchElementException, StaleElementReferenceException]
        return WebDriverWait(self.driver, timeout, ignored_exceptions=ignored).until(read)[0]

    def console_errors(self) -> list[dict[str, Any]]:
        # The CI runner's Windows now and then runs out of socket buffers (WSAENOBUFS) late in a long
        # run; that is the machine, not the page, so only this exact network error is let through.
        return [entry for entry in self.driver.get_log("browser") if entry["level"] == "SEVERE"
                and not (entry.get("source") == "network" and "net::ERR_NO_BUFFER_SPACE" in entry.get("message", ""))]

    def tearDown(self) -> None:
        try:
            self.assertEqual(self.console_errors(), [], "Browser console contains errors or CSP violations")
        finally:
            # Leave the page before the cleanups stop its server and delete its files:
            # a request still in flight would keep a file open, which Windows will not delete.
            try:
                self.collect_coverage()
            finally:
                self.driver.get("about:blank")
                super().tearDown()


class PageTestCase(BrowserTestCase):
    """A fresh vault copy and server per test, with the clock of the golden files.

    Page tests subclass this: the pages then show exactly what tests/fixtures/golden/*.json
    contains. Set ``beyin = False`` for plain mode, ``display_name`` and ``language`` as needed,
    or change ``self.vault`` and call ``restart_server()``.
    """

    beyin: bool = True
    display_name: str = ""
    read_only: bool = False
    backup_view: dict[str, str] | None = None
    backup_dir: Path | None = None
    language: str = "tr"
    vault: Path
    messages: dict[str, Any]

    def setUp(self) -> None:
        super().setUp()
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.vault = make_vault(Path(temporary.name))
        static = Path(__file__).resolve().parents[2] / "beyin_web" / "static"
        self.messages = json.loads((static / "i18n" / f"{self.language}.json").read_text(encoding="utf-8"))
        self.driver.set_window_size(1672, 941)
        self._stop_page_server: Any = None
        self.restart_server()
        self.addCleanup(self.stop_page_server)

    def restart_server(self) -> None:
        from scripts.update_golden import NOW, TZ
        if self._stop_page_server is not None:
            # Cancel old-page requests before closing their server, so their
            # connection errors cannot leak into the next origin's assertions.
            self.collect_coverage()
            self.driver.execute_cdp_cmd("Page.stopLoading", {})
            self.driver.get("about:blank")
            self.driver.get_log("browser")
        self.stop_page_server()
        self.settings = Settings(vault=self.vault, port=0, token_enabled=False, display_name=self.display_name,
                                 read_only=self.read_only, language=self.language,
                                 backup_view=self.backup_view, backup_dir=self.backup_dir)
        self.source = MarkdownSource(self.vault, min_interval=0)
        self.runtime = BeyinRuntime(self.vault, script=FIXTURES / "fake_beyin.py", enabled=self.beyin)
        server = create_server(self.settings, self.source, self.runtime)
        # The real server stores the port it bound; a viewer opened from a backup is told to return to it.
        self.settings = server.settings = replace(self.settings, port=server.server_address[1])
        server.api.clock = lambda: NOW
        server.api.tz = TZ
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.server = server
        self.base_url = f"http://127.0.0.1:{server.server_address[1]}"

        def stop() -> None:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()

        self._stop_page_server = stop

    def stop_page_server(self) -> None:
        if self._stop_page_server is not None:
            self._stop_page_server()
            self._stop_page_server = None

    def golden(self, name: str) -> Any:
        return json.loads((FIXTURES / "golden" / f"{name}.json").read_text(encoding="utf-8"))

    def wait_until(self, condition: Any, timeout: float = 5) -> Any:
        from selenium.common.exceptions import StaleElementReferenceException
        from selenium.webdriver.support.ui import WebDriverWait
        # A page that redraws itself can replace an element between finding it and reading it;
        # that is "not yet", not a failure.
        return WebDriverWait(self.driver, timeout, ignored_exceptions=[StaleElementReferenceException]).until(condition)

    def all(self, css: str) -> list[Any]:
        return list(self.driver.find_elements("css selector", css))

    def hash(self) -> str:
        return str(self.driver.execute_script("return location.hash"))

    def assert_no_overflow(self, widths: tuple[int, ...] = (1280, 1672)) -> None:
        for width in widths:
            self.driver.set_window_size(width, 941)
            overflow = self.driver.execute_script(
                "return document.documentElement.scrollWidth - document.documentElement.clientWidth")
            self.assertLessEqual(overflow, 0, f"horizontal overflow at {width}px")
        self.driver.set_window_size(1672, 941)

    def assert_clean_text(self, css: str = "#main") -> None:
        words = self.text(css).split()
        for leaked in ("null", "undefined", "NaN", "[object"):
            self.assertNotIn(leaked, words)
