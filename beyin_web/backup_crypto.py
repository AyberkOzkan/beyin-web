# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import base64
import hashlib
import json
import os
import unicodedata
from functools import cache
from pathlib import Path
from typing import Any, BinaryIO

MAGIC = b"BEYINWEB-ENC\x00\x01"
CHUNK = 1048576


def _aesgcm() -> type[Any] | None:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        return None
    return AESGCM


@cache
def available() -> bool:
    return _aesgcm() is not None


def check_password(password: str) -> None:
    if not isinstance(password, str) or not 10 <= len(unicodedata.normalize("NFC", password)) <= 1024:
        raise ValueError("password_weak")


def _header(stream: BinaryIO) -> tuple[dict[str, Any], bytes]:
    try:
        magic = stream.read(len(MAGIC))
        length_bytes = stream.read(4)
        length = int.from_bytes(length_bytes, "big")
        if magic != MAGIC or len(length_bytes) != 4 or not 0 < length <= 4096:
            raise ValueError
        raw = stream.read(length)
        if len(raw) != length:
            raise ValueError
        header = json.loads(raw.decode("utf-8"))
        if not isinstance(header, dict):
            raise ValueError
        n = header.get("n")
        if (type(header.get("schema")) is not int or header["schema"] != 1
                or header.get("kdf") != "scrypt" or header.get("cipher") != "AES-256-GCM"
                or type(n) is not int or not 2**14 <= n <= 2**20 or n & (n - 1)
                or type(header.get("r")) is not int or header["r"] != 8
                or type(header.get("p")) is not int or header["p"] != 1
                or type(header.get("chunk")) is not int or header["chunk"] != CHUNK):
            raise ValueError
        for name, size in (("salt", 16), ("nonce_prefix", 7)):
            value = header.get(name)
            if not isinstance(value, str) or len(base64.b64decode(value, validate=True)) != size:
                raise ValueError
        return header, magic + length_bytes + raw
    except (ValueError, UnicodeError, TypeError, KeyError, RecursionError):
        raise ValueError("backup_invalid") from None


def read_header(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        return _header(stream)[0]


def _cipher(header: dict[str, Any], password: str) -> Any:
    if not available():
        raise RuntimeError("encryption_unavailable")
    aesgcm = _aesgcm()
    if aesgcm is None:
        raise RuntimeError("encryption_unavailable")
    try:
        key = hashlib.scrypt(
            unicodedata.normalize("NFC", password).encode("utf-8"),
            salt=base64.b64decode(header["salt"]), n=header["n"], r=8, p=1,
            maxmem=256 * 1024 * 1024, dklen=32,
        )
    except (ValueError, UnicodeError):
        raise ValueError("backup_password") from None
    return aesgcm(key)


def encrypt_file(source: Path, destination_stream: BinaryIO, password: str) -> None:
    check_password(password)
    header = {
        "schema": 1, "kdf": "scrypt", "n": 131072, "r": 8, "p": 1,
        "salt": base64.b64encode(os.urandom(16)).decode("ascii"),
        "cipher": "AES-256-GCM", "chunk": CHUNK,
        "nonce_prefix": base64.b64encode(os.urandom(7)).decode("ascii"),
    }
    raw = json.dumps(header, separators=(",", ":")).encode("utf-8")
    aad = MAGIC + len(raw).to_bytes(4, "big") + raw
    cipher = _cipher(header, password)
    prefix = base64.b64decode(header["nonce_prefix"])
    destination_stream.write(aad)
    with source.open("rb") as stream:
        chunk = stream.read(CHUNK)
        index = 0
        while True:
            following = stream.read(CHUNK)
            final = not following
            nonce = prefix + index.to_bytes(4, "big") + bytes([final])
            encrypted = cipher.encrypt(nonce, chunk, aad)
            destination_stream.write(len(encrypted).to_bytes(4, "big"))
            destination_stream.write(encrypted)
            if final:
                break
            chunk = following
            index += 1


def decrypt_file(source: Path, destination_stream: BinaryIO, password: str) -> None:
    with source.open("rb") as stream:
        header, aad = _header(stream)
        cipher = _cipher(header, password)
        prefix = base64.b64decode(header["nonce_prefix"])
        length_bytes = stream.read(4)
        index = 0
        while True:
            length = int.from_bytes(length_bytes, "big")
            if len(length_bytes) != 4 or not 16 <= length <= CHUNK + 16 or index >= 2**32:
                raise ValueError("backup_password")
            encrypted = stream.read(length)
            following = stream.read(4)
            final = not following
            if len(encrypted) != length or (not final and length != CHUNK + 16):
                raise ValueError("backup_password")
            nonce = prefix + index.to_bytes(4, "big") + bytes([final])
            try:
                plain = cipher.decrypt(nonce, encrypted, aad)
            except Exception:
                # Authentication failures deliberately do not distinguish corruption from a wrong password.
                raise ValueError("backup_password") from None
            destination_stream.write(plain)
            if final:
                return
            length_bytes = following
            index += 1
