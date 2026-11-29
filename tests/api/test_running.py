# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import http.client
import json
import os
import secrets
import select
import socket
import tempfile
import threading
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from beyin_web.__main__ import find_running, serve
from beyin_web.config import load_settings
from beyin_web.http.security import running_proof
from beyin_web.http.server import BeyinHTTPServer
from beyin_web.running import find_running as find_running_port
from beyin_web.running import read_running, remove_running, write_running
from beyin_web.runtime.beyin_cli import BeyinRuntime
from beyin_web.vault.scan import MarkdownSource
from tests.support import make_vault
from upstream import beyin_v3_web as launcher


class RunningTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.vault = make_vault(self.root)
        self.config = self.root / "config"
        self.threads: dict[int, threading.Thread] = {}
        self.settings = load_settings(self.vault, self.config, port=0)

    def start(self, *, token_enabled: bool = True, read_only: bool = False) -> BeyinHTTPServer:
        server = BeyinHTTPServer(replace(self.settings, token_enabled=token_enabled, read_only=read_only),
                                 MarkdownSource(self.vault), BeyinRuntime(self.vault, enabled=False))
        write_running(server)
        thread = threading.Thread(target=serve, args=(server, None))
        thread.start()
        self.threads[server.server_port] = thread

        def stop() -> None:
            if thread.is_alive():
                server.shutdown()
            thread.join(timeout=5)
            server.server_close()

        self.addCleanup(stop)
        return server

    def lock(self, port_number: int, **changes: object) -> Path:
        directory = self.config / "running"
        directory.mkdir(exist_ok=True)
        path = directory / f"{port_number}.json"
        path.write_text(json.dumps({"schema": 1, "port": port_number, "pid": os.getpid(),
                                    "vault": str(self.vault.resolve()), "session": "temporary_session",
                                    **changes}), encoding="utf-8")
        return path

    def both(self, expected: int | None) -> None:
        self.assertEqual(find_running(self.settings), expected)
        self.assertEqual(launcher.find_running(self.vault, self.config), expected)

    def test_no_connection_to_a_listener_without_a_lock_even_in_port_range(self) -> None:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            self.settings = replace(self.settings, port=listener.getsockname()[1])
            self.both(None)
            self.assertEqual(select.select([listener], [], [], 0)[0], [])

    def test_live_server_and_no_token_server_are_found_even_with_port_zero(self) -> None:
        for enabled in (True, False):
            server = self.start(token_enabled=enabled)
            port = server.server_port
            path = self.config / "running" / f"{port}.json"
            value = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(value, {"schema": 1, "port": port, "pid": os.getpid(),
                                     "vault": str(self.vault.resolve()), "read_only": False,
                                     "session": server.session if enabled else ""})
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.both(port)
            server.shutdown()
            self.threads[port].join(timeout=5)
            self.assertFalse(self.threads[port].is_alive())
            self.assertFalse(path.exists())

    def test_other_vault_is_rejected_without_connecting(self) -> None:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            path = self.lock(listener.getsockname()[1], vault=str(self.root / "other"))
            self.both(None)
            self.assertEqual(select.select([listener], [], [], 0)[0], [])
            self.assertTrue(path.exists())

    def test_stale_lock_is_left_in_place(self) -> None:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        path = self.lock(port)
        before = path.read_bytes()
        self.both(None)
        self.assertEqual(path.read_bytes(), before)

    def test_fake_server_is_rejected_and_probes_never_send_secrets(self) -> None:
        received: list[tuple[str, dict[str, str]]] = []

        class FakeHandler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                received.append((self.path, dict(self.headers.items())))
                body = json.dumps({"proof": secrets.token_hex(32)}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:
                pass

        with HTTPServer(("127.0.0.1", 0), FakeHandler) as fake:
            path = self.lock(fake.server_port)
            session = json.loads(path.read_text(encoding="utf-8"))["session"]
            thread = threading.Thread(target=fake.serve_forever, daemon=True)
            thread.start()
            try:
                self.both(None)
            finally:
                fake.shutdown()
                thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(len(received), 2)
            nonces = []
            for target, headers in received:
                self.assertNotIn("cookie", {name.lower() for name in headers})
                self.assertNotIn(session, target + str(headers))
                self.assertNotIn(self.settings.token, target + str(headers))
                self.assertFalse(any(name.lower().startswith("x-beyin-web") for name in headers))
                url = urlsplit(target)
                self.assertEqual(url.path, "/api/v1/proof")
                query = parse_qs(url.query, keep_blank_values=True)
                self.assertEqual(set(query), {"nonce"})
                self.assertEqual(len(query["nonce"]), 1)
                self.assertRegex(query["nonce"][0], r"^[0-9a-f]{32}$")
                nonces.append(query["nonce"][0])
            self.assertNotEqual(nonces[0], nonces[1])
            self.assertTrue(path.exists())

    def test_wrong_session_is_not_reused_or_deleted(self) -> None:
        server = self.start()
        path = self.config / "running" / f"{server.server_port}.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        value["session"] = "other_session"
        path.write_text(json.dumps(value), encoding="utf-8")
        self.both(None)
        server.shutdown()
        self.threads[server.server_port].join(timeout=5)
        self.assertFalse(self.threads[server.server_port].is_alive())
        self.assertTrue(path.exists())
        remove_running(server)
        self.assertTrue(path.exists())

    def test_invalid_proofs_are_ignored_and_response_reads_are_bounded(self) -> None:
        self.lock(12345)
        for payload in ({"proof": "ü"}, {"proof": 42}, {"proof": None}, {}, [], None):
            with self.subTest(payload=payload), patch("beyin_web.running.http.client.HTTPConnection") as connect:
                response = connect.return_value.getresponse.return_value
                response.status = 200
                response.read.return_value = json.dumps(payload).encode("utf-8")
                self.assertIsNone(find_running_port(self.vault, self.config))
                response.read.assert_called_once_with(4096)
                connect.return_value.close.assert_called_once_with()

    def test_read_only_lock_must_match_the_server_proof(self) -> None:
        for enabled in (True, False):
            for read_only in (True, False):
                with self.subTest(token_enabled=enabled, read_only=read_only):
                    server = self.start(token_enabled=enabled, read_only=read_only)
                    path = self.config / "running" / f"{server.server_port}.json"
                    value = json.loads(path.read_text(encoding="utf-8"))
                    self.assertEqual(find_running_port(self.vault, self.config, read_only), server.server_port)
                    value["read_only"] = not read_only
                    path.write_text(json.dumps(value), encoding="utf-8")
                    self.assertIsNone(find_running_port(self.vault, self.config, not read_only))
                    self.assertEqual(json.loads(path.read_text(encoding="utf-8")), value)
                    server.shutdown()
                    self.threads[server.server_port].join(timeout=5)
                    path.unlink(missing_ok=True)

    def test_public_proof_validates_nonce_and_does_not_count_as_activity(self) -> None:
        for enabled in (True, False):
            for read_only in (True, False):
                with self.subTest(token_enabled=enabled, read_only=read_only):
                    server = self.start(token_enabled=enabled, read_only=read_only)
                    nonce = "0123456789abcdef" * 2
                    queries = ("", "?nonce=", "?nonce=xyz", f"?nonce={nonce}&nonce={nonce}",
                               f"?nonce={nonce.upper()}", f"?nonce={nonce}0", f"?nonce={nonce[:-1]}",
                               f"?nonce={nonce}")
                    with patch.object(server, "note_request") as note_request:
                        for query in queries:
                            connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                            try:
                                connection.request("GET", "/api/v1/proof" + query)
                                response = connection.getresponse()
                                body = json.loads(response.read())
                                if query == f"?nonce={nonce}":
                                    self.assertEqual(response.status, 200)
                                    self.assertEqual(body, {"proof": running_proof(
                                        server.session if enabled else "", nonce,
                                        str(self.vault.resolve()), read_only,
                                    )})
                                else:
                                    self.assertEqual(response.status, 400)
                            finally:
                                connection.close()
                        note_request.assert_not_called()
                    server.shutdown()
                    self.threads[server.server_port].join(timeout=5)

    def test_invalid_locks_are_never_probed(self) -> None:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            invalid = ({"schema": True}, {"schema": 2}, {"port": True}, {"port": str(port)},
                       {"port": 0}, {"pid": False}, {"pid": -1}, {"vault": 42}, {"vault": "relative"},
                       {"session": None}, {"session": "injected\r\nHeader: value"}, {"port": port % 65535 + 1})
            for changes in invalid:
                with self.subTest(changes=changes):
                    path = self.lock(port, **changes)
                    self.assertIsNone(read_running(path))
                    self.assertIsNone(launcher.read_running(path))
                    self.both(None)
            for text in ("{", "[]", "null", "{}", "\ufeff\xff"):
                path.write_text(text, encoding="utf-8")
                self.both(None)
            path.write_bytes(b"\xff\xfe")
            self.both(None)
            path.unlink()
            path.mkdir()
            self.both(None)
            path.rmdir()
            self.assertEqual(select.select([listener], [], [], 0)[0], [])

    def test_unreadable_lock_is_ignored(self) -> None:
        path = self.lock(12345)
        with patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertIsNone(read_running(path))
            self.assertIsNone(launcher.read_running(path))
            self.both(None)
        self.assertTrue(path.exists())

    def test_symlink_lock_is_ignored(self) -> None:
        path = self.lock(12345)
        target = path.with_suffix(".txt")
        path.rename(target)
        try:
            path.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links unavailable")
        self.both(None)
        self.assertIsNone(read_running(path))
        self.assertIsNone(launcher.read_running(path))

    def test_lock_failures_do_not_stop_the_server_or_leave_temporary_files(self) -> None:
        server = self.start()
        path = self.config / "running" / f"{server.server_port}.json"
        before = path.read_bytes()
        with patch("beyin_web.running.os.replace", side_effect=OSError):
            write_running(server)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(path.parent.glob("*.tmp")), [])
        with patch.object(Path, "unlink", side_effect=OSError):
            remove_running(server)
        self.both(server.server_port)


if __name__ == "__main__":
    unittest.main()
