# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

from beyin_web.http import api
from beyin_web.domain.obsidian import obsidian_uri, obsidian_vault_uri
from beyin_web.vault.records import make_rid
from scripts.update_golden import ENDPOINTS, NOW, TZ, normalize, request, running_server
from tests.support import FIXTURES, make_vault


class APITests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.vault = make_vault(Path(temporary.name))
        environment = patch.dict(os.environ, {"FAKE_BEYIN_MODE": "ok", "FAKE_BEYIN_LOG": "",
                                              "FAKE_BEYIN_SOURCE": "notes/Çınar Projesi.md", "FAKE_BEYIN_TEXT": "Sentetik bağlam"})
        environment.start()
        self.addCleanup(environment.stop)
        self.now = NOW
        context = running_server(self.vault, clock=lambda: self.now)
        self.server = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def payload(self, endpoint: str, expected_status: int = 200) -> dict[str, object]:
        status, headers, body = request(self.server, endpoint)
        self.assertEqual(status, expected_status, body)
        self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
        payload = json.loads(body)
        self.assertIn("generation", payload)
        content = json.dumps(normalize(payload, self.vault), ensure_ascii=False)
        self.assertNotIn(str(self.vault), content)
        self.assertNotIn(self.vault.as_posix(), content)
        return payload

    def test_superseded_summary_and_equal_score_search_order(self) -> None:
        for name in ("atlas-superseded", "atlas-replacement"):
            path = self.vault / "notes" / f"{name}.md"
            path.write_text(path.read_text(encoding="utf-8").replace("kind: note", "kind: fact"), encoding="utf-8")
        old_rid = make_rid("notes/atlas-superseded.md")
        new_rid = make_rid("notes/atlas-replacement.md")
        replacement = {"rid": new_rid, "title": "Sürüm karşılaştırması"}
        self.assertEqual(self.payload("/records/" + old_rid)["superseded_by"], replacement)
        self.assertIsNone(self.payload("/records/" + new_rid)["superseded_by"])
        snapshot = self.server.source.snapshot()
        self.assertEqual(api.record_summary(snapshot.records[old_rid], snapshot)["superseded_by"], replacement)
        self.assertEqual(api.record_summary(snapshot.records[old_rid])["superseded_by"], replacement)
        for records in (
            self.payload("/projects/atlas")["knowledge"],
            [record for group in self.payload("/knowledge")["groups"] for record in group["records"]],
        ):
            summary = next(record for record in records if record["rid"] == old_rid)
            self.assertEqual(summary["superseded_by"], replacement)
        # A newer mtime on the old note must not win an otherwise equal score.
        for name, at in (("atlas-superseded", NOW + timedelta(days=1)), ("atlas-replacement", NOW)):
            os.utime(self.vault / "notes" / f"{name}.md", (at.timestamp(), at.timestamp()))
        results = self.payload("/search?q=" + quote("sürüm karşılaştırması"))["results"]
        self.assertEqual([record["rid"] for record in results], [new_rid, old_rid])
        self.assertEqual(results[1]["superseded_by"], replacement)

    def test_fixture_search_filters_are_not_truncated_by_the_default_limit(self) -> None:
        results = self.payload("/search?q=Atlas")["results"]
        notes = [record for record in results if record["kind"] == "note"]
        filtered = self.payload("/search?q=Atlas&kind=note")["results"]
        self.assertEqual([record["rid"] for record in filtered], [record["rid"] for record in notes])
        scoped = self.payload("/search?q=Atlas&kind=note&project=atlas")["results"]
        self.assertEqual([record["rid"] for record in scoped],
                         [record["rid"] for record in notes if record["project"] == "atlas"])

    def test_strict_task_summary_preserves_evidence_presence(self) -> None:
        snapshot = self.server.source.snapshot()
        rid = make_rid("tasks/atlas-a1.md")
        base = snapshot.records[rid]
        cases = (({}, True), ({"completion": None}, False), ({"evidence": []}, False))
        for evidence, missing in cases:
            with self.subTest(evidence=evidence):
                record = replace(base, meta={**base.meta, "completion_contract": "strict", "status": "done", **evidence})
                altered = replace(snapshot, records={rid: record})
                task = api.build_tasks(altered)[0]
                payload = api.API._task(task, altered)
                self.assertTrue(payload["strict"])
                self.assertIs(payload["strict_missing"], missing)

    def test_all_golden_responses_and_privacy(self) -> None:
        for name, endpoint in ENDPOINTS.items():
            with self.subTest(endpoint=endpoint):
                payload = self.payload(endpoint)
                expected = json.loads((FIXTURES / "golden" / f"{name}.json").read_text(encoding="utf-8"))
                self.assertEqual(normalize(payload, self.vault), expected)
                if name not in {"record", "pulse"}:
                    self.assertNotIn("obsidian://", json.dumps(payload))
                    self.assertNotIn("obsidian_uri", json.dumps(payload))
                self.assertNotIn("GIZLI-SIZINTI-ISARETI", json.dumps(payload))
        snapshot = self.server.source.snapshot()
        for rid in snapshot.records:
            self.assertNotIn("GIZLI-SIZINTI-ISARETI", json.dumps(self.payload("/records/" + rid)))
        self.assertNotIn("GIZLI-SIZINTI-ISARETI", json.dumps(self.payload("/graph?receipts=1&unresolved=1")))

    def test_health_hides_sensitive_or_missing_memory_directory(self) -> None:
        from unittest.mock import patch

        from beyin_web.vault.scan import MarkdownSource

        marker = "GIZLI-SIZINTI-ISARETI"
        directory = "private-memory"
        folder = self.vault / directory
        folder.mkdir()
        (folder / f"{marker}.md").write_text("# Memory\n", encoding="utf-8")
        snapshot = MarkdownSource(self.vault, companion_dir=directory).snapshot()
        for reported_dir in (directory, str(folder), None):
            with self.subTest(directory=reported_dir):
                doctor = {"updates": {"current_version": "test"}, "companion_hygiene": {
                    "directory": reported_dir, "files": {f"{marker}.md": {"chars": 123}},
                }}
                with patch.object(self.server, "runtime") as runtime, \
                        patch.object(self.server.source, "snapshot", return_value=snapshot):
                    runtime.available = True
                    runtime.doctor.return_value = doctor
                    payload = self.payload("/health")
                self.assertIsNone(payload["health_summary"]["memory_files"])
                self.assertIsNone(payload["health_summary"]["companion_dir"])
                self.assertNotIn(marker, json.dumps(payload))

    def test_health_keeps_visible_memory_files_and_filters_hidden_or_absent_ones(self) -> None:
        from unittest.mock import patch

        from beyin_web.vault.scan import MarkdownSource

        marker = "GIZLI-SIZINTI-ISARETI"
        directory = "visible-memory"
        folder = self.vault / directory
        folder.mkdir()
        (folder / "Core.md").write_text("# Visible\n", encoding="utf-8")
        (folder / f"{marker}.md").write_text("---\nvisibility: private\n---\nHidden\n", encoding="utf-8")
        snapshot = MarkdownSource(self.vault, companion_dir=directory).snapshot()
        for reported_dir in (directory, str(folder)):
            with self.subTest(directory=reported_dir):
                doctor = {"updates": {"current_version": "test"}, "companion_hygiene": {
                    "directory": reported_dir, "files": {
                        "Core.md": {"chars": 10, "limit": 100, "over_limit": False},
                        f"{marker}.md": {"chars": 123}, f"{marker}-missing.md": {"chars": 456},
                    },
                }}
                with patch.object(self.server, "runtime") as runtime, \
                        patch.object(self.server.source, "snapshot", return_value=snapshot):
                    runtime.available = True
                    runtime.doctor.return_value = doctor
                    payload = self.payload("/health")
                self.assertEqual(payload["health_summary"]["companion_dir"], directory)
                self.assertEqual(payload["health_summary"]["memory_files"], {
                    "Core.md": {"chars": 10, "limit": 100, "over_limit": False},
                })
                self.assertNotIn(marker, json.dumps(payload))

    def test_invalid_session_card_does_not_break_journal_day(self) -> None:
        from unittest.mock import patch

        from beyin_web.vault.scan import MarkdownSource

        directory = "visible-memory"
        folder = self.vault / directory
        folder.mkdir()
        (folder / "Last-Session.md").write_text(
            "## 2026-02-30 · a: b\n- **Not:** Invalid\n"
            "## 2026-02-28 · Valid\n- **Not:** Kept\n", encoding="utf-8",
        )
        snapshot = MarkdownSource(self.vault, companion_dir=directory).snapshot()
        with patch.object(self.server.source, "snapshot", return_value=snapshot):
            self.payload("/journal/days/2026-02-28")

    def home_since(self, at: datetime) -> dict[str, object]:
        return self.payload("/home?since=" + quote(at.isoformat()))["since"]

    def since_file(self, path: str, content: str, at: datetime) -> str:
        target = self.vault / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        os.utime(target, (at.timestamp(), at.timestamp()))
        return make_rid(path)

    def since_receipt(self, name: str, at: datetime) -> str:
        return self.since_file(f"receipts/since-{name}.md",
                               f'---\nkind: receipt\ncreated_at: "{at.isoformat()}"\n'
                               'refs: ["notes/atlas.md"]\n---\nIncoming work. Next sentence.\n',
                               NOW - timedelta(days=40))

    def test_home_since_filters_creation_and_modification_times(self) -> None:
        self.assertIsNone(self.payload("/home")["since"])
        at = NOW - timedelta(minutes=15)
        receipt = self.since_receipt("new", at + timedelta(minutes=1))
        self.since_receipt("equal", at)
        self.since_receipt("old", at - timedelta(seconds=1))
        note = self.vault / "notes/atlas.md"
        note_rid = self.since_file("notes/atlas.md", note.read_text(encoding="utf-8") + "\nUpdated.\n",
                                   at + timedelta(minutes=2))
        self.since_file("notes/since-equal.md", "# At the boundary\n", at)
        self.since_file("notes/since-old.md", "# Older\n", at - timedelta(seconds=1))
        for name, header in (("habit", "kind: habit"), ("index", "generated: true"),
                             ("rejected", "kind: inference\nvalidity: rejected"), ("private", "visibility: private")):
            self.since_file(f"notes/since-{name}.md", f"---\n{header}\n---\n# Excluded\n", NOW)
        companion = self.vault / "🔮 850-Companion/Core.md"
        os.utime(companion, (NOW.timestamp(), NOW.timestamp()))
        window = self.home_since(at)
        self.assertEqual(window["at"], at.isoformat())
        self.assertFalse(window["clamped"])
        self.assertEqual(window["receipts"]["total"], 1)
        self.assertEqual([item["rid"] for item in window["receipts"]["items"]], [receipt])
        self.assertEqual(window["changed"]["total"], 1)
        self.assertEqual([item["rid"] for item in window["changed"]["items"]], [note_rid])
        project_receipt = self.payload("/projects/atlas")["receipts"][0]
        self.assertEqual(window["receipts"]["items"][0], project_receipt)
        summary = {key: self.payload("/records/" + note_rid)[key] for key in window["changed"]["items"][0]}
        self.assertEqual(window["changed"]["items"][0], summary)
        self.assertEqual(window["unreceipted"], {"total": 0, "items": []})

    def test_home_since_unreceipted_excludes_only_mentions_in_the_window(self) -> None:
        at = NOW - timedelta(minutes=15)
        note = self.vault / "notes/atlas.md"
        mentioned = self.since_file("notes/atlas.md", note.read_text(encoding="utf-8") + "\nUpdated.\n",
                                    at + timedelta(minutes=1))
        silent = self.since_file("notes/since-silent.md", "# Silent change\n", at + timedelta(minutes=2))
        self.since_receipt("old-mention", at - timedelta(seconds=1))
        before = self.home_since(at)
        self.assertEqual(before["unreceipted"], before["changed"])
        self.assertEqual([item["rid"] for item in before["unreceipted"]["items"]], [silent, mentioned])
        self.since_receipt("new-mention", at + timedelta(minutes=3))
        after = self.home_since(at)
        self.assertEqual(after["changed"], before["changed"])
        self.assertEqual(after["unreceipted"], {"total": 1, "items": [before["changed"]["items"][0]]})

    def test_home_since_unreceipted_uses_receipts_beyond_the_item_limit(self) -> None:
        at = NOW - timedelta(minutes=15)
        note = self.vault / "notes/atlas.md"
        mentioned = self.since_file("notes/atlas.md", note.read_text(encoding="utf-8") + "\nUpdated.\n",
                                    at + timedelta(seconds=1))
        oldest = self.since_receipt("oldest-mention", at + timedelta(seconds=1))
        for index in range(10):
            timestamp = at + timedelta(seconds=index + 2)
            self.since_file(f"receipts/since-unrelated-{index}.md",
                            f'---\nkind: receipt\ncreated_at: "{timestamp.isoformat()}"\n---\nUnrelated work.\n',
                            NOW - timedelta(days=40))
        window = self.home_since(at)
        self.assertEqual(window["receipts"]["total"], 11)
        self.assertNotIn(oldest, [item["rid"] for item in window["receipts"]["items"]])
        self.assertEqual([item["rid"] for item in window["changed"]["items"]], [mentioned])
        self.assertEqual(window["unreceipted"], {"total": 0, "items": []})

    def test_home_since_totals_sorting_and_ten_item_limit(self) -> None:
        at = NOW - timedelta(minutes=15)
        notes, receipts = [], []
        for index in range(12):
            timestamp = at + timedelta(seconds=index + 1)
            notes.append(self.since_file(f"notes/since-{index:02}.md", f"# Change {index}\n", timestamp))
            receipts.append(self.since_receipt(str(index), timestamp))
        window = self.home_since(at)
        for key, rids in (("receipts", receipts), ("changed", notes), ("unreceipted", notes)):
            self.assertEqual(window[key]["total"], 12)
            self.assertEqual([item["rid"] for item in window[key]["items"]], list(reversed(rids))[:10])

    def test_home_since_clamps_to_thirty_days(self) -> None:
        cutoff = NOW - timedelta(days=30)
        old = self.since_file("notes/since-old.md", "# Too old\n", cutoff - timedelta(seconds=1))
        equal = self.since_file("notes/since-equal.md", "# At cutoff\n", cutoff)
        new = self.since_file("notes/since-new.md", "# Within window\n", cutoff + timedelta(seconds=1))
        self.since_receipt("old", cutoff - timedelta(seconds=1))
        self.since_receipt("equal", cutoff)
        fresh = self.since_receipt("new", cutoff + timedelta(seconds=1))
        clamped = self.home_since(NOW - timedelta(days=90))
        exact = self.home_since(cutoff)
        self.assertTrue(clamped["clamped"])
        self.assertFalse(exact["clamped"])
        self.assertEqual(clamped, {**exact, "clamped": True})
        self.assertEqual(clamped["at"], cutoff.isoformat())
        # More than ten fixture notes are in range: totals still expose an incorrect boundary filter.
        snapshot = self.server.source.snapshot()
        expected = [record for record in snapshot.records.values()
                    if api.classify(record) not in {"index", "rejected", "memory", "receipt"}
                    and record.kind != "habit" and record.rid not in {old, equal}]
        self.assertIn(new, [record.rid for record in expected])
        self.assertEqual(clamped["changed"]["total"], len(expected))
        self.assertEqual(clamped["receipts"]["total"], 7)
        self.assertIn(fresh, [item["rid"] for item in clamped["receipts"]["items"]])

    def test_home_since_future_window_is_empty(self) -> None:
        at = NOW + timedelta(days=1)
        self.since_file("notes/since-future.md", "# Future mtime\n", at + timedelta(hours=1))
        self.since_receipt("future", at + timedelta(hours=1))
        window = self.home_since(at)
        self.assertEqual(window, {"at": at.isoformat(), "clamped": False,
                                  "receipts": {"total": 0, "items": []}, "changed": {"total": 0, "items": []},
                                  "unreceipted": {"total": 0, "items": []}})

    def test_home_since_validates_timezone_and_parameters(self) -> None:
        for raw in ("", "garbage", "2026-01-12", "2026-01-12T12:00:00", "2026-13-12T12:00:00Z",
                    "2026-01-12T12:00:00+25:00"):
            with self.subTest(since=raw):
                error = self.payload("/home?since=" + quote(raw), 400)["error"]
                self.assertEqual(error, {"code": "bad_request", "message": "invalid_parameter: since"})
        self.assertEqual(self.payload("/home?since=2026-01-12T12:00:00Z")["since"]["at"], "2026-01-12T12:00:00+00:00")
        for query in ("other=1", "since=2026-01-12T12:00:00Z&since=2026-01-12T12:00:00Z"):
            self.assertEqual(self.payload("/home?" + query, 400)["error"]["code"], "bad_request")

    def test_home_since_etags_include_the_window(self) -> None:
        first = "/home?since=" + quote((NOW - timedelta(days=1)).isoformat())
        second = "/home?since=" + quote((NOW - timedelta(days=2)).isoformat())
        _, headers, first_body = request(self.server, first)
        status, same_headers, body = request(self.server, first, headers["ETag"])
        self.assertEqual((status, body), (304, b""))
        self.assertEqual(same_headers["ETag"], headers["ETag"])
        status, other_headers, other_body = request(self.server, second, headers["ETag"])
        self.assertEqual(status, 200)
        self.assertNotEqual(other_headers["ETag"], headers["ETag"])
        self.assertNotEqual(json.loads(first_body)["since"]["at"], json.loads(other_body)["since"]["at"])
        status, absent_headers, _ = request(self.server, "/home", headers["ETag"])
        self.assertEqual(status, 200)
        self.assertNotEqual(absent_headers["ETag"], headers["ETag"])

    def test_record_obsidian_uri_uses_server_vault_and_encodes_paths(self) -> None:
        for path in ("notes/atlas.md", "notes/Çınar Projesi.md"):
            with self.subTest(path=path):
                payload = self.payload("/records/" + make_rid(path))
                self.assertEqual(payload["obsidian_uri"], obsidian_uri(str(self.server.settings.vault), path))
                if "Çınar" in path:
                    self.assertIn("%C3%87%C4%B1nar%20Projesi.md", payload["obsidian_uri"])
        self.assertEqual(self.payload("/records/" + make_rid("notes/gizli.md"), 404)["error"]["code"], "not_found")

    def test_private_receipt_title_never_leaks(self) -> None:
        marker = "PRIVATE-RECEIPT-TITLE"
        path = "receipts/" + "f" * 64 + ".md"
        (self.vault / path).write_text(
            '---\nkind: receipt\nvisibility: private\ncreated_at: "2026-01-12T12:00:00+03:00"\n---\n'
            + marker + ".\n", encoding="utf-8",
        )
        for endpoint in (*ENDPOINTS.values(), "/graph?receipts=1&unresolved=1",
                         "/search?q=" + marker, "/records/" + make_rid(path)):
            with self.subTest(endpoint=endpoint):
                status = 404 if endpoint == "/records/" + make_rid(path) else 200
                self.assertNotIn(marker, json.dumps(self.payload(endpoint, status)))
        for rid in self.server.source.snapshot().records:
            self.assertNotIn(marker, json.dumps(self.payload("/records/" + rid)))

    def test_sensitive_sources_withhold_receipts_across_endpoints(self) -> None:
        endpoints = (*ENDPOINTS.values(), "/graph?receipts=1&unresolved=1&connected_only=0", "/goals")
        before_hidden = self.payload("/health")["hidden_private"]
        hidden = {
            "Müşteriler/CLIENT-FILENAME.md": "---\nkind: fact\nproject: CLIENT-PROJECT\n---\n# CLIENT-TITLE\n\nCLIENT-BODY\n",
            "notes/Finans/2026/FINANCE-FILENAME.md": "---\nvisibility: private\n---\n# FINANCE-TITLE\n\nFINANCE-BODY\n",
            "notes/PRIVATE-FILENAME.md": "---\nvisibility: private\n---\n# PRIVATE-TITLE\n\nPRIVATE-BODY\n",
            "receipts/client-source.md": '---\nkind: receipt\ncreated_at: "2026-01-12T12:00:00+03:00"\nunsupported: |\n  partial\n'
                                         'refs: ["notes/atlas.md", "Müşteriler/CLIENT-FILENAME", "FINANCE-FILENAME.md"]\n---\n'
                                         'CLIENT-RECEIPT-SUMMARY\nÖğrenilen: CLIENT-LEARNED\n',
            "receipts/private-source.md": '---\nkind: receipt\ncreated_at: "2026-01-12T12:00:00+03:00"\n'
                                          'refs: ["PRIVATE-FILENAME"]\n---\nPRIVATE-SOURCE-SUMMARY\n',
        }
        for relative, text in hidden.items():
            path = self.vault / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        forbidden = (*tuple(path for path in hidden if not path.startswith("receipts/")), "CLIENT-FILENAME", "FINANCE-FILENAME", "PRIVATE-FILENAME", "PRIVATE-TITLE", "PRIVATE-BODY", "CLIENT-PROJECT", "CLIENT-TITLE", "CLIENT-BODY", "FINANCE-TITLE", "FINANCE-BODY",
                     "CLIENT-RECEIPT-SUMMARY", "CLIENT-LEARNED", "PRIVATE-SOURCE-SUMMARY")
        private_searches = {"/search?q=" + quote(value) for value in forbidden}
        for endpoint in (*endpoints, *sorted(private_searches),
                         *("/records/" + make_rid(path) for path in hidden)):
            with self.subTest(endpoint=endpoint):
                status = 404 if endpoint.startswith("/records/") and any(endpoint.endswith(make_rid(path)) for path in hidden if not path.startswith("receipts/")) else 200
                payload = self.payload(endpoint, status)
                encoded = json.dumps(payload, ensure_ascii=False)
                for value in forbidden:
                    self.assertNotIn(value, encoded)
                if endpoint in private_searches:
                    self.assertEqual(payload["results"], [])
        self.assertEqual(self.payload("/health")["hidden_private"], before_hidden + 3)
        snapshot = self.server.source.snapshot()
        client_rid = make_rid("receipts/client-source.md")
        private_rid = make_rid("receipts/private-source.md")
        expected_counts = {client_rid: 2, private_rid: 1}
        for rid, count in expected_counts.items():
            record = snapshot.records[rid]
            self.assertEqual(record.body, "")
            self.assertEqual(record.excerpt, "")
            self.assertEqual(record.meta["withheld_private"], count)

        def receipt_items(value: object) -> list[dict[str, object]]:
            if isinstance(value, dict):
                found = [value] if "summary" in value and "withheld_private" in value else []
                return found + [item for child in value.values() for item in receipt_items(child)]
            if isinstance(value, list):
                return [item for child in value for item in receipt_items(child)]
            return []

        related = {
            ENDPOINTS["journal_day"]: {client_rid, private_rid},
            ENDPOINTS["project"]: {client_rid},
            "/home?since=2026-01-01T00:00:00%2B03:00": {client_rid, private_rid},
        }
        for endpoint, expected_rids in related.items():
            payload = self.payload(endpoint)
            seen: set[str] = set()
            for receipt in receipt_items(payload):
                if receipt["rid"] in expected_counts:
                    self.assertEqual(receipt["summary"], "")
                    self.assertIsNone(receipt["learned"])
                    self.assertEqual(receipt["withheld_private"], expected_counts[receipt["rid"]])
                    seen.add(receipt["rid"])
            self.assertEqual(seen, expected_rids, endpoint)
            for value in forbidden:
                self.assertNotIn(value, json.dumps(payload, ensure_ascii=False))
        for rid in self.server.source.snapshot().records:
            encoded = json.dumps(self.payload("/records/" + rid), ensure_ascii=False)
            for value in forbidden:
                self.assertNotIn(value, encoded)

    def test_all_untrusted_markers_remain_visible_with_unchanged_record_metadata(self) -> None:
        before = self.payload("/health")["hidden_private"]
        cases = {
            "untrusted.md": ({"trust": "untrusted"}, "trust: untrusted"),
            "trusted-false.md": ({"trusted": False}, "trusted: false"),
            "trusted-false-json.md": ({"trusted": False}, '{"trusted": false}'),
            "status-untrusted.md": ({"status": "untrusted"}, "status: untrusted"),
            "kind-untrusted.md": ({"kind": "untrusted"}, "kind: untrusted"),
        }
        for name, (_, frontmatter) in cases.items():
            (self.vault / "notes" / name).write_text(f"---\n{frontmatter}\n---\n# {name}\nVISIBLE-TRUST-BODY\n",
                                                   encoding="utf-8")
        for name, (meta, _) in cases.items():
            record = self.payload("/records/" + make_rid("notes/" + name))
            self.assertEqual(record["kind"], meta.get("kind", "note"))
            self.assertEqual(record["meta"], {key: value for key, value in meta.items() if key != "kind"})
            self.assertIn("VISIBLE-TRUST-BODY", record["body"])
            self.assertEqual(set(record), set(self.payload(ENDPOINTS["record"])))
        results = self.payload("/search?q=VISIBLE-TRUST-BODY")["results"]
        self.assertEqual({record["rid"] for record in results}, {make_rid("notes/" + name) for name in cases})
        self.assertEqual(self.payload("/health")["hidden_private"], before)

    def test_receipt_prefix_tracks_visible_projects_and_preserves_explicit_titles(self) -> None:
        body = "roundtrip: **Başlıkla** aranabilen çalışma tamamlandı. Devam."
        title = "Başlıkla aranabilen çalışma tamamlandı"
        path = "receipts/" + "a" * 64 + ".md"
        receipt = self.vault / path
        header = '---\nkind: receipt\ncreated_at: "2026-01-12T12:00:00+03:00"\n'
        receipt.write_text(header + "---\n" + body, encoding="utf-8")
        rid = make_rid(path)
        self.assertEqual(self.payload("/records/" + rid)["title"], "roundtrip: " + title)
        project = self.vault / "notes" / "roundtrip.md"
        project.write_text("---\nproject: roundtrip\n---\n# Roundtrip\n", encoding="utf-8")
        record = self.payload("/records/" + rid)
        self.assertEqual(record["title"], title)
        snapshot = self.server.source.snapshot()
        self.assertIs(self.server.source.snapshot(), snapshot)
        self.assertEqual(snapshot.records[rid].title, title)
        results = self.payload("/search?q=" + quote("Başlıkla"))["results"]
        self.assertEqual(next(item["title"] for item in results if item["rid"] == rid), title)
        graph = self.payload("/graph?receipts=1&connected_only=0")
        self.assertEqual(next(item["title"] for item in graph["nodes"] if item["id"] == rid), title)
        project.unlink()
        self.assertEqual(self.payload("/records/" + rid)["title"], "roundtrip: " + title)
        project.write_text("---\nproject: roundtrip\nvisibility: private\n---\n# Gizli\n", encoding="utf-8")
        self.assertEqual(self.payload("/records/" + rid)["title"], "roundtrip: " + title)
        project.write_text("---\nproject: roundtrip\n---\n# Roundtrip\n", encoding="utf-8")
        receipt.write_text(header + 'title: "roundtrip: Özel başlık"\n---\n' + body, encoding="utf-8")
        self.assertEqual(self.payload("/records/" + rid)["title"], "roundtrip: Özel başlık")

    def test_normalize_rejects_wrong_vault_without_exposing_uri(self) -> None:
        payload = self.payload(ENDPOINTS["record"])
        with self.assertRaisesRegex(RuntimeError, "^invalid obsidian_uri$"):
            normalize({**payload, "obsidian_uri": obsidian_uri("/elsewhere", payload["path"])}, self.vault)
        self.assertEqual(payload["obsidian_uri"], obsidian_uri(str(self.vault), payload["path"]))

    def test_pulse_stamp_refreshes_cached_doctor(self) -> None:
        from types import SimpleNamespace

        runtime = self.server.runtime
        doctor = runtime.doctor()
        stamp = self.vault / ".beyin-version"
        stamp.write_text("3.9.0\n", encoding="utf-8")
        runtime.forget_doctor()

        def run_doctor(*args: object) -> dict[str, object]:
            return {**doctor, "updates": {**doctor["updates"],
                    "current_version": runtime.stamped_version(),
                    "status": doctor["updates"]["status"] if runtime.stamped_version() == "3.9.0" else "outdated"}}

        with patch.object(runtime, "_run", side_effect=run_doctor) as run, \
                patch.object(runtime, "forget_doctor", wraps=runtime.forget_doctor) as forget, \
                patch("beyin_web.runtime.beyin_cli.time", SimpleNamespace(monotonic=lambda: 100.0)):
            first = self.payload("/pulse")["beyin"]
            self.assertEqual(first["stamp"], "3.9.0")
            self.assertEqual(first["version"], "3.9.0")
            self.assertEqual(self.payload("/pulse")["beyin"], first)
            self.assertEqual(run.call_count, 1)
            forget.assert_not_called()
            stamp.write_text("3.10.0\n", encoding="utf-8")
            changed = self.payload("/pulse")["beyin"]
            self.assertEqual(changed["stamp"], "3.10.0")
            self.assertEqual(changed["version"], "3.10.0")
            self.assertNotEqual(changed["up_to_date"], first["up_to_date"])
            self.assertEqual(run.call_count, 2)
            forget.assert_called_once_with()
            self.assertEqual(self.payload("/pulse")["beyin"], changed)
            self.assertEqual(run.call_count, 2)

    def test_pulse_without_beyin_has_no_stamp(self) -> None:
        (self.vault / ".beyin-version").write_text("3.9.0\n", encoding="utf-8")
        with patch.object(self.server.runtime, "enabled", False):
            beyin = self.payload("/pulse")["beyin"]
        self.assertFalse(beyin["available"])
        self.assertIsNone(beyin["stamp"])

    def test_pulse_vault_name_and_server_drawings(self) -> None:
        payload = self.payload("/pulse")
        self.assertEqual(payload["obsidian_uri"], obsidian_vault_uri(str(self.server.settings.vault)))
        self.assertEqual(normalize(payload, self.vault)["obsidian_uri"], obsidian_vault_uri("/vault"))
        with self.assertRaisesRegex(RuntimeError, "^invalid obsidian_uri$"):
            normalize({**payload, "obsidian_uri": obsidian_vault_uri("/elsewhere")}, self.vault)
        self.assertEqual(payload["vault_name"], self.vault.name)
        self.assertEqual(payload["language"], "tr")
        self.assertEqual({slot: len(paths) for slot, paths in payload["drawings"].items()},
                         {"hero-palace": 8, "sidebar-tree": 7, "heading-mountains": 8, "card-window": 8, "margin-doodle": 16})
        self.assertEqual(payload["drawings"]["card-window"][0], "/static/img/card-window-01.svg")
        self.server.drawings = {"hero-palace": ["/static/img/hero-palace.png"]}
        self.assertEqual(self.payload("/pulse")["drawings"], self.server.drawings)
        self.server.settings = replace(self.server.settings, language="en")
        self.assertEqual(self.payload("/pulse")["language"], "en")

    def test_fresh_beyin_without_an_update_check_shows_its_stamped_version(self) -> None:
        doctor = self.server.runtime.doctor()
        fresh = {**doctor, "updates": {"status": "unknown"}}
        stamp = self.vault / ".beyin-version"
        for text, expected in (("3.9.0\n", "3.9.0"), ("bozuk", None)):
            stamp.write_text(text, encoding="utf-8")
            with self.subTest(text=text), patch.object(self.server.runtime, "doctor", return_value=fresh):
                self.assertEqual(self.payload("/pulse")["beyin"]["version"], expected)
        # A Beyin that does not answer is not given a version from the stamp.
        stamp.write_text("3.9.0\n", encoding="utf-8")
        with patch.object(self.server.runtime, "doctor", return_value=None):
            self.assertIsNone(self.payload("/pulse")["beyin"]["version"])

    def test_etags_and_generation_changes(self) -> None:
        for name, endpoint in ENDPOINTS.items():
            if name == "search_beyin":
                continue
            with self.subTest(endpoint=endpoint):
                status, headers, _ = request(self.server, endpoint)
                self.assertEqual(status, 200)
                status, second_headers, body = request(self.server, endpoint, headers["ETag"])
                self.assertEqual(status, 304)
                self.assertEqual(body, b"")
                self.assertEqual(second_headers["ETag"], headers["ETag"])
        _, headers, before = request(self.server, ENDPOINTS["record"])
        note = self.vault / "notes" / "atlas.md"
        note.write_text(note.read_text(encoding="utf-8") + "\nYeni içerik.\n", encoding="utf-8")
        status, changed_headers, after = request(self.server, ENDPOINTS["record"], headers["ETag"])
        self.assertEqual(status, 200)
        self.assertNotEqual(headers["ETag"], changed_headers["ETag"])
        self.assertGreater(json.loads(after)["generation"], json.loads(before)["generation"])
        self.assertIn("Yeni içerik.", json.loads(after)["body"])

    def test_time_dependent_etags(self) -> None:
        endpoints = ("/home", "/projects", "/projects/atlas", "/journal/heatmap", "/reports")
        old = {endpoint: request(self.server, endpoint)[1]["ETag"] for endpoint in endpoints}
        self.now += timedelta(days=1)
        for endpoint in endpoints:
            self.assertEqual(request(self.server, endpoint, old[endpoint])[0], 200)
        _, headers, _ = request(self.server, "/home")
        self.now = self.now.replace(hour=20)
        self.assertEqual(request(self.server, "/home", headers["ETag"])[0], 200)
        self.assertEqual(self.payload("/home")["greeting"]["period"], "evening")

    def test_projects_quiet_changes_at_local_day(self) -> None:
        (self.vault / "notes" / "quiet.md").write_text('---\nproject: quiet\n---\n# Quiet\n', encoding="utf-8")
        timestamp = datetime(2026, 1, 1, 12, tzinfo=TZ).timestamp()
        os.utime(self.vault / "notes" / "quiet.md", (timestamp, timestamp))
        self.now = datetime(2026, 1, 31, 16, tzinfo=TZ)
        before = self.payload("/projects/quiet")
        self.assertFalse(before["project"]["quiet"])
        self.now += timedelta(days=1)
        self.assertTrue(self.payload("/projects/quiet")["project"]["quiet"])

    def test_reports_default_week_validation_and_midnight(self) -> None:
        before = self.payload("/reports")
        self.assertEqual(before["week"]["start"], "2026-01-12")
        self.assertEqual(before, self.payload("/reports?week=2026-01-18"))
        self.assertEqual(before["today"], "2026-01-12")
        self.assertEqual(before["month"]["end"], before["today"])
        _, headers, _ = request(self.server, "/reports")
        self.assertEqual(request(self.server, "/reports", headers["ETag"])[0], 304)
        self.now += timedelta(days=1)
        status, after_headers, body = request(self.server, "/reports", headers["ETag"])
        self.assertEqual(status, 200)
        self.assertNotEqual(headers["ETag"], after_headers["ETag"])
        self.assertNotEqual(json.loads(body), before)
        for query, parameter in (("week=20260107", "week"), ("week=2026-02-30", "week"),
                                 ("week=2026-01-19", "week"), ("week=", "week"),
                                 ("week=2026-01-07&week=2026-01-08", "week"), ("other=secret", "other")):
            with self.subTest(query=query):
                self.assertEqual(self.payload("/reports?" + query, 400)["error"],
                                 {"code": "bad_request", "message": "invalid_parameter: " + parameter})

    def test_reports_private_records_and_receipts_do_not_affect_any_values(self) -> None:
        before = self.payload("/reports?week=2026-01-07")
        (self.vault / "notes" / "private-report.md").write_text(
            '---\nvisibility: private\nproject: secret\n---\n# SECRET-NOTE\n', encoding="utf-8")
        (self.vault / "receipts" / "private-report.md").write_text(
            '---\nkind: receipt\nvisibility: private\ncreated_at: "2026-01-07T12:00:00+03:00"\n'
            'refs: [notes/atlas.md]\n---\nSECRET-SUMMARY\nÖğrenilen: SECRET-LEARNED\n', encoding="utf-8")
        after = self.payload("/reports?week=2026-01-07")
        self.assertEqual({key: value for key, value in before.items() if key != "generation"},
                         {key: value for key, value in after.items() if key != "generation"})
        self.assertNotIn("SECRET", json.dumps(after))
        for item in after["knowledge"]["most_worked"]:
            record = self.server.source.snapshot().records[item["record"]["rid"]]
            self.assertEqual(item["record"], api.record_summary(record))

    def test_runtime_dependent_etags(self) -> None:
        for endpoint in ("/pulse", "/health"):
            _, headers, before = request(self.server, endpoint)
            doctor = self.server.runtime.doctor()
            doctor = {**doctor, "updates": {**doctor["updates"], "current_version": "0.2.0", "status": "outdated"}}
            with patch.object(self.server.runtime, "doctor", return_value=doctor):
                status, _, after = request(self.server, endpoint, headers["ETag"])
            self.assertEqual(status, 200)
            self.assertNotEqual(before, after)
        _, headers, _ = request(self.server, "/health")
        doctor["hook-health.json"] = {"at": 1767225601, "sync": {"status": "failed"}}
        with patch.object(self.server.runtime, "doctor", return_value=doctor):
            self.assertEqual(request(self.server, "/health", headers["ETag"])[0], 200)

    def test_health_directory_is_relative(self) -> None:
        doctor = self.server.runtime.doctor()
        for directory, expected in ((str(self.vault / "🔮 850-Companion"), "🔮 850-Companion"),
                                    ("/outside/companion", None), ("C:/outside/companion", None)):
            report = {**doctor, "companion_hygiene": {**doctor["companion_hygiene"], "directory": directory}}
            with self.subTest(directory=directory), patch.object(self.server.runtime, "doctor", return_value=report):
                self.assertEqual(self.payload("/health")["health_summary"]["companion_dir"], expected)

    def test_derived_models_are_cached(self) -> None:
        with patch.object(api, "build_tasks", wraps=api.build_tasks) as tasks, patch.object(api, "build_projects", wraps=api.build_projects) as projects:
            for endpoint in ("/home", "/projects", "/tasks", "/projects/atlas", "/graph", "/home"):
                self.payload(endpoint)
            self.assertEqual(tasks.call_count, 1)
            self.assertEqual(projects.call_count, 1)
            self.now += timedelta(days=1)
            self.payload("/home")
            self.assertEqual(tasks.call_count, 1)
            self.assertEqual(projects.call_count, 2)
            (self.vault / "notes" / "added.md").write_text("# Added\n", encoding="utf-8")
            self.payload("/home")
            self.assertEqual(tasks.call_count, 2)

    def test_unknown_records_projects_and_invalid_parameters(self) -> None:
        for endpoint in ("/records/missing", "/projects/missing", "/records/" + make_rid("notes/gizli.md")):
            self.assertEqual(self.payload(endpoint, 404)["error"]["code"], "not_found")
        for endpoint, parameter in (
            ("/journal/months/2026-13", "month"), ("/journal/days/2026-02-30", "day"),
            ("/journal/days/20260112", "day"), ("/search?limit=51", "limit"),
            ("/search?limit=secret-value", "limit"), ("/search?limit=0", "limit"),
            ("/search?mode=secret-value", "mode"), ("/tasks?status=secret-value", "status"),
            ("/graph?receipts=secret-value", "receipts"), ("/graph?depth=2", "depth"),
            ("/graph?focus=missing&depth=-1", "depth"), ("/search?kind=secret-value", "kind"),
            ("/journal/heatmap?weeks=-1", "weeks"), ("/search?limit=2&limit=3", "limit"),
        ):
            with self.subTest(endpoint=endpoint):
                error = self.payload(endpoint, 400)["error"]
                self.assertEqual(error["code"], "bad_request")
                self.assertIn(parameter, error["message"])
                self.assertNotIn("secret-value", error["message"])

    def test_raw_markdown_and_consistent_summaries(self) -> None:
        payload = self.payload("/records/" + make_rid("notes/güvenilmez.md"))
        self.assertIn("<script>alert(1)</script>", payload["body"])
        self.assertIn("![x]", payload["body"])
        self.assertNotIn("<html", payload["body"])
        snapshot = self.server.source.snapshot()
        for item in self.payload("/search?q=Atlas")["results"]:
            expected = api.record_summary(snapshot.records[item["rid"]])
            self.assertEqual({key: item[key] for key in expected}, expected)
        record = self.payload(ENDPOINTS["record"])
        self.assertEqual(record["wikilinks"]["kavram-bir"], make_rid("knowledge/concepts/kavram-bir.md"))
        self.assertNotIn("gizli", record["wikilinks"])
        self.assertNotIn("kod-icinde", record["wikilinks"])
        knowledge = self.payload("/knowledge")
        items = [item for group in knowledge["groups"] for item in group["records"]]
        self.assertEqual(next(item for item in items if item["rid"] == make_rid("knowledge/concepts/kavram-bir.md"))["summary"], "Atlas için temel kavramın özeti.")

    def test_filters_and_focus(self) -> None:
        tasks = self.payload("/tasks?project=atlas&status=active")["tasks"]
        self.assertTrue(tasks)
        self.assertTrue(all(task["project"] == "atlas" and task["status"] == "active" for task in tasks))
        rid = make_rid("notes/atlas.md")
        result = self.payload("/graph?focus=" + rid + "&depth=1")
        neighbors = api.graph.neighborhood(rid, self.server.api._models.links)
        self.assertEqual({node["id"] for node in result["nodes"]}, neighbors)
        graph = self.payload("/graph?kinds=task&project=atlas&connected_only=0")
        self.assertTrue(graph["nodes"])
        self.assertTrue(all(node["kind"] == "task" and node["project"] == "atlas" for node in graph["nodes"]))

    def test_beyin_search_and_errors(self) -> None:
        endpoint = "/search?q=" + quote("-Atlas") + "&mode=beyin"
        status, headers, body = request(self.server, endpoint)
        self.assertEqual(status, 200)
        self.assertNotIn("ETag", headers)
        self.assertEqual(json.loads(body)["results"][0]["text"], "Sentetik bağlam")
        self.assertEqual(request(self.server, endpoint, '"1"')[0], 200)
        for mode, status, code in (("fail", 503, "runtime_unavailable"), ("badjson", 503, "runtime_unavailable"), ("slow", 504, "timeout")):
            with self.subTest(mode=mode), patch.dict(os.environ, {"FAKE_BEYIN_MODE": mode}):
                self.server.runtime.timeout = 0.2 if mode == "slow" else 5
                self.assertEqual(self.payload(endpoint, status)["error"]["code"], code)

    def test_beyin_search_omits_hidden_and_unknown_sources(self) -> None:
        for source in ("notes/gizli.md", "notes/missing.md", "../notes/atlas.md", str(self.vault / "notes" / "atlas.md")):
            with self.subTest(source=source), patch.dict(os.environ, {"FAKE_BEYIN_SOURCE": source, "FAKE_BEYIN_TEXT": "GIZLI-SIZINTI-ISARETI"}):
                payload = self.payload("/search?q=Atlas&mode=beyin")
                self.assertEqual(payload["omitted"], 1)
                self.assertEqual(payload["results"], [])
                self.assertNotIn("GIZLI-SIZINTI-ISARETI", json.dumps(payload))
                self.assertNotIn("fake-1", json.dumps(payload))

    def test_beyin_search_withholds_receipt_text_from_hidden_source(self) -> None:
        relative = "receipts/withheld-search.md"
        (self.vault / relative).write_text(
            '---\nkind: receipt\nrefs: ["notes/gizli.md"]\n---\nReceipt summary\n', encoding="utf-8",
        )
        with patch.dict(os.environ, {"FAKE_BEYIN_SOURCE": relative, "FAKE_BEYIN_TEXT": "GIZLI-OZET"}):
            payload = self.payload("/search?q=Atlas&mode=beyin")
        self.assertNotIn("GIZLI-OZET", json.dumps(payload))
        self.assertEqual(len(payload["results"]), 1)
        self.assertEqual(payload["results"][0]["text"], "")
        self.assertEqual(payload["results"][0]["withheld_private"], 1)

    def test_restored_vault_reports_disabled_reason(self) -> None:
        from beyin_web.runtime.beyin_cli import BeyinRuntime

        with patch.object(self.server, "settings", replace(
                self.server.settings, beyin_enabled=False, beyin_disabled_reason="restored")), \
                patch.object(self.server, "runtime", BeyinRuntime(self.vault, enabled=False)):
            pulse = self.payload("/pulse")
            health = self.payload("/health")
        self.assertFalse(pulse["beyin"]["available"])
        self.assertEqual(pulse["beyin"]["disabled_reason"], "restored")
        self.assertFalse(health["beyin_available"])
        self.assertEqual(health["health_summary"]["disabled_reason"], "restored")

    def test_beyin_search_rejects_malformed_records(self) -> None:
        for report in ({"records": None}, {"records": [{"source": "notes/atlas.md", "text": {"unexpected": "value"}}]}):
            with self.subTest(report=report), patch.object(self.server.runtime, "context", return_value=report):
                self.assertEqual(self.payload("/search?mode=beyin&q=Atlas", 503)["error"]["code"], "runtime_unavailable")

    def test_session_times_have_offsets(self) -> None:
        for card in (self.payload("/home")["last_session"],
                     self.payload("/memory")["last_session"]["card"],
                     self.payload("/journal/days/2026-01-12")["cards"][0]):
            self.assertEqual(datetime.fromisoformat(card["time"]).utcoffset(), timedelta(hours=3))
        self.assertIsNone(self.payload("/journal/days/2026-01-05")["cards"][0]["time"])

    def test_plain_vault(self) -> None:
        shutil.rmtree(self.vault / "🔮 850-Companion")
        with running_server(self.vault, beyin=False) as server:
            for endpoint in ("/health", "/home", "/memory"):
                status, _, body = request(server, endpoint)
                self.assertEqual(status, 200, body)
                payload = json.loads(body)
                if endpoint == "/health":
                    self.assertFalse(payload["beyin_available"])
                if endpoint == "/home":
                    self.assertIsNone(payload["last_session"])
                    self.assertEqual(payload["threads"], [])
                if endpoint == "/memory":
                    self.assertTrue(all(section["raw"] == "" for key, section in payload.items() if key != "generation"))
            status, _, body = request(server, "/search?mode=beyin&q=Atlas")
            self.assertEqual(status, 503)
            self.assertEqual(json.loads(body)["error"]["code"], "runtime_unavailable")


if __name__ == "__main__":
    unittest.main()
