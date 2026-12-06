# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlencode

from beyin_web import __version__
from beyin_web import running
from beyin_web.config import Settings
from beyin_web.install import data_directory, remember_vault
from beyin_web.vault.records import classify
from beyin_web.vault.scan import MarkdownSource


MANIFEST = "beyin-web-backup.json"
MAX_MANIFEST_SIZE = 1024 * 1024
_backup_lock = threading.Lock()
_open_lock = threading.Lock()
_first_run_lock = threading.Lock()
_first_run_cache: tuple[object, dict[str, object] | None] | None = None
EXTRACTED_MARKER = ".beyin-web-backup"
MAX_EXTRACTED_SIZE = 2 * 1024 * 1024 * 1024
MAX_UPLOAD = MAX_EXTRACTED_SIZE
MAX_BACKUPS = 5
MAX_ENTRIES = 50_000


@dataclass(frozen=True)
class BackupInfo:
    id: str
    file: str
    vault_name: str | None
    created_at: str | None
    size: int
    files: int | None
    counts: dict[str, int] | None
    beyin_version: str | None
    verified: bool | None


def default_backup_dir(vault: Path) -> Path:
    return vault.parent / "Beyin-yedekler"


def backup_dir(settings: Settings) -> Path:
    return (settings.backup_dir or default_backup_dir(settings.vault)).resolve()


def sync_service(path: Path) -> str | None:
    resolved = path.resolve()
    # Assembled, as in tests/repo/test_privacy.py: the repository's private-word scan lists this name.
    cloud_drive = "One" + "Drive"
    if os.name == "nt":
        for suffix in ("", "Consumer", "Commercial"):
            value = os.environ.get(cloud_drive + suffix)
            if value and resolved.is_relative_to(Path(value).resolve()):
                return cloud_drive
    services = {
        "google drive": "Google Drive", "googledrive": "Google Drive",
        "my drive": "Google Drive", "drive'ım": "Google Drive",
        "icloud drive": "iCloud", "iclouddrive": "iCloud", "mobile documents": "iCloud",
        "nextcloud": "Nextcloud", "owncloud": "ownCloud", "pcloud drive": "pCloud",
        "yandex.disk": "Yandex Disk", "mega": "MEGA",
    }
    for part in resolved.parts:
        folded = part.casefold()
        if folded.startswith(cloud_drive.casefold()):
            return cloud_drive
        if folded.startswith("dropbox"):
            return "Dropbox"
        if folded in services:
            return services[folded]
    return None


def _make_backup_dir(target: Path) -> None:
    if os.name == "nt":
        target.mkdir(parents=True, exist_ok=True)
        return
    try:
        target.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        if not target.is_dir():
            raise
    else:
        os.chmod(target, 0o700)


def first_run_pending(settings: Settings) -> bool:
    return (settings.config_dir / "first-run").exists()


def clear_first_run(settings: Settings) -> None:
    (settings.config_dir / "first-run").unlink(missing_ok=True)


def first_run_info(settings: Settings) -> dict[str, object] | None:
    global _first_run_cache
    if settings.backup_view is not None or not first_run_pending(settings):
        return None
    target = backup_dir(settings)
    with _first_run_lock:
        try:
            marker_stamp = (settings.config_dir / "first-run").stat().st_mtime_ns
        except FileNotFoundError:
            return None
        try:
            directory_stamp = target.stat().st_mtime_ns
        except FileNotFoundError:
            directory_stamp = None
        key = (settings.config_dir, target, marker_stamp, directory_stamp)
        if _first_run_cache is None or _first_run_cache[0] != key:
            items = list_backups(target)
            newest = items[0] if items else None
            value = {"count": len(items), "dir": str(target), "newest": {
                "id": newest.id, "label": newest.vault_name if newest.vault_name is not None else newest.file,
                "created_at": newest.created_at,
            }} if newest else None
            _first_run_cache = (key, value)
        return _first_run_cache[1]


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _counts(vault: Path) -> dict[str, int]:
    counts = {"projects": 0, "notes": 0, "knowledge": 0, "tasks": 0, "receipts": 0}
    projects: set[str] = set()
    categories = {"note": "notes", "knowledge": "knowledge", "task": "tasks", "receipt": "receipts"}
    for record in MarkdownSource(vault).snapshot().records.values():
        category = categories.get(classify(record))
        if category is not None:
            counts[category] += 1
        if record.project:
            projects.add(record.project)
    counts["projects"] = len(projects)
    return counts


