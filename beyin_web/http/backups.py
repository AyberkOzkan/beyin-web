# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import re
import secrets
import time
import zipfile
import zlib
from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING
from urllib.parse import unquote

from beyin_web import backup_crypto

from beyin_web.backup import (
    MAX_BACKUPS, backup_dir, clear_first_run, create_backup, delete_backup, import_backup,
    list_backups, open_backup, restore_backup, sync_service,
)

if TYPE_CHECKING:
    from beyin_web.http.server import BeyinHTTPServer, RequestHandler


def register_backups(server: BeyinHTTPServer) -> None:
    def listing(request: RequestHandler, match: re.Match[str]) -> dict[str, object]:
        target = backup_dir(server.settings)
        items = list_backups(target)
        return {"dir": str(target), "items": [asdict(item) for item in items],
                "last": items[0].created_at if items else None, "limit": MAX_BACKUPS,
                "sync": sync_service(target), "encryption": backup_crypto.available()}

    def download(handler: RequestHandler, match: re.Match[str], body: dict[str, object]) -> None:
        if server.settings.backup_view is not None:
            handler._refuse(403, "read_only")
            return
        if body:
            handler._refuse(400, "bad_request")
            return
        target = backup_dir(server.settings)
        item = next((item for item in list_backups(target) if item.id == match.group("id")), None)
        if item is None:
            handler._refuse(404, "not_found")
            return
        if item.verified is not True:
            handler._refuse(409, "backup_unverified")
            return
        try:
            path = target / item.file
            if path.is_symlink() or not path.resolve().is_relative_to(target):
                handler._refuse(409, "backup_changed")
                return
            path = path.resolve()
            info = path.stat()
        except OSError:
            handler._refuse(409, "backup_changed")
            return
        ticket = secrets.token_urlsafe(32)
        with server.download_lock:
            now = time.monotonic()
            for expired, entry in list(server.download_tickets.items()):
                if entry[3] <= now:
                    del server.download_tickets[expired]
            if len(server.download_tickets) >= 8:
                del server.download_tickets[next(iter(server.download_tickets))]
            server.download_tickets[ticket] = (path, info.st_size, info.st_mtime_ns, now + 60)
        handler.send_json({"url": f"/download/{ticket}"})

    def create(handler: RequestHandler, match: re.Match[str], body: dict[str, object]) -> None:
        if (body.keys() - {"exclude_private", "password"}
                or ("exclude_private" in body and type(body["exclude_private"]) is not bool)
                or ("password" in body and not isinstance(body["password"], str))):
            handler._refuse(400, "bad_request")
            return
        try:
            item = create_backup(
                server.settings.vault, backup_dir(server.settings),
                now=datetime.now().astimezone(), beyin_version=server.runtime.stamped_version(),
                **body,
            )
        except RuntimeError as error:
            code = str(error)
            known = code in {"backup_busy", "backup_limit", "encryption_unavailable"}
            handler._refuse(409 if known else 500, code if known else "backup_failed")
            return
        except ValueError as error:
            if str(error) == "password_weak":
                handler._refuse(400, "password_weak")
                return
            if str(error) != "backup_dir_inside_vault":
                raise
            handler.send_json({"error": {
                "code": "bad_request", "message": "bad_request", "parameter": "backup_dir",
            }}, 400)
            return
        except OSError:
            handler._refuse(500, "backup_failed")
            return
        handler.send_json(asdict(item), 201)

    def upload(handler: RequestHandler, match: re.Match[str], length: int) -> None:
        try:
            item = import_backup(backup_dir(server.settings), handler.rfile, length,
                                 now=datetime.now().astimezone(), vault=server.settings.vault,
                                 filename=unquote(handler.headers["X-Beyin-Web-File"], encoding="utf-8", errors="strict"))
        except RuntimeError as error:
            code = str(error)
            handler._refuse(409 if code in {"backup_busy", "backup_limit", "backup_exists"} else 422,
                            code if code in {"backup_busy", "backup_limit", "backup_exists"} else "backup_invalid")
            return
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError):
            handler._refuse(422, "backup_invalid")
            return
        except ValueError as error:
            code = str(error)
            if code == "backup_dir_inside_vault":
                handler.send_json({"error": {
                    "code": "bad_request", "message": "bad_request", "parameter": "backup_dir",
                }}, 400)
                return
            handler._refuse(400 if code == "bad_request" else 422,
                            "bad_request" if code == "bad_request" else
                            "backup_unsafe" if code in {"unsafe_entry", "too_large"} else "backup_invalid")
            return
        except OSError:
            handler._refuse(400, "bad_request")
            return
        handler.send_json(asdict(item), 201)

    def delete(handler: RequestHandler, match: re.Match[str], body: dict[str, object]) -> None:
        if server.settings.read_only or server.settings.backup_view is not None:
            handler._refuse(403, "read_only")
            return
        if body:
            handler._refuse(400, "bad_request")
            return
        try:
            delete_backup(server.settings, match.group("id"))
        except LookupError:
            handler._refuse(404, "not_found")
            return
        except RuntimeError as error:
            code = str(error)
            handler._refuse(409 if code in {"backup_in_use", "backup_busy", "backup_minimum"} else 500,
                            code if code in {"backup_in_use", "backup_busy", "backup_minimum"} else "backup_failed")
            return
        except (ValueError, OSError):
            handler._refuse(500, "backup_failed")
            return
        handler.send_body(204, b"")

    def open_view(handler: RequestHandler, match: re.Match[str], body: dict[str, object]) -> None:
        run_backup(handler, match, body, restore=False)

    def restore(handler: RequestHandler, match: re.Match[str], body: dict[str, object]) -> None:
        if server.settings.read_only or server.settings.backup_view is not None:
            handler._refuse(403, "read_only")
            return
        run_backup(handler, match, body, restore=True)

    def run_backup(handler: RequestHandler, match: re.Match[str], body: dict[str, object], *, restore: bool) -> None:
        if body.keys() - {"password"} or ("password" in body and not isinstance(body["password"], str)):
            handler._refuse(400, "bad_request")
            return
        try:
            if restore:
                destination = restore_backup(server.settings, match.group("id"), **body)
            else:
                address = open_backup(server.settings, match.group("id"), **body)
                clear_first_run(server.settings)
        except LookupError:
            handler._refuse(404, "not_found")
            return
        except ValueError as error:
            if str(error) == "unverified":
                handler._refuse(409, "backup_unverified")
            elif str(error) in {"unsafe_entry", "too_large"}:
                handler._refuse(422, "backup_unsafe")
            elif str(error) in {"password_required", "bad_request"}:
                handler._refuse(400, str(error))
            elif str(error) in {"backup_password", "backup_invalid"}:
                handler._refuse(422, str(error))
            else:
                raise
            return
        except RuntimeError as error:
            code = "encryption_unavailable" if str(error) == "encryption_unavailable" else "backup_failed"
            handler._refuse(409 if code == "encryption_unavailable" else 500, code)
            return
        except TimeoutError:
            handler._refuse(504, "timeout")
            return
        except FileExistsError:
            handler._refuse(409 if restore else 500, "restore_target_exists" if restore else "backup_failed")
            return
        except OSError:
            handler._refuse(500, "backup_failed")
            return
        if restore:
            handler.send_json({"vault_name": destination.name}, 201)
        else:
            handler.send_json({"url": address})

    def dismiss(handler: RequestHandler, match: re.Match[str], body: dict[str, object]) -> None:
        if body:
            handler._refuse(400, "bad_request")
            return
        try:
            clear_first_run(server.settings)
        except OSError:
            handler._refuse(500, "backup_failed")
            return
        handler.send_response(204)
        handler.send_header("Content-Length", "0")
        handler.end_headers()

    def missing_view(handler: RequestHandler, match: re.Match[str], body: dict[str, object]) -> None:
        handler._refuse(404, "not_found")

    server.register(r"/api/v1/backups", listing)
    server.control_patterns.add(r"/api/v1/backups")
    server.register_write(r"/api/v1/backups", create)
    server.register_upload(r"/api/v1/backups/upload", upload)
    server.register_write(r"/api/v1/backups/(?P<id>[0-9a-f]{12})/delete", delete)
    server.register_write(r"/api/v1/backups/(?![0-9a-f]{12}/delete$)[^/]+/delete", missing_view)
    downloading = r"/api/v1/backups/(?P<id>[0-9a-f]{12})/download"
    server.control_patterns.add(downloading)
    server.register_write(downloading, download)
    missing_download = r"/api/v1/backups/(?![0-9a-f]{12}/download$)[^/]+/download"
    server.control_patterns.add(missing_download)
    server.register_write(missing_download, missing_view)
    opening = r"/api/v1/backups/(?P<id>[0-9a-f]{12})/open"
    server.control_patterns.add(opening)
    server.register_write(opening, open_view)
    server.register_write(r"/api/v1/backups/(?P<id>[0-9a-f]{12})/restore", restore)
    server.register_write(r"/api/v1/backups/(?![0-9a-f]{12}/restore$)[^/]+/restore", missing_view)
    dismissal = r"/api/v1/backups/first-run/dismiss"
    server.control_patterns.add(dismissal)
    server.register_write(dismissal, dismiss)
    server.register_write(r"/api/v1/backups/(?![0-9a-f]{12}/open$)[^/]+/open", missing_view)
