# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import json
import os
import re
import secrets
import stat
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socket import socket as ConnectionSocket
from socketserver import TCPServer
from typing import cast
from urllib.parse import parse_qs, quote, unquote, urlsplit

from beyin_web.config import Settings
from beyin_web.http.security import (
    LEGACY_COOKIE_CLEAR, SECURITY_HEADERS, authenticated, authenticated_api, running_proof,
    session_cookie, valid_host, valid_token, valid_write,
)
from beyin_web.runtime.beyin_cli import BeyinRuntime
from beyin_web.vault.scan import VaultSource


CONTENT_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".woff2": "font/woff2",
}
DRAWING = re.compile(r"(hero-palace|sidebar-tree|heading-mountains|card-window|margin-doodle)(?:-[a-z0-9]+)*\.(?:png|svg|webp)")
APIHandler = Callable[["RequestHandler", re.Match[str]], Mapping[str, object] | None]
WriteHandler = Callable[["RequestHandler", re.Match[str], Mapping[str, object]], None]
UploadHandler = Callable[["RequestHandler", re.Match[str], int], None]
MAX_WRITE_BODY = 16 * 1024


class BeyinHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"
    MAX_CONNECTIONS = 32
    # Python's default listen queue is 5. A page load opens a burst of connections; while the server
    # is busy (a scan of a large vault), Windows refused the rest and scripts and styles failed to load.
    request_queue_size = 128

    def __init__(
        self, settings: Settings, source: VaultSource, runtime: BeyinRuntime,
    ) -> None:
        if settings.token_enabled and not settings.token:
            raise ValueError("missing_token")
        self.session = secrets.token_urlsafe(32)
        self.api_key = secrets.token_urlsafe(32)
        self.download_tickets: dict[str, tuple[Path, int, int, float]] = {}
        self.download_lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(self.MAX_CONNECTIONS)
        self.settings = settings
        self.source = source
        self.runtime = runtime
        # Every slot may hold several drawings (hero-palace.png, hero-palace-02.svg, ...); the page shows one at random.
        self.drawings: dict[str, list[str]] = {}
        static_root = settings.static_dir.resolve()
        try:
            for path in sorted((static_root / "img").iterdir(), key=lambda item: item.name):
                match = DRAWING.fullmatch(path.name)
                if match is not None and path.is_file() and path.resolve().is_relative_to(static_root):
                    self.drawings.setdefault(match.group(1), []).append(f"/static/img/{path.name}")
        except OSError:
            pass
        self.routes: list[tuple[re.Pattern[str], APIHandler]] = []
        self.write_routes: list[tuple[re.Pattern[str], WriteHandler]] = []
        self.upload_routes: list[tuple[re.Pattern[str], UploadHandler]] = []
        # Commands to the server itself; they write nothing to the vault, so read-only mode keeps them.
        self.control_patterns: set[str] = set()
        self.activity = threading.Condition()
        self.last_request = time.monotonic()
        self.last_seen = self.last_request
        self.closing_at: float | None = None
        super().__init__(("127.0.0.1", settings.port), RequestHandler)
        from beyin_web.http.api import register_api
        self.api = register_api(self)
        from beyin_web.http.backups import register_backups
        register_backups(self)
        from beyin_web.http.bridges import register_bridges
        register_bridges(self)
        self.control_patterns.add(r"/api/v1/shutdown")
        self.register_write(r"/api/v1/shutdown", _stop)
        self.control_patterns.add(r"/api/v1/closing")
        self.register_write(r"/api/v1/closing", _closing)

    def process_request(self, request: ConnectionSocket, client_address: tuple[str, int]) -> None:
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request: ConnectionSocket, client_address: tuple[str, int]) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def server_bind(self) -> None:
        # HTTPServer's default bind performs an unnecessary reverse DNS lookup.
        TCPServer.server_bind(self)
        self.server_name = "127.0.0.1"
        self.server_port = self.server_address[1]

    def register(self, pattern: str, handler: APIHandler) -> None:
        """Register a full-path regex and a handler returning a JSON mapping."""
        self.routes.append((re.compile(pattern), handler))

    def register_write(self, pattern: str, handler: WriteHandler) -> None:
        """Register a full-path regex for POST; every other path keeps refusing the method."""
        self.write_routes.append((re.compile(pattern), handler))

    def note_request(self) -> None:
        with self.activity:
            self.last_request = time.monotonic()
            self.activity.notify_all()

    def register_upload(self, pattern: str, handler: UploadHandler) -> None:
        self.upload_routes.append((re.compile(pattern), handler))

    def handle_error(self, request: object, client_address: object) -> None:
        if isinstance(sys.exc_info()[1], TimeoutError):
            return
        print("internal_error", file=sys.stderr)


