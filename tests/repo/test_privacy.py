# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import re
import subprocess
import unittest

from tests.support import REPO_ROOT

USER_PATTERNS = (
    r"C:[\\/]+Users[\\/]+",
    r"/mnt/c/Users/",
    r"/home/",
    r"/Users/",
)
ALLOWED = {s.casefold() for s in ("KULLANICI", "deniz", "USER", "user", "you", "<ad>", "$USER", "%USERNAME%",
                                         # tests/js/handoff.test.mjs plants this name to prove it never leaks
                                         "private-user",
                                         # the synthetic vault's made-up owner (tests/unit/test_obsidian.py)
                                         "Çınar")}
USERNAME = r"(<ad>|[^\\/\s\"'`<>]+)"
FORBIDDEN = "One" + "Drive"


class PrivacyTests(unittest.TestCase):
    def test_tracked_text_has_no_personal_paths_or_cloud_folder(self) -> None:
        try:
            result = subprocess.run(["git", "ls-files", "-z"], cwd=REPO_ROOT,
                                    capture_output=True, check=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("git is unavailable or this is not a repository")
        patterns = [re.compile(prefix + USERNAME, re.I) for prefix in USER_PATTERNS]
        found = []
        for name in filter(None, result.stdout.decode("utf-8").split("\0")):
            path = REPO_ROOT / name
            try:
                with path.open("rb") as stream:
                    prefix = stream.read(8192)
                    if b"\0" in prefix:
                        continue
                    text = (prefix + stream.read()).decode("utf-8-sig", errors="replace")
            except OSError:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                if FORBIDDEN.casefold() in line.casefold() or any(
                    match[1].casefold() not in ALLOWED for pattern in patterns for match in pattern.finditer(line)
                ):
                    found.append(f"{name}:{number}")
        self.assertEqual(found, [], "Personal path/cloud-folder findings (locations only): " + ", ".join(found))
