# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import hashlib
import json
import re
import secrets
import unicodedata
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from functools import partial
from pathlib import PurePosixPath
from threading import RLock
from typing import TYPE_CHECKING, cast
from urllib.parse import parse_qs, urlsplit

from beyin_web import __version__
from beyin_web.domain import goals as goal_model
from beyin_web.domain import graph, journal
from beyin_web.domain.obsidian import obsidian_uri, obsidian_vault_uri
from beyin_web.domain.projects import Project, build_projects
from beyin_web.domain.receipts import Receipt, build_receipts
from beyin_web.domain.reports import build_report
from beyin_web.domain.search import search
from beyin_web.domain.tasks import OPEN_STATUSES, TASK_STATUSES, Task, build_tasks
from beyin_web.runtime.beyin_cli import RuntimeUnavailable, health_summary
from beyin_web.runtime.beyin_cli import relative_companion_dir
from beyin_web.vault.companion import Companion, SessionCard, load_companion
from beyin_web.vault.links import LinkIndex, build_links, without_code
from beyin_web.vault.records import Record, classify, make_rid, wikilink_target
from beyin_web.vault.scan import VaultSnapshot
from beyin_web.vault.sensitive import sensitive_path
from beyin_web.vault.writer import VaultWriter, WriteConflict

if TYPE_CHECKING:
    from beyin_web.http.server import BeyinHTTPServer, RequestHandler


def record_summary(record: Record, snapshot: VaultSnapshot | None = None) -> dict[str, object]:
    replacement = snapshot.records.get(record.superseded_by) if snapshot and record.superseded_by else None
    superseded_by = {"rid": replacement.rid, "title": replacement.title} if replacement else (
        {"rid": record.superseded_by, "title": record.superseded_by_title}
        if snapshot is None and record.superseded_by and record.superseded_by_title is not None else None)
    return {"rid": record.rid, "title": record.title, "kind": record.kind,
            "project": record.project, "path": record.path,
            "mtime": record.mtime.isoformat(), "excerpt": record.excerpt,
            "superseded_by": superseded_by}


