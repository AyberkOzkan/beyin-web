# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import re
import unittest

from tests.support import REPO_ROOT


class CIWorkflowTests(unittest.TestCase):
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
