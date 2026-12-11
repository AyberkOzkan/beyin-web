# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from threading import RLock

ALLOWED_COMMANDS: frozenset[str] = frozenset({"doctor", "context", "companion-compact", "bridge"})
DOCTOR_CACHE_SECONDS: float = 30.0


class RuntimeUnavailable(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class BeyinRuntime:
    def __init__(
        self,
        vault: Path,
        python: str = sys.executable,
        script: Path | None = None,
        timeout: float = 10.0,
        enabled: bool = True,
    ) -> None:
        self.vault = Path(vault).resolve()
        self.python = python
        self.script = Path(script).resolve() if script is not None else self.vault / "beyin.py"
        self.timeout = timeout
        self.enabled = enabled
        self.last_error: str | None = None
        self._lock = RLock()
        self._doctor_result: dict[str, object] | None = None
        self._doctor_at: float | None = None

    @property
    def available(self) -> bool:
        return self.enabled and self.script.is_file()

    def doctor(self) -> dict[str, object] | None:
        with self._lock:
            if (
                self._doctor_at is not None
                and time.monotonic() - self._doctor_at < DOCTOR_CACHE_SECONDS
            ):
                return self._doctor_result
            try:
                self._doctor_result = self._run("doctor")
            except RuntimeUnavailable as error:
                self._doctor_result = None
                self.last_error = error.code
            else:
                self.last_error = None
            self._doctor_at = time.monotonic()
            return self._doctor_result

    def forget_doctor(self) -> None:
        with self._lock:
            self._doctor_result = None
            self._doctor_at = None

    def stamped_version(self) -> str | None:
        """The version Beyin's installer wrote into the vault (.beyin-version).

        doctor reports a version only after Beyin has checked for updates once; a fresh install has not."""
        try:
            text = (self.vault / ".beyin-version").read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            return None
        return text if re.fullmatch(r"\d+\.\d+\.\d+", text) else None

    def context(
        self,
        query: str,
        project: str | None = None,
        limit: int = 20,
        budget_chars: int = 20000,
    ) -> dict[str, object]:
        arguments = ["--no-sync", "--limit", str(limit), "--budget-chars", str(budget_chars)]
        if project is not None:
            arguments.extend(["--project", project])
        arguments.extend(["--", query])
        return self._run("context", arguments)

    def compact_preview(self) -> dict[str, object]:
        with self._lock:
            return self._run("companion-compact", ("--dry-run",))

    def compact_apply(self) -> dict[str, object]:
        with self._lock:
            result = self._run("companion-compact")
            self.forget_doctor()
            return result

    def bridge_preview(self, harness: str, roots: Sequence[Path | str]) -> dict[str, object]:
        return self._bridge(harness, roots, "--print-config")

    def bridge_install(self, harness: str, roots: Sequence[Path | str]) -> dict[str, object]:
        return self._bridge(harness, roots, "--install")

    def bridge_uninstall(self, harness: str) -> dict[str, object]:
        return self._bridge(harness, (), "--uninstall")

    def _bridge(self, harness: str, roots: Sequence[Path | str], action: str) -> dict[str, object]:
        arguments = ["--harness", harness]
        for root in roots:
            arguments.extend(("--project-root", str(root)))
        arguments.append(action)
        try:
            return self._run("bridge", arguments)
        except RuntimeUnavailable as error:
            if not error.code.startswith("bridge_") and error.code != "root_missing":
                raise RuntimeUnavailable("bridge_failed") from None
            raise

    def _run(
        self, command: str, arguments: Sequence[str] = ()
    ) -> dict[str, object]:
        if command not in ALLOWED_COMMANDS:
            raise ValueError(f"Unsupported command: {command}")
        if command == "companion-compact" and tuple(arguments) not in ((), ("--dry-run",)):
            raise ValueError("Companion compaction only accepts --dry-run or no arguments")
        if command == "bridge":
            self._validate_bridge(arguments)
        # Keep both safety arguments mandatory even for internal calls.
        if command == "context" and (
            len(arguments) < 3 or arguments[0] != "--no-sync" or arguments[-2] != "--"
        ):
            raise ValueError("Context requires --no-sync and a query after --")
        with self._lock:
            if not self.available:
                raise RuntimeUnavailable("missing")
            environment = os.environ.copy()
            environment["PYTHONUTF8"] = "1"
            try:
                result = subprocess.run(
                    [self.python, str(self.script), command, *arguments],
                    shell=False,
                    cwd=self.vault,
                    capture_output=True,
                    encoding="utf-8",
                    timeout=self.timeout * (2 if command == "companion-compact" and not arguments else 1),
                    env=environment,
                    check=False,
                )
            except subprocess.TimeoutExpired as error:
                raise RuntimeUnavailable("timeout") from error
            except UnicodeError as error:
                raise RuntimeUnavailable("bad_output") from error
            except OSError as error:
                raise RuntimeUnavailable("failed") from error
            if result.returncode != 0:
                if command == "bridge":
                    stderr = result.stderr or ""
                    code = ("bridge_other_vault" if "owned by another vault" in stderr else
                            "bridge_unidentified" if "ownership; preserved" in stderr else
                            "root_missing" if "must exist" in stderr else "bridge_failed")
                    raise RuntimeUnavailable(code)
                raise RuntimeUnavailable("failed")
            try:
                output = json.loads(result.stdout.lstrip("\ufeff"))
            except (ValueError, RecursionError) as error:
                raise RuntimeUnavailable("bad_output") from error
            if not isinstance(output, dict):
                raise RuntimeUnavailable("bad_output")
            return output

    @staticmethod
    def _validate_bridge(arguments: Sequence[str]) -> None:
        harness = None
        actions: list[str] = []
        roots = 0
        index = 0
        while index < len(arguments):
            arg = arguments[index]
            if arg in {"--print-config", "--install", "--uninstall"}:
                actions.append(arg)
            elif arg in {"--harness", "--project-root"} and index + 1 < len(arguments):
                index += 1
                value = arguments[index]
                if arg == "--harness":
                    if harness is not None or value not in {"claude", "codex"}:
                        raise ValueError("Invalid bridge harness")
                    harness = value
                else:
                    if not Path(value).is_absolute() or value.startswith("--"):
                        raise ValueError("Invalid bridge root")
                    roots += 1
            else:
                raise ValueError("Invalid bridge arguments")
            index += 1
        if harness is None or len(actions) != 1 or (actions[0] != "--uninstall" and not roots):
            raise ValueError("Invalid bridge arguments")


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _iso_timestamp(value: object) -> str | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def relative_companion_dir(value: object, vault: Path) -> str | None:
    """Normalise doctor paths while keeping companion folders inside the vault."""
    if not isinstance(value, str) or not value:
        return None
    directory = PurePosixPath(unicodedata.normalize("NFC", value.replace("\\", "/")))
    if ".." in directory.parts:
        return None
    normalised = directory.as_posix()
    root = PurePosixPath(unicodedata.normalize("NFC", str(vault.resolve()).replace("\\", "/"))).as_posix().rstrip("/")
    if normalised.startswith(root + "/"):
        normalised = normalised[len(root) + 1:]
    if (normalised in {".", root} or PurePosixPath(normalised).is_absolute()
            or re.match(r"^[A-Za-z]:", normalised)):
        return None
    return normalised


def health_summary(doctor: Mapping[str, object] | None) -> dict[str, object]:
    """Return version, sync and companion details with nullable missing fields."""
    report = _mapping(doctor)
    updates = _mapping(report.get("updates"))
    hook = _mapping(report.get("hook-health.json"))
    sync = _mapping(hook.get("sync"))
    companion = _mapping(report.get("companion_hygiene"))
    limits = _mapping(companion.get("limits"))
    raw_files = companion.get("files")
    files: dict[str, object] | None = None
    if isinstance(raw_files, Mapping):
        files = {}
        for name, details in raw_files.items():
            detail = _mapping(details)
            files[name] = {
                "chars": detail.get("chars"),
                "limit": detail.get("limit", limits.get(name)),
                "over_limit": detail.get("over_limit"),
            }
    update_status = updates.get("status")
    tasks = _mapping(report.get("task_completion"))
    review = _mapping(report.get("review"))
    knowledge = _mapping(report.get("knowledge_freshness"))
    backup = _mapping(report.get("backup"))

    def integer(value: object) -> int | None:
        return value if type(value) is int else None

    return {
        "pending_events": integer(report.get("pending_events")),
        "secrets_redacted": integer(report.get("secrets_redacted")),
        "strict_task_issues": integer(tasks.get("strict_issue_count")),
        "legacy_done_tasks": integer(tasks.get("legacy_done_count")),
        "automatic_model_calls": report.get("automatic_model_calls") if type(report.get("automatic_model_calls")) is bool else None,
        "review_due": integer(review.get("due_count")),
        "knowledge_days": integer(knowledge.get("days_ago")),
        "receipts_since_knowledge": integer(knowledge.get("receipts_since")),
        "git_backup": {"status": backup["status"], "reason": backup["reason"]}
        if isinstance(backup.get("status"), str) and isinstance(backup.get("reason"), str) else None,
        "installed_version": updates.get("current_version"),
        "latest_version": updates.get("version"),
        "up_to_date": update_status == "up_to_date" if update_status is not None else None,
        "checked_at": _iso_timestamp(updates.get("checked_at")),
        "last_sync_at": _iso_timestamp(hook.get("at")),
        "last_sync_status": sync.get("status"),
        "potential_missing_receipts": report.get("potential_missing_receipts"),
        "memory_files": files,
        "memory_limits": companion.get("limits"),
        "companion_dir": companion.get("directory"),
    }