def _json(value: object) -> object:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _json(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {key: _json(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json(item) for item in value]
    return value


def _fields(value: object) -> dict[str, object]:
    return cast(dict[str, object], _json(value))


def _period(now: datetime) -> str:
    return "morning" if 5 <= now.hour < 12 else "day" if 12 <= now.hour < 18 else "evening"


def _path_key(value: str) -> str:
    return unicodedata.normalize("NFC", value.replace("\\", "/"))


def _targets(body: str) -> tuple[str, ...]:
    return tuple(sorted({target for match in re.finditer(r"!?\[\[([^\[\]\r\n]+)\]\]", without_code(body))
                         if (target := wikilink_target(match[1]))}))


def _warnings(warnings: tuple[str, ...]) -> list[dict[str, object]]:
    result = []
    for warning in sorted(set(warnings)):
        code, separator, path = warning.partition(": ")
        result.append({"code": code, "path": path if separator else None})
    return result


class APIError(Exception):
    def __init__(self, status: int, code: str, parameter: str | None = None) -> None:
        self.status = status
        self.code = code
        self.message = f"invalid_parameter: {parameter}" if parameter else code


@dataclass(frozen=True)
class Models:
    links: LinkIndex
    companion: Companion
    tasks: tuple[Task, ...]
    receipts: tuple[Receipt, ...]
    warnings: tuple[str, ...]
    targets: Mapping[str, str]


class API:
    def _etag(self, generation: int, *parts: str) -> str:
        return '"' + "-".join((self._instance, str(generation), *parts)) + '"'

    def __init__(
        self, server: BeyinHTTPServer, *, clock: Callable[[], datetime] | None = None,
        tz: tzinfo | None = None,
    ) -> None:
        self._instance = secrets.token_hex(4)
        self.server = server
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.tz = tz
        self._lock = RLock()
        self._generation: int | None = None
        self._models: Models | None = None
        self._responses: dict[tuple[object, ...], dict[str, object]] = {}
        self._project_cache: dict[date, tuple[Project, ...]] = {}
        self.writer = VaultWriter(server.settings.vault)

    def _derive(self, snapshot: VaultSnapshot) -> Models:
        if self._models is None:
            tasks = build_tasks(snapshot)
            names = {record.project for record in snapshot.records.values()
                     if record.project and classify(record) not in {"index", "rejected", "receipt"}}
            receipts, warnings = build_receipts(snapshot, names)
            companion = load_companion(snapshot)
            targets = sorted({target for record in snapshot.records.values() for target in _targets(record.body)})
            # Let the vault resolver handle names, collisions and self-links too.
            probes = {f"api-target-{index}": Record(
                f"api-target-{index}", f".api-targets/[{index}].md", "note", "", None,
                "internal", snapshot.scanned_at, {}, f"[[{target}]]", "", None,
            ) for index, target in enumerate(targets)}
            resolved = build_links(replace(snapshot, records={**snapshot.records, **probes}))
            target_rids = {target: resolved.outgoing[f"api-target-{index}"][0]
                           for index, target in enumerate(targets)
                           if resolved.outgoing[f"api-target-{index}"]}
            self._models = Models(build_links(snapshot), companion, tasks, receipts,
                                  warnings + companion.warnings, target_rids)
        return self._models

    def handle(self, request: RequestHandler, match: re.Match[str]) -> None:
        snapshot = self.server.source.snapshot()
        now = self.clock()
        now = now.astimezone(self.tz) if self.tz is not None else now.astimezone()
        path = match["endpoint"]
        try:
            query = parse_qs(urlsplit(request.path).query, keep_blank_values=True,
                             encoding="utf-8", errors="strict")
            with self._lock:
                if snapshot.generation != self._generation:
                    self._generation = snapshot.generation
                    self._models = None
                    self._responses.clear()
                    self._project_cache.clear()
                data, etag = self._response(path, query, snapshot, now)
            payload = cast(dict[str, object], _json({"generation": snapshot.generation, **data}))
            request.send_json(payload, etag=etag)
        except (ValueError, UnicodeError):
            request.send_json({"generation": snapshot.generation,
                               "error": {"code": "bad_request", "message": "invalid_parameter: query"}}, 400)
        except APIError as error:
            request.send_json({"generation": snapshot.generation,
                               "error": {"code": error.code, "message": error.message}}, error.status)

    def _response(
        self, path: str, query: dict[str, list[str]], snapshot: VaultSnapshot, now: datetime,
    ) -> tuple[dict[str, object], str | None]:
        allowed = {
            "home": {"since"},
            "tasks": {"project", "status"}, "search": {"q", "mode", "kind", "project", "limit"},
            "graph": {"kinds", "project", "receipts", "unresolved", "connected_only", "focus", "depth"},
            "journal/heatmap": {"weeks"},
            "reports": {"week"},
        }.get(path, set())
        for name, values in query.items():
            if name not in allowed or len(values) != 1:
                raise APIError(400, "bad_request", name)
        params = {key: values[0] for key, values in query.items()}
        if path in {"pulse", "health"}:
            available = self.server.runtime.available
            stamp = None
            if path == "pulse":
                from beyin_web.backup import first_run_info

                stamp = self.server.runtime.stamped_version() if available else None
                if hasattr(self, "_last_beyin_stamp") and self._last_beyin_stamp != stamp:
                    self.server.runtime.forget_doctor()
                self._last_beyin_stamp: str | None = stamp
            doctor = self.server.runtime.doctor() if available else None
            health = health_summary(doctor)
            if self.server.settings.beyin_disabled_reason is not None:
                health["disabled_reason"] = self.server.settings.beyin_disabled_reason
            if doctor is not None and not health["installed_version"]:
                # Beyin answered but has not checked for updates yet (a fresh install): its own stamp says the version.
                health["installed_version"] = self.server.runtime.stamped_version()
            health["companion_dir"] = relative_companion_dir(health.get("companion_dir"), snapshot.root)
            if path == "pulse":
                companion_dir = health.get("companion_dir")
                memory_files = health.get("memory_files")
                over_limit = sorted(name for name in ("Last-Session.md", "Threads.md")
                                    if isinstance(memory_files, dict)
                                    and isinstance(memory_files.get(name), dict)
                                    and memory_files[name].get("over_limit") is True)
                if companion_dir is None or sensitive_path(companion_dir + "/x.md"):
                    over_limit = []
                data = {"scanned_at": snapshot.scanned_at.isoformat(), "records": len(snapshot.records),
                        "memory_over_limit": over_limit,
                        "vault_name": snapshot.root.name, "drawings": dict(self.server.drawings),
                        "obsidian_uri": obsidian_vault_uri(str(self.server.settings.vault)),
                        "hidden_private": snapshot.hidden_private,
                        "language": self.server.settings.language,
                        "backup_view": self.server.settings.backup_view,
                        "first_run": first_run_info(self.server.settings),
                        "read_only": self.server.settings.read_only,
                        "app_version": __version__,
                        "beyin": {"available": available, "stamp": stamp, "version": health["installed_version"],
                                  "up_to_date": health["up_to_date"]}}
                if self.server.settings.beyin_disabled_reason is not None:
                    data["beyin"]["disabled_reason"] = self.server.settings.beyin_disabled_reason
            else:
                companion_dir = health.get("companion_dir")
                if companion_dir is None or sensitive_path(companion_dir + "/x.md"):
                    health["memory_files"] = None
                    health["companion_dir"] = None
                elif isinstance(health.get("memory_files"), dict):
                    visible_paths = {record.path for record in snapshot.records.values()}
                    health["memory_files"] = {
                        name: details for name, details in health["memory_files"].items()
                        if f"{companion_dir}/{name}" in visible_paths
                    }
                models = self._derive(snapshot)
                data = {"health_summary": health, "warnings": _warnings(snapshot.warnings + models.warnings),
                        "hidden_private": snapshot.hidden_private, "records": len(snapshot.records),
                        "counts": dict(sorted(Counter(classify(record) for record in snapshot.records.values()).items())),
                        "beyin_available": available}
            digest = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]
            return data, self._etag(snapshot.generation, digest)
        dynamic = (now.date().isoformat(), _period(now)) if path in {"home", "journal/heatmap"} else (
            (now.date().isoformat(),) if path in {"projects", "reports", "goals"} or path.startswith("projects/") else ())
        key = (path, tuple(sorted(params.items())), *dynamic)
        # The trash is outside the scan: its list changes without a new generation, so it is never cached.
        beyin_search = (path == "search" and params.get("mode") == "beyin") or path == "goals/trash"
        if beyin_search or key not in self._responses:
            data = self._build(path, params, snapshot, self._derive(snapshot), now)
            if not beyin_search:
                # Search queries are unbounded; do not let one long session grow the cache forever.
                if len(self._responses) >= 256:
                    self._responses.clear()
                self._responses[key] = data
        else:
            data = self._responses[key]
        if path == "home":
            dynamic += (hashlib.sha256(params.get("since", "").encode("utf-8")).hexdigest()[:20],)
        etag = self._etag(snapshot.generation, *dynamic)
        return data, None if beyin_search else etag

    @staticmethod
    def _integer(params: Mapping[str, str], name: str, default: int, maximum: int, minimum: int = 1) -> int:
        raw = params.get(name, str(default))
        if not re.fullmatch(r"[0-9]+", raw) or len(raw) > 8:
            raise APIError(400, "bad_request", name)
        value = int(raw)
        if not minimum <= value <= maximum:
            raise APIError(400, "bad_request", name)
        return value

    @staticmethod
    def _record(snapshot: VaultSnapshot, rid: str) -> Record:
        if rid not in snapshot.records:
            raise APIError(404, "not_found")
        return snapshot.records[rid]

    @staticmethod
    def _task(task: Task, snapshot: VaultSnapshot) -> dict[str, object]:
        record = snapshot.records[task.rid]
        return {**_fields(task), "record": record_summary(record, snapshot),
                "strict_missing": task.strict and task.status == "done"
                and "completion" not in record.meta and "evidence" not in record.meta}

    @staticmethod
    def _receipt(receipt: Receipt, snapshot: VaultSnapshot, tz: tzinfo) -> dict[str, object]:
        return {"rid": receipt.rid, "time": receipt.created_at.astimezone(tz).isoformat(),
                "event_id": receipt.event_id, "harness": receipt.harness, "session": receipt.session,
                "summary": receipt.summary, "learned": receipt.learned, "projects": receipt.projects,
                "project_inferred": receipt.project_inferred,
                "withheld_private": receipt.withheld_private,
                "refs": [record_summary(snapshot.records[rid], snapshot) for rid in receipt.ref_rids]}

    @staticmethod
    def _card(card: SessionCard, tz: tzinfo) -> dict[str, object]:
        timestamp = None
        if card.time:
            try:
                timestamp = datetime.fromisoformat(f"{card.date}T{card.time}").replace(tzinfo=tz).isoformat()
            except ValueError:
                pass
        return {**_fields(card), "time": timestamp}

    def _projects(self, snapshot: VaultSnapshot, models: Models, now: datetime) -> tuple[Project, ...]:
        today = now.date()
        if today not in self._project_cache:
            self._project_cache[today] = build_projects(
                snapshot, models.tasks, models.receipts, datetime.combine(today, time(), now.tzinfo))
        return self._project_cache[today]

    def _build(
        self, path: str, params: dict[str, str], snapshot: VaultSnapshot, models: Models, now: datetime,
    ) -> dict[str, object]:
        tz = now.tzinfo
        assert tz is not None
        if path == "reports":
            raw = params.get("week", now.date().isoformat())
            try:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
                    raise ValueError
                anchor = date.fromisoformat(raw)
                start = anchor - timedelta(days=anchor.weekday())
                if start > now.date() - timedelta(days=now.weekday()):
                    raise ValueError
                end = start + timedelta(days=6)
                min(end, now.date()) - timedelta(days=29)
            except (ValueError, OverflowError):
                raise APIError(400, "bad_request", "week") from None
            result = build_report(snapshot, models.links, models.tasks, models.receipts,
                                  self._projects(snapshot, models, now), anchor, now.date(), tz)
            knowledge = cast(dict[str, object], result["knowledge"])
            worked = cast(list[dict[str, object]], knowledge["most_worked"])
            knowledge["most_worked"] = [
                {"record": record_summary(snapshot.records[cast(str, item["rid"])], snapshot), "receipts": item["receipts"]}
                for item in worked
            ]
            return result
        if path == "goals/trash":
            return {"writable": not self.server.settings.read_only,
                    "items": [{key: item[key] for key in ("id", "title", "kind")} for item in self._trash()]}
        if path == "goals":
            def writable(item: goal_model.Goal | goal_model.Habit) -> dict[str, object]:
                parts = PurePosixPath(snapshot.records[item.rid].path).parts
                return {**_fields(item), "writable":
                        not self.server.settings.read_only and len(parts) >= 2 and parts[0] == self.writer.folder}

            goals = goal_model.build_goals(snapshot)
            themes = [goal for goal in goals if goal.horizon == "theme"]
            theme = next((goal for goal in themes if goal.period == str(now.year)), themes[-1] if themes else None)
            return {"today": now.date().isoformat(), "writable": not self.server.settings.read_only,
                    "goals": [writable(goal) for goal in goals if goal.horizon != "theme"],
                    "theme": writable(theme) if theme else None,
                    "areas": goal_model.areas(goals), "habits": [writable(habit) for habit in goal_model.build_habits(snapshot)]}
        if path == "projects":
            return {"projects": self._projects(snapshot, models, now)}
        if path.startswith("projects/"):
            project = next((item for item in self._projects(snapshot, models, now)
                            if item.name == path[len("projects/"):]), None)
            if project is None:
                raise APIError(404, "not_found")
            note = snapshot.records.get(project.note_rid) if project.note_rid else None
            return {"project": project, "note": {**record_summary(note, snapshot), "body": note.body} if note else None,
                    "tasks": [self._task(task, snapshot) for task in models.tasks if task.rid in project.task_rids],
                    "knowledge": [record_summary(snapshot.records[rid], snapshot) for rid in project.knowledge_rids],
                    "receipts": [self._receipt(receipt, snapshot, tz) for rid in project.receipt_rids[:5]
                                 for receipt in models.receipts if receipt.rid == rid]}
        if path == "tasks":
            status = params.get("status") or None
            if status is not None and status not in TASK_STATUSES | {"unknown"}:
                raise APIError(400, "bad_request", "status")
            return {"tasks": [self._task(task, snapshot) for task in models.tasks
                              if (not params.get("project") or task.project == params["project"])
                              and (status is None or task.status == status)]}
        if path == "knowledge":
            summaries: dict[str, str] = {}
            for record in sorted(snapshot.records.values(), key=lambda item: item.path):
                if classify(record) == "index" or PurePosixPath(record.path).name == "index.md":
                    for match in re.finditer(r"^[ \t]*- +\[\[([^\]]+)\]\]:[ \t]*(.+)$",
                                             without_code(record.body), re.MULTILINE):
                        target = _targets(f"[[{match[1]}]]")
                        if target and target[0] in models.targets:
                            summaries.setdefault(models.targets[target[0]], match[2].strip())
            groups: dict[str | None, list[dict[str, object]]] = {}
            for record in sorted(snapshot.records.values(), key=lambda item: (item.title, item.path)):
                if classify(record) == "knowledge":
                    groups.setdefault(record.project, []).append({**record_summary(record, snapshot),
                                                                  "summary": summaries.get(record.rid, record.excerpt)})
            return {"groups": [{"project": project, "records": groups[project]}
                               for project in sorted(groups, key=lambda item: (item is not None, item or ""))]}
        if path.startswith("records/"):
            record = self._record(snapshot, path[len("records/"):])
            return {**record_summary(record, snapshot), "meta": record.meta, "body": record.body,
                    "obsidian_uri": obsidian_uri(str(self.server.settings.vault), record.path),
                    "links_out": [record_summary(snapshot.records[rid], snapshot) for rid in models.links.outgoing.get(record.rid, ())],
                    "links_in": [record_summary(snapshot.records[rid], snapshot) for rid in models.links.incoming.get(record.rid, ())],
                    "unresolved": models.links.unresolved.get(record.rid, ()),
                    "receipts": [self._receipt(receipt, snapshot, tz) for receipt in models.receipts if record.rid in receipt.ref_rids],
                    "wikilinks": {target: models.targets[target] for target in _targets(record.body) if target in models.targets}}
        if path.startswith("journal/months/"):
            raw = path[len("journal/months/"):]
            try:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}", raw):
                    raise ValueError
                selected = date.fromisoformat(raw + "-01")
            except ValueError:
                raise APIError(400, "bad_request", "month") from None
            return {"month": raw, "days": journal.month(selected.year, selected.month, models.receipts, tz)}
        if path.startswith("journal/days/"):
            raw = path[len("journal/days/"):]
            try:
                if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
                    raise ValueError
                selected = date.fromisoformat(raw)
            except ValueError:
                raise APIError(400, "bad_request", "day") from None
            result = journal.day(selected, models.receipts, models.companion.cards, snapshot, tz)
            return {**result, "receipts": [self._receipt(receipt, snapshot, tz) for receipt in result["receipts"]],
                    "cards": [self._card(card, tz) for card in result["cards"]],
                    "changed": [record_summary(record, snapshot) for record in result["changed"]]}
        if path == "journal/heatmap":
            weeks = self._integer(params, "weeks", 20, 520, 0)
            # The client must not guess the date from its own clock or zone.
            return {"today": now.date().isoformat(), "days": journal.heatmap(weeks, now.date(), models.receipts, tz)}
        if path == "graph":
            flags = {}
            for name, default in (("receipts", "0"), ("unresolved", "0"), ("connected_only", "1")):
                if params.get(name, default) not in {"0", "1"}:
                    raise APIError(400, "bad_request", name)
                flags[name] = params.get(name, default) == "1"
            kinds = params.get("kinds")
            self._validate_kinds(kinds.split(",") if kinds else (), snapshot, "kinds")
            depth = self._integer(params, "depth", 1, 10, 0)
            if "depth" in params and not params.get("focus"):
                raise APIError(400, "bad_request", "depth")
            result = graph.build_graph(snapshot, models.links, models.receipts,
                                       kinds=kinds.split(",") if kinds else None, project=params.get("project") or None,
                                       include_receipts=flags["receipts"], include_unresolved=flags["unresolved"],
                                       connected_only=flags["connected_only"] if not params.get("focus") else False)
            if params.get("focus"):
                self._record(snapshot, params["focus"])
                neighbors = graph.neighborhood(params["focus"], models.links, depth)
                result = {"nodes": [node for node in result["nodes"] if node["id"] in neighbors],
                          "edges": [edge for edge in result["edges"] if edge["source"] in neighbors and edge["target"] in neighbors]}
            return result
        if path == "search":
            limit = self._integer(params, "limit", 20, 50)
            mode = params.get("mode", "local")
            if mode not in {"local", "beyin"}:
                raise APIError(400, "bad_request", "mode")
            kind = params.get("kind") or None
            self._validate_kinds([kind] if kind else [], snapshot, "kind")
            if mode == "local":
                results = search(snapshot, models.receipts, params.get("q", ""), kind=kind,
                                 project=params.get("project") or None, limit=limit)
                return {"results": [{**record_summary(snapshot.records[result["rid"]], snapshot),
                                     "snippet": result["snippet"], "highlights": result["highlights"]} for result in results]}
            try:
                context = self.server.runtime.context(params.get("q", ""), project=params.get("project") or None, limit=limit)
            except RuntimeUnavailable as error:
                raise APIError(504 if error.code == "timeout" else 503,
                               "timeout" if error.code == "timeout" else "runtime_unavailable") from None
            by_path = {_path_key(record.path): record for record in snapshot.records.values()}
            results = []
            raw_records = context.get("records", [])
            if not isinstance(raw_records, list):
                raise APIError(503, "runtime_unavailable")
            omitted = context.get("omitted_count", 0)
            omitted = omitted if type(omitted) is int and omitted >= 0 else 0
            for item in raw_records:
                source = item.get("source") if isinstance(item, Mapping) else None
                record = by_path.get(_path_key(source)) if isinstance(source, str) else None
                if record is None:
                    omitted += 1
                elif kind is None or kind in {record.kind, classify(record)}:
                    withheld = record.meta.get("withheld_private", 0)
                    text = "" if withheld else item.get("text", "")
                    if not isinstance(text, str):
                        raise APIError(503, "runtime_unavailable")
                    result = {**record_summary(record, snapshot), "text": text}
                    if withheld:
                        result["withheld_private"] = withheld
                    results.append(result)
            return {"results": results[:limit], "abstained": context.get("abstained", False),
                    "stale_count": context.get("stale_count", 0), "omitted": omitted}
        if path == "memory":
            companion = models.companion
            decisions = []
            for decision in companion.decisions:
                prefix, colon, _ = decision.label.partition(":")
                project = prefix if colon and prefix and len(prefix) < 40 and not any(char.isspace() for char in prefix) else None
                decisions.append({**vars(decision), "project": project})
            identities = [snapshot.records[rid] for rid in (companion.core_rid, companion.soul_rid) if rid]
            return {"identity": {"structured": False, "raw": "\n\n".join(record.body for record in identities),
                                 "records": [{**record_summary(record, snapshot), "body": record.body} for record in identities]},
                    "rules": {"structured": companion.rules.structured, "raw": companion.rules.raw, "items": companion.rules.rules},
                    "last_session": {"structured": companion.cards.structured, "raw": companion.cards.raw,
                                     "card": self._card(companion.cards[0], tz) if companion.cards else None},
                    "threads": {"structured": companion.threads.structured, "raw": companion.threads.raw,
                                "active": companion.threads.active, "closed": companion.threads.closed},
                    "decisions": {"raw": "", "items": decisions,
                                  "projects": sorted({item["project"] for item in decisions if item["project"]})}}
        if path == "home":
            return self._home(snapshot, models, now, params.get("since"))
        raise APIError(404, "not_found")

    def _trash(self) -> list[dict[str, str]]:
        items = []
        for name, text in self.writer.trashed():
            note = goal_model.trashed_note(text, PurePosixPath(name).stem)
            if note is not None:
                # The client names a trashed note by this id, never by its file name.
                items.append({"id": make_rid(".trash/" + name), "name": name, **note})
        return sorted(items, key=lambda item: (goal_model.fold_name(item["title"]), item["name"]))

    def write(self, action: str, request: RequestHandler, match: re.Match[str], body: Mapping[str, object]) -> None:
        snapshot = self.server.source.snapshot()
        now = self.clock()
        today = (now.astimezone(self.tz) if self.tz is not None else now.astimezone()).date()
        try:
            rid = self._write(action, match, body, snapshot, today)
        except APIError as error:
            request.send_json({"generation": snapshot.generation,
                               "error": {"code": error.code, "message": error.message}}, error.status)
            return
        except (goal_model.GoalConflict, WriteConflict):
            request.send_json({"generation": snapshot.generation,
                               "error": {"code": "conflict", "message": "conflict"}}, 409)
            return
        invalidate = getattr(self.server.source, "invalidate", None)
        if callable(invalidate):
            invalidate()
        request.send_json({"generation": self.server.source.snapshot().generation, "rid": rid})

    def _write(
        self, action: str, match: re.Match[str], body: Mapping[str, object], snapshot: VaultSnapshot, today: date,
    ) -> str:
        def only(*names: str) -> None:
            unknown = sorted(set(body) - set(names))
            if unknown:
                raise APIError(400, "bad_request", unknown[0])

        def line(name: str, limit: int, required: bool = False) -> str | None:
            value = body.get(name)
            if value in (None, "") and not required:
                return None
            text = goal_model.clean_line(value, limit)
            if text is None:
                raise APIError(400, "bad_request", name)
            return text

        def flag() -> bool:
            if type(body.get("done")) is not bool:
                raise APIError(400, "bad_request", "done")
            return cast(bool, body["done"])

        def existing(kind: str) -> Record:
            record = snapshot.records.get(match["rid"])
            parts = PurePosixPath(record.path).parts if record else ()
            if record is None or record.kind != kind or len(parts) < 2 or parts[0] != self.writer.folder:
                raise APIError(404, "not_found")
            return record

        if action == "goal":
            only("title", "horizon", "period", "area", "steps")
            title = cast(str, line("title", goal_model.MAX_TITLE, True))
            horizon = body.get("horizon")
            if horizon not in ("long", "year"):
                raise APIError(400, "bad_request", "horizon")
            raw_steps = body.get("steps", [])
            if not isinstance(raw_steps, list) or len(raw_steps) > goal_model.MAX_STEPS:
                raise APIError(400, "bad_request", "steps")
            steps = [goal_model.clean_line(step, 200) for step in raw_steps]
            if any(step is None for step in steps):
                raise APIError(400, "bad_request", "steps")
            period = line("period", goal_model.MAX_LABEL) or (str(today.year) if horizon == "year" else None)
            document = goal_model.goal_document(title, cast(str, horizon), period,
                                                line("area", goal_model.MAX_LABEL), cast(list[str], steps))
            return make_rid(self.writer.create(goal_model.slug(title) or "hedef", document))
        if action == "habit":
            only("title")
            title = cast(str, line("title", goal_model.MAX_TITLE, True))
            return make_rid(self.writer.create(goal_model.slug(title) or "aliskanlik", goal_model.habit_document(title)))
        if action == "step":
            only("done", "text")
            done = flag()
            expected = body.get("text")
            if not isinstance(expected, str):
                raise APIError(400, "bad_request", "text")
            record = existing("goal")
            self.writer.update(record.path, lambda text: goal_model.set_step(text, int(match["index"]), expected, done))
            return record.rid
        if action in ("trash_restore", "trash_delete"):
            only("title")
            shown = body.get("title")
            if not isinstance(shown, str):
                raise APIError(400, "bad_request", "title")
            item = next((item for item in self._trash() if item["id"] == match["id"]), None)
            if item is None:
                raise APIError(404, "not_found")
            name = item["name"]
            stem = PurePosixPath(name).stem

            def unchanged(text: str) -> None:
                goal_model.check_trashed(text, shown, stem)

            if action == "trash_restore":
                return make_rid(self.writer.restore(name, unchanged))
            self.writer.purge(name, unchanged)
            return item["id"]
        if action in ("goal_delete", "habit_delete"):
            only("title")
            shown = body.get("title")
            if not isinstance(shown, str):
                raise APIError(400, "bad_request", "title")
            record = existing("goal" if action == "goal_delete" else "habit")
            stem = PurePosixPath(record.path).stem
            self.writer.discard(record.path, lambda text: goal_model.check_title(text, shown, stem))
            return record.rid
        only("done")
        done = flag()
        try:
            day = date.fromisoformat(match["day"])
        except ValueError:
            raise APIError(400, "bad_request", "day") from None
        if day > today:
            raise APIError(400, "bad_request", "day")
        record = existing("habit")
        self.writer.update(record.path, lambda text: goal_model.set_day(text, day, done))
        return record.rid

    @staticmethod
    def _validate_kinds(kinds: list[str] | tuple[str, ...], snapshot: VaultSnapshot, parameter: str) -> None:
        valid = {"note", "knowledge", "fact", "task", "receipt", "memory", "index", "rejected", "untrusted", "inference", "preference"}
        valid.update(record.kind for record in snapshot.records.values())
        if any(kind not in valid for kind in kinds):
            raise APIError(400, "bad_request", parameter)

    def _home(
        self, snapshot: VaultSnapshot, models: Models, now: datetime, since: str | None = None,
    ) -> dict[str, object]:
        tz = now.tzinfo
        assert tz is not None
        start = now.date() - timedelta(days=6)
        # A habit file changes with every tick; it is the Goals page's data, not a note someone worked on.
        records = [record for record in snapshot.records.values()
                   if classify(record) not in {"index", "rejected", "memory", "receipt"} and record.kind != "habit"]
        window = None
        if since is not None:
            try:
                at = datetime.fromisoformat(since)
                if at.utcoffset() is None:
                    raise ValueError("Missing timezone")
            except ValueError:
                raise APIError(400, "bad_request", "since") from None
            earliest = now - timedelta(days=30)
            clamped = at < earliest
            at = max(at, earliest)
            receipts = [receipt for receipt in models.receipts if receipt.created_at > at] if at <= now else []
            changed = sorted((record for record in records if record.mtime > at),
                             key=lambda record: (-record.mtime.timestamp(), record.path)) if at <= now else []
            mentioned = {rid for receipt in receipts for rid in receipt.ref_rids}
            unreceipted = [record for record in changed if record.rid not in mentioned]
            window = {"at": at.isoformat(), "clamped": clamped,
                      "receipts": {"total": len(receipts),
                                   "items": [self._receipt(receipt, snapshot, tz) for receipt in receipts[:10]]},
                      "changed": {"total": len(changed), "items": [record_summary(record, snapshot) for record in changed[:10]]},
                      "unreceipted": {"total": len(unreceipted),
                                       "items": [record_summary(record, snapshot) for record in unreceipted[:10]]}}
        categories = {name: [record for record in records if classify(record) == kind]
                      for name, kind in (("notes", "note"), ("knowledge", "knowledge"))}
        categories["open_tasks"] = [snapshot.records[task.rid] for task in models.tasks if task.status in OPEN_STATUSES]
        counts = {name: {"total": len(items), "last_7_days": sum(start <= record.mtime.astimezone(tz).date() <= now.date() for record in items)}
                  for name, items in categories.items()}
        counts["receipts"] = {"total": len(models.receipts), "last_7_days": sum(start <= receipt.created_at.astimezone(tz).date() <= now.date() for receipt in models.receipts)}
        projects = sorted(self._projects(snapshot, models, now), key=lambda project: (-project.last_activity.timestamp(), project.name))
        upcoming = []
        for record in records:
            for field in ("due_at", "review_at"):
                value = record.meta.get(field)
                if isinstance(value, str):
                    try:
                        due = datetime.fromisoformat(value) if "T" in value else date.fromisoformat(value)
                        due_date = due.astimezone(tz).date() if isinstance(due, datetime) else due
                        if isinstance(due, datetime) and due.utcoffset() is None:
                            continue
                    except ValueError:
                        continue
                    if due_date >= now.date():
                        upcoming.append({"record": record_summary(record, snapshot), "field": field, "date": due_date.isoformat(), "value": due.isoformat()})
        upcoming.sort(key=lambda item: (item["date"], item["record"]["rid"], item["field"]))
        week = journal.heatmap(1, now.date(), models.receipts, tz)
        week_start = now.date() - timedelta(days=now.weekday())
        return {"greeting": {"period": _period(now), "display_name": self.server.settings.display_name},
                "last_session": self._card(models.companion.cards[0], tz) if models.companion.cards else None,
                "counts": counts, "threads": models.companion.threads.active,
                "projects": [{**_fields(project), "note_count": sum(record.project == project.name for record in records if classify(record) == "note")} for project in projects],
                "tasks": [self._task(task, snapshot) for task in models.tasks if task.status in {"active", "waiting", "blocked"}],
                "recent": [record_summary(record, snapshot) for record in sorted(records, key=lambda record: (-record.mtime.timestamp(), record.path))[:5]],
                "week": {"days": week, "receipts": sum(week.values()), "changed": sum(week_start <= record.mtime.astimezone(tz).date() <= now.date() for record in records)},
                "upcoming": upcoming, "since": window}


