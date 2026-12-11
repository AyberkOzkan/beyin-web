# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Standalone, fail-open stdin adapter for Windows agents calling a WSL bridge."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

NOTE = ("Windows host: run these Beyin commands with the PowerShell tool. In Bash, prefix "
        "MSYS_NO_PATHCONV=1, otherwise Git Bash rewrites the /usr and /mnt arguments.")
MAX_INPUT = 1024 * 1024


def windows_path(value: str, distro: str) -> str:
    if re.match(r"^[a-zA-Z]:[\\/]", value):
        return "/mnt/" + value[0].lower() + "/" + value[3:].replace("\\", "/")
    match = re.match(r"^\\\\(?:wsl\$|wsl\.localhost)\\([^\\]+)(?:\\(.*))?$", value, re.I)
    if match and match[1].casefold() == distro.casefold():
        return "/" + (match[2] or "").replace("\\", "/")
    return value


def disk_spelling(value: str) -> str:
    path = Path(value)
    if os.name == "nt":
        drive = re.fullmatch(r"/mnt/([A-Za-z])(?:/(.*))?", value)
        if drive:
            path = Path(drive[1].upper() + ":\\" + (drive[2] or "").replace("/", "\\"))
    if not path.is_absolute():
        return value
    current = Path(path.anchor)
    for part in path.parts[1:]:
        try:
            names = [entry.name for entry in current.iterdir()]
        except OSError:
            # An unreadable ancestor need not prevent spelling a readable project.
            current /= part
            continue
        actual = part if part in names else next((name for name in names if name.casefold() == part.casefold()), part)
        current /= actual
    return str(current) if current.is_dir() else value


def translate(value: Any, distro: str) -> Any:
    if isinstance(value, list):
        return [translate(item, distro) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if isinstance(item, str) and (key in {"cwd", "path"} or key.endswith(("_path", "_dir", "_cwd"))):
            item = windows_path(item, distro)
            if key == "cwd" or key.endswith("_cwd"):
                item = disk_spelling(item)
        else:
            item = translate(item, distro)
        result[key] = item
    return result


def run() -> Any:
    # Split explicitly so every argument after -- reaches Beyin unchanged.
    separator = sys.argv.index("--")
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--python", required=True)
    parser.add_argument("--bridge", required=True)
    parser.add_argument("--distro", required=True)
    with contextlib.redirect_stderr(io.StringIO()):
        options = parser.parse_args(sys.argv[1:separator])
    arguments = sys.argv[separator + 1:]
    raw = sys.stdin.buffer.read(MAX_INPUT)
    payload = translate(json.loads(raw.decode("utf-8-sig")), options.distro)
    completed = subprocess.run(
        [options.python, options.bridge, *arguments], input=json.dumps(payload, ensure_ascii=False),
        encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30,
        shell=False, check=False,
    )
    if completed.returncode:
        return {}
    output = json.loads(completed.stdout)
    if not isinstance(output, dict):
        return {}
    specific = output.get("hookSpecificOutput")
    if isinstance(specific, dict) and isinstance(specific.get("additionalContext"), str):
        vault = next(arguments[i + 1] for i, arg in enumerate(arguments[:-1]) if arg == "--vault")
        command = shlex.join([options.python, f"{vault.rstrip('/')}/beyin.py"])
        prefix = "wsl.exe -d " + shlex.quote(options.distro) + " --exec "
        specific["additionalContext"] = specific["additionalContext"].replace(command, prefix + command) + "\n\n" + NOTE
    return output


def main() -> int:
    try:
        output = run()
        encoded = json.dumps(output, ensure_ascii=False, allow_nan=False)
    except (Exception, SystemExit):
        encoded = "{}"
    sys.stdout.write(encoded + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
