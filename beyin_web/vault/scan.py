# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import errno
import os
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Protocol, TypeVar

from beyin_web.vault import safe_open
from beyin_web.vault.frontmatter import declares_private, parse_frontmatter
from beyin_web.vault.records import (
    Record, _memory_role, _normalize_path, _ref_key, build_record, receipt_ref_index, resolve_supersedes,
    with_receipt_titles,
)
from beyin_web.vault.sensitive import sensitive_path


_MAX_WORKERS = 8
_POOL_THRESHOLD = 8
_Input = TypeVar("_Input")
_Output = TypeVar("_Output")


def _parallel_map(function: Callable[[_Input], _Output], items: Sequence[_Input]) -> list[_Output]:
    if len(items) < _POOL_THRESHOLD or _MAX_WORKERS < 2:
        return [function(item) for item in items]
    # Batch cheap cached stats to avoid creating one Future per file on Windows.
    batch_size = (len(items) + _MAX_WORKERS - 1) // _MAX_WORKERS
    batches = [items[start:start + batch_size] for start in range(0, len(items), batch_size)]

    def process_batch(batch: Sequence[_Input]) -> list[_Output]:
        return [function(item) for item in batch]

    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as executor:
        return [result for batch in executor.map(process_batch, batches) for result in batch]


def _stat_entry(entry: os.DirEntry[str]) -> os.stat_result | None:
    try:
        return entry.stat(follow_symlinks=False)
    except (OSError, RuntimeError):
        return None


class _SkippedSymlink(Exception):
    pass


@dataclass(frozen=True)
class VaultSnapshot:
    generation: int
    scanned_at: datetime
    root: Path
    records: Mapping[str, Record]
    companion_dir: str | None
    hidden_private: int
    warnings: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "records", MappingProxyType(dict(self.records)))
        object.__setattr__(self, "warnings", tuple(self.warnings))


class VaultSource(Protocol):
    def snapshot(self) -> VaultSnapshot: ...


@dataclass(frozen=True)
class _CachedFile:
    signature: tuple[str, int, int]
    record: Record | None
    hidden: bool
    warnings: tuple[str, ...]


def _hidden_receipts(cache: Mapping[str, _CachedFile]) -> tuple[set[str], dict[str, int]]:
    paths: dict[str, set[str]] = {}
    for path in cache:
        key = _ref_key(path)
        paths.setdefault(key, set()).add(path)
        if key.endswith(".md"):
            paths.setdefault(key[:-3], set()).add(path)
    names: dict[str, set[str]] = {}
    for path in cache:
        name = PurePosixPath(_ref_key(path)).name
        names.setdefault(name, set()).add(path)
        if name.endswith(".md"):
            names.setdefault(name[:-3], set()).add(path)
    for name, candidates in names.items():
        paths.setdefault(name, candidates)
    sources: dict[str, set[str]] = {}
    dependents: dict[str, set[str]] = {}
    hidden = {relative for relative, cached in cache.items() if cached.hidden}
    for relative, cached in cache.items():
        record = cached.record
        if record is None or record.kind != "receipt" or relative in hidden:
            continue
        refs = record.meta.get("refs")
        if not isinstance(refs, (list, tuple)):
            continue
        for ref in refs:
            candidates = paths.get(_ref_key(ref), ()) if isinstance(ref, str) else ()
            for resolved in candidates:
                sources.setdefault(relative, set()).add(resolved)
                dependents.setdefault(resolved, set()).add(relative)
    withheld: set[str] = set()
    pending = list(hidden)
    while pending:
        for relative in dependents.get(pending.pop(), ()):
            if relative not in withheld:
                withheld.add(relative)
                pending.append(relative)
    blocked = hidden | withheld
    return hidden, {relative: len(sources[relative] & blocked) for relative in sorted(withheld)}


MAX_NOTE_BYTES = 4 * 1024 * 1024


class _TooLarge(Exception):
    pass


