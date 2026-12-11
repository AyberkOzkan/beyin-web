# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import contextlib
import errno
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections.abc import Mapping
from pathlib import Path
from tests.support import REPO_ROOT
from typing import cast
from unittest.mock import Mock, patch

from beyin_web import __version__
from beyin_web.__main__ import bind_server, main, open_address, parse_args, serve
from beyin_web.config import Settings
from beyin_web.http.security import SECURITY_HEADERS
from beyin_web.http.server import BeyinHTTPServer, RequestHandler, create_server
from beyin_web.runtime.beyin_cli import BeyinRuntime
from beyin_web.vault.scan import MarkdownSource
from tests.support import FIXTURES, make_vault


ROOT = REPO_ROOT


class ServerCase(unittest.TestCase):
    token_enabled = False

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.vault = make_vault(self.root)
        self.static_dir = self.root / "static"
        shutil.copytree(ROOT / "beyin_web" / "static", self.static_dir)
        self.settings = Settings(
            vault=self.vault, port=0, token_enabled=self.token_enabled,
            token="test_session_secret", static_dir=self.static_dir,
        )
        self.source = MarkdownSource(self.vault, min_interval=0)
        self.runtime = BeyinRuntime(self.vault)
        self.server = cast(BeyinHTTPServer, create_server(self.settings, self.source, self.runtime))
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self) -> None:
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()

    def request(
        self, path: str, method: str = "GET", headers: Mapping[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            connection.request(method, path, headers=dict(headers or {}))
            response = connection.getresponse()
            response_headers = dict(response.getheaders())
            body = response.read()
            for name, value in SECURITY_HEADERS.items():
                self.assertEqual(response_headers.get(name), value)
            self.assertNotIn("Access-Control-Allow-Origin", response_headers)
            self.assertEqual(response_headers.get("Cache-Control"), "no-store")
            return response.status, response_headers, body
        finally:
            connection.close()


class FaviconTests(ServerCase):
    token_enabled = True

    def test_public_favicon_get_head_and_exact_path(self) -> None:
        expected = (ROOT / "beyin_web" / "assets" / "app-icon.png").read_bytes()
        status, headers, body = self.request("/favicon.png")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "image/png")
        self.assertEqual(body, expected)
        status, headers, body = self.request("/favicon.png", "HEAD")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Length"], str(len(expected)))
        self.assertEqual(headers["Content-Type"], "image/png")
        self.assertEqual(body, b"")
        for path in ("/favicon.png/..", "/favicon.png/../assets/app-icon.png", "/favicon.png-extra"):
            with self.subTest(path=path):
                self.assertNotEqual(self.request(path)[2], expected)

    def test_both_html_pages_reference_the_public_favicon(self) -> None:
        for name in ("index.html", "login.html"):
            with self.subTest(name=name):
                html = (self.static_dir / name).read_text(encoding="utf-8")
                self.assertIn('href="/favicon.png"', html)
                self.assertNotIn("data:,", html)


class ListenBacklogTests(unittest.TestCase):
    def test_a_burst_of_connections_waits_instead_of_being_refused(self) -> None:
        # A page load opens many connections at once; while the server is busy they wait in the
        # listen queue. Python's default queue of 5 made Windows refuse the rest, and the page came
        # up without some of its scripts and styles (measured 2026-11-29). Nothing accepts here, so
        # every connection has to fit in the queue.
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        vault = make_vault(Path(temporary.name))
        server = create_server(Settings(vault=vault, port=0, token_enabled=False),
                               MarkdownSource(vault), BeyinRuntime(vault))
        self.addCleanup(server.server_close)
        sockets: list[socket.socket] = []
        self.addCleanup(lambda: [item.close() for item in sockets])
        refused = 0
        for _ in range(40):
            item = socket.socket()
            item.settimeout(2)
            sockets.append(item)
            try:
                item.connect(("127.0.0.1", server.server_address[1]))
            except OSError:
                refused += 1
                break  # Windows retries a refused connection for seconds; one is enough to fail.
        self.assertEqual(refused, 0)


class RestoredVaultTests(unittest.TestCase):
    def test_main_disables_restored_vault_without_running_beyin(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            vault = make_vault(root)
            (vault / ".beyin-web-restored").write_text("Restored\n", encoding="utf-8")
            called = vault / "executed"
            (vault / "beyin.py").write_text(
                'from pathlib import Path\nPath(__file__).with_name("executed").write_text("called", encoding="utf-8")\n',
                encoding="utf-8",
            )
            with patch("beyin_web.__main__.config_directory", return_value=root / "config"), \
                    patch("beyin_web.__main__.find_running", return_value=None), \
                    patch("beyin_web.__main__.notify"), \
                    patch("beyin_web.__main__.bind_server", side_effect=OSError("stop before serving")) as bind:
                self.assertEqual(main(["--vault", str(vault), "--no-token"]), 2)
            bind.assert_called_once()
            settings, _, runtime = bind.call_args.args
            self.assertIs(settings.beyin_enabled, False)
            self.assertEqual(settings.beyin_disabled_reason, "restored")
            self.assertFalse(runtime.available)
            self.assertFalse(called.exists())


class ServerTests(ServerCase):
    def test_request_timeout_is_bounded(self) -> None:
        self.assertGreater(RequestHandler.timeout, 0)
        self.assertLess(RequestHandler.timeout, 60)

    def test_read_body_restores_request_timeout(self) -> None:
        handler = RequestHandler.__new__(RequestHandler)
        with socket.socket() as connection:
            handler.connection = connection
            for failing in (False, True):
                with self.subTest(failing=failing):
                    connection.settimeout(None)
                    handler.rfile = Mock(read=Mock(side_effect=TimeoutError)) if failing else io.BytesIO(b"body")
                    self.assertEqual(handler._read_body(4), b"" if failing else b"body")
                    self.assertEqual(connection.gettimeout(), handler.timeout)

    def test_connection_limit_rejects_overflow_and_recovers(self) -> None:
        self.assertEqual(self.server.MAX_CONNECTIONS, 32)
        original = self.server.process_request_thread
        condition = threading.Condition()
        started = 0
        finished = 0

        def serve(request: socket.socket, address: tuple[str, int]) -> None:
            nonlocal started, finished
            with condition:
                started += 1
                condition.notify_all()
            try:
                original(request, address)
            finally:
                with condition:
                    finished += 1
                    condition.notify_all()

        connections: list[socket.socket] = []
        with patch.object(RequestHandler, "timeout", 1), \
                patch.object(self.server, "process_request_thread", side_effect=serve):
            try:
                for index in range(32):
                    connections.append(socket.create_connection(self.server.server_address, timeout=1))
                    with condition:
                        self.assertTrue(condition.wait_for(lambda: started == index + 1, timeout=0.5))
                with socket.create_connection(self.server.server_address, timeout=1) as overflow:
                    overflow.settimeout(0.3)
                    try:
                        overflow.sendall(b"GET /api/v1/pulse HTTP/1.0\r\n\r\n")
                        response = overflow.recv(1024)
                    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, socket.timeout):
                        response = b""
                    self.assertEqual(response, b"")
                with condition:
                    self.assertEqual(started, 32)
            finally:
                for connection in connections:
                    connection.close()
            with condition:
                self.assertTrue(condition.wait_for(lambda: finished == 32, timeout=1.5))
            begin = time.monotonic()
            connection = http.client.HTTPConnection(*self.server.server_address, timeout=2)
            try:
                connection.request("GET", "/api/v1/pulse")
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                response.read()
            finally:
                connection.close()
            self.assertLess(time.monotonic() - begin, 2)

    def test_connection_timeouts_are_silent(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            try:
                raise TimeoutError
            except TimeoutError:
                self.server.handle_error(None, None)
        self.assertEqual(output.getvalue(), "")

    def test_loopback_binding_and_no_token(self) -> None:
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertGreater(self.server.server_port, 0)
        status, _, body = self.request("/api/v1/pulse")
        self.assertEqual(status, 200)
        self.assertIn("generation", json.loads(body))

    def test_pulse_and_conditional_requests(self) -> None:
        status, headers, body = self.request("/api/v1/pulse")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        snapshot = self.source.snapshot()
        self.assertEqual(set(payload), {"generation", "scanned_at", "records", "hidden_private", "beyin", "vault_name", "drawings", "obsidian_uri", "language", "backup_view", "read_only", "first_run", "app_version", "memory_over_limit"})
        self.assertEqual(payload["memory_over_limit"], [])
        self.assertEqual(payload["app_version"], __version__)
        self.assertEqual(payload["vault_name"], self.vault.name)
        self.assertEqual(payload["drawings"], self.server.drawings)
        self.assertEqual(payload["generation"], snapshot.generation)
        self.assertEqual(payload["records"], len(snapshot.records))
        self.assertEqual(payload["hidden_private"], snapshot.hidden_private)
        self.assertEqual(payload["beyin"], {"available": False, "stamp": None, "version": None, "up_to_date": None})
        self.assertNotIn("Gizli", body.decode("utf-8"))
        for validator in (headers["ETag"], f'W/{headers["ETag"]}', f'"other", {headers["ETag"]}', "*"):
            with self.subTest(validator=validator):
                status, second_headers, body = self.request("/api/v1/pulse", headers={"If-None-Match": validator})
                self.assertEqual(status, 304)
                self.assertEqual(body, b"")
                self.assertEqual(second_headers["ETag"], headers["ETag"])
        note = self.vault / "notes" / "added.md"
        note.write_text("# Added\n", encoding="utf-8")
        status, changed_headers, body = self.request("/api/v1/pulse", headers={"If-None-Match": headers["ETag"]})
        self.assertEqual(status, 200)
        self.assertNotEqual(changed_headers["ETag"], headers["ETag"])
        self.assertEqual(json.loads(body)["records"], payload["records"] + 1)

    def test_pulse_reuses_doctor_cache(self) -> None:
        log = self.root / "cli.jsonl"
        self.server.runtime = BeyinRuntime(self.vault, script=FIXTURES / "fake_beyin.py")
        with patch.dict(os.environ, {"FAKE_BEYIN_LOG": str(log), "FAKE_BEYIN_MODE": "ok"}):
            self.server.runtime.doctor()
            for _ in range(2):
                status, _, body = self.request("/api/v1/pulse")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["beyin"], {
                    "available": True, "stamp": None, "version": "0.1.0", "up_to_date": True,
                })
        self.assertEqual(log.read_text(encoding="utf-8").splitlines(), ['["doctor"]'])

    def test_drawings_are_discovered_once_at_startup(self) -> None:
        shipped = dict(self.server.drawings)
        self.assertEqual(sorted(shipped), ["card-window", "heading-mountains", "hero-palace", "margin-doodle", "sidebar-tree"])
        images = self.static_dir / "img"
        shutil.rmtree(images)
        images.mkdir()
        for name in ("hero-palace.png", "hero-palace.svg", "hero-palace-02.svg", "hero-palace-by-the-lake.webp",
                     "sidebar-tree.svg", "heading-mountains.webp", "card-window.jpg", "unknown.png", "hero-palace-.svg",
                     "hero-palace_03.svg", "hero-palaces.svg", "hero-palace-02.svg.bak", "card-window.txt"):
            (images / name).write_bytes(b"image")
        (images / "card-window.png").mkdir()
        legacy_names = ("hero-" + "saray", "yan-" + "agac", "baslik-" + "daglar", "kart-" + "cam")
        for name in legacy_names:
            (images / (name + ".png")).write_bytes(b"legacy")
        self.assertEqual(json.loads(self.request("/api/v1/pulse")[2])["drawings"], shipped)
        self.stop_server()
        self.server = create_server(self.settings, self.source, self.runtime)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        self.thread.start()
        expected = {"hero-palace": ["/static/img/hero-palace-02.svg", "/static/img/hero-palace-by-the-lake.webp",
                                    "/static/img/hero-palace.png", "/static/img/hero-palace.svg"],
                    "sidebar-tree": ["/static/img/sidebar-tree.svg"], "heading-mountains": ["/static/img/heading-mountains.webp"]}
        self.assertEqual(json.loads(self.request("/api/v1/pulse")[2])["drawings"], expected)
        (images / "card-window.svg").write_bytes(b"image")
        self.assertEqual(json.loads(self.request("/api/v1/pulse")[2])["drawings"], expected)

    def test_disabled_runtime_pulse_never_calls_cli(self) -> None:
        shutil.copyfile(FIXTURES / "fake_beyin.py", self.vault / "beyin.py")
        self.server.runtime = BeyinRuntime(self.vault, enabled=False)
        with patch("beyin_web.runtime.beyin_cli.subprocess.run") as run:
            payload = json.loads(self.request("/api/v1/pulse")[2])
        self.assertFalse(payload["beyin"]["available"])
        run.assert_not_called()

    def test_pulse_with_unreachable_beyin(self) -> None:
        self.server.runtime = BeyinRuntime(self.vault, script=FIXTURES / "fake_beyin.py")
        with patch.dict(os.environ, {"FAKE_BEYIN_MODE": "badjson"}):
            status, _, body = self.request("/api/v1/pulse")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["beyin"], {"available": True, "stamp": None, "version": None, "up_to_date": None})

    def test_index_fallback_and_unknown_api(self) -> None:
        for path in ("/", "/unknown/page?query=secret", "/apiary"):
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
                self.assertEqual(body, (self.static_dir / "index.html").read_bytes())
        for path in ("/api/v1/missing", "/api/v2/pulse", "/api/"):
            with self.subTest(path=path):
                status, headers, body = self.request(path)
                self.assertEqual(status, 404)
                self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
                self.assertEqual(json.loads(body)["error"]["code"], "not_found")

    def test_head_has_headers_and_no_body(self) -> None:
        for path in ("/", "/static/index.html", "/api/v1/pulse", "/api/v1/missing"):
            with self.subTest(path=path):
                get_status, get_headers, get_body = self.request(path)
                head_status, head_headers, body = self.request(path, "HEAD")
                self.assertEqual(head_status, get_status)
                self.assertEqual(body, b"")
                self.assertEqual(head_headers["Content-Length"], str(len(get_body)))
                self.assertEqual(head_headers["Content-Type"], get_headers["Content-Type"])
        _, headers, _ = self.request("/api/v1/pulse")
        status, _, body = self.request("/api/v1/pulse", "HEAD", {"If-None-Match": headers["ETag"]})
        self.assertEqual((status, body), (304, b""))

    def test_unsupported_methods(self) -> None:
        for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE", "CONNECT", "CUSTOM"):
            with self.subTest(method=method):
                status, headers, body = self.request("/api/v1/pulse", method)
                self.assertEqual(status, 405)
                self.assertEqual(headers["Allow"], "GET, HEAD")
                self.assertEqual(json.loads(body)["error"]["code"], "method_not_allowed")

    def test_static_content_types_and_disallowed_extensions(self) -> None:
        content_types = {
            "html": "text/html; charset=utf-8", "css": "text/css; charset=utf-8",
            "js": "text/javascript; charset=utf-8", "json": "application/json; charset=utf-8",
            "svg": "image/svg+xml", "png": "image/png", "webp": "image/webp", "woff2": "font/woff2",
        }
        for extension, content_type in content_types.items():
            with self.subTest(extension=extension):
                asset = self.static_dir / f"asset.{extension}"
                asset.write_bytes(b"static-content")
                status, headers, body = self.request(f"/static/asset.{extension}")
                self.assertEqual((status, body), (200, b"static-content"))
                self.assertEqual(headers["Content-Type"], content_type)
        for name in ("secret.md", "unknown.txt", "extensionless"):
            (self.static_dir / name).write_text("secret-content", encoding="utf-8")
            status, _, body = self.request(f"/static/{name}")
            self.assertEqual(status, 404)
            self.assertNotIn(b"secret-content", body)
        self.assertEqual(self.request("/static/missing.js")[0], 404)

    def test_static_traversal(self) -> None:
        (self.root / "outside.html").write_text("outside-secret", encoding="utf-8")
        paths = (
            "/static/../../pyproject.toml", "/static/%2e%2e/%2e%2e/pyproject.toml",
            "/static/%2E%2E%2foutside.html", "/static/../outside.html",
            "/static/..%5coutside.html", "/static/%252e%252e/outside.html",
            "/static/%2foutside.html", "/static/%00.html",
        )
        for path in paths:
            with self.subTest(path=path):
                status, _, body = self.request(path)
                self.assertEqual(status, 404)
                self.assertNotIn(b"outside-secret", body)

    def test_static_symlink_escape(self) -> None:
        outside = self.root / "outside.html"
        outside.write_text("outside-secret", encoding="utf-8")
        try:
            (self.static_dir / "escape.html").symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("Symbolic links are unavailable on this platform")
        self.assertEqual(self.request("/static/escape.html")[0], 404)
        (self.static_dir / "hidden.md").symlink_to(self.static_dir / "index.html")
        self.assertEqual(self.request("/static/hidden.md")[0], 404)

    def test_invalid_url_encoding_is_bad_request(self) -> None:
        status, _, body = self.request("/static/%ff.html")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["error"]["code"], "bad_request")

    def test_register_dispatch_and_exception_redaction(self) -> None:
        def registered(request: RequestHandler, match: re.Match[str]) -> Mapping[str, object]:
            return {"generation": request.application.source.snapshot().generation, "value": match["value"]}

        def failing(request: RequestHandler, match: re.Match[str]) -> Mapping[str, object]:
            raise RuntimeError(f"{self.vault}: sensitive-query-token")

        self.server.register(r"/api/v1/items/(?P<value>[^/]+)", registered)
        self.server.register(r"/api/v1/failing", failing)
        status, _, body = self.request("/api/v1/items/example")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["value"], "example")
        self.assertEqual(self.request("/api/v1/items/example/extra")[0], 404)
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            status, _, body = self.request("/api/v1/failing?t=sensitive-query-token")
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(body)["error"]["code"], "internal_error")
        for secret in (str(self.vault), "sensitive-query-token", "/api/v1/failing", "Traceback"):
            self.assertNotIn(secret, body.decode("utf-8") + output.getvalue())

    def test_successful_requests_are_silent(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stderr(output):
            self.request("/?t=secret-query")
            self.request("/api/v1/pulse")
        self.assertEqual(output.getvalue(), "")


class LaunchTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.vault = make_vault(self.root)

    def test_startup_avoids_dns_lookups(self) -> None:
        with patch("socket.getfqdn", side_effect=AssertionError("unexpected DNS lookup")):
            server = create_server(
                Settings(self.vault, port=0, token_enabled=False),
                MarkdownSource(self.vault), BeyinRuntime(self.vault),
            )
        self.addCleanup(server.server_close)
        self.assertEqual(server.server_name, "127.0.0.1")

    def test_port_retry_limit_and_non_address_errors(self) -> None:
        settings = Settings(self.vault, port=7373, token_enabled=False)
        source = MarkdownSource(self.vault)
        runtime = BeyinRuntime(self.vault)
        expected = Mock()
        with patch("beyin_web.__main__.create_server", side_effect=[OSError(errno.EADDRINUSE, "busy"), expected]) as factory:
            self.assertIs(bind_server(settings, source, runtime), expected)
            self.assertEqual([call.args[0].port for call in factory.call_args_list], [7373, 7374])
        with patch("beyin_web.__main__.create_server", side_effect=OSError(errno.EADDRINUSE, "busy")) as factory:
            with self.assertRaises(OSError):
                bind_server(settings, source, runtime)
            self.assertEqual(factory.call_count, 21)
            self.assertEqual(factory.call_args.args[0].port, 7393)
        with patch("beyin_web.__main__.create_server", side_effect=OSError(errno.EACCES, "denied")) as factory:
            with self.assertRaises(OSError):
                bind_server(settings, source, runtime)
            self.assertEqual(factory.call_count, 1)

    def test_occupied_port_is_skipped(self) -> None:
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            port = occupied.getsockname()[1]
            server = bind_server(
                Settings(self.vault, port=port, token_enabled=False),
                MarkdownSource(self.vault), BeyinRuntime(self.vault),
            )
            self.addCleanup(server.server_close)
            self.assertGreater(server.server_port, port)
            self.assertLessEqual(server.server_port, port + 20)

    def test_browser_opening(self) -> None:
        # The default browser path only: with an app window allowed, the real Edge or Chrome on this machine
        # (WSL sees Windows' Edge; CI runners have Chrome) would be found and started. tests/install/test_app_window.py
        # covers that path with its lookups replaced.
        address = "http://127.0.0.1:7373/?t=secret"
        with patch.dict(os.environ, {}, clear=True), patch("beyin_web.__main__.webbrowser.open") as browser:
            open_address(address, app_window=False)
            browser.assert_called_once_with(address)
        found = {"wslview": {"wslview": "/usr/bin/wslview", "rundll32.exe": "/mnt/c/WINDOWS/system32/rundll32.exe"},
                 "rundll32": {"rundll32.exe": "/mnt/c/WINDOWS/system32/rundll32.exe"}, "nothing": {}}
        expected = {"wslview": ["/usr/bin/wslview", address],
                    "rundll32": ["/mnt/c/WINDOWS/system32/rundll32.exe", "url.dll,FileProtocolHandler", address],
                    "nothing": ["/mnt/c/Windows/System32/rundll32.exe", "url.dll,FileProtocolHandler", address]}
        for case, programs in found.items():
            with (
                self.subTest(case=case),
                patch.dict(os.environ, {"WSL_DISTRO_NAME": "test"}),
                patch("beyin_web.__main__.shutil.which", side_effect=programs.get),
                patch("beyin_web.__main__.subprocess.Popen") as process,
            ):
                open_address(address, app_window=False)
                # explorer.exe is never used: it opens the Documents folder for an address that carries a token.
                self.assertEqual(process.call_args.args[0], expected[case])

    def test_main_config_and_companion_setup(self) -> None:
        config_dir = self.root / "config"
        config_dir.mkdir()
        (config_dir / "config.json").write_text(json.dumps({"vault": str(self.vault), "port": 7474}), encoding="utf-8")
        runtime = Mock(available=True)
        runtime.doctor.return_value = {"companion_hygiene": {"directory": "custom-companion"}}
        server = Mock(server_address=("127.0.0.1", 7474))
        for arguments, expected_port in (([], 7474), (["--port", "0"], 0)):
            with (
                self.subTest(arguments=arguments),
                patch("beyin_web.__main__.config_directory", return_value=config_dir),
                patch.dict(os.environ, {}, clear=True),
                patch("beyin_web.__main__.BeyinRuntime", return_value=runtime),
                patch("beyin_web.__main__.MarkdownSource") as source,
                patch("beyin_web.__main__.running_state.write_running"),
                patch("beyin_web.__main__.bind_server", return_value=server) as bind,
                patch("beyin_web.__main__.serve") as serving,
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(main(arguments), 0)
                source.assert_called_once_with(self.vault.resolve(), companion_dir="custom-companion")
                self.assertEqual(bind.call_args.args[0].port, expected_port)
                self.assertIn("/?t=", output.getvalue())
                serving.assert_called_once_with(server, None)

    def test_no_beyin_and_config_false_force_plain_mode(self) -> None:
        config_dir = self.root / "config"
        config_dir.mkdir()
        shutil.copyfile(FIXTURES / "fake_beyin.py", self.vault / "beyin.py")
        for arguments, configured in ((["--no-beyin"], True), ([], False), (["--no-beyin"], False)):
            (config_dir / "config.json").write_text(json.dumps({"beyin": configured}), encoding="utf-8")
            with (
                self.subTest(arguments=arguments, configured=configured),
                patch("beyin_web.__main__.config_directory", return_value=config_dir),
                patch("beyin_web.runtime.beyin_cli.subprocess.run") as run,
                patch("beyin_web.__main__.running_state.write_running"),
                patch("beyin_web.__main__.bind_server", return_value=Mock(server_address=("127.0.0.1", 7474))) as bind,
                patch("beyin_web.__main__.serve"),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(["--vault", str(self.vault), "--no-token", *arguments]), 0)
                self.assertFalse(bind.call_args.args[2].available)
                self.assertFalse(bind.call_args.args[0].beyin_enabled)
                run.assert_not_called()

    def test_lock_exists_before_the_browser_opens_and_is_removed_after_serving(self) -> None:
        from beyin_web.config import load_settings
        from beyin_web.running import read_running

        directory = self.root / "config"
        settings = load_settings(self.vault, directory, port=0)
        server = create_server(settings, MarkdownSource(self.vault), BeyinRuntime(self.vault, enabled=False))
        self.addCleanup(server.server_close)
        path = directory / "running" / f"{server.server_port}.json"

        def opened(address: str, app_window: bool) -> None:
            self.assertIs(app_window, True)
            self.assertEqual(read_running(path)["session"], server.session)
            self.assertIn(f":{server.server_port}/?t={settings.token}", address)
            self.assertNotIn(server.session, address)

        with (patch("beyin_web.__main__.config_directory", return_value=directory),
              patch("beyin_web.__main__.bind_server", return_value=server),
              patch.object(server, "serve_forever", side_effect=KeyboardInterrupt),
              patch("beyin_web.__main__.open_address", side_effect=opened) as browser,
              contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO())):
            self.assertEqual(main(["--vault", str(self.vault), "--port", "0", "--no-beyin", "--open"]), 0)
        browser.assert_called_once()
        self.assertFalse(path.exists())

    def test_clean_ctrl_c_and_no_idle_thread_by_default(self) -> None:
        server = Mock()
        server.serve_forever.side_effect = KeyboardInterrupt
        with patch("beyin_web.__main__.threading.Thread") as thread, \
                patch("beyin_web.__main__.running_state.remove_running"):
            serve(server, None)
        server.server_close.assert_called_once()
        thread.assert_not_called()

    def test_idle_shutdown_and_request_reset(self) -> None:
        server = cast(BeyinHTTPServer, create_server(
            Settings(self.vault, port=0, token_enabled=False, config_dir=self.root / "config"),
            MarkdownSource(self.vault), BeyinRuntime(self.vault),
        ))
        # A short test deadline exercises the same minutes-to-seconds conversion.
        runner = threading.Thread(target=serve, args=(server, 0.01))
        runner.start()
        try:
            for _ in range(3):
                time.sleep(0.25)
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    connection.request("GET", "/")
                    self.assertEqual(connection.getresponse().status, 200)
                finally:
                    connection.close()
                self.assertTrue(runner.is_alive())
            runner.join(timeout=5)
            self.assertFalse(runner.is_alive())
        finally:
            if runner.is_alive():
                server.shutdown()
                runner.join(timeout=5)
            server.server_close()

    def test_background_requests_do_not_postpone_idle_shutdown(self) -> None:
        server = cast(BeyinHTTPServer, create_server(
            Settings(self.vault, port=0, token_enabled=False, config_dir=self.root / "config"),
            MarkdownSource(self.vault), BeyinRuntime(self.vault),
        ))
        runner = threading.Thread(target=serve, args=(server, 0.01))
        started = time.monotonic()
        runner.start()
        try:
            # An open tab nobody touches keeps polling; the server still closes after its 0.6 s.
            while runner.is_alive() and time.monotonic() - started < 3:
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    connection.request("GET", "/api/v1/pulse", headers={"X-Beyin-Web-Background": "1"})
                    self.assertEqual(connection.getresponse().status, 200)
                except OSError:
                    break
                finally:
                    connection.close()
                time.sleep(0.1)
            runner.join(timeout=5)
            self.assertFalse(runner.is_alive())
            self.assertLess(time.monotonic() - started, 2)
        finally:
            if runner.is_alive():
                server.shutdown()
                runner.join(timeout=5)
            server.server_close()

    def test_invalid_port_and_idle_values(self) -> None:
        for arguments in (["--port", "-1"], ["--port", "65536"], ["--idle-exit", "0"], ["--idle-exit", "-1"]):
            with self.subTest(arguments=arguments), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    parse_args(arguments)
                self.assertEqual(caught.exception.code, 2)

    def test_cli_fixture_pulse(self) -> None:
        environment = os.environ.copy()
        environment.update({"APPDATA": str(self.root), "XDG_CONFIG_HOME": str(self.root), "PYTHONUTF8": "1"})
        process = subprocess.Popen(
            [sys.executable, "-m", "beyin_web", "--vault", "tests/fixtures/vault", "--no-token", "--port", "0"],
            cwd=ROOT, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
        )
        try:
            assert process.stdout is not None
            line = process.stdout.readline()
            match = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
            self.assertIsNotNone(match, line)
            assert match is not None
            connection = http.client.HTTPConnection("127.0.0.1", int(match[1]), timeout=5)
            try:
                connection.request("GET", "/api/v1/pulse")
                response = connection.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn("generation", json.loads(response.read()))
            finally:
                connection.close()
        finally:
            process.terminate()
            _, stderr = process.communicate(timeout=10)
        self.assertIn("yalın kip", stderr)
        self.assertFalse((self.root / "beyin-web" / "login-token").exists())


if __name__ == "__main__":
    unittest.main()
