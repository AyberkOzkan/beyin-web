from __future__ import annotations

import re
from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING

from beyin_web.backup import backup_dir, create_backup, list_backups

if TYPE_CHECKING:
    from beyin_web.http.server import BeyinHTTPServer, RequestHandler


def register_backups(server: BeyinHTTPServer) -> None:
    def listing(request: RequestHandler, match: re.Match[str]) -> dict[str, object]:
        target = backup_dir(server.settings)
        items = list_backups(target)
        return {"dir": str(target), "items": [asdict(item) for item in items],
                "last": items[0].created_at if items else None}

    def create(handler: RequestHandler, match: re.Match[str], body: dict[str, object]) -> None:
        if body:
            handler._refuse(400, "bad_request")
            return
        try:
            item = create_backup(
                server.settings.vault, backup_dir(server.settings),
                now=datetime.now().astimezone(), beyin_version=server.runtime.stamped_version(),
            )
        except RuntimeError as error:
            if str(error) != "backup_busy":
                raise
            handler._refuse(409, "backup_busy")
            return
        except ValueError as error:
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

    server.register(r"/api/v1/backups", listing)
    server.control_patterns.add(r"/api/v1/backups")
    server.register_write(r"/api/v1/backups", create)
