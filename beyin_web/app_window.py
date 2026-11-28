# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Open the local application in a Chromium app window when available."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
import webbrowser


def find_app_browser(
    platform: str = sys.platform,
    env: Mapping[str, str] = os.environ,
    exists: Callable[[Path], bool] = Path.is_file,
    which: Callable[[str], str | None] = shutil.which,
) -> list[str] | None:
    if platform == "win32" or "WSL_DISTRO_NAME" in env:
        if "WSL_DISTRO_NAME" in env:
            roots = [Path("/mnt/c/Program Files (x86)"), Path("/mnt/c/Program Files")]
        else:
            roots = [Path(env[key]) for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") if env.get(key)]
        for parts in (
            ("Microsoft", "Edge", "Application", "msedge.exe"),
            ("Google", "Chrome", "Application", "chrome.exe"),
            ("BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        ):
            for root in roots:
                candidate = root.joinpath(*parts)
                if exists(candidate):
                    return [str(candidate)]
    elif platform == "darwin":
        for bundle, executable in (
            ("Microsoft Edge", "Microsoft Edge"),
            ("Google Chrome", "Google Chrome"),
            ("Brave Browser", "Brave Browser"),
            ("Chromium", "Chromium"),
        ):
            candidate = Path("/Applications") / f"{bundle}.app" / "Contents" / "MacOS" / executable
            if exists(candidate):
                return [str(candidate)]
    else:
        for name in (
            "microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable",
            "chromium", "chromium-browser", "brave-browser",
        ):
            executable = which(name)
            if executable:
                return [executable]
    return None


def _open_default(address: str) -> None:
    if os.environ.get("WSL_DISTRO_NAME"):
        viewer = shutil.which("wslview")
        if viewer:
            command = [viewer, address]
        else:
            # Not explorer.exe: it takes an address with a query string for a folder and opens Documents (measured).
            handler = shutil.which("rundll32.exe") or "/mnt/c/Windows/System32/rundll32.exe"
            command = [handler, "url.dll,FileProtocolHandler", address]
        subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(address)


def open_address(address: str, app_window: bool = True) -> None:
    if app_window:
        command = find_app_browser()
        if command:
            detached = {"creationflags": subprocess.DETACHED_PROCESS} if sys.platform == "win32" else {"start_new_session": True}
            try:
                subprocess.Popen(
                    [*command, f"--app={address}"], stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detached,
                )
                return
            except OSError:
                pass
    _open_default(address)