class RequestHandler(BaseHTTPRequestHandler):
    timeout = 15
    _body_read = False

    @property
    def application(self) -> BeyinHTTPServer:
        return cast(BeyinHTTPServer, self.server)

    def log_message(self, format: str, *args: object) -> None:
        pass

    def log_error(self, format: str, *args: object) -> None:
        # Parser diagnostics can contain the request line and its secret.
        print("http_error", file=sys.stderr)

    def end_headers(self) -> None:
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)
        self.send_header("Cache-Control", "no-store")
        if getattr(self, "_upload_request", False):
            self.send_header("Connection", "close")
        super().end_headers()

    def send_error(
        self, code: int, message: str | None = None, explain: str | None = None,
    ) -> None:
        if self.request_version == "HTTP/0.9":
            self.request_version = "HTTP/1.0"
        self._drain()
        error_code = {
            400: "bad_request", 401: "unauthorized", 403: "forbidden_host",
            404: "not_found", 405: "method_not_allowed", 500: "internal_error",
        }.get(code, "bad_request")
        print(f"http_error: {code}", file=sys.stderr)
        self.send_json(
            {"error": {"code": error_code, "message": error_code}}, code,
            {"Allow": "GET, HEAD"} if code == 405 else None,
        )

    def send_json(
        self, data: Mapping[str, object], status: int = 200,
        headers: Mapping[str, str] | None = None,
        *, etag: str | None = None,
    ) -> None:
        body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        response_headers = dict(headers or {})
        if status == 200 and etag is not None:
            response_headers["ETag"] = etag
            validators = self.headers.get("If-None-Match", "").split(",")
            if any(value.strip().removeprefix("W/") in {etag, "*"} for value in validators):
                self.send_body(304, b"", headers=response_headers)
                return
        self.send_body(status, body, "application/json; charset=utf-8", response_headers)

    def send_body(
        self, status: int, body: bytes, content_type: str | None = None,
        headers: Mapping[str, str] | Sequence[tuple[str, str]] | None = None,
    ) -> None:
        self.send_response(status)
        if content_type is not None:
            self.send_header("Content-Type", content_type)
        if status != 304:
            self.send_header("Content-Length", str(len(body)))
        for name, value in (headers.items() if isinstance(headers, Mapping) else headers or ()):
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD" and status != 304:
            self.wfile.write(body)

    def do_GET(self) -> None:
        self._handle()

    def do_HEAD(self) -> None:
        self._handle()

    def __getattr__(self, name: str) -> Callable[[], None]:
        if name.startswith("do_"):
            return self._method_not_allowed
        raise AttributeError(name)

    def _method_not_allowed(self) -> None:
        self._handle()

    def _handle(self) -> None:
        try:
            self._dispatch()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # The browser went away mid-response (reload, navigation); there is nobody to answer
            # and nothing the user can act on, so the terminal stays quiet.
            pass
        except Exception:
            self.send_error(500)

    def _dispatch(self) -> None:
        self._upload_request = self.command == "POST" and self.path.split("?", 1)[0] == "/api/v1/backups/upload"
        application = self.application
        port = application.server_address[1]
        if not valid_host(self.headers.get_all("Host", []), port):
            self.send_error(403)
            return
        try:
            target = urlsplit(self.path)
            path = unquote(target.path, encoding="utf-8", errors="strict")
        except (ValueError, UnicodeError):
            self.send_error(405 if self.command not in {"GET", "HEAD"} else 400)
            return
        if path not in {"/api/v1/closing", "/api/v1/proof"}:
            with application.activity:
                application.last_seen = time.monotonic()
        # Neither discovery probes nor the page refreshing itself should postpone --idle-exit.
        if path != "/api/v1/proof" and self.headers.get("X-Beyin-Web-Background") != "1":
            application.note_request()
        write = None
        upload = None
        if self.command == "POST":
            upload = next(((handler, match) for pattern, handler in application.upload_routes
                           if (match := pattern.fullmatch(path)) is not None), None)
            self._upload_request = upload is not None
            if self._upload_request:
                self.close_connection = True
            write = next(((handler, match) for pattern, handler in application.write_routes
                          if (match := pattern.fullmatch(path)) is not None), None)
        if self.command not in {"GET", "HEAD"} and write is None and upload is None and not path.startswith("/download/"):
            self.send_error(405)
            return
        settings = application.settings
        if path == "/api/v1/proof" and self.command == "GET":
            nonces = parse_qs(target.query, keep_blank_values=True).get("nonce", [])
            if len(nonces) != 1 or re.fullmatch(r"[0-9a-f]{32}", nonces[0]) is None:
                self.send_error(400)
                return
            self.send_json({"proof": running_proof(
                application.session if settings.token_enabled else "", nonces[0],
                str(settings.vault.resolve()), settings.read_only,
            )})
            return
        if path == "/login" and self.command in {"GET", "HEAD"}:
            self._serve_file("login.html")
            return
        if path == "/favicon.png" and self.command in {"GET", "HEAD"}:
            body = (Path(__file__).resolve().parent.parent / "assets" / "app-icon.png").read_bytes()
            self.send_body(200, body, "image/png")
            return
        if settings.token_enabled:
            query = parse_qs(target.query, keep_blank_values=True)
            tokens = query.get("t", [])
            if write is None and path == "/" and len(tokens) == 1 and valid_token(tokens[0], settings.token):
                self.send_body(302, b"", headers=[
                    ("Location", f"/#bw-key={application.api_key}"),
                    # 0.2.0 kept the persistent token in this cookie for 30 days.
                    ("Set-Cookie", LEGACY_COOKIE_CLEAR),
                    ("Set-Cookie", session_cookie(application.session, port)),
                ])
                return
            if not authenticated(self.headers.get_all("Cookie", []), application.session, port):
                if path.startswith(("/api/", "/static/")) or path in {"/api", "/static"}:
                    self.send_error(401)
                else:
                    self._serve_file("login.html", 401)
                return
            if path.startswith("/api/") and not authenticated_api(
                self.headers.get_all("Cookie", []), self.headers.get_all("X-Beyin-Web-Key", []),
                application.session, application.api_key, port,
            ):
                self.send_error(401)
                return
        if path.startswith("/download/"):
            self._download(path[len("/download/"):])
            return
        if upload is not None:
            self._upload(*upload, port)
            return
        if write is not None:
            self._write(*write, port)
            return
        if path.startswith("/api/") or path == "/api":
            for pattern, handler in application.routes:
                match = pattern.fullmatch(path)
                if match is not None:
                    data = handler(self, match)
                    if data is not None:
                        self.send_json(data)
                    return
            self.send_error(404)
        elif path == "/sw.js":
            self._serve_file("sw.js")
        elif path.startswith("/static/"):
            self._serve_file(path[len("/static/"):])
        else:
            self._serve_file("index.html")

    def _download(self, ticket: str) -> None:
        from beyin_web.backup import backup_dir

        if self.command != "GET":
            self.send_json({"error": {"code": "method_not_allowed", "message": "method_not_allowed"}},
                           405, {"Allow": "GET"})
            return
        if re.fullmatch(r"[A-Za-z0-9_-]{43}", ticket) is None:
            self._refuse(404, "not_found")
            return
        with self.application.download_lock:
            entry = self.application.download_tickets.pop(ticket, None)
        if entry is None or entry[3] <= time.monotonic():
            self._refuse(404, "not_found")
            return
        path, size, modified, _ = entry
        started = False
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(backup_dir(self.application.settings)):
                self._refuse(409, "backup_changed")
                return
            stream = path.open("rb")
            with stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size != size or info.st_mtime_ns != modified:
                    self._refuse(409, "backup_changed")
                    return
                name = path.name
                fallback = "".join(char if 32 <= ord(char) < 127 and char not in '\\"' else "_" for char in name)
                started = True
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream" if path.suffix.lower() == ".bwenc" else "application/zip")
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(name, safe="")}')
                self.end_headers()
                remaining = size
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            raise
        except OSError:
            if started:
                self.close_connection = True
            else:
                self._refuse(409, "backup_changed")

    def _drain(self) -> None:
        """Take a small unread request body off the socket before refusing the request.

        Closing a connection with unread data makes some systems reset it, and the client then
        sees a broken connection instead of the 401, 403 or 405 it was sent.
        """
        if getattr(self, "_upload_request", False):
            self.close_connection = True
            return
        headers = getattr(self, "headers", None)
        length = headers.get("Content-Length", "") if headers is not None else ""
        if not self._body_read and re.fullmatch(r"[0-9]{1,9}", length) and 0 < int(length) <= MAX_WRITE_BODY:
            self._read_body(int(length))

    def _read_body(self, length: int) -> bytes:
        self._body_read = True
        # A client that announces a body and never sends it must not hold this thread for good.
        self.connection.settimeout(5)
        try:
            return self.rfile.read(length)
        except OSError:
            return b""
        finally:
            self.connection.settimeout(self.timeout)

    def _refuse(self, status: int, code: str) -> None:
        self.send_json({"error": {"code": code, "message": code}}, status)

    def _write(self, handler: WriteHandler, match: re.Match[str], port: int) -> None:
        length = self.headers.get("Content-Length", "")
        if self.headers.get("Transfer-Encoding") or not re.fullmatch(r"[0-9]{1,9}", length):
            self._refuse(400, "bad_request")
            return
        # Read the body before any refusal, so the client receives the answer instead of a reset.
        raw = self._read_body(min(int(length), MAX_WRITE_BODY + 1))
        if int(length) > MAX_WRITE_BODY:
            self._refuse(413, "payload_too_large")
            return
        if len(raw) != int(length):
            self._refuse(400, "bad_request")
            return
        if self.application.settings.read_only and match.re.pattern not in self.application.control_patterns:
            self._refuse(403, "read_only")
            return
        if not valid_write({name: self.headers.get_all(name, [])
                            for name in ("Origin", "Content-Type", "X-Beyin-Web")}, port):
            self._refuse(403, "forbidden_origin")
            return
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError):
            body = None
        if not isinstance(body, dict):
            self._refuse(400, "bad_request")
            return
        handler(self, match, body)

    def _upload(self, handler: UploadHandler, match: re.Match[str], port: int) -> None:
        from beyin_web.backup import MAX_UPLOAD

        lengths = self.headers.get_all("Content-Length", [])
        if (self.headers.get_all("Transfer-Encoding") is not None or len(lengths) != 1
                or re.fullmatch(r"[0-9]{1,10}", lengths[0]) is None or int(lengths[0]) == 0):
            self._refuse(400, "bad_request")
            return
        length = int(lengths[0])
        if length > MAX_UPLOAD:
            self._refuse(413, "backup_too_large")
            return
        settings = self.application.settings
        if settings.read_only or settings.backup_view is not None:
            self._refuse(403, "read_only")
            return
        names = self.headers.get_all("X-Beyin-Web-File", [])
        try:
            if len(names) != 1 or re.search(r"%(?![0-9A-Fa-f]{2})", names[0]):
                raise ValueError("bad_request")
            name = unquote(names[0], encoding="utf-8", errors="strict")
            if len(name) > 255 or not name.lower().endswith((".zip", ".bwenc")) or any(ord(char) < 32 for char in name):
                raise ValueError("bad_request")
        except (ValueError, UnicodeError):
            self._refuse(400, "bad_request")
            return
        if not valid_write({key: self.headers.get_all(key, [])
                            for key in ("Origin", "Content-Type", "X-Beyin-Web")}, port,
                           content_type="application/octet-stream" if name.lower().endswith(".bwenc") else "application/zip"):
            self._refuse(403, "forbidden_origin")
            return
        previous_timeout = self.connection.gettimeout()
        try:
            self.connection.settimeout(30)
            handler(self, match, length)
        finally:
            self.connection.settimeout(previous_timeout)

    def _serve_file(self, relative: str, status: int = 200) -> None:
        root = self.application.settings.static_dir.resolve()
        try:
            candidate = root / relative
            content_type = CONTENT_TYPES.get(candidate.suffix.lower())
            path = candidate.resolve()
            if not path.is_relative_to(root) or not path.is_file():
                self.send_error(404)
                return
            if content_type is None or path.suffix.lower() not in CONTENT_TYPES:
                self.send_error(404)
                return
            body = path.read_bytes()
        except (OSError, ValueError, RuntimeError):
            self.send_error(404)
            return
        self.send_body(status, body, content_type)


def _closing(request: RequestHandler, match: re.Match[str], body: Mapping[str, object]) -> None:
    if body:
        request._refuse(400, "bad_request")
        return
    with request.application.activity:
        request.application.closing_at = time.monotonic()
        request.application.activity.notify_all()
    request.send_body(204, b"")


def _stop(request: RequestHandler, match: re.Match[str], body: dict[str, object]) -> None:
    if body:
        request._refuse(400, "bad_request")
        return
    request.send_json({"stopping": True})
    # shutdown() waits for the serving loop, which is waiting for this very request to return.
    threading.Thread(target=request.application.shutdown, daemon=True).start()


def create_server(
    settings: Settings, source: VaultSource, runtime: BeyinRuntime,
) -> ThreadingHTTPServer:
    return BeyinHTTPServer(settings, source, runtime)