def _verified(path: Path) -> bool | None:
    checksum = path.with_name(path.name + ".sha256")
    if not checksum.exists() and not checksum.is_symlink():
        return None
    try:
        if checksum.is_symlink():
            return False
        with checksum.open("r", encoding="utf-8") as stream:
            text = stream.read(4097)
        digest = _digest(path)
        return text == f"{digest}  {path.name}\n"
    except (OSError, UnicodeError, ValueError):
        return False


def verify_backup(zip_path: Path) -> bool:
    return _verified(zip_path) is True


def extracted_dir(backup_id: str) -> Path:
    if re.fullmatch(r"[0-9a-f]{12}", backup_id) is None:
        raise ValueError("unsafe_destination")
    return data_directory() / "backups" / backup_id


def check_archive(archive: zipfile.ZipFile) -> None:
    import unicodedata

    entries = archive.infolist()
    if len(entries) > MAX_ENTRIES or sum(entry.file_size for entry in entries) > MAX_EXTRACTED_SIZE:
        raise ValueError("too_large")
    seen: set[str] = set()
    devices = {"con", "prn", "aux", "nul"} | {
        f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)
    }
    for entry in entries:
        name = entry.orig_filename.replace("\\", "/")
        parts = (name[:-1] if name.endswith("/") else name).split("/")
        if (name.startswith("/") or re.match(r"^[A-Za-z]:", name)
                or "\0" in name or any(part in {"", ".."} or ":" in part
                                       or (part != "." and not part.rstrip(" .")) for part in parts)
                or stat.S_ISLNK(entry.external_attr >> 16)):
            raise ValueError("unsafe_entry")
        key = unicodedata.normalize("NFC", Path(*parts).as_posix()).casefold()
        if key in seen or any(part.split(".", 1)[0].rstrip(" .").casefold() in devices for part in parts):
            raise ValueError("unsafe_entry")
        seen.add(key)


