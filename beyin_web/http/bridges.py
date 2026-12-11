# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Authenticated POST-only bridge changes with single-use preview tickets."""
from __future__ import annotations

import secrets
import threading
import time
from typing import TYPE_CHECKING, Any

from beyin_web.bridge import Bridges
from beyin_web.bridge import windows
from beyin_web.bridge.roots import RootError, check_roots
from beyin_web.bridge.status import BridgeError, fingerprint
from beyin_web.runtime.beyin_cli import RuntimeUnavailable

if TYPE_CHECKING:
    from beyin_web.http.server import BeyinHTTPServer, RequestHandler


def register_bridges(server: BeyinHTTPServer) -> None:
    bridges = Bridges(server.runtime)
    tickets: dict[str, dict[str, Any]] = {}
    lock = threading.RLock()

    def fail(request: RequestHandler, error: Exception) -> None:
        if isinstance(error, RootError):
            request.send_json({"error": {"code": "bad_root", "index": error.index, "reason": error.reason}}, 400)
        elif isinstance(error, BridgeError):
            request._refuse(error.status, error.code)
        elif isinstance(error, RuntimeUnavailable):
            allowed = {"bridge_other_vault", "bridge_unidentified", "root_missing", "bridge_failed"}
            request._refuse(409, error.code if error.code in allowed else "bridge_failed")
        else:
            request._refuse(409, "bridge_failed")

    def listing(request: RequestHandler, match: object) -> dict[str, Any] | None:
        try:
            return {**bridges.listing(), "read_only": bool(server.settings.read_only or getattr(server.settings, "backup_view", None) is not None)}
        except (BridgeError, OSError, ValueError) as error:
            fail(request, error)
            return None

    def writable(request: RequestHandler) -> bool:
        if server.settings.read_only or getattr(server.settings, "backup_view", None) is not None:
            request._refuse(403, "read_only")
            return False
        if not server.runtime.available:
            request._refuse(409, "beyin_unavailable")
            return False
        return True

    def selection(body: Any) -> bool:
        return body.get("side") in ("wsl", "windows") and body.get("harness") in ("claude", "codex")

    def preview(request: RequestHandler, match: object, body: Any) -> None:
        if not writable(request):
            return
        if (set(body) != {"side", "harness", "roots"} or not selection(body) or
                not isinstance(body["roots"], list) or not body["roots"] or
                any(not isinstance(root, str) for root in body["roots"])):
            request._refuse(400, "bad_request")
            return
        try:
            with lock:
                response, entry = bridges.preview(body["side"], body["harness"], body["roots"])
                now = time.monotonic()
                for key in list(tickets):
                    if tickets[key]["expires"] <= now:
                        del tickets[key]
                while len(tickets) >= 4:
                    del tickets[next(iter(tickets))]
                token = secrets.token_urlsafe(32)
                tickets[token] = {**entry, "expires": now + 600}
                request.send_json({"token": token, **response})
        except (BridgeError, RuntimeUnavailable, ValueError, OSError) as error:
            fail(request, error)

    def install(request: RequestHandler, match: object, body: Any) -> None:
        if not writable(request):
            return
        if set(body) != {"token", "replace_existing"} or not isinstance(body["token"], str) or type(body["replace_existing"]) is not bool:
            request._refuse(400, "bad_request")
            return
        try:
            with lock:
                entry = tickets.pop(body["token"], None)
                if entry is None or entry["expires"] <= time.monotonic() or fingerprint(entry["path"]) != entry["stamp"]:
                    raise BridgeError("bridge_stale")
                side, harness = entry["side"], entry["harness"]
                if bridges.config_path(side, harness) != entry["path"]:
                    raise BridgeError("bridge_stale")
                # Revalidate paths in case a directory was replaced since preview.
                checked = check_roots([str(root) for root in entry["roots"]], side, vault=bridges.vault,
                                      windows_profile=bridges.environment("windows").get("profile"))
                if checked != entry["roots"]:
                    raise BridgeError("bridge_stale")
                if side == "windows":
                    result = windows.install(entry["path"], bridges.vault, entry["preview"], entry["stamp"], body["replace_existing"])
                else:
                    server.runtime.bridge_install(harness, entry["roots"])
                    result = bridges.get_status(side, harness)
                request.send_json(result)
        except (BridgeError, RuntimeUnavailable, ValueError, OSError) as error:
            fail(request, error)

    def uninstall(request: RequestHandler, match: object, body: Any) -> None:
        if not writable(request):
            return
        if set(body) != {"side", "harness"} or not selection(body):
            request._refuse(400, "bad_request")
            return
        try:
            with lock:
                side, harness = body["side"], body["harness"]
                if side == "windows":
                    result = windows.uninstall(bridges.config_path(side, harness), bridges.vault)
                else:
                    server.runtime.bridge_uninstall(harness)
                    result = bridges.get_status(side, harness)
                request.send_json(result)
        except (BridgeError, RuntimeUnavailable, ValueError, OSError) as error:
            fail(request, error)

    server.register(r"/api/v1/bridges", listing)
    server.register_write(r"/api/v1/bridges/preview", preview)
    server.register_write(r"/api/v1/bridges/install", install)
    server.register_write(r"/api/v1/bridges/uninstall", uninstall)
