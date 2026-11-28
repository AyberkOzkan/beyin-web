# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from beyin_web.domain.supersedes import resolve_supersedes
from beyin_web.vault.records import Record, build_record


class SupersedesTests(unittest.TestCase):
    def record(self, path: str, **meta: object) -> Record:
        record, warning = build_record(path, meta, "# Note\n", datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.assertIsNone(warning)
        self.assertIsNotNone(record)
        assert record is not None
        return record

    def test_exact_resolution_forms(self) -> None:
        old = self.record("notes/Old.md", id="explicit-ID")
        for value in ("explicit-ID", "notes/Old.md", "notes/Old", "[[notes/Old|Alias]]",
                      "[[notes/Old.md]]", "/NOTES/OLD.MD/", "notes\\Old.md", "Old", "OLD.md"):
            with self.subTest(value=value):
                new = self.record("notes/new.md", supersedes=value)
                self.assertEqual(resolve_supersedes({old.rid: old, new.rid: new}), {old.rid: new.rid})

    def test_id_precedes_path_and_wikilink(self) -> None:
        identified = self.record("identified.md", id="notes/old.md")
        old = self.record("notes/old.md")
        new = self.record("new.md", supersedes="notes/old.md")
        self.assertEqual(resolve_supersedes([identified, old, new]), {identified.rid: new.rid})

    def test_duplicate_basename_and_substrings_do_not_resolve(self) -> None:
        old = self.record("notes/old.md")
        duplicate = self.record("other/old.md")
        new = self.record("new.md", supersedes=["old", "ote", "notes/ol"])
        self.assertEqual(resolve_supersedes([old, duplicate, new]), {})

    def test_full_path_precedes_duplicate_basename(self) -> None:
        old = self.record("notes/old.md")
        duplicate = self.record("other/old.md")
        new = self.record("new.md", supersedes="[[notes/old|Alias]]")
        self.assertEqual(resolve_supersedes([old, duplicate, new]), {old.rid: new.rid})

    def test_list_and_replacement_chain_keep_direct_targets(self) -> None:
        first = self.record("first.md")
        second = self.record("second.md")
        replacement = self.record("replacement.md", supersedes=["first", "second"])
        latest = self.record("latest.md", supersedes="replacement")
        self.assertEqual(resolve_supersedes([first, second, replacement, latest]), {
            first.rid: replacement.rid, second.rid: replacement.rid, replacement.rid: latest.rid,
        })

    def test_invalid_values_are_ignored(self) -> None:
        old = self.record("old.md")
        for value in (None, 42, True, {"old": "old"}, [42, None, False]):
            with self.subTest(value=value):
                new = self.record("new.md", supersedes=value)
                self.assertEqual(resolve_supersedes([old, new]), {})
        new = self.record("new.md", supersedes=[42, "old"])
        self.assertEqual(resolve_supersedes([old, new]), {old.rid: new.rid})

    def test_self_reference_does_not_supersede(self) -> None:
        record = self.record("self.md", id="self-id", supersedes=["self-id", "self.md", "[[self]]"])
        self.assertEqual(resolve_supersedes([record]), {})

    def test_cycles_do_not_supersede(self) -> None:
        a = self.record("a.md", supersedes="b")
        b = self.record("b.md", supersedes="a")
        self.assertEqual(resolve_supersedes([a, b]), {})
        c = self.record("c.md", supersedes="b")
        a = replace(a, meta={"supersedes": "c"})
        self.assertEqual(resolve_supersedes([a, b, c]), {})

    def test_cycle_edges_do_not_hide_an_external_replacement(self) -> None:
        a = self.record("a.md", supersedes="b")
        b = self.record("b.md", supersedes="a")
        c = self.record("c.md", supersedes="a")
        self.assertEqual(resolve_supersedes([a, b, c]), {a.rid: c.rid})

    def test_untrusted_cannot_supersede_or_be_superseded(self) -> None:
        for meta in ({"trust": "untrusted"}, {"trusted": False}, {"kind": "untrusted"}):
            with self.subTest(meta=meta):
                old = self.record("old.md")
                new = self.record("new.md", supersedes="old", **meta)
                self.assertEqual(resolve_supersedes([old, new]), {})
                old = self.record("old.md", **meta)
                new = self.record("new.md", supersedes="old")
                self.assertEqual(resolve_supersedes([old, new]), {})

    def test_newest_replacement_wins(self) -> None:
        old = self.record("old.md")
        first = self.record("first.md", supersedes="old")
        newest = replace(self.record("newest.md", supersedes="old"), mtime=old.mtime + timedelta(days=1))
        self.assertEqual(resolve_supersedes([old, newest, first]), {old.rid: newest.rid})
        self.assertEqual(resolve_supersedes([first, old, newest]), {old.rid: newest.rid})


if __name__ == "__main__":
    unittest.main()
