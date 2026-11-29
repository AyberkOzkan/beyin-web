# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Closing notifications use the usual authenticated control-write path."""

from dataclasses import replace
import http.client
import unittest
from unittest.mock import Mock, patch

from beyin_web.__main__ import serve
from beyin_web.http.security import session_cookie
from tests.api.test_server import ServerCase


class ClosingServerTests(ServerCase):
    token_enabled = True

    def headers(self) -> dict[str, str]:
        return {
            "Cookie": session_cookie(self.server.session, self.server.server_port).split(";", 1)[0],
            "X-Beyin-Web-Key": self.server.api_key,
            "Origin": f"http://127.0.0.1:{self.server.server_port}",
            "Content-Type": "application/json",
            "X-Beyin-Web": "1",
        }

    def close_page(self, headers: dict[str, str], body: str = "{}") -> tuple[int, bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request("POST", "/api/v1/closing", body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read()
        finally:
            connection.close()

    def test_closing_records_time_and_returns_empty_204(self) -> None:
        self.server.last_seen = -1.0
        with patch("beyin_web.http.server.time.monotonic", return_value=123.0):
            self.assertEqual(self.close_page(self.headers()), (204, b""))
        self.assertEqual(self.server.closing_at, 123.0)
        self.assertEqual(self.server.last_seen, -1.0)

    def test_closing_requires_authentication_and_write_headers(self) -> None:
        self.assertEqual(self.close_page({})[0], 401)
        for missing, expected in (("Cookie", 401), ("X-Beyin-Web-Key", 401),
                                  ("Origin", 403), ("Content-Type", 403), ("X-Beyin-Web", 403)):
            with self.subTest(missing=missing):
                headers = self.headers()
                del headers[missing]
                self.assertEqual(self.close_page(headers)[0], expected)
                self.assertIsNone(self.server.closing_at)

    def test_closing_is_available_in_read_only_mode(self) -> None:
        self.server.settings = replace(self.settings, read_only=True)
        self.assertIn(r"/api/v1/closing", self.server.control_patterns)
        self.assertEqual(self.close_page(self.headers()), (204, b""))
        self.assertIsNotNone(self.server.closing_at)

    def test_background_requests_advance_last_seen_without_resetting_idle(self) -> None:
        self.server.last_seen = -1.0
        self.server.last_request = -2.0
        headers = {**self.headers(), "X-Beyin-Web-Background": "1"}
        self.assertEqual(self.request("/api/v1/pulse", headers=headers)[0], 200)
        self.assertGreater(self.server.last_seen, -1.0)
        self.assertEqual(self.server.last_request, -2.0)

    def test_proof_does_not_advance_last_seen(self) -> None:
        self.server.last_seen = -1.0
        self.server.last_request = -2.0
        self.assertEqual(self.request("/api/v1/proof?nonce=" + "a" * 32)[0], 200)
        self.assertEqual(self.server.last_seen, -1.0)
        self.assertEqual(self.server.last_request, -2.0)

    def test_foreground_request_updates_both_activity_times(self) -> None:
        self.server.last_seen = self.server.last_request = -1.0
        self.assertEqual(self.request("/api/v1/pulse", headers=self.headers())[0], 200)
        self.assertGreater(self.server.last_seen, -1.0)
        self.assertGreaterEqual(self.server.last_request, self.server.last_seen)

    def test_closing_rejects_nonempty_body(self) -> None:
        self.assertEqual(self.close_page(self.headers(), '{"unexpected": true}')[0], 400)
        self.assertIsNone(self.server.closing_at)


class ManualServerTests(unittest.TestCase):
    def test_without_idle_exit_closing_does_not_start_a_watcher(self) -> None:
        server = Mock(closing_at=0.0)
        with patch("beyin_web.__main__.threading.Thread") as watcher, \
                patch("beyin_web.__main__.running_state.remove_running"):
            serve(server, None)
        watcher.assert_not_called()
        server.serve_forever.assert_called_once_with()
        server.shutdown.assert_not_called()
