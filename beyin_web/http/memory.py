# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import hashlib
import re
import secrets
import time
from collections.abc import Mapping
from threading import RLock
from typing import TYPE_CHECKING

from beyin_web.http.api import APIError
from beyin_web.runtime.beyin_cli import RuntimeUnavailable, relative_companion_dir
from beyin_web.vault.sensitive import sensitive_path

if TYPE_CHECKING:
    from beyin_web.http.server import BeyinHTTPServer, RequestHandler

FILES = ("Last-Session.md", "Threads.md")
STATUSES = frozenset({"dry_run", "within_limit", "limit_off", "planned", "compacted",
                      "needs_rewrite", "needs_attention", "conflict"})


def _status(value: object) -> str:
    return value if isinstance(value, str) and value in STATUSES else "needs_attention"


def public_result(result: Mapping[str, object], *, preview: bool) -> dict[str, object]:
    keys = ("chars", "limit", "chars_after", "moved_entries", "decisions_planned") if preview else (
        "chars", "limit", "chars_after", "decisions_added")
    files = {}
    raw = result.get("files")
    for name in FILES:
        file = raw.get(name) if isinstance(raw, Mapping) else None
        if not isinstance(file, Mapping):
            continue
        item: dict[str, object] = {"status": _status(file.get("status"))}
        item.update({key: file[key] for key in keys if type(file.get(key)) is int})
        if preview and type(file.get("within_limit_after")) is bool:
            item["within_limit_after"] = file["within_limit_after"]
        if file.get("backup") in ("planned", "written", "exists"):
            item["backup"] = file["backup"]
        files[name] = item
    return {"status": _status(result.get("status")), "files": files}


class MemoryCompact:
    def __init__(self, server: BeyinHTTPServer) -> None:
        self.server = server
        self._lock = RLock()
        self.tokens: dict[str, tuple[dict[str, str], dict[str, object], float]] = {}

    def _hashes(self) -> dict[str, str]:
        root = self.server.settings.vault.resolve()
        doctor = self.server.runtime.doctor()
        hygiene = doctor.get("companion_hygiene") if isinstance(doctor, Mapping) else None
        directory = relative_companion_dir(hygiene.get("directory") if isinstance(hygiene, Mapping) else None, root)
        if directory is None or sensitive_path(directory + "/x.md"):
            raise APIError(409, "compact_stale")
        hashes = {}
        for name in FILES:
            path = root / directory / name
            if not path.resolve().is_relative_to(root):
                raise APIError(409, "compact_stale")
            try:
                hashes[f"{directory}/{name}"] = hashlib.sha256(path.read_bytes()).hexdigest()
            except FileNotFoundError:
                continue
        return hashes

    def handle(self, request: RequestHandler, match: re.Match[str], body: Mapping[str, object]) -> None:
        preview = match.re.pattern.endswith("/preview")
        try:
            if self.server.settings.read_only or self.server.settings.backup_view:
                raise APIError(403, "read_only")
            if not self.server.runtime.available:
                raise APIError(409, "beyin_unavailable")
            if (preview and body) or (not preview and (set(body) != {"token"} or not isinstance(body.get("token"), str))):
                raise APIError(400, "bad_request")
            with self._lock:
                if preview:
                    # Hash first: a write that lands during the dry run then fails the check at apply time.
                    hashes = self._hashes()
                    result = public_result(self.server.runtime.compact_preview(), preview=True)
                    token = secrets.token_urlsafe(32)
                    now = time.monotonic()
                    for expired, entry in list(self.tokens.items()):
                        if entry[2] <= now:
                            del self.tokens[expired]
                    if len(self.tokens) >= 4:
                        del self.tokens[next(iter(self.tokens))]
                    self.tokens[token] = (hashes, result, now + 600)
                    result = {"token": token, **result}
                else:
                    entry = self.tokens.pop(str(body["token"]), None)
                    if entry is None or entry[2] <= time.monotonic():
                        raise APIError(409, "compact_stale")
                    hashes, planned, _ = entry
                    files = planned["files"]
                    if planned["status"] != "dry_run" or not isinstance(files, dict) or not any(
                        file["status"] in ("planned", "needs_rewrite") for file in files.values()
                    ):
                        raise APIError(409, "compact_nothing")
                    if hashes != self._hashes():
                        raise APIError(409, "compact_stale")
                    result = public_result(self.server.runtime.compact_apply(), preview=False)
                    self.server.source.invalidate()
            request.send_json(result)
        except APIError as error:
            request.send_json({"error": {"code": error.code, "message": error.message}}, error.status)
        except OSError:
            request.send_json({"error": {"code": "compact_stale", "message": "compact_stale"}}, 409)
        except RuntimeUnavailable as error:
            code = "timeout" if error.code == "timeout" else "runtime_unavailable"
            request.send_json({"error": {"code": code, "message": code}}, 504 if code == "timeout" else 503)


def register_memory(server: BeyinHTTPServer) -> MemoryCompact:
    api = MemoryCompact(server)
    patterns = (r"/api/v1/memory/compact/preview", r"/api/v1/memory/compact")
    server.write_routes = [(route, handler) for route, handler in server.write_routes if route.pattern not in patterns]
    for pattern in patterns:
        server.register_write(pattern, api.handle)
    return api
