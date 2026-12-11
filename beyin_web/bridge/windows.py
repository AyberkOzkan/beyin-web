# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Build Windows hooks and update only the agent's own settings file."""
from __future__ import annotations

import base64
import copy
import json
import os
import re
import shlex
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .status import SHIM, BridgeError, command_kind, fingerprint, iter_hooks, read_config, status


def powershell_quote(value: str) -> str:
    if any(c in value for c in "\r\n\0"):
        raise BridgeError("bridge_failed")
    return "'" + re.sub(r"['‘’‚‛]", lambda match: match[0] * 2, value) + "'"


def windows_preview(preview: dict[str, Any], vault: Path, distro: str, system_root: str) -> dict[str, Any]:
    result = copy.deepcopy(preview)
    if not isinstance(result.get("hooks"), dict) or not result["hooks"]:
        raise BridgeError("bridge_failed")
    expected = (vault / ".claude/scripts/beyin_v3_bridge.py").resolve()
    wsl = system_root.replace("\\", "/").rstrip("/") + "/System32/wsl.exe"
    powershell = system_root.replace("\\", "/").rstrip("/") + "/System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        count = 0
        for hook in iter_hooks(result):
            count += 1
            parts = shlex.split(hook["command"])
            if len(parts) < 2 or Path(parts[1]).resolve() != expected:
                raise BridgeError("bridge_failed")
            python, bridge, *arguments = parts
            invocation = ["-d", distro, "--exec", python, str(SHIM), "--python", python,
                          "--bridge", bridge, "--distro", distro, "--", *arguments]
            script = (
                "$ProgressPreference = 'SilentlyContinue'; $env:WSL_UTF8 = '1'; "
                "$up = @($null | & " + powershell_quote(wsl) +
                " '--list' '--running' '--quiet' 2>$null) -replace \"`0\", '' | ForEach-Object { $_.Trim() }; "
                "$env:WSL_UTF8 = $null; if ($up -notcontains " + powershell_quote(distro) +
                ") { '{}'; exit 0 }; & " + powershell_quote(wsl) + " " +
                " ".join(powershell_quote(arg) for arg in invocation) + "; exit $LASTEXITCODE"
            )
            encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
            hook["command"] = subprocess.list2cmdline([powershell]) + " -NoProfile -NonInteractive -EncodedCommand " + encoded
            hook["timeout"] = hook.get("timeout", 5) + 5
        if not count:
            raise BridgeError("bridge_failed")
    except (KeyError, TypeError, ValueError, OSError, AttributeError):
        raise BridgeError("bridge_failed") from None
    return result


def merge_hooks(
    data: dict[str, Any], additions: dict[str, Any], *, uninstall: bool = False,
) -> tuple[dict[str, Any], int, int, int]:
    result = copy.deepcopy(data)
    events = result.setdefault("hooks", {})
    removed = kept = 0
    for event, groups in list(events.items()):
        remaining = []
        for group in groups:
            hooks = []
            count = 0
            for hook in group.get("hooks", []):
                kind = command_kind(hook.get("command"), "windows")
                if kind == "beyin-web" or (kind is not None and not uninstall):
                    removed += 1
                    count += 1
                else:
                    kept += 1
                    hooks.append(hook)
            if not count:
                remaining.append(group)
            elif hooks:
                remaining.append({**group, "hooks": hooks})
        if remaining or not groups:
            events[event] = remaining
        else:
            del events[event]
    added = sum(1 for _ in iter_hooks(additions))
    for event, groups in additions.get("hooks", {}).items():
        events.setdefault(event, []).extend(copy.deepcopy(groups))
    return result, removed, kept, added


def write_config(path: Path, data: dict[str, Any], expected: tuple[int, int] | None) -> None:
    if fingerprint(path) != expected:
        raise BridgeError("bridge_config_changed")
    temporary: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if expected is not None:
            original = path.read_bytes()
            if fingerprint(path) != expected:
                raise BridgeError("bridge_config_changed")
            moment = datetime.now()
            backup = path.with_name(path.name + ".beyin-web-" + moment.strftime("%Y%m%d-%H%M%S") + ".bak")
            while backup.exists():
                moment += timedelta(seconds=1)
                backup = path.with_name(path.name + ".beyin-web-" + moment.strftime("%Y%m%d-%H%M%S") + ".bak")
            with backup.open("xb") as stream:
                stream.write(original)
            pattern = re.compile(re.escape(path.name) + r"\.beyin-web-\d{8}-\d{6}\.bak")
            backups = sorted(item for item in path.parent.iterdir() if pattern.fullmatch(item.name) and item.is_file() and not item.is_symlink())
            for old in backups[:-3]:
                old.unlink()
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, prefix=".beyin-web-", suffix=".tmp", delete=False) as stream:
            temporary = stream.name
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        if fingerprint(path) != expected:
            raise BridgeError("bridge_config_changed")
        os.replace(temporary, path)
        temporary = None
    except OSError:
        raise BridgeError("bridge_failed") from None
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def install(
    path: Path, vault: Path, preview: dict[str, Any], expected: tuple[int, int] | None,
    replace_existing: bool,
) -> dict[str, Any]:
    if fingerprint(path) != expected:
        raise BridgeError("bridge_config_changed")
    data = read_config(path)
    existing = status(path, "windows", vault, data)
    if existing["kind"] in {"other", "mixed"} and not replace_existing:
        raise BridgeError("bridge_existing")
    if existing["kind"] == "beyin-web" and not existing["vault_matches"]:
        raise BridgeError("bridge_other_vault")
    merged, _, _, _ = merge_hooks(data, preview)
    write_config(path, merged, expected)
    return status(path, "windows", vault, merged)


def uninstall(path: Path, vault: Path) -> dict[str, Any]:
    expected = fingerprint(path)
    data = read_config(path)
    merged, removed, _, _ = merge_hooks(data, {}, uninstall=True)
    if not removed:
        raise BridgeError("bridge_not_installed", 404)
    write_config(path, merged, expected)
    return status(path, "windows", vault, merged)
