# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""App browser discovery and default-browser fallback without launching processes."""

from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from beyin_web.__main__ import _watch_idle
from beyin_web.app_window import find_app_browser, open_address


class AppBrowserTests(unittest.TestCase):
    def test_windows_browser_and_root_order(self) -> None:
        roots = [Path("x86"), Path("programs"), Path("local")]
        expected = [root / vendor / browser / "Application" / exe
                    for vendor, browser, exe in (
                        ("Microsoft", "Edge", "msedge.exe"),
                        ("Google", "Chrome", "chrome.exe"),
                        ("BraveSoftware", "Brave-Browser", "brave.exe"),
                    ) for root in roots]
        for index, available in enumerate(expected):
            with self.subTest(available=available):
                checked = []

                def exists(path: Path) -> bool:
                    checked.append(path)
                    return path == available

                result = find_app_browser("win32", dict(zip(
                    ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"), map(str, roots),
                )), exists, Mock(side_effect=AssertionError("Unexpected PATH lookup")))
                self.assertEqual(result, [str(available)])
                self.assertEqual(checked, expected[:index + 1])

    def test_windows_missing_roots(self) -> None:
        exists = Mock(return_value=False)
        self.assertIsNone(find_app_browser("win32", {}, exists, Mock()))
        exists.assert_not_called()

    def test_wsl_browser_and_root_order(self) -> None:
        expected = [Path(root) / vendor / browser / "Application" / exe
                    for vendor, browser, exe in (
                        ("Microsoft", "Edge", "msedge.exe"),
                        ("Google", "Chrome", "chrome.exe"),
                        ("BraveSoftware", "Brave-Browser", "brave.exe"),
                    ) for root in ("/mnt/c/Program Files (x86)", "/mnt/c/Program Files")]
        checked = []

        def exists(path: Path) -> bool:
            checked.append(path)
            return path == expected[-1]

        self.assertEqual(find_app_browser("linux", {"WSL_DISTRO_NAME": "Ubuntu"}, exists, Mock()), [str(expected[-1])])
        self.assertEqual(checked, expected)

    def test_macos_order(self) -> None:
        expected = [Path("/Applications") / f"{name}.app" / "Contents" / "MacOS" / name
                    for name in ("Microsoft Edge", "Google Chrome", "Brave Browser", "Chromium")]
        for index, available in enumerate(expected):
            exists = Mock(side_effect=lambda path: path == available)
            self.assertEqual(find_app_browser("darwin", {}, exists, Mock()), [str(available)])
            self.assertEqual([call.args[0] for call in exists.call_args_list], expected[:index + 1])

    def test_wsl_environment_uses_mounted_roots_on_windows_host(self) -> None:
        checked = []

        def exists(path: Path) -> bool:
            checked.append(path)
            return "native-programs" in path.parts

        result = find_app_browser("win32", {
            "WSL_DISTRO_NAME": "test", "ProgramFiles": "native-programs",
        }, exists, Mock(side_effect=AssertionError("Unexpected PATH lookup")))
        self.assertIsNone(result)
        self.assertEqual(len(checked), 6)
        self.assertTrue(all(path.is_relative_to(Path("/mnt/c")) for path in checked))

    def test_linux_order(self) -> None:
        names = ["microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable",
                 "chromium", "chromium-browser", "brave-browser"]
        for index, name in enumerate(names):
            which = Mock(side_effect=lambda candidate: "/bin/browser" if candidate == name else None)
            self.assertEqual(find_app_browser("linux", {}, Mock(), which), ["/bin/browser"])
            self.assertEqual([call.args[0] for call in which.call_args_list], names[:index + 1])

    def test_no_browser(self) -> None:
        for platform, env in (("win32", {"ProgramFiles": "programs"}), ("linux", {}),
                              ("darwin", {}), ("linux", {"WSL_DISTRO_NAME": "Ubuntu"})):
            with self.subTest(platform=platform, env=env):
                self.assertIsNone(find_app_browser(platform, env, lambda path: False, lambda name: None))


