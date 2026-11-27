from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import threading
import zipfile
import zlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from beyin_web import __version__
from beyin_web.config import Settings
from beyin_web.vault.records import classify
from beyin_web.vault.scan import MarkdownSource


MANIFEST = "beyin-web-backup.json"
MAX_MANIFEST_SIZE = 1024 * 1024
_backup_lock = threading.Lock()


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
    for _, path in candidates[:200]:
        try:
            items.append(_info(path))
        except OSError:
            continue
    return sorted(items, key=_created_key, reverse=True)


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
        target.mkdir(parents=True, exist_ok=True)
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
