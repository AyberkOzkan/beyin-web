# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Agent bridge hosts, settings locations and preview preparation."""
from __future__ import annotations

import copy
import os
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

from beyin_web.runtime.beyin_cli import BeyinRuntime

from .roots import check_roots, to_windows, to_wsl
from .status import BridgeError, decoded_command, fingerprint, iter_hooks, read_config, status
from .windows import merge_hooks, windows_preview

HARNESSES = ("claude", "codex")


@lru_cache(maxsize=1)
def windows_environment() -> dict[str, Any]:
    distro = os.environ.get("WSL_DISTRO_NAME", "")
    if not distro:
        return {"available": False, "reason": "not_wsl"}
    if not any(Path("/proc/sys/fs/binfmt_misc", name).exists() for name in ("WSLInterop", "WSLInterop-late")):
        return {"available": False, "reason": "no_interop"}
    try:
        result = subprocess.run(
            ["/mnt/c/Windows/System32/cmd.exe", "/d", "/c", "echo %USERPROFILE%^|%SystemRoot%"],
            cwd="/mnt/c", timeout=5, shell=False, capture_output=True, check=False,
        )
        profile, system = result.stdout.decode("utf-8-sig").strip().split("|", 1)
        if result.returncode or not profile or not system or to_wsl(profile) == profile or to_wsl(system) == system:
            raise ValueError
    except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired):
        return {"available": False, "reason": "no_interop"}
    return {"available": True, "distro": distro, "profile": Path(to_wsl(profile)), "system_root": system}


class Bridges:
    def __init__(self, runtime: BeyinRuntime) -> None:
        self.runtime = runtime
        self.vault = runtime.vault

    def environment(self, side: str) -> dict[str, Any]:
        return {"available": self.runtime.available} if side == "wsl" else windows_environment()

    def config_path(self, side: str, harness: str) -> Path:
        if side == "windows":
            environment = windows_environment()
            if not environment["available"]:
                raise BridgeError("bridge_failed")
            home = environment["profile"]
            directory = home / (".claude" if harness == "claude" else ".codex")
        else:
            variable = "CLAUDE_CONFIG_DIR" if harness == "claude" else "CODEX_HOME"
            directory = Path(os.environ.get(variable) or Path.home() / (".claude" if harness == "claude" else ".codex"))
        return directory / ("settings.json" if harness == "claude" else "hooks.json")

    def get_status(self, side: str, harness: str) -> dict[str, Any]:
        return status(self.config_path(side, harness), side, self.vault)

    def listing(self) -> dict[str, Any]:
        result = {}
        for side in ("wsl", "windows"):
            environment = self.environment(side)
            result[side] = {"available": environment["available"]}
            if not environment["available"]:
                if "reason" in environment:
                    result[side]["reason"] = environment["reason"]
                continue
            for harness in HARNESSES:
                result[side][harness] = self.get_status(side, harness)
        return result

    def preview(self, side: str, harness: str, texts: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
        environment = windows_environment()
        if not self.environment(side)["available"]:
            raise BridgeError("bridge_failed")
        roots = check_roots(texts, side, vault=self.vault, windows_profile=environment.get("profile"))
        path = self.config_path(side, harness)
        stamp = fingerprint(path)
        data = read_config(path)
        existing = status(path, side, self.vault, data)
        preview = self.runtime.bridge_preview(harness, roots)
        if side == "windows":
            preview = windows_preview(preview, self.vault, environment["distro"], environment["system_root"])
        try:
            _, removed, kept, added = merge_hooks(data, preview)
        except (TypeError, AttributeError, KeyError):
            raise BridgeError("bridge_failed") from None
        if fingerprint(path) != stamp:
            raise BridgeError("bridge_config_changed")
        readable = copy.deepcopy(preview)
        if side == "windows":
            for hook in iter_hooks(readable):
                hook["command"] = decoded_command(hook["command"])
        response = {"config": existing["config"], "existing": existing, "remove": removed,
                    "keep": kept, "add": added, "roots": [to_windows(root) if side == "windows" else str(root) for root in roots],
                    "hooks": readable.get("hooks", {})}
        entry = {"side": side, "harness": harness, "roots": roots, "path": path, "stamp": stamp, "preview": preview}
        return response, entry
