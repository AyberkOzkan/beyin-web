# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import json
import re
import unittest

from tests.support import REPO_ROOT


class CIWorkflowTests(unittest.TestCase):
    def test_each_job_installs_static_tools_before_checks(self) -> None:
        text = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        for job in ("quick", "full"):
            with self.subTest(job=job):
                match = re.search(r"^  " + job + r":\n(?P<body>.*?)(?=^  \w+:|\Z)", text, re.M | re.S)
                self.assertIsNotNone(match)
                body = match["body"]
                setup = body.index("uses: actions/setup-node@")
                install = body.index("- run: npm ci --no-audit --no-fund")
                check = body.index("scripts/check.py")
                self.assertLess(setup, install)
                self.assertLess(install, check)

    def test_static_tool_versions_are_exact(self) -> None:
        data = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8-sig"))
        self.assertTrue(data["private"])
        dependencies = data["devDependencies"]
        self.assertTrue(dependencies)
        for name, version in dependencies.items():
            with self.subTest(package=name):
                self.assertRegex(version, r"^\d+\.\d+\.\d+$")

    def test_lockfile_uses_only_npm_registry(self) -> None:
        path = REPO_ROOT / "package-lock.json"
        self.assertTrue(path.is_file())
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        self.assertEqual(data["lockfileVersion"], 3)
        resolved: list[str] = []

        def collect(value: object) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    if key == "resolved":
                        self.assertIsInstance(item, str)
                        resolved.append(item)
                    else:
                        collect(item)
            elif isinstance(value, list):
                for item in value:
                    collect(item)

        collect(data)
        self.assertTrue(resolved)
        for address in resolved:
            with self.subTest(address=address):
                self.assertTrue(address.startswith("https://registry.npmjs.org/"))

    def test_workflow_permissions_actions_and_checks(self) -> None:
        text = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("permissions:", text)
        self.assertIn("contents: read", text)
        self.assertNotIn("secrets.", text)
        self.assertIn("check.py quick --strict", text)
        self.assertIn("check.py full --strict", text)
        actions = re.findall(r"^\s*-?\s*uses:\s*(.+)$", text, re.M)
        self.assertTrue(actions)
        for action in actions:
            with self.subTest(action=action):
                # Pinned to a full commit; the comment names the release it came from.
                self.assertRegex(action, r"^actions/(?:checkout|setup-python|setup-node|upload-artifact)@[a-f0-9]{40} # v\d+\.\d+\.\d+$")
