# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from beyin_web.vault import safe_open


class SafeOpenTests(unittest.TestCase):
    def test_open_file_rejects_traversal_before_opening_on_every_platform(self) -> None:
        for relative in ("../note.md", "notes/../note.md", "notes/..", "", "/note.md", "notes//note.md",
                         "./note.md", "notes/."):
            with self.subTest(relative=relative), \
                    patch.object(safe_open.os, "open", side_effect=AssertionError("Unexpected open")), \
                    self.assertRaises(ValueError):
                safe_open.open_file(Path("unused"), relative, os.O_RDONLY)

    def test_open_dir_rejects_invalid_components_before_opening(self) -> None:
        for part in ("", ".", "..", "a/b"):
            with self.subTest(part=part), \
                    patch.object(safe_open.os, "open", side_effect=AssertionError("Unexpected open")), \
                    self.assertRaises(ValueError):
                safe_open.open_dir(Path("unused"), [part])

    @unittest.skipUnless(safe_open.supported(), "Directory descriptors required")
    def test_open_dir_accepts_real_directories_and_rejects_parent_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "vault"
            (root / "a/b").mkdir(parents=True)
            descriptor = safe_open.open_dir(root, ["a", "b"])
            try:
                self.assertEqual(os.fstat(descriptor).st_ino, (root / "a/b").stat().st_ino)
            finally:
                os.close(descriptor)
            outside = Path(temporary) / "outside"
            (outside / "b").mkdir(parents=True)
            (root / "a").rename(root / "original-a")
            (root / "a").symlink_to(outside, target_is_directory=True)
            with self.assertRaises(OSError):
                safe_open.open_dir(root, ["a", "b"])

    @unittest.skipUnless(safe_open.supported(), "Directory descriptors required")
    def test_failed_opens_close_the_directory_descriptors(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "a").mkdir()
            original = os.open
            descriptors: list[int] = []

            def opened(path: str | Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
                descriptor = original(path, flags, mode, dir_fd=dir_fd)
                descriptors.append(descriptor)
                return descriptor

            for open_path in (lambda: safe_open.open_dir(root, ["a", "missing"]),
                              lambda: safe_open.open_file(root, "a/missing.md", os.O_RDONLY)):
                with self.subTest(open_path=open_path), patch.object(safe_open.os, "open", side_effect=opened):
                    with self.assertRaises(OSError):
                        open_path()
                for descriptor in descriptors:
                    with self.assertRaises(OSError):
                        os.fstat(descriptor)
                descriptors.clear()

    @unittest.skipUnless(safe_open.supported(), "Directory descriptors required")
    def test_open_file_reads_regular_files_and_rejects_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "notes").mkdir()
            note = root / "notes/note.md"
            note.write_bytes(b"inside")
            descriptor = safe_open.open_file(root, "notes/note.md", os.O_RDONLY)
            with os.fdopen(descriptor, "rb") as stream:
                self.assertEqual(stream.read(), b"inside")
            (root / "notes/link.md").symlink_to(note)
            with self.assertRaises(OSError):
                safe_open.open_file(root, "notes/link.md", os.O_RDONLY)
