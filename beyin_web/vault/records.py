# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import hashlib
import posixpath
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import PurePosixPath
from types import MappingProxyType

from beyin_web.vault.sensitive import sensitive_path


MEMORY_ROLES: Mapping[str, str] = MappingProxyType({
    "Core.md": "core",
    "Soul.md": "soul",
    "Kurallar.md": "rules",
    "Last-Session.md": "last_session",
    "Threads.md": "threads",
    "Journal.md": "journal",
    "Kararlar.md": "decisions",
})


def _normalize_path(value: str) -> str:
    path = unicodedata.normalize("NFC", value.replace("\\", "/"))
    normalized = posixpath.normpath(path)
    if normalized != ".." and not normalized.startswith("../"):
        path = normalized
    return path


def _ref_key(value: str) -> str:
    # Case folding may match distinct Linux files; extra hiding is acceptable for privacy.
    return _normalize_path(value).casefold()


def receipt_ref_index(paths: Iterable[str]) -> dict[str, str]:
    ordered = sorted(paths, key=lambda path: (len(path), path))
    result: dict[str, str] = {}
    # Full paths take precedence over basename aliases, including root-level notes.
    for path in ordered:
        key = _ref_key(path)
        result.setdefault(key, path)
        if key.lower().endswith(".md"):
            result.setdefault(key[:-3], path)
    for path in ordered:
        name = PurePosixPath(_ref_key(path)).name
        result.setdefault(name, path)
        if name.lower().endswith(".md"):
            result.setdefault(name[:-3], path)
    return result


def _freeze(value: object) -> object:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


@dataclass(frozen=True)
class Record:
    rid: str
    path: str
    kind: str
    title: str
    project: str | None
    visibility: str
    mtime: datetime
    meta: Mapping[str, object]
    body: str
    excerpt: str
    role: str | None
    superseded_by: str | None = None
    superseded_by_title: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "meta", _freeze(self.meta))


@dataclass(frozen=True)
class _DerivedReceiptRecord(Record):
    """Keep title provenance without changing Record fields or exposed metadata."""


def with_receipt_titles(records: Mapping[str, Record]) -> dict[str, Record]:
    names = {record.project for record in records.values()
             if record.project and classify(record) not in {"index", "rejected", "receipt"}}
    result = dict(records)
    for rid, record in records.items():
        if isinstance(record, _DerivedReceiptRecord):
            title = receipt_title(record.body, record.path, names)
            if title != record.title:
                result[rid] = replace(record, title=title)
    return result


def make_rid(rel_path: str) -> str:
    return hashlib.sha1(_normalize_path(rel_path).encode("utf-8")).hexdigest()[:12]


def classify(record: Record) -> str:
    if record.meta.get("generated") is True or record.kind == "receipt-index":
        return "index"
    if record.kind == "receipt":
        return "receipt"
    if record.kind == "task":
        return "task"
    if record.kind == "fact":
        return "knowledge"
    if record.kind in ("inference", "preference") and (
        record.meta.get("validity") == "rejected" or record.meta.get("status") == "rejected"
    ):
        return "rejected"
    if record.role:
        return "memory"
    return "note"


def _excerpt(body: str) -> str:
    paragraph: list[str] = []
    fence: str | None = None
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            if paragraph:
                break
            marker = stripped[:3]
            fence = None if fence == marker else marker if fence is None else fence
            continue
        if fence is not None:
            continue
        if not stripped or re.match(r"^#{1,6}(?:\s|$)", stripped):
            if paragraph:
                break
            continue
        paragraph.append(stripped)
    result = re.sub(r"\s+", " ", _plain_markdown(" ".join(paragraph))).strip()
    return result[:239].rstrip() + "…" if len(result) > 240 else result