class OpenAddressTests(unittest.TestCase):
    def test_app_command_is_detached(self) -> None:
        for platform in ("win32", "linux"):
            with self.subTest(platform=platform), patch("beyin_web.app_window.sys.platform", platform), \
                    patch("beyin_web.app_window.subprocess.DETACHED_PROCESS", 8, create=True), \
                    patch("beyin_web.app_window.find_app_browser", return_value=["browser"]), \
                    patch("beyin_web.app_window.subprocess.Popen") as popen, \
                    patch("beyin_web.app_window._open_default") as default:
                open_address("http://localhost/?t=secret")
                detached = {"creationflags": 8} if platform == "win32" else {"start_new_session": True}
                popen.assert_called_once_with(
                    ["browser", "--app=http://localhost/?t=secret"], stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached,
                )
                default.assert_not_called()

    def test_tab_skips_discovery(self) -> None:
        with patch("beyin_web.app_window.find_app_browser") as find, \
                patch("beyin_web.app_window._open_default") as default:
            open_address("address", False)
            find.assert_not_called()
            default.assert_called_once_with("address")

    def test_missing_browser_uses_default(self) -> None:
        with patch("beyin_web.app_window.find_app_browser", return_value=None), \
                patch("beyin_web.app_window._open_default") as default:
            open_address("address")
            default.assert_called_once_with("address")

    def test_launch_failure_uses_default(self) -> None:
        with patch("beyin_web.app_window.find_app_browser", return_value=["browser"]), \
                patch("beyin_web.app_window.subprocess.Popen", side_effect=OSError), \
                patch("beyin_web.app_window._open_default") as default:
            open_address("address")
            default.assert_called_once_with("address")


class ClosingIdleTests(unittest.TestCase):
    def run_watcher(self, closing_at: float | None, request_after_close: bool = False) -> tuple[SimpleNamespace, float]:
        clock = [10.0 if closing_at is not None else 0.0]
        server = SimpleNamespace(
            activity=MagicMock(), last_request=0.0, last_seen=0.0,
            closing_at=closing_at, shutdown=Mock(),
        )

        def wait(seconds: float) -> None:
            self.assertLessEqual(seconds, 5)
            clock[0] += seconds
            if request_after_close:
                server.last_seen = clock[0]

        server.activity.wait.side_effect = wait
        stopped = Mock()
        stopped.is_set.side_effect = lambda: request_after_close and clock[0] >= 110
        with patch("beyin_web.__main__.time.monotonic", side_effect=lambda: clock[0]):
            _watch_idle(server, 1800, stopped)
        return server, clock[0]

    def test_closing_shuts_down_after_ninety_seconds(self) -> None:
        server, now = self.run_watcher(10.0)
        server.shutdown.assert_called_once_with()
        self.assertEqual(now, 100.0)

    def test_later_request_cancels_closing_shutdown(self) -> None:
        server, now = self.run_watcher(10.0, request_after_close=True)
        server.shutdown.assert_not_called()
        self.assertGreaterEqual(now, 100.0)

    def test_without_closing_preserves_thirty_minute_timeout(self) -> None:
        server, now = self.run_watcher(None)
        server.shutdown.assert_called_once_with()
        self.assertEqual(now, 1800.0)

    def test_elapsed_closing_deadline_breaks_without_waiting(self) -> None:
        server = SimpleNamespace(
            activity=MagicMock(), last_request=0.0, last_seen=0.0,
            closing_at=10.0, shutdown=Mock(),
        )
        stopped = Mock()
        stopped.is_set.return_value = False
        with patch("beyin_web.__main__.time.monotonic", return_value=101.0):
            _watch_idle(server, 1800, stopped)
        server.activity.wait.assert_not_called()
        server.shutdown.assert_called_once_with()