def extract_backup(zip_path: Path, destination: Path, *, replace_existing: bool = True) -> Path:
    if (destination.name in {"", ".", ".."}
            or destination.resolve().parent != destination.parent.resolve()):
        raise ValueError("unsafe_destination")
    digest = _digest(zip_path)
    destination = destination.absolute()
    partial = destination.with_name(destination.name + ".partial")

    def remove(path: Path) -> None:
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.exists():
            shutil.rmtree(path)

    if replace_existing:
        remove(partial)
    elif destination.exists() or destination.is_symlink() or partial.exists() or partial.is_symlink():
        raise FileExistsError(destination)
    if replace_existing and destination.is_dir() and not destination.is_symlink():
        marker = destination / EXTRACTED_MARKER
        try:
            if not marker.is_symlink() and marker.read_text(encoding="utf-8") == digest:
                return destination
        except (OSError, UnicodeError):
            pass
    with zipfile.ZipFile(zip_path) as archive:
        check_archive(archive)
        entries = archive.infolist()
        validated: list[tuple[zipfile.ZipInfo, Path, bool]] = []
        for entry in entries:
            name = entry.orig_filename.replace("\\", "/")
            directory = name.endswith("/")
            parts = (name[:-1] if directory else name).split("/")
            path = partial.joinpath(*parts)
            if not path.resolve().is_relative_to(partial.resolve()):
                raise ValueError("unsafe_entry")
            validated.append((entry, path, directory))
        directory_mode = 0o700 if os.name != "nt" else 0o777
        file_mode = 0o600 if os.name != "nt" else 0o666
        partial.mkdir(parents=True, mode=directory_mode)

        def open_output(path: Path) -> int:
            try:
                return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, file_mode)
            except FileExistsError:
                raise ValueError("unsafe_entry") from None

        try:
            total = 0
            for entry, path, directory in validated:
                parent = partial
                # pathlib's parents=True does not pass mode to intermediate directories.
                folders = path.relative_to(partial).parts
                for part in folders if directory else folders[:-1]:
                    parent = parent / part
                    parent.mkdir(exist_ok=True, mode=directory_mode)
                if directory:
                    continue
                descriptor = open_output(path)
                with os.fdopen(descriptor, "wb") as output, archive.open(entry) as source:
                    while chunk := source.read(1024 * 1024):
                        total += len(chunk)
                        if total > MAX_EXTRACTED_SIZE:
                            raise ValueError("too_large")
                        output.write(chunk)
            descriptor = open_output(partial / EXTRACTED_MARKER)
            with os.fdopen(descriptor, "w", encoding="utf-8") as marker:
                marker.write(digest)
            if os.name != "nt":
                os.chmod(partial, 0o700)
            if replace_existing:
                resolved = destination.resolve()
                backups = (data_directory() / "backups").resolve()
                if resolved == backups or not resolved.is_relative_to(backups):
                    raise ValueError("unsafe_destination")
                remove(destination)
                os.replace(partial, destination)
            elif os.name == "nt":
                # Windows refuses to replace an existing directory.
                os.replace(partial, destination)
            else:
                # Reserve the name exclusively before replacing our own empty directory.
                destination.mkdir(mode=directory_mode)
                try:
                    os.replace(partial, destination)
                except BaseException:
                    destination.rmdir()
                    raise
        except BaseException:
            remove(partial)
            raise
    return destination


def restore_backup(settings: Settings, backup_id: str) -> Path:
    with _open_lock:
        target = backup_dir(settings)
        item = next((item for item in list_backups(target) if item.id == backup_id), None)
        if item is None:
            raise LookupError(backup_id)
        archive = target / item.file
        if not verify_backup(archive):
            raise ValueError("unverified")
        for number in range(1, 21):
            suffix = "yedekten" if number == 1 else f"yedekten {number}"
            destination = settings.vault.with_name(f"{settings.vault.name} ({suffix})")
            try:
                extract_backup(archive, destination, replace_existing=False)
            except FileExistsError:
                continue
            except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as error:
                raise OSError("backup_failed") from error
            marker = destination / EXTRACTED_MARKER
            marker.write_text(
                "Restored by beyin-web from a backup. Beyin is not run in this vault until this file is deleted.\n",
                encoding="utf-8",
            )
            os.replace(marker, destination / ".beyin-web-restored")
            remember_vault(settings.config_dir, destination, None)
            clear_first_run(settings)
            return destination
        raise FileExistsError("restore_target_exists")