def split_wikilink(inner: str) -> tuple[str, str | None]:
    """Split the text between ``[[`` and ``]]`` into target and alias.

    Inside a Markdown table Obsidian writes the alias separator as ``\\|``;
    it means the same as ``|`` everywhere.
    """
    target, separator, alias = inner.replace("\\|", "|").partition("|")
    return target, alias if separator else None


def wikilink_target(inner: str) -> str:
    return unicodedata.normalize("NFC", split_wikilink(inner)[0].split("#", 1)[0].strip())


def _plain_markdown(result: str) -> str:
    def label(match: re.Match[str]) -> str:
        target, alias = split_wikilink(match[1])
        return alias if alias is not None else target.split("#", 1)[0]

    result = re.sub(r"!?\[\[([^\[\]]+)\]\]", label, result)
    if "]" in result:
        result = re.sub(r"!?\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)", r"\1", result)
        result = re.sub(r"!?\[([^\]]+)\]\[[^\]]*\]", r"\1", result)
    for marker in ("**", "__", "~~", "*", "_", "`"):
        result = re.sub(
            rf"(?<!\w){re.escape(marker)}(.+?){re.escape(marker)}(?!\w)", r"\1", result,
        )
    return result


def receipt_summary(body: str) -> tuple[str, str | None]:
    from beyin_web.vault.links import fold_name

    lines: list[str] = []
    learned: list[str] = []
    for line in body.lstrip("\ufeff").splitlines():
        label, separator, value = line.strip().partition(":")
        if separator and fold_name(label) == "öğrenilen":
            value = value.strip()
            if value and fold_name(value) != "yok":
                learned.append(value)
        else:
            lines.append(line)
    return "\n".join(lines).strip(), "\n".join(learned) or None


def receipt_project(summary: str, known_projects: Iterable[str]) -> str | None:
    from beyin_web.vault.links import fold_name

    prefix, separator, _ = summary.partition(":")
    if separator:
        key = fold_name(prefix.strip())
        return next((name for name in sorted(known_projects) if fold_name(name) == key), None)
    return None


def receipt_title(body: str, path: str, known_projects: Iterable[str] = ()) -> str:
    summary, _ = receipt_summary(body)
    if receipt_project(summary, known_projects) is not None:
        summary = summary.partition(":")[2].lstrip()
    fallback = PurePosixPath(path).stem[:12] + "…"
    if summary.startswith(("~~~", "\x60\x60\x60")):
        return fallback
    plain = _plain_markdown(summary).strip()
    title = re.split(r"[.!?\r\n]", plain, maxsplit=1)[0].strip()
    if not title or "\ufffd" in title:
        return fallback
    if len(title) > 80:
        cut = title[:79]
        if not title[79].isspace() and " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        title = cut.rstrip() + "…"
    return title


def _memory_role(rel_path: str, companion_dir: str | None) -> str | None:
    if companion_dir is None:
        return None
    path = PurePosixPath(_normalize_path(rel_path))
    if path.parent == PurePosixPath(_normalize_path(companion_dir)):
        return MEMORY_ROLES.get(path.name)
    return None


def _heading(body: str) -> str | None:
    fence: str | None = None
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            marker = stripped[:3]
            fence = None if fence == marker else marker if fence is None else fence
        elif fence is None:
            match = re.match(r"^# +(.+?)\s*$", line)
            if match:
                return match[1].strip()
    return None


def build_record(
    rel_path: str,
    meta: Mapping[str, object],
    body: str,
    mtime: datetime,
    companion_dir: str | None = None,
) -> tuple[Record | None, str | None]:
    if sensitive_path(rel_path):
        return None, None
    visibility = meta.get("visibility", "internal")
    if visibility == "private":
        return None, None
    if visibility not in ("public", "internal"):
        return None, "invalid_visibility"
    path = _normalize_path(rel_path)
    body = body.lstrip("\ufeff")
    kind = meta.get("kind", "note")
    if not isinstance(kind, str) or not kind:
        kind = "note"
    title = meta.get("title")
    record_type = Record
    if not isinstance(title, str) or not title.strip():
        title = receipt_title(body, path) if kind == "receipt" else _heading(body) or PurePosixPath(path).stem
        if kind == "receipt":
            record_type = _DerivedReceiptRecord
    project = meta.get("project")
    if not isinstance(project, str) or not project:
        project = None
    remaining = {key: value for key, value in meta.items() if key not in {"title", "kind", "project", "visibility"}}
    return record_type(
        rid=make_rid(path), path=path, kind=kind, title=title, project=project,
        visibility=visibility, mtime=mtime, meta=remaining, body=body,
        excerpt=_excerpt(body), role=_memory_role(path, companion_dir),
    ), None


