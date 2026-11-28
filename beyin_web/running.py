# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import hmac
import http.client
import json
import os
import re
import secrets
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from beyin_web.http.security import running_proof

if TYPE_CHECKING:
    from beyin_web.http.server import BeyinHTTPServer


def read_running(path: Path) -> dict[str, object] | None:
    try:
        if path.is_symlink() or not path.is_file():
            return None
        value = json.loads(path.read_text(encoding="utf-8").lstrip("\ufeff"))
        if not isinstance(value, dict):
            return None
        if (type(value.get("schema")) is not int or value["schema"] != 1
                or type(value.get("port")) is not int or not 1 <= value["port"] <= 65535
                or path.name != f'{value["port"]}.json'
                or type(value.get("pid")) is not int or value["pid"] <= 0
                or not isinstance(value.get("vault"), str) or not Path(value["vault"]).is_absolute()
                or not isinstance(value.get("session"), str)
                or re.fullmatch(r"[A-Za-z0-9_-]{0,256}", value["session"]) is None
                or type(value.get("read_only", False)) is not bool):
            return None
        value.setdefault("read_only", False)
        return value
    except (OSError, ValueError, UnicodeError, RuntimeError):
        return None


def write_running(server: BeyinHTTPServer) -> None:
    temporary: Path | None = None
    try:
        directory = server.settings.config_dir / "running"
        directory.mkdir(parents=True, exist_ok=True)
        port = server.server_address[1]
        descriptor, name = tempfile.mkstemp(dir=directory, suffix=".tmp")
        temporary = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump({"schema": 1, "port": port, "pid": os.getpid(),
                       "vault": str(server.settings.vault.resolve()),
                       "read_only": server.settings.read_only,
                       "session": server.session if server.settings.token_enabled else ""}, stream)
        if os.name != "nt":
            try:
                temporary.chmod(0o600)
            except (OSError, NotImplementedError):
                pass
        os.replace(temporary, directory / f"{port}.json")
    except (OSError, ValueError):
        pass
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def remove_running(server: BeyinHTTPServer) -> None:
    path = server.settings.config_dir / "running" / f"{server.server_address[1]}.json"
    value = read_running(path)
    if value is not None and value["session"] == (server.session if server.settings.token_enabled else ""):
        try:
            path.unlink()
        except OSError:
            pass


def find_running(vault: Path, directory: Path, read_only: bool = False) -> int | None:
    vault = vault.resolve()
    try:
        paths = sorted((directory / "running").glob("*.json"))
    except OSError:
        return None
    for path in paths:
        value = read_running(path)
        if value is None or value["vault"] != str(vault) or value["read_only"] != read_only:
            continue
        port = int(value["port"])
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        try:
            nonce = secrets.token_hex(16)
            connection.request("GET", f"/api/v1/proof?nonce={nonce}")
            response = connection.getresponse()
            body = response.read(4096)
            proof = json.loads(body).get("proof") if response.status == 200 else None
            if isinstance(proof, str) and hmac.compare_digest(proof, running_proof(
                value["session"], nonce, value["vault"], value["read_only"],
            )):
                return port
        except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException):
            pass
        finally:
            connection.close()
    return None
