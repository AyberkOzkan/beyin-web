# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import errno
import hashlib
import http.client
import http.cookiejar
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import replace
from contextlib import redirect_stderr
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from beyin_web import __version__, backup_crypto
from beyin_web.__main__ import bind_server, main, parse_args, serve
from beyin_web.backup import (
    EXTRACTED_MARKER, MANIFEST, MAX_UPLOAD, create_backup, default_backup_dir, delete_backup, extract_backup,
    import_backup,
    sweep_encrypted_copies, wipe_encrypted_copy,
    extracted_dir, first_run_info, first_run_pending, list_backups, open_backup, restore_backup, sync_service, verify_backup,
)
from beyin_web.config import Settings, load_settings
from beyin_web.http.server import BeyinHTTPServer
from beyin_web.install import remember_vault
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

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_new_backup_and_import_directories_and_files_are_private(self) -> None:
        previous_umask = os.umask(0)
        self.addCleanup(os.umask, previous_umask)
        item = self.create()
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o700)
        raw = (self.target / item.file).read_bytes()
        for operation in ("create", "import"):
            for existing in (False, True):
                with self.subTest(operation=operation, existing=existing):
                    target = self.root / f"{operation}-{existing}"
                    if existing:
                        target.mkdir()
                        os.chmod(target, 0o755)
                    if operation == "create":
                        result = create_backup(self.vault, target, now=self.now, beyin_version=None)
                    else:
                        result = import_backup(target, io.BytesIO(raw), len(raw), now=self.now)
                    self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755 if existing else 0o700)
                    for name in (result.file, result.file + ".sha256"):
                        self.assertEqual(stat.S_IMODE((target / name).stat().st_mode), 0o600)

    def test_sync_service_matches_path_components(self) -> None:
        cloud_drive = "One" + "Drive"
        cases = (
            (f"{cloud_drive} - Atlas/Belgeler/Beyin-yedekler", cloud_drive),
            (f"{cloud_drive.swapcase()}/x", cloud_drive), ("Dropbox/x", "Dropbox"),
            ("Dropbox Business/x", "Dropbox"), ("Google Drive/x", "Google Drive"),
            ("GoogleDrive/x", "Google Drive"), ("My Drive/x", "Google Drive"),
            ("Drive'ım/x", "Google Drive"), ("iCloud Drive/x", "iCloud"),
            ("iCloudDrive/x", "iCloud"), ("Mobile Documents/x", "iCloud"),
            ("Nextcloud/x", "Nextcloud"), ("ownCloud/x", "ownCloud"),
            ("pCloud Drive/x", "pCloud"), ("Yandex.Disk/x", "Yandex Disk"),
            ("MEGA/x", "MEGA"), ("Documents/Beyin-yedekler", None),
            ("megatron/x", None), ("nextcloudish/x", None),
        )
        with patch.dict(os.environ, {cloud_drive + suffix: "" for suffix in ("", "Consumer", "Commercial")}):
            for relative, expected in cases:
                with self.subTest(relative=relative):
                    path = self.root / relative
                    path.mkdir(parents=True)
                    self.assertEqual(sync_service(path), expected)

    @unittest.skipUnless(os.name == "nt", "Windows cloud drive environment")
    def test_sync_service_uses_cloud_environment_with_path_boundary(self) -> None:
        cloud_drive = "One" + "Drive"
        names = tuple(cloud_drive + suffix for suffix in ("", "Consumer", "Commercial"))
        folder = self.root / "cloud"
        folder.mkdir()
        for name in names:
            with self.subTest(name=name), patch.dict(os.environ, {key: "" for key in names}):
                with patch.dict(os.environ, {name: str(folder)}):
                    self.assertEqual(sync_service(folder / "backups"), cloud_drive)
                    self.assertEqual(sync_service(folder), cloud_drive)
                    self.assertIsNone(sync_service(self.root / "cloud-other"))

    def test_five_backup_limit_preserves_files_and_lists_legacy_six(self) -> None:
        self.target.mkdir()
        for index in range(4):
            (self.target / f"old-{index}.zip").write_bytes(b"legacy")
        self.create()
        before = {path.name: path.read_bytes() for path in self.target.iterdir()}
        with self.assertRaisesRegex(RuntimeError, "^backup_limit$"):
            self.create()
        self.assertEqual({path.name: path.read_bytes() for path in self.target.iterdir()}, before)
        (self.target / "old-six.zip").write_bytes(b"legacy")
        self.assertEqual(len(list_backups(self.target)), 6)

    def test_cli_limit_exits_one_in_both_languages_without_starting_server(self) -> None:
        self.target.mkdir()
        for index in range(5):
            (self.target / f"old-{index}.zip").write_bytes(b"legacy")
        for language, message in (("tr", "En fazla 5 yedek"), ("en", "At most 5 backups")):
            with self.subTest(language=language), \
                    patch("beyin_web.__main__.config_directory", return_value=self.root / "config"), \
                    patch("beyin_web.__main__.bind_server") as bind, \
                    patch("beyin_web.__main__.notify") as notify:
                code = main(["--vault", str(self.vault), "--backup", "--backup-dir", str(self.target), "--lang", language])
                self.assertEqual(code, 1)
                self.assertIn(message, notify.call_args.args[0])
                self.assertIn(str(self.target.resolve()), notify.call_args.args[0])
                bind.assert_not_called()

    def test_import_round_trip_manifest_name_checksum_and_duplicate(self) -> None:
        original = self.create()
        raw = (self.target / original.file).read_bytes()
        target = self.root / "imported"
        imported = import_backup(target, io.BytesIO(raw), len(raw), now=self.now + timedelta(days=1))
        self.assertEqual(imported.file, original.file)
        self.assertEqual(imported.vault_name, original.vault_name)
        self.assertEqual(imported.created_at, original.created_at)
        self.assertEqual(imported.counts, original.counts)
        self.assertEqual(list_backups(target), [imported])
        self.assertTrue(verify_backup(target / imported.file))
        before = {path.name: path.read_bytes() for path in target.iterdir()}
        with self.assertRaisesRegex(RuntimeError, "^backup_exists$"):
            import_backup(target, io.BytesIO(raw), len(raw), now=self.now)
        self.assertEqual({path.name: path.read_bytes() for path in target.iterdir()}, before)

    def test_import_invalid_unsafe_and_short_stream_leave_no_files(self) -> None:
        for names, manifest, expected in (
            (("note.md",), None, "not_a_backup"),
            (("../x",), {"schema": 1}, "unsafe_entry"),
            (("note.md",), [], "not_a_backup"),
            (("note.md",), {"schema": 2}, "not_a_backup"),
        ):
            with self.subTest(expected=expected, manifest=manifest):
                stream = io.BytesIO()
                with zipfile.ZipFile(stream, "w") as archive:
                    for name in names:
                        archive.writestr(name, "test")
                    if manifest is not None:
                        archive.writestr(MANIFEST, json.dumps(manifest))
                raw = stream.getvalue()
                with self.assertRaisesRegex(ValueError, f"^{expected}$"):
                    import_backup(self.target, io.BytesIO(raw), len(raw), now=self.now)
                self.assertEqual(list(self.target.iterdir()), [])
        with self.assertRaisesRegex(ValueError, "^bad_request$"):
            import_backup(self.target, io.BytesIO(b"short"), 100, now=self.now)
        self.assertEqual(list(self.target.iterdir()), [])
        class TimedOutStream:
            def read(self, length: int) -> bytes:
                raise TimeoutError()
        with self.assertRaises(TimeoutError):
            import_backup(self.target, TimedOutStream(), 10, now=self.now)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_import_limit_does_not_read_stream(self) -> None:
        self.target.mkdir()
        for index in range(5):
            (self.target / f"old-{index}.zip").write_bytes(b"legacy")
        stream = io.BytesIO(b"unread")
        with self.assertRaisesRegex(RuntimeError, "^backup_limit$"):
            import_backup(self.target, stream, 6, now=self.now)
        self.assertEqual(stream.tell(), 0)
        self.assertEqual(len(list(self.target.iterdir())), 5)

    def test_import_refuses_a_backup_dir_inside_the_vault_without_reading(self) -> None:
        inside = self.vault / "yedekler"
        stream = io.BytesIO(b"unread")
        with self.assertRaisesRegex(ValueError, "^backup_dir_inside_vault$"):
            import_backup(inside, stream, 6, now=self.now, vault=self.vault)
        self.assertEqual(stream.tell(), 0)
        self.assertFalse(inside.exists())

    def test_import_sanitises_manifest_name_and_uses_now_for_invalid_date(self) -> None:
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr(MANIFEST, json.dumps({"schema": 1, "vault_name": "../a/b", "created_at": "invalid"}))
        raw = stream.getvalue()
        item = import_backup(self.target, io.BytesIO(raw), len(raw), now=self.now)
        self.assertEqual(item.file, "_a_b-20261127-193000.zip")
        self.assertTrue((self.target / item.file).resolve().is_relative_to(self.target.resolve()))
        self.assertEqual(list(self.root.glob("*.zip")), [])

    def test_delete_removes_archive_checksum_and_marked_copy_only(self) -> None:
        first = self.create()
        second = self.create()
        others = [self.create(), self.create()]
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target)
        data = self.root / "data"
        with patch("beyin_web.backup.data_directory", return_value=data), \
                patch("beyin_web.backup.running.find_running", return_value=None):
            destination = extract_backup(self.target / first.file, extracted_dir(first.id))
            other = extract_backup(self.target / second.file, extracted_dir(second.id))
            delete_backup(settings, first.id)
            self.assertFalse(destination.exists())
            self.assertFalse((self.target / first.file).exists())
            self.assertFalse((self.target / (first.file + ".sha256")).exists())
            self.assertTrue(other.is_dir())
            self.assertTrue(verify_backup(self.target / second.file))
            with self.assertRaises(LookupError):
                delete_backup(settings, first.id)
            (other / EXTRACTED_MARKER).unlink()
            delete_backup(settings, second.id)
            self.assertTrue(other.is_dir())
            self.assertEqual(len(list_backups(self.target)), 2)
            for item in others:
                self.assertTrue(verify_backup(self.target / item.file))

    def test_delete_preserves_a_minimum_of_two_backups(self) -> None:
        first = self.create()
        second = self.create()
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target)
        before = {path.name: path.read_bytes() for path in self.target.iterdir()}
        with patch("beyin_web.backup.running.find_running") as running:
            for item in (first, second):
                with self.assertRaisesRegex(RuntimeError, "^backup_minimum$"):
                    delete_backup(settings, item.id)
            running.assert_not_called()
        self.assertEqual({path.name: path.read_bytes() for path in self.target.iterdir()}, before)
        with self.assertRaises(LookupError):
            delete_backup(settings, "0" * 12)
        third = self.create()
        with patch("beyin_web.backup.data_directory", return_value=self.root / "data"), \
                patch("beyin_web.backup.running.find_running", return_value=None):
            delete_backup(settings, third.id)
        self.assertEqual({item.id for item in list_backups(self.target)}, {first.id, second.id})
        self.assertEqual({path.name: path.read_bytes() for path in self.target.iterdir()}, before)

    def test_delete_in_use_and_unsafe_destination_change_nothing(self) -> None:
        item = self.create()
        self.create()
        self.create()
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target)
        with patch("beyin_web.backup.data_directory", return_value=self.root / "data"):
            destination = extract_backup(self.target / item.file, extracted_dir(item.id))
            with patch("beyin_web.backup.running.find_running", return_value=7374):
                with self.assertRaisesRegex(RuntimeError, "^backup_in_use$"):
                    delete_backup(settings, item.id)
            self.assertTrue(destination.is_dir())
            self.assertTrue(verify_backup(self.target / item.file))
            with patch("beyin_web.backup.extracted_dir", return_value=self.root / "outside"):
                with self.assertRaisesRegex(ValueError, "^unsafe_destination$"):
                    delete_backup(settings, item.id)
            self.assertTrue(destination.is_dir())
            self.assertTrue(verify_backup(self.target / item.file))

    def test_restore_uses_new_vaults_and_preserves_existing_files(self) -> None:
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target)
        remember_vault(settings.config_dir, self.vault, "en")
        info = self.create()
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns)
                  for path in self.vault.rglob("*") if path.is_file()}
        destination = restore_backup(settings, info.id)
        self.assertEqual(destination, self.vault.with_name(f"{self.vault.name} (yedekten)"))
        self.assertFalse((destination / EXTRACTED_MARKER).exists())
        self.assertEqual((destination / ".beyin-web-restored").read_text(encoding="utf-8"),
                         "Restored by beyin-web from a backup. Beyin is not run in this vault until this file is deleted.\n")
        self.assertFalse(first_run_pending(settings))
        before.update({path: (path.read_bytes(), path.stat().st_mtime_ns)
                       for path in destination.rglob("*") if path.is_file()})
        first_stamp = destination.stat().st_mtime_ns
        vault_stamp = self.vault.stat().st_mtime_ns
        second = restore_backup(settings, info.id)
        self.assertEqual(second, self.vault.with_name(f"{self.vault.name} (yedekten 2)"))
        self.assertEqual(destination.stat().st_mtime_ns, first_stamp)
        self.assertEqual(self.vault.stat().st_mtime_ns, vault_stamp)
        self.assertFalse((second / EXTRACTED_MARKER).exists())
        for path, expected in before.items():
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), expected)
        config = json.loads((settings.config_dir / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["vault"], str(second))
        self.assertEqual(config["language"], "en")
        self.assertEqual(settings.vault, self.vault)

    def test_restore_rejects_unverified_unsafe_missing_and_occupied_targets(self) -> None:
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target)
        with self.assertRaises(LookupError):
            restore_backup(settings, "0" * 12)
        info = self.create()
        archive = self.target / info.file
        checksum = archive.with_name(info.file + ".sha256")
        checksum.write_text("wrong", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "^unverified$"):
            restore_backup(settings, info.id)
        destination = self.vault.with_name(f"{self.vault.name} (yedekten)")
        self.assertFalse(destination.exists())
        with zipfile.ZipFile(archive, "w") as output:
            output.writestr("../escape.md", "unsafe")
        checksum.write_text(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {info.file}\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "^unsafe_entry$"):
            restore_backup(settings, info.id)
        self.assertFalse(destination.exists())
        self.assertFalse(destination.with_name(destination.name + ".partial").exists())
        info = self.create()
        for number in range(1, 21):
            suffix = "yedekten" if number == 1 else f"yedekten {number}"
            self.vault.with_name(f"{self.vault.name} ({suffix})").mkdir()
        with self.assertRaisesRegex(FileExistsError, "restore_target_exists"):
            restore_backup(settings, info.id)

    def test_first_run_cache_tracks_marker_and_directory(self) -> None:
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target)
        self.assertIsNone(first_run_info(settings))
        remember_vault(settings.config_dir, self.vault)
        self.assertIsNone(first_run_info(settings))
        info = self.create()
        with patch("beyin_web.backup.list_backups", wraps=list_backups) as listing:
            value = first_run_info(settings)
            self.assertEqual(first_run_info(settings), value)
            self.assertEqual(listing.call_count, 1)
        self.assertEqual(value, {"count": 1, "dir": str(self.target), "newest": {
            "id": info.id, "label": self.vault.name, "created_at": info.created_at, "encrypted": False}})
        self.assertIsNone(first_run_info(replace(settings, backup_view={"label": "Backup"})))

    def test_restore_preserves_existing_partial_directory(self) -> None:
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target)
        info = self.create()
        partial = self.vault.with_name(f"{self.vault.name} (yedekten).partial")
        partial.mkdir()
        existing = partial / "keep.txt"
        existing.write_text("keep", encoding="utf-8")
        before = (existing.read_bytes(), existing.stat().st_mtime_ns, partial.stat().st_mtime_ns)
        destination = restore_backup(settings, info.id)
        self.assertEqual(destination.name, f"{self.vault.name} (yedekten 2)")
        self.assertEqual((existing.read_bytes(), existing.stat().st_mtime_ns, partial.stat().st_mtime_ns), before)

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

    def test_verify_backup(self) -> None:
        info = self.create()
        archive = self.target / info.file
        checksum = archive.with_name(info.file + ".sha256")
        self.assertTrue(verify_backup(archive))
        checksum.unlink()
        self.assertFalse(verify_backup(archive))
        checksum.write_text(f"{'0' * 64}  {info.file}\n", encoding="utf-8")
        self.assertFalse(verify_backup(archive))

    def test_dot_named_backup_preserves_application_data(self) -> None:
        info = self.create()
        archive = self.target / "...zip"
        (self.target / info.file).rename(archive)
        archive.with_name(archive.name + ".sha256").write_text(
            f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n", encoding="utf-8",
        )
        data = self.root / "application-data"
        data.mkdir()
        sentinel = data / "keep.txt"
        sentinel.write_text("keep", encoding="utf-8")
        item = next(item for item in list_backups(self.target) if item.file == archive.name)
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target)
        with patch("beyin_web.backup.data_directory", return_value=data), \
                patch("beyin_web.backup.running.find_running", return_value=7378), \
                patch("beyin_web.backup.subprocess.Popen") as spawn:
            open_backup(settings, item.id)
            destination = extracted_dir(item.id)
        spawn.assert_not_called()
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
        self.assertEqual(destination, data / "backups" / item.id)
        self.assertRegex(item.id, r"^[0-9a-f]{12}$")
        self.assertTrue((destination / EXTRACTED_MARKER).is_file())
        with zipfile.ZipFile(archive) as output:
            note = next(name for name in output.namelist() if name.endswith(".md"))
            self.assertEqual((destination / note).read_bytes(), output.read(note))

    def test_extract_rejects_unsafe_destinations(self) -> None:
        info = self.create()
        archive = self.target / info.file
        with patch("beyin_web.backup.data_directory", return_value=self.root):
            for destination in (self.root / "x" / "..", self.root / "outside", self.target):
                with self.subTest(destination=destination), self.assertRaisesRegex(ValueError, "^unsafe_destination$"):
                    extract_backup(archive, destination)
        for backup_id in ("..", "", "A" * 12, "a" * 11, "a" * 13, "a" * 12 + "/x"):
            with self.subTest(backup_id=backup_id), self.assertRaises(ValueError):
                extracted_dir(backup_id)

    def test_extract_and_reuse_and_replace(self) -> None:
        self.enterContext(patch("beyin_web.backup.data_directory", return_value=self.root))
        info = self.create()
        archive = self.target / info.file
        destination = self.root / "backups" / "extracted"
        self.assertEqual(extract_backup(archive, destination), destination)
        marker = destination / EXTRACTED_MARKER
        self.assertEqual(marker.read_text(encoding="utf-8"), hashlib.sha256(archive.read_bytes()).hexdigest())
        note = next(destination.rglob("*.md"))
        relative = note.relative_to(destination)
        stamp = 1_600_000_000_000_000_000
        os.utime(note, ns=(stamp, stamp))
        before = note.stat().st_mtime_ns
        extract_backup(archive, destination)
        self.assertEqual(note.stat().st_mtime_ns, before)
        marker.write_text("different digest", encoding="utf-8")
        (destination / "stale.txt").write_text("stale", encoding="utf-8")
        extract_backup(archive, destination)
        self.assertFalse((destination / "stale.txt").exists())
        self.assertTrue((destination / relative).is_file())
        self.assertEqual(marker.read_text(encoding="utf-8"), hashlib.sha256(archive.read_bytes()).hexdigest())

    def test_extract_cleans_partial_and_normalises_separators(self) -> None:
        self.enterContext(patch("beyin_web.backup.data_directory", return_value=self.root))
        archive = self.root / "example.zip"
        with zipfile.ZipFile(archive, "w") as output:
            output.writestr("notes/", "")
            output.writestr("notes\\example.md", "# Example\n")
        destination = self.root / "backups" / "extracted"
        partial = self.root / "backups" / "extracted.partial"
        partial.mkdir(parents=True)
        (partial / "stale.txt").write_text("stale", encoding="utf-8")
        extract_backup(archive, destination)
        self.assertFalse(partial.exists())
        self.assertFalse((destination / "stale.txt").exists())
        self.assertEqual((destination / "notes" / "example.md").read_text(encoding="utf-8"), "# Example\n")
        partial.mkdir(parents=True)
        (partial / "stale.txt").write_text("stale", encoding="utf-8")
        extract_backup(archive, destination)
        self.assertFalse(partial.exists())

    def test_extract_rejects_unsafe_entries_before_writing(self) -> None:
        link = zipfile.ZipInfo("link")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for name in ("../x", "/etc/x", "C:/x", "a\\..\\b", "a//b", "/", "//server/x", ".. /x", link):
            with self.subTest(name=name):
                archive = self.root / "unsafe.zip"
                with zipfile.ZipFile(archive, "w") as output:
                    output.writestr("safe.md", "must not be extracted")
                    output.writestr(name, "target")
                destination = self.root / "backups" / "extracted"
                with self.assertRaisesRegex(ValueError, "^unsafe_entry$"):
                    extract_backup(archive, destination)
                self.assertFalse(destination.exists())
                self.assertFalse(destination.with_name("extracted.partial").exists())

    def manual_archive(self, names: tuple[str, ...]) -> Path:
        archive = self.root / "manual.zip"
        with zipfile.ZipFile(archive, "w") as output:
            for name in names:
                output.writestr(name, "" if name.endswith("/") else "# Note\n")
        archive.with_name(archive.name + ".sha256").write_text(
            f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n", encoding="utf-8",
        )
        return archive

    def test_extract_rejects_colliding_full_paths(self) -> None:
        for names in (("notes/a.md", "notes/A.md"), ("notes/ç.md", "notes/c\u0327.md"),
                      ("notes/a.md", "notes/A.md/"), ("notes/", "NOTES/")):
            with self.subTest(names=names):
                archive = self.manual_archive(names)
                destination = self.root / "extracted"
                with self.assertRaisesRegex(ValueError, "^unsafe_entry$"):
                    extract_backup(archive, destination, replace_existing=False)
                self.assertFalse(destination.exists())
                self.assertFalse(destination.with_name("extracted.partial").exists())

    def test_extract_rejects_windows_device_names_on_every_platform(self) -> None:
        names = ("notes/CON.md", "aux", "notes/com1.txt ", "notes/PRN/x.md", "NUL.md",
                 "notes/Lpt9.log", "notes/CON .md")
        for name in names:
            with self.subTest(name=name):
                archive = self.manual_archive((name,))
                destination = self.root / "extracted"
                with self.assertRaisesRegex(ValueError, "^unsafe_entry$"):
                    extract_backup(archive, destination, replace_existing=False)
                self.assertFalse(destination.exists())
                self.assertFalse(destination.with_name("extracted.partial").exists())
        archive = self.manual_archive(("notes/", "notes/console.md", "notes/CONx.md"))
        destination = extract_backup(archive, self.root / "extracted", replace_existing=False)
        self.assertTrue((destination / "notes/console.md").is_file())
        self.assertTrue((destination / "notes/CONx.md").is_file())

    @unittest.skipIf(os.name == "nt", "POSIX permissions only")
    def test_extracted_backup_is_private_including_implicit_directories_and_marker(self) -> None:
        archive = self.manual_archive(("notes/deep/", "notes/deep/note.md", "other/nested/note.md"))
        destination = extract_backup(archive, self.root / "extracted", replace_existing=False)
        for path in (destination, destination / "notes", destination / "notes/deep",
                     destination / "other", destination / "other/nested",
                     destination / "notes/deep/note.md", destination / EXTRACTED_MARKER):
            with self.subTest(path=path):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode) & 0o077, 0)
        self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o700)

    def test_extract_rejects_existing_output_and_cleans_partial(self) -> None:
        archive = self.manual_archive(("notes/a.md",))
        destination = self.root / "extracted"
        original = os.open

        def occupied(path: Path, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
            if Path(path).name == "a.md":
                raise FileExistsError(path)
            return original(path, flags, mode, dir_fd=dir_fd)

        with patch("beyin_web.backup.os.open", side_effect=occupied), \
                self.assertRaisesRegex(ValueError, "^unsafe_entry$"):
            extract_backup(archive, destination, replace_existing=False)
        self.assertFalse(destination.exists())
        self.assertFalse(destination.with_name("extracted.partial").exists())

    def test_extract_rejects_too_many_entries(self) -> None:
        archive = self.root / "many.zip"
        with zipfile.ZipFile(archive, "w") as output:
            for index in range(50_001):
                output.writestr(str(index), b"")
        with self.assertRaisesRegex(ValueError, "^too_large$"):
            extract_backup(archive, self.root / "backups" / "extracted")

    def test_extract_rejects_declared_size_over_two_gib(self) -> None:
        archive = self.root / "large.zip"
        with zipfile.ZipFile(archive, "w"):
            pass
        entry = zipfile.ZipInfo("large")
        entry.file_size = 2 * 1024 * 1024 * 1024 + 1
        with patch.object(zipfile.ZipFile, "infolist", return_value=[entry]), \
                self.assertRaisesRegex(ValueError, "^too_large$"):
            extract_backup(archive, self.root / "backups" / "extracted")

    def test_backup_view_requires_directory_and_forces_safe_flags(self) -> None:
        for language in ("tr", "en"):
            with self.subTest(language=language), self.assertRaises(SystemExit) as error:
                parse_args(["--backup-view", "Example", "--lang", language])
            self.assertEqual(error.exception.code, 2)
        args = parse_args(["--backup-view", "Example", "--backup-dir", str(self.target)])
        self.assertTrue(args.read_only)
        self.assertTrue(args.no_beyin)
        self.assertEqual(args.port, 7374)

    def test_backup_view_binding_starts_at_7374(self) -> None:
        attempted: list[int] = []
        expected = object()

        def create(settings: Settings, source: object, runtime: object):
            attempted.append(settings.port)
            if settings.port == 7374:
                raise OSError(errno.EADDRINUSE, "occupied")
            return expected

        settings = Settings(vault=self.vault, port=8100, backup_view={"label": "Example"})
        with patch("beyin_web.__main__.create_server", side_effect=create):
            self.assertIs(bind_server(settings, None, None), expected)
        self.assertEqual(attempted, [7374, 7375])

    def test_open_missing_unverified_and_timeout(self) -> None:
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target)
        with self.assertRaises(LookupError):
            open_backup(settings, "0" * 12)
        info = self.create()
        checksum = self.target / (info.file + ".sha256")
        checksum.unlink()
        with self.assertRaisesRegex(ValueError, "^unverified$"), patch("beyin_web.backup.subprocess.Popen") as spawn:
            open_backup(settings, info.id)
        spawn.assert_not_called()
        archive = self.target / info.file
        checksum.write_text(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {info.file}\n", encoding="utf-8")
        with patch("beyin_web.backup.data_directory", return_value=self.root), \
                patch("beyin_web.backup.extracted_dir", return_value=self.root / "backups" / "extracted"), \
                patch("beyin_web.backup.running.find_running", return_value=None), \
                patch("beyin_web.backup.subprocess.Popen"), \
                patch("beyin_web.backup.time.monotonic", side_effect=[0, 16]), \
                self.assertRaises(TimeoutError):
            open_backup(settings, info.id)

    def test_open_address_is_loopback_and_token_is_encoded(self) -> None:
        info = self.create()
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target,
                            token="a+b&c")
        with patch("beyin_web.backup.data_directory", return_value=self.root), \
                patch("beyin_web.backup.extracted_dir", return_value=self.root / "backups" / "extracted"), \
                patch("beyin_web.backup.running.find_running", return_value=7378), \
                patch("beyin_web.backup.subprocess.Popen") as spawn:
            address = open_backup(settings, info.id)
        parsed = urllib.parse.urlsplit(address)
        self.assertEqual((parsed.scheme, parsed.hostname, parsed.port, parsed.path),
                         ("http", "127.0.0.1", 7378, "/"))
        self.assertEqual(urllib.parse.parse_qs(parsed.query), {"t": [settings.token]})
        spawn.assert_not_called()

    def test_open_real_viewer_reuses_server_and_never_calls_beyin(self) -> None:
        called = self.root / "beyin-called.txt"
        (self.vault / "beyin.py").write_text(
            f"from pathlib import Path\nPath({str(called)!r}).write_text('called', encoding='utf-8')\n",
            encoding="utf-8",
        )
        password = "portable viewer password" if getattr(self, "encrypted_view", False) else None
        with patch("beyin_web.backup.data_directory", return_value=self.root / "creation-data"):
            info = self.create(password=password)
        data = self.root / "data"
        environment = {"LOCALAPPDATA": str(data), "XDG_DATA_HOME": str(data)}
        if sys.platform == "darwin":
            environment["HOME"] = str(data)
        real_popen = subprocess.Popen
        for token_enabled in (True, False):
            with self.subTest(token_enabled=token_enabled), patch.dict(os.environ, environment):
                settings = load_settings(self.vault, self.root / "viewer-config", port=7373,
                                         token_enabled=token_enabled, backup_dir=self.target)
                processes: list[subprocess.Popen] = []

                def spawn(*args: object, **kwargs: object):
                    process = real_popen(*args, **kwargs)
                    processes.append(process)
                    return process

                opener = urllib.request.build_opener(
                    urllib.request.ProxyHandler({}),
                    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                )
                base = ""
                api_key = None

                def request(method: str, path: str, body: object = None):
                    headers = {"Origin": base.rstrip("/"), "X-Beyin-Web": "1",
                               "Content-Type": "application/json"}
                    if api_key is not None:
                        headers["X-Beyin-Web-Key"] = api_key
                    data_bytes = json.dumps(body).encode("utf-8") if body is not None else None
                    query = urllib.request.Request(base + path, data=data_bytes, headers=headers, method=method)
                    try:
                        response = opener.open(query, timeout=5)
                    except urllib.error.HTTPError as error:
                        response = error
                    with response:
                        return response.status, json.loads(response.read())

                try:
                    with patch("beyin_web.backup.subprocess.Popen", side_effect=spawn) as popen:
                        address = open_backup(settings, info.id, password)
                        parsed = urllib.parse.urlsplit(address)
                        self.assertEqual(parsed.hostname, "127.0.0.1")
                        self.assertEqual(bool(parsed.query), token_enabled)
                        base = f"http://127.0.0.1:{parsed.port}/"
                        with opener.open(address, timeout=5) as response:
                            response.read()
                            if token_enabled:
                                fragment = urllib.parse.urlsplit(response.geturl()).fragment
                                self.assertTrue(fragment.startswith("bw-key="))
                                api_key = fragment.removeprefix("bw-key=")
                                self.assertTrue(api_key)
                        status, pulse = request("GET", "api/v1/pulse")
                        self.assertEqual(status, 200)
                        self.assertEqual(pulse["backup_view"], {
                            "label": info.vault_name, "created_at": info.created_at,
                            "home": "http://127.0.0.1:7373/",
                        })
                        self.assertTrue(pulse["read_only"])
                        self.assertFalse(pulse["beyin"]["available"])
                        status, payload = request("POST", "api/v1/goals", {})
                        self.assertEqual(status, 403)
                        self.assertEqual(payload["error"]["code"], "read_only")
                        request("GET", "api/v1/search?mode=beyin&q=example")
                        self.assertFalse(called.exists())
                        self.assertEqual(open_backup(settings, info.id), address)
                        self.assertEqual(popen.call_count, 1)
                        expected_data = (data / "Library" / "Application Support" / "beyin-web"
                                         if sys.platform == "darwin" else data / "beyin-web")
                        self.assertEqual(extracted_dir(info.id).parent, expected_data / "backups")
                finally:
                    try:
                        if base:
                            status, _ = request("POST", "api/v1/shutdown", {})
                            self.assertEqual(status, 200)
                    finally:
                        for process in processes:
                            try:
                                process.wait(timeout=10)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                process.wait(timeout=5)
                                self.fail("Backup viewer did not stop after shutdown")
                        if password is not None:
                            self.assertFalse(extracted_dir(info.id).exists())


    @unittest.skipUnless(backup_crypto.available(), "optional cryptography is unavailable")
    def test_encrypted_real_viewer_wipes_on_shutdown(self) -> None:
        self.encrypted_view = True
        self.test_open_real_viewer_reuses_server_and_never_calls_beyin()

    def test_private_exclusion_includes_sensitive_attachments_and_receipts(self) -> None:
        additions = {
            "notes/secret-source.md": "---\nvisibility: private\n---\n# Secret\n",
            "private/secret.md": "# Sensitive\n",
            "private/image.png": "sensitive attachment",
            "receipts/private-reference.md": "---\nkind: receipt\ntype: receipt\nrefs:\n  - notes/secret-source.md\n---\n# Receipt\n",
            "notes/public-backup.md": "# Public\n",
        }
        for name, content in additions.items():
            path = self.vault / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        info = self.create(exclude_private=True)
        with zipfile.ZipFile(self.target / info.file) as archive:
            names = archive.namelist()
            for name in additions:
                self.assertEqual(name in names, name == "notes/public-backup.md", name)
            manifest = json.loads(archive.read(MANIFEST))
            self.assertIs(manifest["private_excluded"], True)
            self.assertGreaterEqual(manifest["private_skipped"], 4)
            self.assertEqual(manifest["schema"], 1)
            self.assertNotIn("secret-source", json.dumps(manifest))
        self.assertIs(info.private_excluded, True)
        plain = self.create()
        self.assertIs(plain.private_excluded, False)
        with zipfile.ZipFile(self.target / plain.file) as archive:
            self.assertTrue(set(additions).issubset(archive.namelist()))

    def test_missing_encryption_rejects_creation_without_writing(self) -> None:
        with patch.object(backup_crypto, "available", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "^encryption_unavailable$"):
                self.create(password="a strong password")
        self.assertFalse(self.target.exists())

    @unittest.skipUnless(backup_crypto.available(), "optional cryptography is unavailable")
    def test_encrypted_creation_import_open_restore_and_temporary_cleanup(self) -> None:
        password = "portable password 41"
        data = self.root / "data"
        settings = Settings(vault=self.vault, config_dir=self.root / "config", backup_dir=self.target,
                            token_enabled=False)
        with patch("beyin_web.backup.data_directory", return_value=data):
            item = self.create(password=password, exclude_private=True)
            self.assertEqual({p.name for p in self.target.iterdir()}, {item.file, item.file + ".sha256"})
            self.assertTrue(item.file.endswith(".bwenc"))
            self.assertEqual(list((data / "tmp").iterdir()), [])
            listed = list_backups(self.target)[0]
            self.assertTrue(listed.encrypted)
            self.assertIsNone(listed.files)
            self.assertIsNone(listed.counts)
            self.assertIsNone(listed.beyin_version)
            self.assertIsNone(listed.private_excluded)
            self.assertEqual(listed.vault_name, self.vault.name)
            self.assertEqual(datetime.fromisoformat(listed.created_at).strftime("%Y%m%d-%H%M%S"), "20261127-193000")
            for value, code in ((None, "password_required"), ("wrong password", "backup_password")):
                with patch("beyin_web.backup.running.find_running", return_value=None):
                    with self.assertRaisesRegex(ValueError, f"^{code}$"):
                        open_backup(settings, item.id, value)
                self.assertEqual(list((data / "tmp").iterdir()), [])
            with patch("beyin_web.backup.running.find_running", side_effect=[None, 7374]), \
                    patch("beyin_web.backup.subprocess.Popen") as spawn:
                self.assertEqual(open_backup(settings, item.id, password), "http://127.0.0.1:7374/")
                self.assertIn("--wipe-on-exit", spawn.call_args.args[0])
                self.assertNotIn(password, repr(spawn.call_args))
            destination = extracted_dir(item.id)
            self.assertEqual(json.loads((destination / EXTRACTED_MARKER).read_text(encoding="utf-8")), {"encrypted": True})
            with patch("beyin_web.backup.running.find_running", return_value=7374), \
                    patch.object(backup_crypto, "decrypt_file") as decrypt:
                self.assertEqual(open_backup(settings, item.id), "http://127.0.0.1:7374/")
                decrypt.assert_not_called()
            restored = restore_backup(settings, item.id, password)
            for path in destination.rglob("*"):
                if path.is_file() and path.name != EXTRACTED_MARKER:
                    self.assertEqual(path.read_bytes(), (restored / path.relative_to(destination)).read_bytes())
            self.assertTrue((restored / ".beyin-web-restored").exists())
            self.assertEqual(list((data / "tmp").iterdir()), [])
            raw = (self.target / item.file).read_bytes()
            target = self.root / "imported"
            imported = import_backup(target, io.BytesIO(raw), len(raw), now=self.now, filename=item.file)
            self.assertEqual(imported.file, item.file)
            self.assertTrue(imported.encrypted)
            with self.assertRaisesRegex(RuntimeError, "^backup_exists$"):
                import_backup(target, io.BytesIO(raw), len(raw), now=self.now, filename=item.file)
            wipe_encrypted_copy(destination)
            self.assertFalse(destination.exists())
            self.assertTrue(restored.exists())

    @unittest.skipUnless(backup_crypto.available(), "optional cryptography is unavailable")
    def test_encryption_failure_cleans_plain_and_encrypted_temporary_files(self) -> None:
        with patch("beyin_web.backup.data_directory", return_value=self.root / "data"), \
                patch.object(backup_crypto, "encrypt_file", side_effect=OSError("encryption failed")):
            with self.assertRaises(OSError):
                self.create(password="portable password")
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertEqual(list((self.root / "data" / "tmp").iterdir()), [])

    def test_wipe_on_exit_and_startup_sweep_require_encrypted_marker_and_managed_path(self) -> None:
        data = self.root / "data"
        root = data / "backups"
        paths = [root / name for name in ("encrypted", "plain", "unmarked", "active")]
        outside = self.root / "unmanaged-wipe-copy"
        for path in (*paths, outside):
            path.mkdir(parents=True)
        encrypted, plain, unmarked, active = paths
        for path in (encrypted, active, outside):
            (path / EXTRACTED_MARKER).write_text('{"encrypted": true}', encoding="utf-8")
        (plain / EXTRACTED_MARKER).write_text("old checksum", encoding="utf-8")

        class FakeServer:
            settings = Settings(vault=encrypted)

            def serve_forever(self) -> None:
                raise KeyboardInterrupt

            def server_close(self) -> None:
                pass

        with patch("beyin_web.backup.data_directory", return_value=data), \
                patch("beyin_web.__main__.running_state.remove_running"):
            serve(FakeServer(), None, wipe_on_exit=True)
            self.assertFalse(encrypted.exists())
            for path in (plain, unmarked, outside):
                FakeServer.settings = Settings(vault=path)
                serve(FakeServer(), None, wipe_on_exit=True)
                self.assertTrue(path.exists())
            encrypted.mkdir()
            (encrypted / EXTRACTED_MARKER).write_text('{"encrypted": true}', encoding="utf-8")
            with patch("beyin_web.backup.running.find_running", side_effect=lambda path, *_args, **_kw: 7374 if path == active else None):
                sweep_encrypted_copies(self.root / "config")
            self.assertFalse(encrypted.exists())
            self.assertTrue(active.exists())
            self.assertTrue(plain.exists())

    def test_cli_encrypt_requires_terminal_and_exclude_private_creates_backup(self) -> None:
        for language in ("tr", "en"):
            with patch("beyin_web.__main__.config_directory", return_value=self.root / "config"), \
                    patch("beyin_web.__main__.sys.stdin") as terminal, \
                    patch("beyin_web.__main__.notify") as notify:
                terminal.isatty.return_value = False
                code = main(["--vault", str(self.vault), "--backup-dir", str(self.target),
                             "--backup", "--encrypt", "--lang", language])
                self.assertEqual(code, 2)
                self.assertIn("--encrypt", notify.call_args.args[0])
        with patch("beyin_web.__main__.config_directory", return_value=self.root / "config"):
            self.assertEqual(main(["--vault", str(self.vault), "--backup-dir", str(self.target),
                                   "--backup", "--exclude-private"]), 0)
        self.assertTrue(list_backups(self.target)[0].private_excluded)
        for option in ("--encrypt", "--exclude-private"):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                parse_args([option])
            self.assertEqual(error.exception.code, 2)


