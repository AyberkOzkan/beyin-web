# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from beyin_web import running


class RunningModeTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.vault = (self.directory / "vault").resolve()
        self.vault.mkdir()
        (self.directory / "running").mkdir()

    def lock(self, port: int, **fields: object) -> Path:
        path = self.directory / "running" / f"{port}.json"
        path.write_text(json.dumps({"schema": 1, "port": port, "pid": os.getpid(),
                                    "vault": str(self.vault), "session": "", **fields}),
                        encoding="utf-8")
        return path

    def test_reuse_requires_matching_mode_and_accepts_legacy_writable_lock(self) -> None:
        self.lock(7400)
        nonce = "0123456789abcdef" * 2
        with patch("beyin_web.running.http.client.HTTPConnection") as connection, \
                patch("beyin_web.running.secrets.token_hex", return_value=nonce):
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({
                "proof": running.running_proof("", nonce, str(self.vault), False),
            }).encode("utf-8")
            self.assertIsNone(running.find_running(self.vault, self.directory, read_only=True))
            connection.assert_not_called()
            self.assertEqual(running.find_running(self.vault, self.directory), 7400)
            self.lock(7401, read_only=True)
            response.read.return_value = json.dumps({
                "proof": running.running_proof("", nonce, str(self.vault), True),
            }).encode("utf-8")
            self.assertEqual(running.find_running(self.vault, self.directory, read_only=True), 7401)

    def test_read_only_field_must_be_boolean(self) -> None:
        for value in (0, 1, "false", None):
            with self.subTest(value=value):
                self.assertIsNone(running.read_running(self.lock(7400, read_only=value)))
        self.assertIs(running.read_running(self.lock(7400))["read_only"], False)

    def test_write_running_records_read_only_mode(self) -> None:
        server = SimpleNamespace(settings=SimpleNamespace(config_dir=self.directory,
                                 vault=self.vault, read_only=True, token_enabled=False),
                                 server_address=("127.0.0.1", 7400), session="unused")
        running.write_running(server)
        self.assertIs(running.read_running(self.directory / "running" / "7400.json")["read_only"], True)


class WriterModeTests(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "POSIX file permissions")
    def test_update_preserves_private_permissions(self) -> None:
        from beyin_web.vault.writer import VaultWriter

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "goal.md"
            path.write_text("before\n", encoding="utf-8")
            path.chmod(0o600)
            self.assertTrue(VaultWriter(root).update("goal.md", lambda text: text + "after\n"))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.read_text(encoding="utf-8"), "before\nafter\n")


class CompanionDirectoryTests(unittest.TestCase):
    def test_companion_paths_are_relative_and_contained(self) -> None:
        from beyin_web.runtime.beyin_cli import relative_companion_dir

        with tempfile.TemporaryDirectory() as directory:
            vault = Path(directory) / "vault"
            inside = vault / "memory" / "notes"
            for value in (str(inside), str(inside).replace("\\", "/"),
                          str(inside).replace("/", "\\"), "memory/notes", "memory\\notes"):
                with self.subTest(value=value):
                    self.assertEqual(relative_companion_dir(value, vault), "memory/notes")
            for value in (None, 3, "", ".", str(vault), str(vault.parent / "outside"),
                          str(vault) + "-other/memory", "../memory", "memory/../notes",
                          "memory\\..\\notes", "C:memory", "Z:/outside/memory",
                          "Z:\\outside\\memory", "\\\\server\\share\\memory"):
                with self.subTest(value=value):
                    self.assertIsNone(relative_companion_dir(value, vault))


class TokenPublicationTests(unittest.TestCase):
    def test_existing_token_does_not_generate_a_new_secret(self) -> None:
        from beyin_web.config import TOKEN_FILE, load_token

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TOKEN_FILE).write_text("existing_token\n", encoding="utf-8")
            with patch("beyin_web.config.secrets.token_urlsafe", side_effect=AssertionError("unexpected token")):
                self.assertEqual(load_token(root), "existing_token")

    def test_concurrent_first_starts_share_a_valid_token_twenty_times(self) -> None:
        from beyin_web.config import TOKEN_FILE, load_token

        with tempfile.TemporaryDirectory() as directory, ThreadPoolExecutor(max_workers=2) as pool:
            for attempt in range(20):
                root = Path(directory) / str(attempt)
                barrier = Barrier(2)

                def start() -> str:
                    barrier.wait(timeout=5)
                    return load_token(root)

                first = pool.submit(start)
                second = pool.submit(start)
                tokens = (first.result(timeout=10), second.result(timeout=10))
                self.assertEqual(tokens[0], tokens[1])
                self.assertRegex(tokens[0], r"^[A-Za-z0-9_-]{43}$")
                self.assertEqual((root / TOKEN_FILE).read_text(encoding="utf-8").strip(), tokens[0])
                self.assertEqual(list(root.iterdir()), [root / TOKEN_FILE])

    def test_link_publishes_a_complete_private_token(self) -> None:
        from beyin_web.config import TOKEN_FILE, load_token

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            observed: list[str] = []
            real_link = os.link

            def publish(source: Path, destination: Path) -> None:
                observed.append(Path(source).read_text(encoding="utf-8").strip())
                if os.name != "nt":
                    self.assertEqual(stat.S_IMODE(Path(source).stat().st_mode), 0o600)
                real_link(source, destination)

            with patch("beyin_web.config.os.link", side_effect=publish):
                token = load_token(root)
            self.assertEqual(observed, [token])
            self.assertEqual(list(root.iterdir()), [root / TOKEN_FILE])

    def test_unsupported_link_falls_back_without_replacing_existing_token(self) -> None:
        from beyin_web.config import load_token

        for error in (OSError("unsupported"), NotImplementedError()):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as directory:
                with patch("beyin_web.config.os.link", side_effect=error):
                    token = load_token(Path(directory))
                    self.assertEqual(load_token(Path(directory)), token)

    def test_reader_retries_an_empty_legacy_token(self) -> None:
        from beyin_web.config import TOKEN_FILE, load_token

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / TOKEN_FILE).write_text("", encoding="utf-8")
            with patch.object(Path, "read_text", side_effect=["", "valid_token\n"]), \
                    patch("time.sleep") as sleep:
                self.assertEqual(load_token(root), "valid_token")
            sleep.assert_called_once_with(0.05)


class InstanceETagTests(unittest.TestCase):
    def test_same_generation_has_distinct_etags_after_restart(self) -> None:
        from beyin_web.http.api import API

        with tempfile.TemporaryDirectory() as directory:
            server = MagicMock()
            server.settings.vault = Path(directory)
            server.session = "session-secret-must-not-be-an-etag"
            first, second = API(server), API(server)
            for suffix in ((), ("pulse-digest",), ("health-digest",), ("2026-11-27", "morning")):
                with self.subTest(suffix=suffix):
                    first_etag, second_etag = first._etag(1, *suffix), second._etag(1, *suffix)
                    self.assertNotEqual(first_etag, second_etag)
                    self.assertEqual(first_etag, first._etag(1, *suffix))
                    self.assertTrue(first_etag.startswith(f'"{first._instance}-1'))
                    self.assertNotIn(server.session, first_etag)
