# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Project root validation shared by both agent hosts."""
from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path


def to_wsl(text: str) -> str:
    if re.match(r"^[A-Za-z]:[\\/]", text):
        return "/mnt/" + text[0].lower() + "/" + text[3:].replace("\\", "/")
    return text


def to_windows(text: str | Path) -> str:
    value = str(text)
    match = re.fullmatch(r"/mnt/([a-zA-Z])(?:/(.*))?", value)
    if match:
        return match[1].upper() + ":\\" + (match[2] or "").replace("/", "\\")
    return value


def local_path(text: str) -> Path:
    """Resolve paths in the filesystem of the server running the operation."""
    return Path(to_windows(text) if os.name == "nt" else to_wsl(text))


def check_root(
    text: str, side: str, *, vault: Path | None = None,
    windows_profile: Path | None = None,
) -> Path:
    if not text or len(text) > 4096 or any(unicodedata.category(c) == "Cc" for c in text):
        raise ValueError("root_invalid")
    path = local_path(text)
    if not path.is_absolute():
        raise ValueError("root_relative")
    if path.is_symlink():
        raise ValueError("root_symlink")
    if path == Path.home():
        raise ValueError("root_too_broad")
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        raise ValueError("root_missing") from None
    if not resolved.is_dir():
        raise ValueError("root_not_directory")
    if re.match(r"^/mnt/[a-zA-Z]/", resolved.as_posix()):
        from .windows_shim import disk_spelling
        resolved = Path(disk_spelling(str(resolved)))
    forbidden = [Path(resolved.anchor), Path("/mnt"), Path("/home"), Path.home().resolve()]
    if windows_profile is not None:
        forbidden.append(windows_profile.resolve())
    if (re.fullmatch(r"/mnt/[A-Za-z]", resolved.as_posix()) or
            any(target == resolved or target.is_relative_to(resolved) for target in forbidden)):
        raise ValueError("root_too_broad")
    if vault is not None:
        actual_vault = vault.resolve()
        if resolved.is_relative_to(actual_vault) or actual_vault.is_relative_to(resolved):
            raise ValueError("root_vault")
    if side == "windows" and not re.match(r"^/mnt/[a-zA-Z]/.+", to_wsl(str(resolved))):
        raise ValueError("root_not_windows")
    return resolved


def check_roots(
    texts: list[str], side: str, *, vault: Path, windows_profile: Path | None = None,
) -> list[Path]:
    if len(texts) > 16:
        raise RootError(16, "root_too_many")
    result: list[Path] = []
    for index, text in enumerate(texts):
        try:
            root = check_root(text, side, vault=vault, windows_profile=windows_profile)
        except ValueError as error:
            raise RootError(index, str(error)) from None
        if root not in result:
            result.append(root)
    return result


class RootError(ValueError):
    def __init__(self, index: int, reason: str) -> None:
        self.index = index
        self.reason = reason
        super().__init__("bad_root")