def register_api(
    server: BeyinHTTPServer, *, clock: Callable[[], datetime] | None = None, tz: tzinfo | None = None,
) -> API:
    api = API(server, clock=clock, tz=tz)
    pattern = r"/api/v1/(?P<endpoint>pulse|home|projects(?:/[^/]+)?|tasks|knowledge|records/[^/]+|journal/(?:months/[^/]+|days/[^/]+|heatmap)|graph|search|memory|reports|goals(?:/trash)?|health)"
    server.routes = [(route, handler) for route, handler in server.routes if route.pattern != pattern]
    server.register(pattern, api.handle)
    writes = {
        "goal": r"/api/v1/goals", "habit": r"/api/v1/habits",
        "step": r"/api/v1/goals/(?P<rid>[0-9a-f]{12})/steps/(?P<index>[0-9]{1,3})",
        "day": r"/api/v1/habits/(?P<rid>[0-9a-f]{12})/days/(?P<day>[0-9]{4}-[0-9]{2}-[0-9]{2})",
        "goal_delete": r"/api/v1/goals/(?P<rid>[0-9a-f]{12})/delete",
        "habit_delete": r"/api/v1/habits/(?P<rid>[0-9a-f]{12})/delete",
        "trash_restore": r"/api/v1/goals/trash/(?P<id>[0-9a-f]{12})/restore",
        "trash_delete": r"/api/v1/goals/trash/(?P<id>[0-9a-f]{12})/delete",
    }
    server.write_routes = [(route, handler) for route, handler in server.write_routes
                           if route.pattern not in writes.values()]
    for action, route in writes.items():
        server.register_write(route, partial(api.write, action))
    from beyin_web.http.memory import register_memory

    register_memory(server)
    server.api = api
    return api