def _path(value: str) -> str:
    value = value.replace("\\", "/").strip("/").casefold()
    return value[:-3] if value.endswith(".md") else value


def _untrusted(record: Record) -> bool:
    return (record.kind == "untrusted" or record.meta.get("trust") == "untrusted"
            or record.meta.get("trusted") is False)


def _components(graph: Mapping[str, set[str]]) -> dict[str, int]:
    """Find strongly connected components without a recursion depth limit."""
    reverse: dict[str, set[str]] = {rid: set() for rid in graph}
    for source, targets in graph.items():
        for target in targets:
            reverse[target].add(source)
    visited: set[str] = set()
    finished: list[str] = []
    for start in graph:
        if start in visited:
            continue
        visited.add(start)
        stack = [(start, iter(graph[start]))]
        while stack:
            source, targets = stack[-1]
            target = next(targets, None)
            if target is None:
                finished.append(source)
                stack.pop()
            elif target not in visited:
                visited.add(target)
                stack.append((target, iter(graph[target])))
    components: dict[str, int] = {}
    for start in reversed(finished):
        if start in components:
            continue
        component = len(components)
        pending = [start]
        components[start] = component
        while pending:
            for target in reverse[pending.pop()]:
                if target not in components:
                    components[target] = component
                    pending.append(target)
    return components


def resolve_supersedes(records: Mapping[str, Record] | Iterable[Record]) -> dict[str, str]:
    """Return old RID to replacement RID using exact, trusted, acyclic references."""
    items = list(records.values() if isinstance(records, Mapping) else records)
    by_rid = {record.rid: record for record in items}
    ids: dict[str, str] = {}
    paths: dict[str, str] = {}
    names: dict[str, list[str]] = {}
    for record in sorted(items, key=lambda item: item.rid):
        identity = record.meta.get("id")
        if isinstance(identity, str):
            ids.setdefault(identity, record.rid)
        path = _path(record.path)
        paths.setdefault(path, record.rid)
        names.setdefault(path.rsplit("/", 1)[-1], []).append(record.rid)

    def resolve(value: str) -> str | None:
        if value in ids:
            return ids[value]
        path = _path(value)
        if path in paths:
            return paths[path]
        if value.startswith("[[") and value.endswith("]]"):
            path = _path(value[2:-2].split("|", 1)[0])
            if path in paths:
                return paths[path]
        candidates = names.get(path.rsplit("/", 1)[-1], [])
        return candidates[0] if len(candidates) == 1 else None

    graph: dict[str, set[str]] = {record.rid: set() for record in items}
    for record in items:
        if _untrusted(record):
            continue
        values = record.meta.get("supersedes")
        values = [values] if isinstance(values, str) else values
        if not isinstance(values, (list, tuple)):
            continue
        for value in values:
            if not isinstance(value, str):
                continue
            old = resolve(value)
            if old is not None and old != record.rid and not _untrusted(by_rid[old]):
                graph[old].add(record.rid)
    components = _components(graph)
    result: dict[str, str] = {}
    for old, candidates in graph.items():
        eligible = [rid for rid in candidates if components[old] != components[rid]]
        if eligible:
            result[old] = max(eligible, key=lambda rid: (by_rid[rid].mtime, rid))
    return result
