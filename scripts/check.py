# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Portable, offline test entry point. Exit codes: passed=0, broken=1, unavailable=3."""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DRIVER_COMMAND = ('python -c "from selenium import webdriver; o=webdriver.EdgeOptions(); '
                  'o.add_argument(\'--headless=new\'); webdriver.Edge(options=o).quit()"')


@dataclass
class Counts:
    passed: int = 0
    failed: int = 0
    skips: list[tuple[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class Step:
    name: str
    status: str = "passed"
    detail: str = ""
    seconds: float | None = 0
    errors: list[str] = field(default_factory=list)


def parse_unittest(output: str) -> dict[str, Counts]:
    """Split verbose unittest results by module, including class-level skips/errors."""
    results = {"python": Counts(), "e2e": Counts()}
    pattern = re.compile(r"^\s*(\S+) \((tests\.[^)]+)\)")
    pending: tuple[str, str] | None = None
    for line in output.splitlines():
        if re.fullmatch(r"={20,}", line):
            break
        match = pattern.match(line)
        if match:
            pending = (match[1], match[2])
        status = re.search(r"(?:^|\.\.\. )(ok|skipped .*|FAIL(?: .*)?|ERROR(?: .*)?|expected failure|unexpected success)$", line)
        if not pending or not status:
            continue
        test, module = pending
        verdict = status[1]
        pending = None
        counts = results["e2e" if "tests.e2e." in module else "python"]
        if verdict.startswith("skipped "):
            counts.skips.append((module + "." + test, verdict[8:].strip("'\"")))
        elif verdict in {"ok", "expected failure"}:
            counts.passed += 1
        else:
            counts.failed += 1
    blocks = re.split(r"\n={20,}\n", "\n" + output)
    failures = {"python": 0, "e2e": 0}
    for block in blocks[1:]:
        title = block.splitlines()[0] if block.splitlines() else ""
        if title.startswith(("FAIL:", "ERROR:", "UNEXPECTED SUCCESS:")):
            name = "e2e" if "tests.e2e." in title else "python"
            bucket = results[name]
            failures[name] += 1
            diagnostic = re.sub(r"(?m)^-{20,}\n", "", block, count=1)
            bucket.errors.append(re.split(r"\n-{20,}|\nSlowest test durations", diagnostic)[0])
    for name, count in failures.items():
        results[name].failed = max(results[name].failed, count)
    # Imports and interrupted runs must never turn into an empty successful step.
    if not re.search(r"^Ran \d+ tests?", output, re.M):
        results["python"].failed = max(1, results["python"].failed)
        results["python"].errors.append(output)
    return results


def parse_node(output: str) -> Counts:
    """Read either TAP or Node's spec reporter without depending on terminal glyphs."""
    def count(label: str) -> int:
        match = re.search(r"^(?:#|\S)\s+" + label + r"\s+(\d+)\s*$", output, re.M)
        return int(match[1]) if match else 0

    result = Counts(passed=count("pass"), failed=count("fail"))
    result.skips = [("node", "skipped")] * count("skipped")
    start = output.find("failing tests:")
    if start >= 0:
        result.errors.append(output[start:])
    else:
        blocks = re.findall(r"(?ms)^not ok .*?(?=^ok |^not ok |^1\.\.|\Z)", output)
        result.errors.extend(blocks)
    if not re.search(r"^(?:#|\S)\s+tests\s+\d+", output, re.M):
        result.failed = max(1, result.failed)
        result.errors.append(output)
    return result


def summarise_counts(name: str, counts: Counts, *, include_e2e: bool = False,
                     release: bool = False, strict: bool = False, seconds: float = 0) -> Step:
    """Classify expected platform/release skips separately from missing checks."""
    other, intentional, optional = 0, 0, 0
    missing: list[tuple[str, str]] = []
    for module, reason in counts.skips:
        # Password-locked backups need the optional cryptography library. A machine without it skips
        # those tests and still passes; CI (--strict) installs it, so there a skip is a missing check.
        if reason.startswith("optional cryptography") and not strict:
            optional += 1
        elif name == "e2e":
            if not include_e2e and reason == "BEYIN_WEB_E2E=0":
                intentional += 1
            else:
                missing.append((module, reason))
        elif reason == "release only" and not release and ".test_install_smoke." in module:
            intentional += 1
        elif re.search(r"Windows|POSIX|Linux|WSL|macOS|Directory descriptors|symbolic links", reason, re.I):
            other += 1
        else:
            missing.append((module, reason))
    detail = f"{counts.passed} passed"
    if counts.failed:
        detail += f", {counts.failed} failed"
    if other:
        detail += f", {other} skipped (other platform)"
    if intentional:
        detail += f", {intentional} skipped (not requested)"
    if optional:
        detail += f", {optional} skipped (optional cryptography not installed)"
    if missing:
        reasons: dict[str, dict[str, int]] = {}
        for module, reason in missing:
            module = ".".join(module.split(".")[:3])
            reason = reason.split("\\n", 1)[0].replace("\n", " ")[:400]
            group = reasons.setdefault(reason, {})
            group[module] = group.get(module, 0) + 1
        detail += f", {len(missing)} unavailable: " + "; ".join(
            reason + " [" + ", ".join(f"{module}: {count}" for module, count in modules.items()) + "]"
            for reason, modules in reasons.items())
        if name == "e2e":
            detail += "; refresh driver: " + DRIVER_COMMAND
    return Step(name, "failed" if counts.failed else "unavailable" if missing else "passed",
                detail, seconds, counts.errors)


def exit_code(steps: list[Step], strict: bool = False) -> int:
    """Failures take precedence; strict mode treats missing steps as failures."""
    if any(step.status == "failed" for step in steps):
        return 1
    if any(step.status == "unavailable" for step in steps):
        return 1 if strict else 3
    return 0


def short_errors(errors: list[str]) -> list[str]:
    """Remove native Selenium stacks and bound diagnostic size per step."""
    lines = []
    native = re.compile(r"^\s*(?:[\w.]+!)?(GetHandleVerifier|\(No symbol\)|BaseThreadInitThunk|RtlUserThreadStart|Microsoft::|sqlite3_|Stacktrace:)")
    for line in "\n".join(errors).splitlines():
        if line.strip() and not native.match(line) and line != "System.Management.Automation.RemoteException":
            lines.append(line[:400])
    return lines[:160]


def format_seconds(seconds: float | None) -> str:
    """Format elapsed time for both terminals and GitHub's summary."""
    if seconds is None:
        return "included in python time"
    value = round(seconds)
    return f"{value // 60}m{value % 60:02}s" if value >= 60 else f"{value}s"


def markdown_summary(steps: list[Step], verdict: str) -> str:
    """Render the same step details as a Markdown table."""
    def cell(value: str) -> str:
        return value.replace("|", "\\|").replace("\n", " ")
    rows = ["\n| Step | Status | Result | Time |", "| --- | --- | --- | --- |"]
    rows.extend(f"| {cell(s.name)} | {s.status} | {cell(s.detail)} | {format_seconds(s.seconds)} |" for s in steps)
    return "\n".join(rows) + f"\n\ncheck: {verdict}\n"


def merge_browser_coverage(payloads: list[dict[str, Any]],
                           sources: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Union V8 executions, giving each byte its innermost range in each sample.

    V8 offsets are UTF-16 code units. Identical URLs with different query strings
    belong to one file; a range executed in any navigation counts as covered.
    """
    scripts: dict[str, list[dict[str, Any]]] = {}
    for payload in payloads:
        for script in payload.get("result", []):
            if "/static/js/" in script.get("url", ""):
                path = urlsplit(script["url"]).path
                scripts.setdefault(path, []).append(script)
    report = []
    for path, samples in sorted(scripts.items()):
        intervals, named, executed, size = [], set(), set(), 0
        for sample in samples:
            ranges = []
            for function in sample.get("functions", []):
                franges = function.get("ranges", [])
                name = function.get("functionName", "")
                if name:
                    key = (name, franges[0]["startOffset"], franges[0]["endOffset"]) if franges else (name, 0, 0)
                    named.add(key)
                    if franges and franges[0]["count"] > 0:
                        executed.add(key)
                ranges.extend(franges)
            endpoints = sorted({p for r in ranges for p in (r["startOffset"], r["endOffset"])})
            if endpoints:
                size = max(size, endpoints[-1])
            for start, end in zip(endpoints, endpoints[1:]):
                active = [r for r in ranges if r["startOffset"] <= start and r["endOffset"] >= end]
                if active and min(reversed(active), key=lambda r: r["endOffset"] - r["startOffset"])["count"] > 0:
                    intervals.append((start, end))
        merged: list[tuple[int, int]] = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        # Convert V8 offsets to bytes when the local source is available.
        offsets: list[int] | None = None
        if sources is not None and path in sources:
            source_text = sources[path]
            offsets = [0]
            for char in source_text:
                length = len(char.encode("utf-8"))
                if ord(char) > 0xFFFF:
                    offsets.append(offsets[-1])
                offsets.append(offsets[-1] + length)
            size = offsets[-1]
        covered = sum((offsets[min(b, len(offsets)-1)] - offsets[min(a, len(offsets)-1)])
                      if offsets is not None else b-a for a, b in merged)
        unexecuted = [name if sum(k[0] == name for k in named) == 1 else f"{name}@{start}"
                      for name, start, _ in sorted(named - executed)]
        report.append({"file": path, "size": size, "covered": covered,
                       "percent": 100 * covered / size if size else 0,
                       "unexecuted": unexecuted})
    return report


def run_command(command: list[str], env: dict[str, str], verbose: bool = False,
                timeout: float = 1800) -> tuple[str, int, float]:
    """Capture child output consistently on Windows/Linux without invoking a shell."""
    started = time.monotonic()
    try:
        result = subprocess.run(command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding="utf-8", errors="replace", timeout=timeout, check=False)
        output, code = result.stdout, result.returncode
    except OSError as error:
        output, code = str(error), 3
    except subprocess.TimeoutExpired as error:
        partial = error.stdout or b""
        output = (partial.decode("utf-8", errors="replace") if isinstance(partial, bytes) else partial)
        output += "\nCheck timed out"
        code = 1
    if verbose:
        print(output, end="" if output.endswith("\n") else "\n")
    return output, code, time.monotonic() - started


def run_python(args: argparse.Namespace, env: dict[str, str], *, e2e_only: bool = False,
               install_only: bool = False) -> list[Step]:
    """Use one unittest discovery process; e2e results get their own summary."""
    browsers = e2e_only or (args.level != "quick" and args.only is None and not install_only)
    child_env = {**env, "BEYIN_WEB_E2E": env.get("BEYIN_WEB_E2E", "1") if browsers else "0",
                 "BEYIN_WEB_RELEASE": "1" if install_only else "0"}
    if install_only:
        tests = ["-m", "unittest", "-v", "tests.install.test_install_smoke"]
    else:
        tests = ["-m", "unittest", "discover", "-v", "-s", "tests/e2e" if e2e_only else "tests",
                 "-t", ".", "-p", "test_*.py"]
    if args.durations and sys.version_info >= (3, 12):
        tests += ["--durations", str(args.durations)]
    child_env.pop("COVERAGE_PROCESS_START", None)
    coverage = False
    if args.coverage and not install_only:
        try:
            importlib.import_module("coverage")
            coverage = True
        except ImportError:
            pass
    if args.coverage and not coverage and not install_only:
        print("coverage kurulu değil: `pip install -r tests/requirements.txt`, bir sanal ortamda")
    if coverage:
        folder = ROOT / "build/coverage/python"
        folder.mkdir(parents=True, exist_ok=True)
        child_env["COVERAGE_FILE"] = str(folder / ".coverage")
        command = [sys.executable, "-m", "coverage", "run", "--branch", "--source=beyin_web", *tests]
    else:
        command = [sys.executable, *tests]
    output, code, seconds = run_command(command, child_env, args.verbose)
    parsed = parse_unittest(output)
    selected = ["e2e"] if e2e_only else ["python", "e2e"] if browsers else ["python"]
    if code and not any(c.failed for c in parsed.values()):
        parsed[selected[0]].failed = 1
        parsed[selected[0]].errors.append(output)
    steps = [summarise_counts(name, parsed[name], include_e2e=browsers, release=install_only,
                             strict=args.strict, seconds=seconds if i == 0 else None)
             for i, name in enumerate(selected)]
    if install_only:
        steps[0].name = "install"
    if coverage:
        for command in (["html", "-d", str(folder)], ["json", "-o", str(folder / "coverage.json")]):
            report, status, _ = run_command([sys.executable, "-m", "coverage", *command], child_env, args.verbose)
            if status:
                steps.append(Step("coverage-python", "failed", "report generation failed", errors=[report]))
    return steps


def run_node(args: argparse.Namespace, env: dict[str, str]) -> Step:
    """Run Node's test suite and save its native coverage table when requested."""
    command = ["node", "--test"]
    if args.coverage:
        command.append("--experimental-test-coverage")
    output, code, seconds = run_command([*command, "tests/js"], env, args.verbose)
    if code == 3:
        return Step("node", "unavailable", "node is not available", seconds)
    counts = parse_node(output)
    if code and not counts.failed:
        counts.failed = 1
        counts.errors.append(output)
    if args.coverage:
        folder = ROOT / "build/coverage"
        folder.mkdir(parents=True, exist_ok=True)
        start = re.search(r"^.*(?:start of coverage report|file\s*\|\s*line %)", output, re.M)
        (folder / "node.txt").write_text(output[start.start():] if start else "Coverage table unavailable\n", encoding="utf-8")
    return summarise_counts("node", counts, seconds=seconds)


def lint_findings(tool: str, output: str) -> list[str]:
    """Read JSON diagnostics without treating malformed tool output as success."""
    report = json.loads(output.lstrip("\ufeff"))
    if not isinstance(report, list):
        raise ValueError("expected a JSON result list")
    errors: list[str] = []
    for result in report:
        if not isinstance(result, dict):
            raise ValueError("expected a JSON file result")
        path = result.get("source" if tool == "stylelint" else "filePath")
        messages = result.get("warnings" if tool == "stylelint" else "messages")
        if not isinstance(path, str) or not isinstance(messages, list):
            raise ValueError("expected a file path and diagnostic list")
        if tool == "stylelint":
            for key in ("parseErrors", "invalidOptionWarnings"):
                extra = result.get(key, [])
                if not isinstance(extra, list):
                    raise ValueError("expected a diagnostic list")
                messages = messages + extra
        for message in messages:
            if not isinstance(message, dict):
                raise ValueError("expected a JSON diagnostic")
            text = message.get("text" if tool == "stylelint" else "message")
            if not isinstance(text, str):
                raise ValueError("expected a diagnostic message")
            rule = message.get("rule" if tool == "stylelint" else
                               "ruleId") or "parse-error"
            errors.append(f"{path}:{message.get('line') or 0} {rule} {text}")
    return errors


def run_lint(args: argparse.Namespace, env: dict[str, str]) -> Step:
    """Run the installed static checkers offline, in a fixed order."""
    tools = (
        ("eslint", "node_modules/eslint/bin/eslint.js", ["beyin_web/static", "--format", "json"]),
        ("stylelint", "node_modules/stylelint/bin/stylelint.mjs", ["beyin_web/static/**/*.css", "--formatter", "json"]),
        ("html-validate", "node_modules/html-validate/bin/html-validate.mjs",
         ["beyin_web/static", "--ext", ".html", "--formatter", "json"]),
    )
    started = time.monotonic()
    if (not (ROOT / "node_modules").is_dir()
            or any(not (ROOT / entry).is_file() for _, entry, _ in tools)
            or shutil.which("node", path=env.get("PATH")) is None):
        return Step("lint", "unavailable" if args.strict else "n/a",
                    "araçlar kurulu değil: npm ci", time.monotonic() - started)
    details, errors = [], []
    for name, entry, arguments in tools:
        output, code, _ = run_command(["node", entry, *arguments], env, args.verbose)
        try:
            findings = lint_findings(name, output)
        except ValueError as error:
            details.append(f"{name} error")
            errors.append(f"{name}: invalid JSON report ({error})\n{output}")
            continue
        details.append(f"{name} {len(findings)}")
        errors.extend(findings)
        if code and not findings:
            errors.append(f"{name}: exited with code {code} without findings\n{output}")
    return Step("lint", "failed" if errors else "passed", "  ".join(details),
                time.monotonic() - started, errors)


def windows_to_wsl(value: str) -> str | None:
    """Accept absolute drive paths only; never interpret UNC or relative paths."""
    path = PureWindowsPath(value)
    if not re.fullmatch(r"[A-Za-z]:", path.drive) or not path.root:
        return None
    return "/mnt/" + path.drive[0].lower() + "/" + "/".join(path.parts[1:])


def wsl_running(env: dict[str, str]) -> bool:
    """Query running Ubuntu instances only; this command never starts a distro."""
    output, code, _ = run_command(["wsl.exe", "--list", "--running", "--quiet"], {**env, "WSL_UTF8": "1"}, timeout=15)
    return code == 0 and "Ubuntu" in output.replace("\x00", "").split()


def wsl_command(*arguments: str) -> list[str]:
    """Build commands only after the caller has confirmed Ubuntu is running."""
    path = windows_to_wsl(str(ROOT))
    if path is None:
        raise ValueError("repository path cannot be converted to WSL")
    return ["wsl.exe", "-d", "Ubuntu", "--cd", path, "--exec", *arguments]


def run_wsl(args: argparse.Namespace, env: dict[str, str]) -> Step:
    """Run Linux quick checks in-place on Linux or in an already running Ubuntu."""
    if sys.platform.startswith("linux"):
        command = [sys.executable, "scripts/check.py", "quick", "--no-node"]
    elif os.name == "nt":
        if not wsl_running(env):
            return Step("wsl", "unavailable", "WSL is not running")
        command = wsl_command("python3", "scripts/check.py", "quick", "--no-node")
    else:
        return Step("wsl", "unavailable", "Linux quick requires Linux or running Ubuntu")
    if args.strict:
        command.append("--strict")
    output, code, seconds = run_command(command, env, args.verbose)
    status = "passed" if code == 0 else "unavailable" if code == 3 else "failed"
    detail = next((s for s in output.splitlines() if s.startswith("python  ")), "Linux quick")
    return Step("wsl", status, detail, seconds, [output] if code == 1 else [])


def state_snapshot(env: dict[str, str]) -> str:
    """Read only path/size/mtime metadata from Beyin's Linux state directory."""
    if not wsl_running(env):
        raise RuntimeError("WSL is not running; state audit unavailable")
    code = ("import json,os,pathlib\nroot=pathlib.Path.home()/'.local/state/beyin-v3'\n"
            "def failed(error): raise error\n"
            "print(json.dumps(sorted((str(p.relative_to(root)),p.stat().st_size,p.stat().st_mtime_ns) "
            "for d,_,fs in os.walk(root,followlinks=False,onerror=failed) for p in (pathlib.Path(d)/f for f in fs))))")
    output, status, _ = run_command(wsl_command("python3", "-c", code), env, timeout=20)
    if status:
        raise RuntimeError("WSL state metadata could not be read")
    return json.dumps(json.loads(output), sort_keys=True)


def wait_http(port: int, process: subprocess.Popen[Any], timeout: float = 20) -> bool:
    """Wait for the local HTTP listener, stopping early if its process exits."""
    import http.client
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and process.poll() is None:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
        try:
            connection.request("GET", "/")
            response = connection.getresponse()
            response.read()
            if response.status == 200:
                return True
        except OSError:
            pass
        finally:
            connection.close()
        time.sleep(0.1)
    return False


def stop_tour_server(process: subprocess.Popen[Any], port: int) -> None:
    """Ask the Linux server to stop, then reap the WSL client process."""
    import http.client
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("POST", "/api/v1/shutdown", body="{}",
                           headers={"Content-Type": "application/json", "X-Beyin-Web": "1",
                                    "Origin": f"http://127.0.0.1:{port}"})
        connection.getresponse().read()
    except OSError:
        pass
    finally:
        connection.close()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.terminate()
        process.wait(timeout=5)


def run_real_tour(args: argparse.Namespace, env: dict[str, str]) -> Step:
    """Tour an explicitly supplied real vault and audit Linux state metadata."""
    if os.name != "nt":
        return Step("tour", "n/a", "bu platformda yok")
    value = args.vault or env.get("BEYIN_WEB_TOUR_VAULT")
    if not value:
        return Step("tour", "unavailable", "vault yolu verilmedi (--vault / BEYIN_WEB_TOUR_VAULT)")
    linux_vault = windows_to_wsl(value)
    if linux_vault is None:
        return Step("tour", "unavailable", "vault yolu WSL yoluna çevrilemiyor")
    vault = Path(value).expanduser().resolve()
    if not vault.is_dir():
        return Step("tour", "unavailable", "vault klasörü yok")
    # Real-vault screenshots remain outside the repository and CI artifacts.
    destination = Path(tempfile.mkdtemp(prefix="beyin-web-private-tour-"))
    child_env = {k: v for k, v in env.items() if k != "BEYIN_WEB_TOUR_SHOTS"}
    command = [sys.executable, "scripts/tour.py", "--vault", str(vault), "--out", str(destination)]
    if not wsl_running(env):
        output, code, seconds = run_command(command, child_env, args.verbose)
        return Step("tour", "failed" if code not in (0, 3) else "unavailable",
                    "Beyin'li tur koşulmadı: WSL kapalı; rapor: " + str(destination), seconds,
                    [output] if code else [])
    before = state_snapshot(env)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    started = time.monotonic()
    output, code = "", 1
    # Use a file, rather than PIPE, so the server cannot fill an unread pipe.
    with tempfile.TemporaryFile() as log:
        if not wsl_running(env):
            return Step("tour", "unavailable", "WSL is not running")
        process = subprocess.Popen(wsl_command("python3", "-m", "beyin_web", "--vault", linux_vault,
                                               "--read-only", "--no-token", "--port", str(port),
                                               "--idle-exit", "120"),
                                   cwd=ROOT, env={**env, "WSL_UTF8": "1"}, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=log)
        try:
            if wait_http(port, process):
                output, code, _ = run_command([*command, "--url", f"http://127.0.0.1:{port}"], child_env, args.verbose)
            else:
                output = "WSL server was not reachable from Windows within 20s"
        finally:
            stop_tour_server(process, port)
        after = state_snapshot(env)
        if after != before:
            output += "\nBeyin durum dosyalarının yol/boyut/mtime_ns listesi değişti"
            code = 1
    return Step("tour", "passed" if code == 0 else "unavailable" if code == 3 else "failed",
                "rapor: " + str(destination), time.monotonic()-started, [output] if code else [])


def run_privacy(args: argparse.Namespace, env: dict[str, str]) -> Step:
    """Scan tracked text and commit messages without printing private words."""
    started = time.monotonic()
    path = Path(env.get("BEYIN_WEB_PRIVATE_WORDS", "~/.config/beyin-web/private-words.txt")).expanduser()
    if not path.is_file():
        return Step("privacy", "unavailable", "özel sözcük listesi yok")
    if path.resolve().is_relative_to(ROOT):
        return Step("privacy", "failed", "özel sözcük dosyası depo dışında olmalı")
    words = [s.strip() for s in path.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
    if not words:
        return Step("privacy", "unavailable", "özel sözcük listesi boş")
    # Never send raw grep/log output through verbose output or error diagnostics.
    command = ["git", "grep", "-n", "-i", "-I", "-F"]
    for word in words:
        command.extend(["-e", word])
    output, code, _ = run_command([*command, "--", "."], env)
    if code not in (0, 1):
        return Step("privacy", "unavailable", "git taraması koşulamadı")
    findings = set()
    for line in output.splitlines():
        match = re.match(r"(.+?):(\d+):", line)
        if match:
            findings.add(f"{match[1]}:{match[2]}")
    _, exists, _ = run_command(["git", "rev-parse", "--verify", "origin/main"], env)
    command = ["git", "log", "--format=%H%n%B"]
    if exists == 0:
        command.append("origin/main..HEAD")
    output, code, _ = run_command(command, env)
    if code:
        return Step("privacy", "unavailable", "git geçmişi okunamadı")
    commit = ""
    for line in output.splitlines():
        if re.fullmatch(r"[a-fA-F0-9]{40}", line):
            commit = line[:12]
        elif commit and (any(word.casefold() in line.casefold() for word in words)
                         or "co-authored-by" in line.casefold()):
            findings.add("commit " + commit)
    return Step("privacy", "failed" if findings else "passed", f"{len(findings)} findings",
                time.monotonic()-started, sorted(findings))


def coverage_summary() -> Step:
    """Write merged browser coverage and summarise available reports without thresholds."""
    folder = ROOT / "build/coverage"
    details, files = [], []
    python = folder / "python/coverage.json"
    if python.is_file():
        data = json.loads(python.read_text(encoding="utf-8"))
        details.append(f"python {data['totals']['percent_covered']:.0f}% (branch)")
        files.extend((v["summary"]["percent_covered"], "python " + k) for k, v in data["files"].items())
    node = folder / "node.txt"
    if node.is_file():
        for line in node.read_text(encoding="utf-8").splitlines():
            match = re.search(r"all files\s*\|\s*([\d.]+)", line)
            if match:
                details.append(f"node {float(match[1]):.0f}%")
            match = re.search(r"([^|]+)\|\s*([\d.]+)\s*\|", line)
            if match and "all files" not in line:
                files.append((float(match[2]), "node " + match[1].strip(" #│ℹ")))
    payloads = [json.loads(p.read_text(encoding="utf-8")) for p in (folder / "browser-raw").glob("*.json")]
    sources = {"/static/js/" + p.relative_to(ROOT / "beyin_web/static/js").as_posix():
               p.read_bytes().decode("utf-8") for p in (ROOT / "beyin_web/static/js").rglob("*.js")}
    browser = merge_browser_coverage(payloads, sources)
    if browser:
        total = sum(r["size"] for r in browser)
        details.append(f"browser {100*sum(r['covered'] for r in browser)/total if total else 0:.0f}%")
        (folder / "browser.txt").write_text("\n".join(
            f"{r['file']} {r['percent']:.2f}% ({r['covered']}/{r['size']} bytes)\n"
            + "  unexecuted: " + ", ".join(r["unexecuted"]) for r in browser) + "\n", encoding="utf-8")
        files.extend((r["percent"], "browser " + r["file"]) for r in browser)
    least = sorted(files)[:10]
    return Step("coverage", detail="  ".join(details) or "no reports available",
                errors=[f"{name}: {percent:.1f}%" for percent, name in least])


def main(argv: list[str] | None = None) -> int:
    """Select requested steps, print bounded results, and preserve the 0/1/3 contract."""
    for stream in (sys.stdout, sys.stderr):
        # A cp1252 console must not turn one unprintable character in a test name into a failed step.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("level", choices=("quick", "full", "release"))
    parser.add_argument("--only", choices=("python", "node", "lint", "e2e", "tour", "install", "privacy"))
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--vault")
    parser.add_argument("--no-node", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--durations", type=int, default=0)
    args = parser.parse_args(argv)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "WSL_UTF8": "1"}
    steps: list[Step] = []

    def record(step: Step) -> None:
        steps.append(step)
        prefix = "unavailable: " if step.status == "unavailable" and "unavailable" not in step.detail else ""
        print(f"{step.name}  {prefix}{step.detail}  {format_seconds(step.seconds)}", flush=True)
        if step.status == "failed" or step.name == "coverage":
            for line in short_errors(step.errors):
                print("  " + line[:398])

    def perform(name: str, action: Callable[[], Step | list[Step]]) -> None:
        try:
            result = action()
            for step in result if isinstance(result, list) else [result]:
                record(step)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            record(Step(name, "failed", "step could not complete", errors=[str(error)]))

    try:
        if args.coverage:
            folder = ROOT / "build/coverage/browser-raw"
            folder.mkdir(parents=True, exist_ok=True)
            # Reports describe this run, not a previous navigation or invocation.
            for path in folder.glob("*.json"):
                path.unlink()
            for path in (ROOT / "build/coverage/python/coverage.json", ROOT / "build/coverage/node.txt",
                         ROOT / "build/coverage/browser.txt"):
                path.unlink(missing_ok=True)
            env["BEYIN_WEB_JS_COVERAGE"] = str(folder)
        if args.only in (None, "python", "e2e"):
            perform("python", lambda: run_python(args, env, e2e_only=args.only == "e2e"))
        if args.only in (None, "node") and not args.no_node:
            perform("node", lambda: run_node(args, env))
        if args.only in (None, "lint") and not args.no_node:
            perform("lint", lambda: run_lint(args, env))
        if args.level == "release" or args.only in ("install", "tour", "privacy"):
            if args.only is None:
                perform("wsl", lambda: run_wsl(args, env))
            if args.only in (None, "install"):
                if os.name == "nt":
                    perform("install", lambda: run_python(args, env, install_only=True))
                else:
                    record(Step("install", "n/a", "bu platformda yok"))
            if args.only in (None, "tour"):
                perform("tour", lambda: run_real_tour(args, env))
            if args.only in (None, "privacy"):
                perform("privacy", lambda: run_privacy(args, env))
        if args.coverage:
            perform("coverage", coverage_summary)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        record(Step("check", "failed", "check could not complete", errors=[str(error)]))
    code = exit_code(steps, args.strict)
    verdict = "passed" if code == 0 else "FAILED" if code == 1 else "UNAVAILABLE"
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        try:
            with Path(summary).open("a", encoding="utf-8") as stream:
                stream.write(markdown_summary(steps, verdict))
        except OSError as error:
            record(Step("summary", "failed", "GitHub summary could not be written", errors=[str(error)]))
            code, verdict = 1, "FAILED"
    print("check: " + verdict)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
