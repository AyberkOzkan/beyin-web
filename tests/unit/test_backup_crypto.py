# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from beyin_web import backup_crypto as crypto


class PasswordTests(unittest.TestCase):
    def test_password_limits_and_normalisation(self) -> None:
        for password in (None, 123, "a" * 9, "a" * 1025, "e\u0301" * 9):
            with self.subTest(password_type=type(password).__name__), self.assertRaisesRegex(ValueError, "^password_weak$"):
                crypto.check_password(password)
        for password in ("a" * 10, "a" * 1024, "e\u0301" * 10):
            crypto.check_password(password)

    def test_availability_is_cached_and_missing_import_is_supported(self) -> None:
        crypto.available.cache_clear()
        self.addCleanup(crypto.available.cache_clear)
        with patch.object(crypto, "_aesgcm", return_value=None) as loader:
            self.assertFalse(crypto.available())
            self.assertFalse(crypto.available())
            loader.assert_called_once_with()

    def test_malicious_kdf_is_rejected_before_scrypt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "bad.bwenc"
            header = {"schema": 1, "kdf": "scrypt", "n": 2**22, "r": 8, "p": 1,
                      "salt": base64.b64encode(b"s" * 16).decode("ascii"),
                      "cipher": "AES-256-GCM", "chunk": crypto.CHUNK,
                      "nonce_prefix": base64.b64encode(b"n" * 7).decode("ascii")}
            raw = json.dumps(header).encode("utf-8")
            source.write_bytes(crypto.MAGIC + len(raw).to_bytes(4, "big") + raw)
            with patch.object(crypto.hashlib, "scrypt") as derive:
                for action in (lambda: crypto.read_header(source),
                               lambda: crypto.decrypt_file(source, io.BytesIO(), "example-password")):
                    with self.assertRaisesRegex(ValueError, "^backup_invalid$"):
                        action()
                derive.assert_not_called()


@unittest.skipUnless(crypto.available(), "optional cryptography is unavailable")
class BackupCryptoTests(unittest.TestCase):
    password = "a portable password"

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.source = Path(directory.name) / "source.zip"
        self.encrypted = Path(directory.name) / "backup.bwenc"

    def encrypt(self, data: bytes) -> bytes:
        self.source.write_bytes(data)
        output = io.BytesIO()
        crypto.encrypt_file(self.source, output, self.password)
        self.encrypted.write_bytes(output.getvalue())
        return output.getvalue()

    def decrypt(self, password: str | None = None) -> bytes:
        output = io.BytesIO()
        crypto.decrypt_file(self.encrypted, output, password or self.password)
        return output.getvalue()

    def test_round_trip_empty_single_full_and_multiple_chunks(self) -> None:
        for size in (0, 1, crypto.CHUNK, crypto.CHUNK * 5 // 2):
            with self.subTest(size=size):
                data = (b"vault contents\x00\xff" * (size // 16 + 1))[:size]
                self.encrypt(data)
                self.assertEqual(self.decrypt(), data)

    def test_wrong_password_and_nfc_equivalence(self) -> None:
        self.password = "e\u0301" * 10
        self.encrypt(b"private")
        self.assertEqual(self.decrypt("é" * 10), b"private")
        with self.assertRaisesRegex(ValueError, "^backup_password$"):
            self.decrypt("another password")

    def test_header_authentication_reordering_truncation_and_trailing_bytes(self) -> None:
        raw = self.encrypt(b"x" * (crypto.CHUNK * 5 // 2))
        start = len(crypto.MAGIC) + 4
        end = start + int.from_bytes(raw[len(crypto.MAGIC):start], "big")
        parts = []
        position = end
        while position < len(raw):
            size = int.from_bytes(raw[position:position + 4], "big")
            parts.append(raw[position:position + 4 + size])
            position += 4 + size
        changed = bytearray(raw)
        salt = changed.index(b'"salt":"') + len(b'"salt":"')
        changed[salt] = ord("A") if changed[salt] != ord("A") else ord("B")
        cases = (bytes(changed), raw[:end] + parts[1] + parts[0] + parts[2],
                 raw[:-1], raw[:end] + b"".join(parts[:-1]), raw + b"trailing bytes")
        for index, data in enumerate(cases):
            with self.subTest(case=index):
                self.encrypted.write_bytes(data)
                with self.assertRaisesRegex(ValueError, "^backup_password$"):
                    self.decrypt()

    def test_same_password_uses_different_salts_and_ciphertext(self) -> None:
        first = self.encrypt(b"same data")
        salt = crypto.read_header(self.encrypted)["salt"]
        second = self.encrypt(b"same data")
        self.assertNotEqual(salt, crypto.read_header(self.encrypted)["salt"])
        self.assertNotEqual(first, second)