class MarkdownSource:
    def __init__(
        self, root: Path, companion_dir: str | None = None, min_interval: float = 2.0,
    ) -> None:
        self._root = root.resolve()
        self._companion_dir = companion_dir
        self._min_interval = min_interval
        self._check_interval = min_interval
        self._lock = threading.Lock()
        self._last_check: float | None = None
        self._snapshot: VaultSnapshot | None = None
        self._cache: dict[str, _CachedFile] = {}

    def _walk(self) -> tuple[dict[str, tuple[Path, os.stat_result]], tuple[str, ...]]:
        files: dict[str, tuple[Path, os.stat_result]] = {}
        warnings: list[str] = []
        candidates: list[tuple[str, Path, os.DirEntry[str]]] = []
        pending = [self._root]
        visited: set[Path] = set()
        while pending:
            directory = pending.pop()
            sensitive_directory = sensitive_path((directory.relative_to(self._root) / "note.md").as_posix())
            try:
                resolved = directory.resolve()
                if not resolved.is_relative_to(self._root) or resolved in visited:
                    continue
                visited.add(resolved)
                with os.scandir(directory) as entries:
                    for entry in entries:
                        if entry.name.startswith(".") or entry.name == "node_modules":
                            continue
                        try:
                            if entry.is_symlink():
                                continue
                            path = Path(entry.path)
                            if entry.is_dir(follow_symlinks=False):
                                pending.append(path)
                                continue
                            if path.suffix.lower() != ".md" or not entry.is_file(follow_symlinks=False):
                                continue
                            relative = path.relative_to(self._root).as_posix()
                            if directory == self._root and entry.name in {"AGENTS.md", "CLAUDE.md", "GEMINI.md"}:
                                continue
                            candidates.append((relative, path, entry))
                        except (OSError, RuntimeError):
                            if not sensitive_directory:
                                warnings.append("walk_error")
            except (OSError, RuntimeError):
                if not sensitive_directory:
                    warnings.append("walk_error")
        candidates.sort(key=lambda item: item[0])
        stats = _parallel_map(_stat_entry, [entry for _, _, entry in candidates])
        for (relative, path, _), stat in zip(candidates, stats):
            if stat is None:
                if not sensitive_path(relative):
                    warnings.append("walk_error")
            elif stat.st_size or sensitive_path(relative):
                files[relative] = (path, stat)
        return files, tuple(sorted(warnings))

    def _find_companion(self, files: Mapping[str, object]) -> str | None:
        if self._companion_dir is not None:
            directory = PurePosixPath(self._companion_dir.replace("\\", "/")).as_posix()
            return None if sensitive_path(directory + "/note.md") else directory
        names = {path for path in files if not sensitive_path(path)}
        for relative in sorted(names):
            path = PurePosixPath(relative)
            if path.name == "Core.md" and (path.parent / "Last-Session.md").as_posix() in names:
                return path.parent.as_posix()
        return None

    def _read_file(self, path: Path, relative: str) -> str:
        # Recheck at open time without resolving every ancestor for each file.
        if not safe_open.supported() and not hasattr(os, "O_NOFOLLOW"):
            if path.is_symlink():
                raise _SkippedSymlink
            with path.open("rb") as stream:
                data = stream.read(MAX_NOTE_BYTES + 1)
            if len(data) > MAX_NOTE_BYTES:
                raise _TooLarge
            return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
        try:
            if safe_open.supported():
                descriptor = safe_open.open_file(self._root, relative, os.O_RDONLY)
            else:
                descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError as error:
            if error.errno in {errno.ELOOP, errno.ENOTDIR}:
                raise _SkippedSymlink from None
            raise
        try:
            stream = os.fdopen(descriptor, "rb")
        except BaseException:
            os.close(descriptor)
            raise
        with stream:
            data = stream.read(MAX_NOTE_BYTES + 1)
        if len(data) > MAX_NOTE_BYTES:
            raise _TooLarge
        return data.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")

    def _load(
        self, relative: str, path: Path, stat: os.stat_result, companion: str | None,
    ) -> _CachedFile:
        signature = (relative, stat.st_mtime_ns, stat.st_size)
        if sensitive_path(relative):
            return _CachedFile(signature, None, True, ())
        if stat.st_size > MAX_NOTE_BYTES:
            return _CachedFile(signature, None, False, ("too_large",))
        try:
            text = self._read_file(path, relative)
        except _TooLarge:
            return _CachedFile(signature, None, False, ("too_large",))
        except _SkippedSymlink:
            return _CachedFile(signature, None, False, ())
        except OSError:
            return _CachedFile(signature, None, False, ("unreadable",))
        meta, body, parse_warning = parse_frontmatter(text)
        if "visibility" not in meta and declares_private(text):
            return _CachedFile(signature, None, True, ())
        record, record_warning = build_record(
            relative, meta, body, datetime.fromtimestamp(stat.st_mtime, timezone.utc), companion,
        )
        if record is None:
            # Keep only a count and a generic diagnostic for hidden files.
            warnings = (record_warning,) if record_warning else ()
            return _CachedFile(signature, None, True, warnings)
        warnings = tuple(warning for warning in (
            f"{parse_warning}: {relative}" if parse_warning else None,
            f"invalid_utf8: {relative}" if "\ufffd" in text else None,
        ) if warning is not None)
        return _CachedFile(signature, record, False, warnings)

    def invalidate(self) -> None:
        """Make the next snapshot look at the files again, e.g. right after this process wrote one."""
        with self._lock:
            self._last_check = None

    def hidden_paths(self) -> set[str]:
        self.snapshot()
        with self._lock:
            hidden, receipts = _hidden_receipts(self._cache)
            return hidden | set(receipts)

    def snapshot(self) -> VaultSnapshot:
        with self._lock:
            now = time.monotonic()
            if self._snapshot is not None and self._last_check is not None:
                if now - self._last_check < self._check_interval:
                    return self._snapshot
            had_snapshot = self._snapshot is not None
            files, walk_warnings = self._walk()
            companion = self._find_companion(files)
            cache: dict[str, _CachedFile] = {}
            to_load: list[tuple[str, Path, os.stat_result]] = []
            for relative, (path, stat) in sorted(files.items()):
                cached = self._cache.get(relative)
                signature = (relative, stat.st_mtime_ns, stat.st_size)
                if cached is None or cached.signature != signature:
                    to_load.append((relative, path, stat))
                    continue
                elif cached.record is not None:
                    role = _memory_role(relative, companion)
                    if role != cached.record.role:
                        cached = replace(cached, record=replace(cached.record, role=role))
                cache[relative] = cached
            loaded = _parallel_map(lambda item: self._load(*item, companion), to_load)
            cache.update((item[0], cached) for item, cached in zip(to_load, loaded))
            cache = dict(sorted(cache.items()))
            hidden, withheld = _hidden_receipts(cache)
            warnings = walk_warnings + tuple(
                warning for relative, cached in cache.items() if relative not in withheld
                for warning in cached.warnings
            )
            changed = (
                self._snapshot is None or cache != self._cache
                or companion != self._snapshot.companion_dir
                or warnings != self._snapshot.warnings
            )
            self._cache = cache
            if changed:
                from beyin_web.vault.records import Record, receipt_title

                paths = receipt_ref_index(cache)
                records: dict[str, Record] = {}
                for relative, cached in cache.items():
                    record = cached.record
                    if record is None or relative in hidden:
                        continue
                    if relative in withheld:
                        refs = record.meta.get("refs", ())
                        public_refs = [ref for ref in refs if isinstance(ref, str)
                                       and paths.get(_ref_key(ref)) not in hidden
                                       and paths.get(_ref_key(ref)) not in withheld]
                        meta = {**record.meta, "refs": public_refs, "withheld_private": withheld[relative]}
                        meta.pop("title", None)
                        record = replace(record, body="", excerpt="", title=receipt_title("", record.path),
                                         meta=meta)
                    records[record.rid] = record
                generation = self._snapshot.generation + 1 if self._snapshot else 1
                # Project names are only known once every record is read; receipt titles drop them here.
                records = with_receipt_titles(records)
                superseded = resolve_supersedes(records)
                records = {rid: replace(record, superseded_by=superseded[rid],
                                        superseded_by_title=records[superseded[rid]].title)
                           if rid in superseded else record
                           for rid, record in records.items()}
                self._snapshot = VaultSnapshot(
                    generation=generation, scanned_at=datetime.now(timezone.utc), root=self._root,
                    records=records,
                    companion_dir=companion,
                    hidden_private=len(hidden),
                    warnings=warnings,
                )
            self._last_check = time.monotonic()
            if had_snapshot and self._min_interval != 0:
                duration = self._last_check - now
                self._check_interval = min(30, max(self._min_interval, 10 * duration))
            assert self._snapshot is not None
            return self._snapshot


def private_paths(vault: Path) -> set[str]:
    hidden = MarkdownSource(vault).hidden_paths()
    for root, directories, names in os.walk(vault, followlinks=False):
        directory = Path(root)
        directories[:] = [name for name in directories if not (directory / name).is_symlink()
                          and name not in {".git", "node_modules"}]
        for name in names:
            relative = (directory / name).relative_to(vault).as_posix()
            if sensitive_path(relative):
                hidden.add(relative)
    return hidden