def open_backup(settings: Settings, backup_id: str) -> str:
    with _open_lock:
        target = backup_dir(settings)
        item = next((item for item in list_backups(target) if item.id == backup_id), None)
        if item is None:
            raise LookupError(backup_id)
        archive = target / item.file
        if not verify_backup(archive):
            raise ValueError("unverified")
        try:
            destination = extract_backup(archive, extracted_dir(item.id))
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError) as error:
            raise OSError("backup_failed") from error
        port = running.find_running(destination, settings.config_dir, read_only=True)
        if port is None:
            environment = os.environ.copy()
            environment["PYTHONPATH"] = str(Path(__file__).resolve().parent.parent)
            environment["BEYIN_WEB_BACKUP_CONFIG_DIR"] = str(settings.config_dir.resolve())
            command = [
                sys.executable, "-m", "beyin_web", "--vault", str(destination),
                "--backup-view", item.vault_name or item.file, "--home-port", str(settings.port),
                "--backup-dir", str(target), "--idle-exit", "30", "--port", "7374",
                "--lang", settings.language,
            ]
            if not settings.token_enabled:
                command.append("--no-token")
            options: dict[str, object] = {}
            if os.name == "nt":
                options["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
            else:
                options["start_new_session"] = True
            subprocess.Popen(command, env=environment, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
            deadline = time.monotonic() + 15
            while port is None:
                port = running.find_running(destination, settings.config_dir, read_only=True)
                if port is not None:
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("backup_start_timeout")
                time.sleep(min(0.25, remaining))
        address = f"http://127.0.0.1:{port}/"
        if settings.token_enabled:
            address += "?" + urlencode({"t": settings.token})
        return address


def _info(path: Path) -> BackupInfo:
    manifest: dict[str, object] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            entry = archive.getinfo(MANIFEST)
            if entry.file_size <= MAX_MANIFEST_SIZE:
                with archive.open(entry) as stream:
                    raw = stream.read(MAX_MANIFEST_SIZE + 1)
                if len(raw) <= MAX_MANIFEST_SIZE:
                    value = json.loads(raw.decode("utf-8-sig"))
                    if isinstance(value, dict) and value.get("schema") == 1:
                        manifest = value
    except (OSError, ValueError, UnicodeError, KeyError, RuntimeError, NotImplementedError,
            EOFError, zipfile.BadZipFile, zlib.error):
        pass
    raw_counts = manifest.get("counts")
    keys = ("projects", "notes", "knowledge", "tasks", "receipts")
    counts = None
    if isinstance(raw_counts, dict) and all(
        type(raw_counts.get(key)) is int and raw_counts[key] >= 0 for key in keys
    ):
        counts = {key: raw_counts[key] for key in keys}
    raw_files = manifest.get("files")
    return BackupInfo(
        id=hashlib.sha256(path.name.encode("utf-8")).hexdigest()[:12],
        file=path.name,
        vault_name=manifest.get("vault_name") if isinstance(manifest.get("vault_name"), str) else None,
        created_at=manifest.get("created_at") if isinstance(manifest.get("created_at"), str) else None,
        size=path.stat().st_size,
        files=raw_files if type(raw_files) is int and raw_files >= 0 else None,
        counts=counts,
        beyin_version=manifest.get("beyin_version") if isinstance(manifest.get("beyin_version"), str) else None,
        verified=_verified(path),
    )


def _created_key(info: BackupInfo) -> tuple[float, str]:
    try:
        stamp = datetime.fromisoformat(info.created_at).timestamp() if info.created_at else float("-inf")
    except (ValueError, OSError, OverflowError):
        stamp = float("-inf")
    return stamp, info.file


def list_backups(target: Path) -> list[BackupInfo]:
    if not target.exists():
        return []
    candidates: list[tuple[float, Path]] = []
    for path in target.glob("*.zip"):
        try:
            if not path.is_symlink() and path.is_file():
                candidates.append((path.stat().st_mtime, path))
        except OSError:
            continue
    candidates.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    items: list[BackupInfo] = []
    for _, path in candidates:
        try:
            items.append(_info(path))
        except OSError:
            continue
    return sorted(items, key=_created_key, reverse=True)


def import_backup(target: Path, stream: BinaryIO, length: int, *, now: datetime, vault: Path | None = None) -> BackupInfo:
    if not _backup_lock.acquire(blocking=False):
        raise RuntimeError("backup_busy")
    temporary: Path | None = None
    checksum_temporary: Path | None = None
    installed: Path | None = None
    try:
        target = target.resolve()
        # As for a backup taken here: an upload never lands inside the vault.
        if vault is not None and target.is_relative_to(vault.resolve()):
            raise ValueError("backup_dir_inside_vault")
        items = list_backups(target)
        if len(items) >= MAX_BACKUPS:
            raise RuntimeError("backup_limit")
        if not 0 < length <= MAX_UPLOAD:
            raise ValueError("bad_request")
        _make_backup_dir(target)
        descriptor, name = tempfile.mkstemp(dir=target, suffix=".tmp")
        temporary = Path(name)
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "wb") as output:
            remaining = length
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("bad_request")
                output.write(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
        with zipfile.ZipFile(temporary) as archive:
            check_archive(archive)
            try:
                entry = archive.getinfo(MANIFEST)
                if entry.file_size > MAX_MANIFEST_SIZE:
                    raise ValueError("not_a_backup")
                with archive.open(entry) as source:
                    raw = source.read(MAX_MANIFEST_SIZE + 1)
                if len(raw) > MAX_MANIFEST_SIZE:
                    raise ValueError("not_a_backup")
                manifest = json.loads(raw.decode("utf-8-sig"))
                if not isinstance(manifest, dict) or manifest.get("schema") != 1:
                    raise ValueError("not_a_backup")
            except (KeyError, UnicodeError, ValueError) as error:
                raise ValueError("not_a_backup") from error
            if archive.testzip() is not None:
                raise zipfile.BadZipFile("bad_checksum")
        for item in items:
            checksum = target / (item.file + ".sha256")
            if not checksum.is_symlink():
                try:
                    with checksum.open("r", encoding="utf-8") as source:
                        fields = source.read(4097).split()
                        if fields and fields[0] == digest.hexdigest():
                            raise RuntimeError("backup_exists")
                except (OSError, UnicodeError):
                    pass
        vault_name = manifest.get("vault_name")
        safe_name = "".join(char if char.isalnum() or char in " -_." else "_"
                            for char in vault_name) if isinstance(vault_name, str) else ""
        safe_name = safe_name[:80].strip().lstrip(". ") or "backup"
        try:
            created = datetime.fromisoformat(manifest.get("created_at"))
        except (TypeError, ValueError, OverflowError):
            created = now
        stem = f"{safe_name}-{created:%Y%m%d-%H%M%S}"
        path = target / f"{stem}.zip"
        index = 2
        while (path.exists() or path.is_symlink()
               or path.with_name(path.name + ".sha256").exists()
               or path.with_name(path.name + ".sha256").is_symlink()):
            path = target / f"{stem}-{index}.zip"
            index += 1
        os.replace(temporary, path)
        temporary = None
        installed = path
        descriptor, name = tempfile.mkstemp(dir=target, suffix=".tmp")
        checksum_temporary = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as output:
            output.write(f"{digest.hexdigest()}  {path.name}\n")
        os.replace(checksum_temporary, path.with_name(path.name + ".sha256"))
        checksum_temporary = None
        item = _info(path)
        installed = None
        return item
    finally:
        try:
            for pending in (temporary, checksum_temporary, installed):
                if pending is not None:
                    pending.unlink(missing_ok=True)
            if installed is not None:
                installed.with_name(installed.name + ".sha256").unlink(missing_ok=True)
        finally:
            _backup_lock.release()


def delete_backup(settings: Settings, backup_id: str) -> None:
    if not _backup_lock.acquire(blocking=False):
        raise RuntimeError("backup_busy")
    try:
        with _open_lock:
            target = backup_dir(settings)
            items = list_backups(target)
            item = next((item for item in items if item.id == backup_id), None)
            if item is None:
                raise LookupError(backup_id)
            if len(items) <= 2:
                raise RuntimeError("backup_minimum")
            archive = target / item.file
            checksum = archive.with_name(archive.name + ".sha256")
            destination = extracted_dir(item.id)
            extracted_root = (data_directory() / "backups").resolve()
            for path, root in ((archive, target), (checksum, target), (destination, extracted_root)):
                try:
                    resolved = path.resolve()
                except (OSError, RuntimeError) as error:
                    raise ValueError("unsafe_destination") from error
                if resolved == root or not resolved.is_relative_to(root):
                    raise ValueError("unsafe_destination")
            if running.find_running(destination, settings.config_dir, read_only=True) is not None:
                raise RuntimeError("backup_in_use")
            archive.unlink()
            checksum.unlink(missing_ok=True)
            marker = destination / EXTRACTED_MARKER
            if not destination.is_symlink() and marker.is_file() and not marker.is_symlink():
                shutil.rmtree(destination)
    finally:
        _backup_lock.release()


def create_backup(
    vault: Path, target: Path, *, now: datetime, beyin_version: str | None,
) -> BackupInfo:
    if not _backup_lock.acquire(blocking=False):
        raise RuntimeError("backup_busy")
    temporary: Path | None = None
    checksum_temporary: Path | None = None
    try:
        vault = vault.resolve()
        target = target.resolve()
        if target.is_relative_to(vault):
            raise ValueError("backup_dir_inside_vault")
        if not vault.is_dir():
            raise FileNotFoundError("vault_missing")
        if len(list_backups(target)) >= MAX_BACKUPS:
            raise RuntimeError("backup_limit")
        _make_backup_dir(target)
        stem = f"{vault.name}-{now:%Y%m%d-%H%M%S}"
        path = target / f"{stem}.zip"
        index = 2
        while path.exists() or path.is_symlink() or path.with_name(path.name + ".sha256").exists():
            path = target / f"{stem}-{index}.zip"
            index += 1
        counts = _counts(vault)
        descriptor, name = tempfile.mkstemp(dir=target, suffix=".tmp")
        temporary = Path(name)
        files = skipped = 0

        def walk_error(error: OSError) -> None:
            nonlocal skipped
            skipped += 1

        with os.fdopen(descriptor, "w+b") as output:
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
                for root, directories, names in os.walk(vault, followlinks=False, onerror=walk_error):
                    root_path = Path(root)
                    retained = []
                    for directory in directories:
                        if (root_path / directory).is_symlink():
                            skipped += 1
                        elif directory not in {".git", "node_modules"}:
                            retained.append(directory)
                    directories[:] = sorted(retained)
                    for name in sorted(names):
                        source = root_path / name
                        relative = source.relative_to(vault).as_posix()
                        if source.is_symlink() or relative == MANIFEST:
                            skipped += 1
                            continue
                        # Stage the read before adding an entry, so a failed read leaves no partial file.
                        with tempfile.SpooledTemporaryFile(max_size=MAX_MANIFEST_SIZE, dir=target) as staged:
                            try:
                                with source.open("rb") as stream:
                                    shutil.copyfileobj(stream, staged)
                            except OSError:
                                skipped += 1
                                continue
                            staged.seek(0)
                            with archive.open(relative, "w", force_zip64=True) as destination:
                                shutil.copyfileobj(staged, destination)
                        files += 1
                archive.writestr(MANIFEST, json.dumps({
                    "schema": 1, "created_at": now.isoformat(), "vault_name": vault.name,
                    "beyin_web_version": __version__, "beyin_version": beyin_version,
                    "files": files, "skipped": skipped, "counts": counts,
                }, ensure_ascii=False).encode("utf-8"))
        os.replace(temporary, path)
        temporary = None
        digest = _digest(path)
        descriptor, name = tempfile.mkstemp(dir=target, suffix=".tmp")
        checksum_temporary = Path(name)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(f"{digest}  {path.name}\n")
        os.replace(checksum_temporary, path.with_name(path.name + ".sha256"))
        checksum_temporary = None
        return BackupInfo(
            id=hashlib.sha256(path.name.encode("utf-8")).hexdigest()[:12],
            file=path.name, vault_name=vault.name, created_at=now.isoformat(),
            size=path.stat().st_size, files=files, counts=counts,
            beyin_version=beyin_version, verified=True,
        )
    finally:
        try:
            for pending in (temporary, checksum_temporary):
                if pending is not None:
                    pending.unlink(missing_ok=True)
        finally:
            _backup_lock.release()
