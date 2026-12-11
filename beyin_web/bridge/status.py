# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Read agent settings without exposing unrelated hooks."""
from __future__ import annotations

import base64
import json
import re
import shlex
from pathlib import Path
from typing import Any, Iterator

from .roots import local_path, to_windows

SHIM = Path(__file__).with_name("windows_shim.py").resolve()


class BridgeError(ValueError):
    def __init__(self, code: str, status: int = 409) -> None:
        self.code = code
        self.status = status
        super().__init__(code)


def fingerprint(path: Path) -> tuple[int, int] | None:
    try:
        info = path.stat()
        return info.st_size, info.st_mtime_ns
    except FileNotFoundError:
        return None
    except OSError:
        raise BridgeError("bridge_config_invalid") from None


def read_config(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        raise BridgeError("bridge_config_invalid") from None
    if not isinstance(data, dict):
        raise BridgeError("bridge_config_invalid")
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        raise BridgeError("bridge_config_invalid")
    for groups in hooks.values():
        if not isinstance(groups, list):
            raise BridgeError("bridge_config_invalid")
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks", []), list):
                raise BridgeError("bridge_config_invalid")
            if any(not isinstance(hook, dict) for hook in group.get("hooks", [])):
                raise BridgeError("bridge_config_invalid")
    return data


def decoded_command(command: str) -> str:
    match = re.search(r"(?i)(?:^|\s)-EncodedCommand\s+[\"']?([A-Za-z0-9+/=]+)", command)
    if match:
        try:
            return base64.b64decode(match[1], validate=True).decode("utf-16le")
        except (ValueError, UnicodeError):
            return command
    return command


def command_kind(command: object, side: str) -> str | None:
    if not isinstance(command, str):
        return None
    text = decoded_command(command)
    if not any(name in text for name in ("beyin_v3_bridge.py", "windows_shim.py", "wsl-bridge.py")):
        return None
    escaped_shim = str(SHIM)
    for quote in "'‘’‚‛":
        escaped_shim = escaped_shim.replace(quote, quote * 2)
    if str(SHIM) in text or escaped_shim in text:
        return "beyin-web"
    if side == "wsl" and "beyin_v3_bridge.py" in text and "wsl-bridge.py" not in text and "windows_shim.py" not in text:
        return "beyin"
    return "other"


def command_arguments(command: str) -> list[str]:
    text = decoded_command(command)
    if text != command or re.search(r"(?:^|;)\s*\$", text):
        result = []
        for part in re.findall(r"'(?:[^']|'')*'|[^\s;]+", text):
            if part.startswith("'"):
                part = part[1:-1]
                for quote in "'‘’‚‛":
                    part = part.replace(quote * 2, quote)
            result.append(part)
        return result
    try:
        return shlex.split(text)
    except ValueError:
        return []


def iter_hooks(data: dict[str, Any]) -> Iterator[dict[str, Any]]:
    for groups in data.get("hooks", {}).values():
        for group in groups:
            yield from group.get("hooks", [])


def status(path: Path, side: str, vault: Path, data: dict[str, Any] | None = None) -> dict[str, Any]:
    data = read_config(path) if data is None else data
    kinds: set[str] = set()
    roots: list[str] = []
    matches: list[bool] = []
    for hook in iter_hooks(data):
        command = hook.get("command")
        kind = command_kind(command, side)
        if kind is None:
            continue
        kinds.add(kind)
        args = command_arguments(command)
        vaults = [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "--vault"]
        matches.append(bool(vaults) and all(local_path(item).resolve() == vault.resolve() for item in vaults))
        for i, arg in enumerate(args[:-1]):
            if arg == "--project-root":
                root = to_windows(args[i + 1]) if side == "windows" else args[i + 1]
                if root not in roots:
                    roots.append(root)
    return {"installed": bool(kinds), "kind": next(iter(kinds)) if len(kinds) == 1 else "mixed" if kinds else None,
            "vault_matches": bool(matches) and all(matches), "roots": roots,
            "config": to_windows(path) if side == "windows" else str(path)}
