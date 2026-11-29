# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

from tests.api.test_server import ServerCase


class OfflineAssetTests(ServerCase):
    token_enabled = True

    def test_worker_requires_session_and_has_javascript_type(self) -> None:
        self.assertEqual(self.request("/sw.js")[0], 401)
        cookie = {"Cookie": f"bw_session_{self.server.server_port}={self.server.session}"}
        status, headers, body = self.request("/sw.js", headers=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/javascript; charset=utf-8")
        self.assertEqual(body, (self.static_dir / "sw.js").read_bytes())
        self.assertIn("worker-src 'self'", headers["Content-Security-Policy"])
        for path in ("/sw.js/..", "/other.js"):
            with self.subTest(path=path):
                self.assertNotEqual(self.request(path, headers=cookie)[2], body)

    def test_offline_document_requires_session(self) -> None:
        self.assertEqual(self.request("/static/offline.html")[0], 401)
        cookie = {"Cookie": f"bw_session_{self.server.server_port}={self.server.session}"}
        status, headers, body = self.request("/static/offline.html", headers=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(body, (self.static_dir / "offline.html").read_bytes())
