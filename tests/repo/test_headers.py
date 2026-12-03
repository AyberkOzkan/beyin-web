# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from tests.support import REPO_ROOT, repository_path


ROOT = REPO_ROOT
SPDX = "SPDX-License-Identifier: MIT"
COPYRIGHT = "Copyright (c) 2026 Ayberk Özkan"
SOURCE_ROOTS = ("beyin_web/", "scripts/", "tests/", "upstream/")
EXCLUDED_ROOTS = (
    "beyin_web/static/vendor/",
    "tests/fixtures/vault/",
    "tests/fixtures/golden/",
    "beyin_web/static/img/",
)
SOURCE_SUFFIXES = {".py", ".js", ".mjs", ".css", ".html", ".ps1", ".cmd"}


def first_lines(path: Path, count: int = 4) -> list[str]:
    with repository_path(path).open(encoding="utf-8", errors="replace") as stream:
        return [stream.readline().rstrip("\r\n") for _ in range(count)]


class HeaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tracked = subprocess.check_output(
            ["git", "ls-files", "-z"], cwd=ROOT, encoding="utf-8"
        ).split("\0")

    def test_source_headers(self) -> None:
        sources = [
            name
            for name in self.tracked
            if (name.startswith(SOURCE_ROOTS) or name == "eslint.config.mjs")
            and not name.startswith(EXCLUDED_ROOTS)
            and (Path(name).suffix in SOURCE_SUFFIXES or name == "scripts/beyin-web")
        ]
        self.assertTrue(sources)
        for name in sources:
            with self.subTest(path=name):
                lines = first_lines(ROOT / name)
                header = "\n".join(lines)
                self.assertIn(SPDX, header)
                self.assertIn(COPYRIGHT, header)
                if Path(name).suffix == ".html":
                    self.assertEqual(lines[0].lower(), "<!doctype html>")
                if any(line.startswith("#!") for line in lines):
                    self.assertTrue(lines[0].startswith("#!"))
                if name == "scripts/beyin-web":
                    self.assertTrue(lines[0].startswith("#!"))
                if Path(name).suffix == ".cmd":
                    self.assertEqual(lines[0].lower(), "@echo off")

    def test_excluded_files_have_no_project_headers(self) -> None:
        for name in self.tracked:
            if name.startswith(EXCLUDED_ROOTS):
                with self.subTest(path=name):
                    header = "\n".join(first_lines(ROOT / name))
                    self.assertNotIn(SPDX, header)
                    self.assertNotIn(COPYRIGHT, header)

    def test_notice_names_the_license_holder(self) -> None:
        notice_path = ROOT / "NOTICE"
        self.assertTrue(notice_path.is_file())
        notice = notice_path.read_text(encoding="utf-8")
        copyright_line = next(
            line
            for line in first_lines(ROOT / "LICENSE", 5)
            if line.startswith("Copyright (c) ")
        )
        holder = copyright_line.split(" ", 3)[3]
        self.assertIn(holder, notice)
        self.assertIn(COPYRIGHT, notice)
