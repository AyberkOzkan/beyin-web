# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path
from tests.support import REPO_ROOT

ROOT = REPO_ROOT
MARKER = re.compile(r"^(<{7}|>{7})(?: |$)|^={7}$", re.MULTILINE)


class ConflictMarkerTests(unittest.TestCase):
    """A three-way apply that leaves markers must not reach a commit unseen."""

    def test_tracked_text_files_have_no_merge_markers(self) -> None:
        try:
            listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git is not available")
        found = []
        for name in filter(None, listed.decode("utf-8").split("\0")):
            path = ROOT / name
            if path.suffix.lower() not in {".md", ".py", ".js", ".mjs", ".css", ".json", ".html", ".cmd", ".txt"} and name != "scripts/beyin-web":
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            if MARKER.search(text.replace("\r\n", "\n")):
                found.append(name)
        self.assertEqual(found, [])
