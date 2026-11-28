# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from beyin_web.vault import safe_open

import os
import stat
import secrets
import threading
from collections.abc import Callable
from pathlib import Path


TRASH = ".trash"
MAX_TRASHED = 500
MAX_TRASHED_BYTES = 1_000_000


class WriteConflict(Exception):
    """The file changed, vanished or cannot be written safely; nothing was written."""


class VaultWriter:
    """The only code that writes to the vault: new notes in one folder, edits to given notes,
    moving a given note to the vault's trash folder and back, and removing a note from the trash.
    Only that last step deletes anything, and only what the caller's check lets through.

    Callers pass paths taken from a scan, never from a request. Every edit is a read, a pure
    transformation and an atomic replace, and is dropped when the file changed in between.
    """

    def __init__(self, root: Path, folder: str = "goals") -> None:
        self._root = root.resolve()
        self._folder = folder
        self._lock = threading.Lock()

    @property
    def folder(self) -> str:
        return self._folder

    def _inside(self, path: Path) -> bool:
        try:
            return not path.is_symlink() and path.resolve().is_relative_to(self._root)
        except (OSError, RuntimeError):
            return False

    @contextmanager
    def _directory(self, path: Path, code: str = "folder") -> Iterator[int | None]:
        descriptor = None
        if safe_open.supported():
            try:
                descriptor = safe_open.open_dir(self._root, path.relative_to(self._root).parts)
            except (OSError, ValueError):
                raise WriteConflict(code) from None
        try:
            yield descriptor
        finally:
            if descriptor is not None:
                os.close(descriptor)

    def _read_bytes(self, path: Path, directory: int | None = None) -> bytes:
        if not safe_open.supported():
            return path.read_bytes()
        if directory is None:
            descriptor = safe_open.open_file(self._root, path.relative_to(self._root).as_posix(), os.O_RDONLY)
        else:
            descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
        try:
            stream = os.fdopen(descriptor, "rb")
        except BaseException:
            os.close(descriptor)
            raise
        with stream:
            return stream.read()

    def create(self, name: str, text: str) -> str:
        """Write a new note without ever replacing one; return its vault-relative path."""
        directory = self._root / self._folder
        with self._lock:
            try:
                directory.mkdir(exist_ok=True)
            except OSError:
                raise WriteConflict("folder") from None
            if not directory.is_dir() or not self._inside(directory):
                raise WriteConflict("folder")
            with self._directory(directory) as parent:
                for attempt in range(1, 100):
                    path = directory / (f"{name}.md" if attempt == 1 else f"{name}-{attempt}.md")
                    try:
                        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
                        if parent is None:
                            descriptor = os.open(path, flags, 0o644)
                        else:
                            descriptor = os.open(path.name, flags | os.O_NOFOLLOW, 0o644, dir_fd=parent)
                    except FileExistsError:
                        continue
                    except OSError:
                        raise WriteConflict("create") from None
                    with os.fdopen(descriptor, "wb") as stream:
                        stream.write(text.encode("utf-8"))
                    return path.relative_to(self._root).as_posix()
        raise WriteConflict("name")

    def discard(self, relative: str, check: Callable[[str], None]) -> str:
        """Move a note into the vault's ``.trash`` folder (Obsidian's own); return its new path.

        ``check`` sees the note as it is on disk now and raises to keep it where it is.
        """
        with self._lock:
            path = self._root / relative
            self._checked(path, check)
            return self._move(path, self._root / TRASH)

    def trashed(self) -> list[tuple[str, str]]:
        """Names and texts of the notes lying in the trash folder; what cannot be read is left out."""
        trash = self._root / TRASH
        notes: list[tuple[str, str]] = []
        with self._lock:
            if not trash.is_dir() or not self._inside(trash):
                return notes
            try:
                entries = sorted(trash.iterdir(), key=lambda entry: entry.name)
            except OSError:
                return notes
            for path in entries[:MAX_TRASHED]:
                try:
                    if path.suffix.lower() != ".md" or path.is_symlink() or not path.is_file():
                        continue
                    if path.stat().st_size <= MAX_TRASHED_BYTES:
                        notes.append((path.name, self._read_bytes(path).decode("utf-8")))
                except (OSError, UnicodeError):
                    continue
        return notes

    def restore(self, name: str, check: Callable[[str], None]) -> str:
        """Move a note from the trash back into the notes folder; return its new path."""
        with self._lock:
            path = self._trashed(name)
            self._checked(path, check)
            return self._move(path, self._root / self._folder)

    def purge(self, name: str, check: Callable[[str], None]) -> None:
        """Delete a note from the trash for good. This is the one thing here that cannot be undone."""
        with self._lock:
            path = self._trashed(name)
            self._checked(path, check)
            try:
                with self._directory(path.parent, "delete") as directory:
                    if directory is None:
                        path.unlink()
                    else:
                        os.unlink(path.name, dir_fd=directory)
            except OSError:
                raise WriteConflict("delete") from None

    def _trashed(self, name: str) -> Path:
        if Path(name).name != name or name in {"", ".", ".."}:
            raise WriteConflict("path")
        return self._root / TRASH / name

    def _checked(self, path: Path, check: Callable[[str], None]) -> None:
        """Let ``check`` see the note as it is on disk now; it raises to leave the note alone."""
        if path.suffix.lower() != ".md" or not self._inside(path) or not path.is_file():
            raise WriteConflict("path")
        try:
            text = self._read_bytes(path).decode("utf-8")
        except (OSError, UnicodeError):
            raise WriteConflict("read") from None
        except ValueError:
            raise WriteConflict("path") from None
        check(text)

    def _move(self, path: Path, directory: Path) -> str:
        try:
            directory.mkdir(exist_ok=True)
        except OSError:
            raise WriteConflict("folder") from None
        if not directory.is_dir() or not self._inside(directory):
            raise WriteConflict("folder")
        with self._directory(path.parent, "move") as source, self._directory(directory) as destination:
            for attempt in range(1, 100):
                target = directory / (path.name if attempt == 1 else f"{path.stem}-{attempt}{path.suffix}")
                # A note already there under this name is somebody else's; never replace it.
                try:
                    if destination is None:
                        if target.exists() or target.is_symlink():
                            continue
                    else:
                        try:
                            os.stat(target.name, dir_fd=destination, follow_symlinks=False)
                        except FileNotFoundError:
                            pass
                        else:
                            continue
                    if source is None:
                        os.rename(path, target)
                    else:
                        os.rename(path.name, target.name, src_dir_fd=source, dst_dir_fd=destination)
                except OSError:
                    raise WriteConflict("move") from None
                return target.relative_to(self._root).as_posix()
        raise WriteConflict("name")

    def _update_at(self, path: Path, transform: Callable[[str], str], directory: int) -> bool:
        try:
            before = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            data = self._read_bytes(path, directory)
            text = data.decode("utf-8")
        except (OSError, UnicodeError):
            raise WriteConflict("read") from None
        changed = transform(text)
        if changed == text:
            return False
        temporary = f".{path.name}.{secrets.token_hex(4)}.tmp"
        created = False
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                 0o644, dir_fd=directory)
            created = True
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(changed.encode("utf-8"))
                stream.flush()
                os.fsync(stream.fileno())
            after = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            if (after.st_mtime_ns, after.st_size) != (before.st_mtime_ns, before.st_size) \
                    or self._read_bytes(path, directory) != data:
                raise WriteConflict("changed")
            os.chmod(temporary, stat.S_IMODE(after.st_mode), dir_fd=directory)
            os.replace(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory)
        except OSError:
            raise WriteConflict("write") from None
        finally:
            if created:
                try:
                    os.unlink(temporary, dir_fd=directory)
                except OSError:
                    pass
        return True

    def update(self, relative: str, transform: Callable[[str], str]) -> bool:
        """Apply transform to a note; return whether the file was rewritten."""
        path = self._root / relative
        with self._lock:
            if path.suffix.lower() != ".md" or not self._inside(path) or not path.is_file():
                raise WriteConflict("path")
            if safe_open.supported():
                with self._directory(path.parent, "read") as directory:
                    assert directory is not None
                    return self._update_at(path, transform, directory)
            try:
                before = path.stat()
                data = path.read_bytes()
                text = data.decode("utf-8")
            except (OSError, UnicodeError):
                raise WriteConflict("read") from None
            changed = transform(text)
            if changed == text:
                return False
            temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
            try:
                descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(changed.encode("utf-8"))
                    stream.flush()
                    os.fsync(stream.fileno())
                after = path.stat()
                # Another program (Obsidian, an assistant) saved the note while we were working.
                if (after.st_mtime_ns, after.st_size) != (before.st_mtime_ns, before.st_size) \
                        or path.read_bytes() != data:
                    raise WriteConflict("changed")
                if os.name != "nt":
                    os.chmod(temporary, stat.S_IMODE(os.stat(path).st_mode))
                os.replace(temporary, path)
            except OSError:
                raise WriteConflict("write") from None
            finally:
                try:
                    temporary.unlink()
                except OSError:
                    pass
            return True
