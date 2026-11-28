# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Open vault paths through directory descriptors without following symlinks."""
from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path


def supported() -> bool:
    return (os.name != "nt" and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")
            and os.open in os.supports_dir_fd)


def _validate(parts: Sequence[str]) -> None:
    if any(part in {"", ".", ".."} or "/" in part for part in parts):
        raise ValueError("unsafe_path")


def open_dir(root: Path, parts: Sequence[str]) -> int:
    _validate(parts)
    current = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts:
            following = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            os.close(current)
            current = following
        return current
    except BaseException:
        os.close(current)
        raise


def open_file(root: Path, relative: str, flags: int, mode: int = 0o600) -> int:
    parts = relative.split("/")
    _validate(parts)
    directory = open_dir(root, parts[:-1])
    try:
        return os.open(parts[-1], flags | os.O_NOFOLLOW, mode, dir_fd=directory)
    finally:
        os.close(directory)