class BackupAPICase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.vault = make_vault(self.root)
        self.target = self.root / "backups"
        self.settings = Settings(vault=self.vault, port=0, token_enabled=False, backup_dir=self.target,
                                 config_dir=self.root / "config")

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

    def request(self, method: str, body: object = None, *, origin: bool = True,
                path: str = "/api/v1/backups"):
        port = self.server.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(connection.close)
        headers = {"Content-Type": "application/json", "X-Beyin-Web": "1"}
        if origin:
            headers["Origin"] = f"http://127.0.0.1:{port}"
        connection.request(method, path, body=json.dumps(body) if body is not None else None,
                           headers=headers)
        response = connection.getresponse()
        raw = response.read()
        return response.status, json.loads(raw) if raw else None

    def upload_request(self, raw: bytes | None, *, changes: dict[str, str | None] | None = None,
                       length: int | None = None, authenticated: bool = True):
        port = self.server.server_port
        headers = {
            "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/zip", "X-Beyin-Web": "1",
            "X-Beyin-Web-File": "desktop%20backup.zip", "Content-Length": str(length if length is not None else len(raw or b"")),
        }
        if authenticated:
            headers["Cookie"] = f"bw_session_{port}={self.server.session}"
            headers["X-Beyin-Web-Key"] = self.server.api_key
        for name, value in (changes or {}).items():
            if value is None:
                headers.pop(name, None)
            else:
                headers[name] = value
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
        self.addCleanup(connection.close)
        connection.putrequest("POST", "/api/v1/backups/upload")
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders()
        if raw is not None:
            connection.send(raw)
        response = connection.getresponse()
        return response.status, json.loads(response.read()), dict(response.getheaders())

    def download_request(self, method: str, path: str, *, body: object = None,
                         cookie: bool = True, key: bool = True, origin: bool = True
                         ) -> tuple[int, bytes, dict[str, str]]:
        port = self.server.server_port
        headers = {"Content-Type": "application/json", "X-Beyin-Web": "1"}
        if cookie:
            headers["Cookie"] = f"bw_session_{port}={self.server.session}"
        if key and method == "POST":
            headers["X-Beyin-Web-Key"] = self.server.api_key
        if origin:
            headers["Origin"] = f"http://127.0.0.1:{port}"
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        response = connection.getresponse()
        return response.status, response.read(), dict(response.getheaders())

    def download_ticket(self, item_id: str) -> str:
        status, raw, _ = self.download_request("POST", f"/api/v1/backups/{item_id}/download", body={})
        self.assertEqual(status, 200)
        url = json.loads(raw)["url"]
        self.assertRegex(url, r"^/download/[A-Za-z0-9_-]{43}$")
        return url

    def test_download_ticket_authentication_validation_and_read_only(self) -> None:
        item = create_backup(self.vault, self.target, now=datetime.now(timezone.utc), beyin_version=None)
        self.settings = replace(self.settings, token_enabled=True, token="test-secret")
        self.start_server()
        path = f"/api/v1/backups/{item.id}/download"
        for kwargs, status, code in (
            ({"key": False}, 401, "unauthorized"),
            ({"origin": False}, 403, "forbidden_origin"),
            ({"body": {"unexpected": True}}, 400, "bad_request"),
            ({"body": []}, 400, "bad_request"),
        ):
            with self.subTest(code=code, kwargs=kwargs):
                arguments = {"body": {}, **kwargs}
                actual, raw, _ = self.download_request("POST", path, **arguments)
                self.assertEqual((actual, json.loads(raw)["error"]["code"]), (status, code))
        self.download_ticket(item.id)
        for unknown in ("0" * 12, "invalid"):
            status, raw, _ = self.download_request("POST", f"/api/v1/backups/{unknown}/download", body={})
            self.assertEqual((status, json.loads(raw)["error"]["code"]), (404, "not_found"))
        self.server.settings = replace(self.server.settings, read_only=True)
        self.download_ticket(item.id)
        self.server.settings = replace(self.server.settings, backup_view={"label": "Work"})
        status, raw, _ = self.download_request("POST", path, body={})
        self.assertEqual((status, json.loads(raw)["error"]["code"]), (403, "read_only"))
        self.server.settings = replace(self.server.settings, backup_view=None)
        (self.target / (item.file + ".sha256")).write_text("0" * 64, encoding="utf-8")
        status, raw, _ = self.download_request("POST", path, body={})
        self.assertEqual((status, json.loads(raw)["error"]["code"]), (409, "backup_unverified"))

    def test_download_stream_headers_cookie_and_single_use(self) -> None:
        renamed = self.vault.with_name("Beyin Notları")
        self.vault.rename(renamed)
        self.vault = renamed
        self.settings = replace(self.settings, vault=renamed, token_enabled=True, token="test-secret")
        item = create_backup(self.vault, self.target, now=datetime.now(timezone.utc), beyin_version=None)
        expected = (self.target / item.file).read_bytes()
        self.start_server()
        url = self.download_ticket(item.id)
        self.assertEqual(self.download_request("GET", url, cookie=False)[0], 401)
        status, raw, headers = self.download_request("GET", url)
        self.assertEqual(status, 200)
        self.assertEqual(raw, expected)
        self.assertEqual(headers["Content-Type"], "application/zip")
        self.assertEqual(headers["Content-Length"], str(len(expected)))
        disposition = headers["Content-Disposition"]
        self.assertTrue(disposition.startswith('attachment; filename="'))
        fallback = disposition.split('filename="', 1)[1].split('"', 1)[0]
        self.assertTrue(fallback.isascii())
        self.assertIn("Beyin Notlar_", fallback)
        self.assertEqual(urllib.parse.unquote(disposition.split("filename*=UTF-8''", 1)[1]), item.file)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("X-Content-Type-Options", headers)
        self.assertEqual(self.download_request("GET", url)[0], 404)

    def test_download_expiry_changes_methods_and_invalid_tickets_without_login_mode(self) -> None:
        self.start_server()
        _, item = self.request("POST", {})
        url = self.download_ticket(item["id"])
        for method in ("HEAD", "POST", "PUT", "DELETE"):
            status, _, headers = self.download_request(method, url, body={} if method == "POST" else None)
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET")
        self.assertEqual(self.download_request("GET", url, cookie=False)[0], 200)
        for malformed in ("/download/../x", "/download/abcdefghij", "/download/" + "z" * 43):
            self.assertEqual(self.download_request("GET", malformed)[0], 404)
        url = self.download_ticket(item["id"])
        expires = self.server.download_tickets[url.removeprefix("/download/")][3]
        with patch("beyin_web.http.server.time.monotonic", return_value=expires + 1):
            self.assertEqual(self.download_request("GET", url)[0], 404)
        self.assertEqual(self.download_request("GET", url)[0], 404)
        url = self.download_ticket(item["id"])
        with (self.target / item["file"]).open("ab") as stream:
            stream.write(b"changed")
        status, raw, _ = self.download_request("GET", url)
        self.assertEqual((status, json.loads(raw)["error"]["code"]), (409, "backup_changed"))
        self.assertNotIn(str(self.target), raw.decode())
        self.assertNotIn(url.removeprefix("/download/"), raw.decode())
        self.assertEqual(self.download_request("GET", url)[0], 404)

    def test_download_ticket_limit_and_expired_ticket_pruning(self) -> None:
        self.start_server()
        _, item = self.request("POST", {})
        urls = [self.download_ticket(item["id"]) for _ in range(9)]
        self.assertEqual(len(self.server.download_tickets), 8)
        self.assertEqual(self.download_request("GET", urls[0])[0], 404)
        self.assertEqual(self.download_request("GET", urls[1])[0], 200)
        expires = max(entry[3] for entry in self.server.download_tickets.values())
        with patch("beyin_web.http.backups.time.monotonic", return_value=expires + 1):
            fresh = self.download_ticket(item["id"])
        self.assertEqual(list(self.server.download_tickets), [fresh.removeprefix("/download/")])

    def test_download_rechecks_mtime_location_and_missing_file(self) -> None:
        self.start_server()
        _, item = self.request("POST", {})
        path = self.target / item["file"]
        url = self.download_ticket(item["id"])
        info = path.stat()
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
        status, raw, _ = self.download_request("GET", url)
        self.assertEqual((status, json.loads(raw)["error"]["code"]), (409, "backup_changed"))
        url = self.download_ticket(item["id"])
        self.server.settings = replace(self.server.settings, backup_dir=self.root / "different")
        status, raw, _ = self.download_request("GET", url)
        self.assertEqual((status, json.loads(raw)["error"]["code"]), (409, "backup_changed"))
        self.server.settings = replace(self.server.settings, backup_dir=self.target)
        url = self.download_ticket(item["id"])
        path.unlink()
        status, raw, _ = self.download_request("GET", url)
        self.assertEqual((status, json.loads(raw)["error"]["code"]), (409, "backup_changed"))

    def test_download_refuses_archive_replaced_by_symlink(self) -> None:
        self.start_server()
        _, item = self.request("POST", {})
        path = self.target / item["file"]
        url = self.download_ticket(item["id"])
        original = self.target / "original.zip"
        path.rename(original)
        try:
            path.symlink_to(original)
        except OSError as error:
            self.skipTest(f"Symlinks unavailable: {error}")
        status, raw, _ = self.download_request("GET", url)
        self.assertEqual((status, json.loads(raw)["error"]["code"]), (409, "backup_changed"))
        self.assertEqual(self.download_request("GET", url)[0], 404)

    def test_listing_reports_sync_service(self) -> None:
        self.start_server(target=self.root / "Dropbox" / "backups")
        status, payload = self.request("GET")
        self.assertEqual(status, 200)
        self.assertEqual(payload["sync"], "Dropbox")

    def test_create_limit_and_legacy_listing(self) -> None:
        self.target.mkdir()
        for index in range(6):
            (self.target / f"old-{index}.zip").write_bytes(b"legacy")
        self.start_server()
        status, payload = self.request("GET")
        self.assertEqual(status, 200)
        self.assertEqual(payload["limit"], 5)
        self.assertEqual(len(payload["items"]), 6)
        status, payload = self.request("POST", {})
        self.assertEqual((status, payload["error"]["code"]), (409, "backup_limit"))
        self.assertEqual(len(list(self.target.iterdir())), 6)

    def test_upload_accepts_zip_with_session_key_and_keeps_json_writes(self) -> None:
        self.settings = replace(self.settings, token_enabled=True, token="test-upload-token")
        self.start_server()
        source = self.root / "from-work"
        item = create_backup(self.vault, source, now=datetime.now(timezone.utc), beyin_version=None)
        raw = (source / item.file).read_bytes()
        status, payload, _ = self.upload_request(raw)
        self.assertEqual(status, 201)
        self.assertEqual(payload["file"], item.file)
        self.assertTrue(verify_backup(self.target / payload["file"]))
        self.assertEqual(len(list_backups(self.target)), 1)
        status, payload, _ = self.upload_request(raw)
        self.assertEqual((status, payload["error"]["code"]), (409, "backup_exists"))
        self.server.settings = replace(self.server.settings, token_enabled=False)
        self.assertEqual(self.request("POST", {})[0], 201)

    def test_upload_early_refusals_do_not_wait_for_the_body(self) -> None:
        self.settings = replace(self.settings, token_enabled=True, token="test-upload-token")
        self.start_server()
        for changes, status, code in (
            ({"Content-Type": "application/json"}, 403, "forbidden_origin"),
            ({"Origin": None}, 403, "forbidden_origin"),
            ({"X-Beyin-Web": None}, 403, "forbidden_origin"),
            ({"X-Beyin-Web-Key": None}, 401, "unauthorized"),
            ({"Cookie": None}, 401, "unauthorized"),
            ({"Content-Length": str(MAX_UPLOAD + 1)}, 413, "backup_too_large"),
            ({"Content-Length": None}, 400, "bad_request"),
            ({"Content-Length": "-1"}, 400, "bad_request"),
            ({"Transfer-Encoding": "chunked"}, 400, "bad_request"),
            ({"X-Beyin-Web-File": "desktop.txt"}, 400, "bad_request"),
            ({"X-Beyin-Web-File": "%FF.zip"}, 400, "bad_request"),
            ({"X-Beyin-Web-File": "x" * 252 + ".zip"}, 400, "bad_request"),
        ):
            with self.subTest(changes=changes):
                actual, payload, headers = self.upload_request(None, length=100, changes=changes)
                self.assertEqual((actual, payload["error"]["code"]), (status, code))
                self.assertEqual(headers["Connection"], "close")
        self.assertFalse(self.target.exists())

    def test_upload_read_only_view_limit_and_busy_refuse_unread_body(self) -> None:
        self.start_server(read_only=True)
        status, payload, _ = self.upload_request(None, length=100)
        self.assertEqual((status, payload["error"]["code"]), (403, "read_only"))
        self.server.settings = replace(self.server.settings, read_only=False, backup_view={"label": "Work"})
        status, payload, _ = self.upload_request(None, length=100)
        self.assertEqual((status, payload["error"]["code"]), (403, "read_only"))
        self.server.settings = replace(self.server.settings, backup_view=None)
        with patch("beyin_web.http.backups.import_backup", side_effect=RuntimeError("backup_busy")):
            status, payload, _ = self.upload_request(None, length=100)
        self.assertEqual((status, payload["error"]["code"]), (409, "backup_busy"))
        self.target.mkdir()
        for index in range(5):
            (self.target / f"old-{index}.zip").write_bytes(b"legacy")
        status, payload, headers = self.upload_request(None, length=100)
        self.assertEqual((status, payload["error"]["code"]), (409, "backup_limit"))
        self.assertEqual(headers["Connection"], "close")

    def test_upload_invalid_archive_and_unsafe_archive_mapping(self) -> None:
        self.start_server()
        for names, expected in ((("note.md",), "backup_invalid"), (("../x",), "backup_unsafe")):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as archive:
                for name in names:
                    archive.writestr(name, "test")
            status, payload, _ = self.upload_request(stream.getvalue())
            self.assertEqual((status, payload["error"]["code"]), (422, expected))
        status, payload, _ = self.upload_request(b"broken zip")
        self.assertEqual((status, payload["error"]["code"]), (422, "backup_invalid"))
        self.assertEqual(list(self.target.iterdir()), [])

    def test_delete_http_success_unknown_read_only_and_json_validation(self) -> None:
        self.start_server()
        status, item = self.request("POST", {})
        self.assertEqual(status, 201)
        self.assertEqual(self.request("POST", {})[0], 201)
        self.assertEqual(self.request("POST", {})[0], 201)
        path = f'/api/v1/backups/{item["id"]}/delete'
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
        self.addCleanup(connection.close)
        connection.request("POST", path, body=b"not-json", headers={
            "Content-Type": "application/json", "X-Beyin-Web": "1",
            "Origin": f"http://127.0.0.1:{self.server.server_port}",
        })
        response = connection.getresponse()
        self.assertEqual(response.status, 400)
        self.assertEqual(json.loads(response.read())["error"]["code"], "bad_request")
        self.assertEqual(self.request("POST", [], path=path)[0], 400)
        self.assertEqual(self.request("POST", {"unexpected": True}, path=path)[0], 400)
        self.server.settings = replace(self.server.settings, read_only=True)
        self.assertEqual(self.request("POST", {}, path=path)[0], 403)
        self.server.settings = replace(self.server.settings, read_only=False, backup_view={"label": "Work"})
        self.assertEqual(self.request("POST", {}, path=path)[0], 403)
        self.server.settings = replace(self.server.settings, backup_view=None)
        with patch("beyin_web.backup.data_directory", return_value=self.root / "data"), \
                patch("beyin_web.backup.running.find_running", return_value=None):
            self.assertEqual(self.request("POST", {}, path=path), (204, None))
        self.assertFalse((self.target / item["file"]).exists())
        self.assertEqual(self.request("POST", {}, path=path)[0], 404)
        self.assertEqual(self.request("POST", {}, path="/api/v1/backups/invalid/delete")[0], 404)

    def test_delete_http_preserves_two_backups(self) -> None:
        self.start_server()
        items = []
        for _ in range(2):
            status, item = self.request("POST", {})
            self.assertEqual(status, 201)
            items.append(item)
        before = {path.name: path.read_bytes() for path in self.target.iterdir()}
        with patch("beyin_web.backup.running.find_running") as running:
            for item in items:
                status, payload = self.request("POST", {}, path=f'/api/v1/backups/{item["id"]}/delete')
                self.assertEqual((status, payload["error"]["code"]), (409, "backup_minimum"))
            running.assert_not_called()
        self.assertEqual({path.name: path.read_bytes() for path in self.target.iterdir()}, before)

    def test_delete_http_busy_and_unsafe_error_mapping(self) -> None:
        self.start_server()
        for error, status, code in ((RuntimeError("backup_in_use"), 409, "backup_in_use"),
                                    (RuntimeError("backup_minimum"), 409, "backup_minimum"),
                                    (ValueError("unsafe_destination"), 500, "backup_failed")):
            with patch("beyin_web.http.backups.delete_backup", side_effect=error):
                actual, payload = self.request("POST", {}, path="/api/v1/backups/012345abcdef/delete")
                self.assertEqual((actual, payload["error"]["code"]), (status, code))

    def test_first_run_pulse_dismiss_and_restore(self) -> None:
        self.start_server()
        pulse_path = "/api/v1/pulse"
        self.assertIsNone(self.request("GET", path=pulse_path)[1]["first_run"])
        remember_vault(self.settings.config_dir, self.vault)
        self.assertIsNone(self.request("GET", path=pulse_path)[1]["first_run"])
        _, item = self.request("POST", {})
        first_run = self.request("GET", path=pulse_path)[1]["first_run"]
        self.assertEqual(first_run["count"], 1)
        self.assertEqual(first_run["newest"]["id"], item["id"])
        self.assertEqual(self.request("POST", {}, path="/api/v1/backups/first-run/dismiss"), (204, None))
        self.assertIsNone(self.request("GET", path=pulse_path)[1]["first_run"])
        status, result = self.request("POST", {}, path=f'/api/v1/backups/{item["id"]}/restore')
        self.assertEqual(status, 201)
        self.assertEqual(result, {"vault_name": f"{self.vault.name} (yedekten)"})
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertEqual(self.server.settings.vault, self.vault)

    def test_restore_is_forbidden_but_dismiss_allowed_in_read_only(self) -> None:
        remember_vault(self.settings.config_dir, self.vault)
        self.start_server(read_only=True)
        status, result = self.request("POST", {}, path="/api/v1/backups/012345abcdef/restore")
        self.assertEqual((status, result["error"]["code"]), (403, "read_only"))
        self.assertEqual(self.request("POST", {}, path="/api/v1/backups/first-run/dismiss"), (204, None))
        self.assertFalse(first_run_pending(self.settings))

    def test_restore_error_mapping_and_request_validation(self) -> None:
        self.start_server()
        path = "/api/v1/backups/012345abcdef/restore"
        for error, expected_status, code in (
            (LookupError(), 404, "not_found"),
            (ValueError("unverified"), 409, "backup_unverified"),
            (ValueError("unsafe_entry"), 422, "backup_unsafe"),
            (ValueError("too_large"), 422, "backup_unsafe"),
            (FileExistsError(), 409, "restore_target_exists"),
            (TimeoutError(), 504, "timeout"),
            (OSError("private path"), 500, "backup_failed"),
        ):
            with self.subTest(code=code), patch("beyin_web.http.backups.restore_backup", side_effect=error):
                status, payload = self.request("POST", {}, path=path)
            self.assertEqual((status, payload["error"]["code"]), (expected_status, code))
            self.assertNotIn("private path", json.dumps(payload))
        with patch("beyin_web.http.backups.restore_backup") as restoring:
            self.assertEqual(self.request("POST", {"unexpected": True}, path=path)[0], 400)
            self.assertEqual(self.request("POST", {}, origin=False, path=path)[0], 403)
            self.assertEqual(self.request("POST", {}, path="/api/v1/backups/invalid/restore")[0], 404)
        restoring.assert_not_called()

    def test_get_and_post(self) -> None:
        self.start_server()
        status, payload = self.request("GET")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"dir": str(self.target.resolve()), "items": [], "last": None, "limit": 5, "sync": None, "encryption": backup_crypto.available()})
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

    def test_open_in_read_only_and_backup_view(self) -> None:
        self.settings = replace(self.settings, backup_view={"label": "Previous backup"})
        remember_vault(self.settings.config_dir, self.vault)
        self.start_server(read_only=True)
        self.assertIsNone(self.request("GET", path="/api/v1/pulse")[1]["first_run"])
        path = "/api/v1/backups/012345abcdef/open"
        with patch("beyin_web.http.backups.open_backup", return_value="http://127.0.0.1:7374/") as opening:
            status, payload = self.request("POST", {}, path=path)
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"url": "http://127.0.0.1:7374/"})
        self.assertEqual(urllib.parse.urlsplit(payload["url"]).hostname, "127.0.0.1")
        opening.assert_called_once_with(self.server.settings, "012345abcdef")
        self.assertFalse(first_run_pending(self.settings))
        self.assertIsNone(self.request("GET", path="/api/v1/pulse")[1]["first_run"])
        status, payload = self.request("POST", {}, path="/api/v1/backups/012345abcdef/restore")
        self.assertEqual((status, payload["error"]["code"]), (403, "read_only"))

    def test_open_error_mapping(self) -> None:
        self.start_server()
        path = "/api/v1/backups/012345abcdef/open"
        cases = (
            (LookupError(), 404, "not_found"),
            (ValueError("unverified"), 409, "backup_unverified"),
            (ValueError("unsafe_entry"), 422, "backup_unsafe"),
            (ValueError("too_large"), 422, "backup_unsafe"),
            (TimeoutError(), 504, "timeout"),
            (OSError("private vault contents"), 500, "backup_failed"),
        )
        for error, expected_status, code in cases:
            with self.subTest(code=code), patch("beyin_web.http.backups.open_backup", side_effect=error):
                status, payload = self.request("POST", {}, path=path)
            self.assertEqual(status, expected_status)
            self.assertEqual(payload["error"]["code"], code)
            self.assertNotIn("private vault contents", json.dumps(payload))

    def test_open_requires_empty_body_origin_and_valid_id(self) -> None:
        self.start_server()
        path = "/api/v1/backups/012345abcdef/open"
        with patch("beyin_web.http.backups.open_backup") as opening:
            self.assertEqual(self.request("POST", {"unexpected": True}, path=path)[0], 400)
            self.assertEqual(self.request("POST", {}, origin=False, path=path)[0], 403)
            self.assertEqual(self.request("POST", {}, path="/api/v1/backups/not-an-id/open")[0], 404)
        opening.assert_not_called()

    def test_unavailable_encryption_and_password_request_validation(self) -> None:
        self.start_server()
        with patch.object(backup_crypto, "available", return_value=False):
            self.assertIs(self.request("GET")[1]["encryption"], False)
            status, payload = self.request("POST", {"password": "portable password"})
            self.assertEqual((status, payload["error"]["code"]), (409, "encryption_unavailable"))
        for body in ({"exclude_private": 1}, {"exclude_private": "yes"}, {"password": None},
                     {"password": 123}, {"unknown": True}):
            with self.subTest(body=body):
                self.assertEqual(self.request("POST", body)[0], 400)
        status, payload = self.request("POST", {"password": "short"})
        self.assertEqual((status, payload["error"]["code"]), (400, "password_weak"))
        _, item = self.request("POST", {"exclude_private": True})
        self.assertIs(item["private_excluded"], True)
        for action in ("open", "restore"):
            status, payload = self.request("POST", {"password": "portable password"},
                                           path=f'/api/v1/backups/{item["id"]}/{action}')
            self.assertEqual((status, payload["error"]["code"]), (400, "bad_request"))

    @unittest.skipUnless(backup_crypto.available(), "optional cryptography is unavailable")
    def test_encrypted_api_password_errors_open_restore_and_no_password_in_stderr(self) -> None:
        self.start_server()
        password = "do not disclose this password"
        captured = io.StringIO()
        data = self.root / "data"
        with redirect_stderr(captured), patch("beyin_web.backup.data_directory", return_value=data):
            status, item = self.request("POST", {"password": password})
            self.assertEqual(status, 201)
            self.assertTrue(item["encrypted"])
            self.assertEqual(self.request("GET")[1]["items"], [item])
            for action in ("open", "restore"):
                endpoint = f'/api/v1/backups/{item["id"]}/{action}'
                for body, expected, code in (({}, 400, "password_required"),
                                             ({"password": password + "wrong"}, 422, "backup_password")):
                    with patch("beyin_web.backup.running.find_running", return_value=None):
                        actual, payload = self.request("POST", body, path=endpoint)
                    self.assertEqual((actual, payload["error"]["code"]), (expected, code))
                    self.assertNotIn(password, json.dumps(payload))
                with patch.object(backup_crypto, "available", return_value=False), \
                        patch("beyin_web.backup.running.find_running", return_value=None):
                    actual, payload = self.request("POST", {"password": password}, path=endpoint)
                self.assertEqual((actual, payload["error"]["code"]), (409, "encryption_unavailable"))
            with patch("beyin_web.backup.running.find_running", side_effect=[None, 7374]), \
                    patch("beyin_web.backup.subprocess.Popen"):
                actual, payload = self.request("POST", {"password": password},
                                               path=f'/api/v1/backups/{item["id"]}/open')
            self.assertEqual(actual, 200)
            self.assertTrue(payload["url"].startswith("http://127.0.0.1:7374/"))
            actual, payload = self.request("POST", {"password": password},
                                           path=f'/api/v1/backups/{item["id"]}/restore')
            self.assertEqual(actual, 201)
            restored = self.vault.with_name(payload["vault_name"])
            for path in self.vault.rglob("*"):
                if path.is_file() and not path.is_symlink() and not {".git", "node_modules"}.intersection(path.relative_to(self.vault).parts):
                    self.assertEqual(path.read_bytes(), (restored / path.relative_to(self.vault)).read_bytes())
            self.assertEqual(list((data / "tmp").iterdir()), [])
            self.assertNotIn(password, json.dumps(item))
            self.assertNotIn(password, json.dumps(payload))
        self.assertNotIn(password, captured.getvalue())

    @unittest.skipUnless(backup_crypto.available(), "optional cryptography is unavailable")
    def test_encrypted_upload_download_and_invalid_header(self) -> None:
        self.start_server()
        with patch("beyin_web.backup.data_directory", return_value=self.root / "data"):
            item = create_backup(self.vault, self.root / "source", now=datetime.now(timezone.utc),
                                 beyin_version=None, password="portable password")
        raw = (self.root / "source" / item.file).read_bytes()
        headers = {"Content-Type": "application/octet-stream", "X-Beyin-Web-File": urllib.parse.quote(item.file)}
        status, payload, _ = self.upload_request(raw, changes=headers)
        self.assertEqual(status, 201)
        self.assertTrue(payload["encrypted"])
        self.assertEqual(self.request("GET")[1]["items"], [payload])
        status, duplicate, _ = self.upload_request(raw, changes=headers)
        self.assertEqual((status, duplicate["error"]["code"]), (409, "backup_exists"))
        status, invalid, _ = self.upload_request(b"invalid header", changes=headers)
        self.assertEqual((status, invalid["error"]["code"]), (422, "backup_invalid"))
        url = self.download_ticket(payload["id"])
        status, downloaded, response_headers = self.download_request("GET", url)
        self.assertEqual(status, 200)
        self.assertEqual(downloaded, raw)
        self.assertEqual(response_headers["Content-Type"], "application/octet-stream")

    def test_invalid_encrypted_upload_is_checked_without_library(self) -> None:
        self.start_server()
        with patch.object(backup_crypto, "available", return_value=False):
            status, payload, _ = self.upload_request(b"bad header", changes={
                "Content-Type": "application/octet-stream", "X-Beyin-Web-File": "backup.bwenc",
            })
        self.assertEqual((status, payload["error"]["code"]), (422, "backup_invalid"))
