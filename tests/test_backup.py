from __future__ import annotations

import hashlib
import http.client
import json
import tempfile
import threading
import unittest
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from beyin_web import __version__
from beyin_web.__main__ import main, parse_args
from beyin_web.backup import MANIFEST, create_backup, default_backup_dir, list_backups
from beyin_web.config import Settings, load_settings
from beyin_web.http.server import BeyinHTTPServer
from beyin_web.runtime.beyin_cli import BeyinRuntime
from beyin_web.vault.records import classify
from beyin_web.vault.scan import MarkdownSource
from tests.support import make_vault


class BackupCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.vault = make_vault(self.root)
        # Each scenario adds its own links to keep the exact skipped count deterministic.
        for path in self.vault.rglob("*"):
            if path.is_symlink():
                path.unlink()
        self.target = self.root / "backups"
        self.now = datetime(2026, 11, 27, 19, 30, 0, tzinfo=timezone.utc)

    def create(self, **kwargs: object):
        return create_backup(self.vault, self.target, now=self.now, beyin_version="1.2.3", **kwargs)

    def test_archive_manifest_checksum_collision_and_unchanged_vault(self) -> None:
        for relative in (".git/config", "node_modules/package/index.js", "notes/node_modules/hidden.js",
                         "notes/.git/config", "notes/backup-example.md"):
            path = self.vault / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# Backup example\n", encoding="utf-8")
        before = {path.relative_to(self.vault): (path.read_bytes(), path.stat().st_mtime_ns)
                  for path in self.vault.rglob("*") if path.is_file()}
        info = self.create()
        archive_path = self.target / info.file
        self.assertEqual(info.file, f"{self.vault.name}-20261127-193000.zip")
        with zipfile.ZipFile(archive_path) as archive:
            names = archive.namelist()
            self.assertIn("notes/backup-example.md", names)
            self.assertEqual(names[-1], MANIFEST)
            self.assertTrue(all("\\" not in name and not name.startswith("/") for name in names))
            self.assertTrue(all(".git" not in Path(name).parts and "node_modules" not in Path(name).parts
                                for name in names))
            manifest = json.loads(archive.read(MANIFEST))
        self.assertEqual(manifest["schema"], 1)
        self.assertEqual(manifest["created_at"], self.now.isoformat())
        self.assertEqual(manifest["vault_name"], self.vault.name)
        self.assertEqual(manifest["beyin_web_version"], __version__)
        self.assertEqual(manifest["beyin_version"], "1.2.3")
        self.assertEqual(manifest["files"], len(names) - 1)
        self.assertEqual(manifest["skipped"], 0)
        records = MarkdownSource(self.vault).snapshot().records.values()
        expected = {key: sum(classify(record) == category for record in records)
                    for key, category in (("notes", "note"), ("knowledge", "knowledge"),
                                          ("tasks", "task"), ("receipts", "receipt"))}
        expected["projects"] = len({record.project for record in records if record.project})
        self.assertEqual(manifest["counts"], expected)
        digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
        self.assertEqual(archive_path.with_name(info.file + ".sha256").read_text(encoding="utf-8"),
                         f"{digest}  {info.file}\n")
        self.assertTrue(info.verified)
        self.assertEqual(info.id, hashlib.sha256(info.file.encode("utf-8")).hexdigest()[:12])
        self.assertEqual(info.size, archive_path.stat().st_size)
        second = self.create()
        self.assertEqual(second.file, f"{self.vault.name}-20261127-193000-2.zip")
        after = {path.relative_to(self.vault): (path.read_bytes(), path.stat().st_mtime_ns)
                 for path in self.vault.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_symlinks_are_skipped(self) -> None:
        outside = self.root / "outside.txt"
        outside.write_text("outside", encoding="utf-8")
        link = self.vault / "linked-file.txt"
        directory_link = self.vault / "linked-directory"
        try:
            link.symlink_to(outside)
            directory_link.symlink_to(self.target.parent, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Symbolic links are unavailable")
        info = self.create()
        with zipfile.ZipFile(self.target / info.file) as archive:
            self.assertNotIn(link.name, archive.namelist())
            self.assertFalse(any(name.startswith(directory_link.name + "/") for name in archive.namelist()))
            self.assertEqual(json.loads(archive.read(MANIFEST))["skipped"], 2)

    def test_inside_vault_rejected(self) -> None:
        for target in (self.vault, self.vault / "backups"):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "^backup_dir_inside_vault$"):
                create_backup(self.vault, target, now=self.now, beyin_version=None)
        self.assertFalse((self.vault / "backups").exists())

    def test_list_sorting_legacy_and_invalid_checksum(self) -> None:
        self.assertEqual(list_backups(self.target), [])
        old = self.create()
        new = create_backup(self.vault, self.target, now=self.now + timedelta(seconds=1), beyin_version=None)
        with zipfile.ZipFile(self.target / "legacy.zip", "w") as archive:
            archive.writestr("note.md", "test")
        (self.target / (old.file + ".sha256")).write_text("bad checksum\n", encoding="utf-8")
        items = list_backups(self.target)
        self.assertEqual([item.file for item in items], [new.file, old.file, "legacy.zip"])
        self.assertTrue(items[0].verified)
        self.assertFalse(items[1].verified)
        self.assertIsNone(items[2].counts)
        self.assertIsNone(items[2].verified)

    def test_large_or_broken_manifest_is_ignored(self) -> None:
        self.target.mkdir()
        for name, content in (("large.zip", b" " * (1024 * 1024 + 1)), ("broken.zip", b"{")):
            with zipfile.ZipFile(self.target / name, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(MANIFEST, content)
        self.assertEqual(len(list_backups(self.target)), 2)
        self.assertTrue(all(item.counts is None for item in list_backups(self.target)))

    def test_concurrent_backup_is_busy(self) -> None:
        entered = threading.Event()
        release = threading.Event()
        failures: list[Exception] = []
        original = MarkdownSource.snapshot

        def blocked_snapshot(source: MarkdownSource):
            entered.set()
            if not release.wait(timeout=5):
                raise TimeoutError("backup test timed out")
            return original(source)

        def worker() -> None:
            try:
                self.create()
            except Exception as error:
                failures.append(error)

        with patch.object(MarkdownSource, "snapshot", blocked_snapshot):
            thread = threading.Thread(target=worker)
            thread.start()
            try:
                self.assertTrue(entered.wait(timeout=5))
                with self.assertRaisesRegex(RuntimeError, "^backup_busy$"):
                    self.create()
            finally:
                release.set()
                thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(failures, [])

    def test_cli_writes_backup_without_starting_server(self) -> None:
        with patch("beyin_web.__main__.config_directory", return_value=self.root / "config"), \
                patch("beyin_web.__main__.bind_server") as bind:
            self.assertEqual(main(["--vault", str(self.vault), "--backup", "--backup-dir", str(self.target)]), 0)
        bind.assert_not_called()
        self.assertEqual(len(list_backups(self.target)), 1)

    def test_cli_rejects_install_combination(self) -> None:
        for option in ("--install", "--uninstall"):
            for language in ("tr", "en"):
                with self.subTest(option=option, language=language), self.assertRaises(SystemExit) as error:
                    parse_args(["--backup", option, "--lang", language])
                self.assertEqual(error.exception.code, 2)

    def test_config_backup_directory(self) -> None:
        directory = self.root / "config"
        directory.mkdir()
        self.assertEqual(default_backup_dir(self.vault), self.vault.parent / "Beyin-yedekler")
        for value in (None, 42, [], "", "relative/backups", "bad\0path"):
            (directory / "config.json").write_text(json.dumps({"backup_dir": value}), encoding="utf-8")
            self.assertIsNone(load_settings(self.vault, directory, token_enabled=False).backup_dir)
        (directory / "config.json").write_text(json.dumps({"backup_dir": str(self.target)}), encoding="utf-8")
        self.assertEqual(load_settings(self.vault, directory, token_enabled=False).backup_dir, self.target)
        override = self.root / "override"
        self.assertEqual(load_settings(self.vault, directory, token_enabled=False, backup_dir=override).backup_dir,
                         override)


class BackupAPICase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.vault = make_vault(self.root)
        self.target = self.root / "backups"
        self.settings = Settings(vault=self.vault, port=0, token_enabled=False, backup_dir=self.target)

    def start_server(self, *, read_only: bool = False, target: Path | None = None) -> None:
        settings = replace(self.settings, read_only=read_only, backup_dir=target or self.target)
        self.server = BeyinHTTPServer(settings, MarkdownSource(self.vault), BeyinRuntime(self.vault, enabled=False))
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()

        def stop() -> None:
            self.server.shutdown()
            thread.join(timeout=5)
            self.server.server_close()

        self.addCleanup(stop)

    def request(self, method: str, body: object = None, *, origin: bool = True):
        port = self.server.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(connection.close)
        headers = {"Content-Type": "application/json", "X-Beyin-Web": "1"}
        if origin:
            headers["Origin"] = f"http://127.0.0.1:{port}"
        connection.request(method, "/api/v1/backups", body=json.dumps(body) if body is not None else None,
                           headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_get_and_post(self) -> None:
        self.start_server()
        status, payload = self.request("GET")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"dir": str(self.target.resolve()), "items": [], "last": None})
        status, created = self.request("POST", {})
        self.assertEqual(status, 201)
        status, payload = self.request("GET")
        self.assertEqual(status, 200)
        self.assertEqual(payload["items"], [created])
        self.assertEqual(payload["last"], created["created_at"])

    def test_read_only_allows_backup(self) -> None:
        self.start_server(read_only=True)
        self.assertEqual(self.request("POST", {})[0], 201)

    def test_invalid_body_and_missing_origin(self) -> None:
        self.start_server()
        self.assertEqual(self.request("POST", {"unexpected": True})[0], 400)
        self.assertEqual(self.request("POST", {}, origin=False)[0], 403)
        self.assertFalse(self.target.exists())

    def test_inside_target_and_busy_and_failure(self) -> None:
        self.start_server(target=self.vault / "backups")
        status, payload = self.request("POST", {})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"]["code"], "bad_request")
        self.assertEqual(payload["error"]["parameter"], "backup_dir")
        with patch("beyin_web.http.backups.create_backup", side_effect=RuntimeError("backup_busy")):
            status, payload = self.request("POST", {})
        self.assertEqual(status, 409)
        self.assertIn("backup_busy", json.dumps(payload))
        with patch("beyin_web.http.backups.create_backup", side_effect=OSError("private vault contents")):
            status, payload = self.request("POST", {})
        self.assertEqual(status, 500)
        self.assertIn("backup_failed", json.dumps(payload))
        self.assertNotIn("private vault contents", json.dumps(payload))
