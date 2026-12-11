# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import argparse
import errno
import getpass
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Mapping, Sequence
from dataclasses import replace
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import cast
from urllib.parse import urlencode

from beyin_web import __version__
from beyin_web.app_window import open_address as open_window
from beyin_web.config import LANGUAGES, Settings, config_directory, load_settings, read_config, resolve_language
from beyin_web import running as running_state
from beyin_web.http.server import BeyinHTTPServer, create_server
from beyin_web.install import install, uninstall
from beyin_web.runtime.beyin_cli import BeyinRuntime, health_summary, relative_companion_dir
from beyin_web.vault.scan import MarkdownSource, VaultSource

MESSAGES = {
    "tr": {
        "port_range": "port 0 ile 65535 arasında olmalıdır",
        "idle_positive": "boşta kapanma süresi pozitif olmalıdır",
        "vault_missing": "Vault bulunamadı. --vault ile var olan bir vault klasörü belirtin.",
        "plain_mode": "Beyin bulunamadı; yalın kipte çalışıyor.",
        "server_failed": "Sunucu başlatılamadı. Ayarları ve kullanılabilir portları kontrol edin.",
        "address": "beyin-web adresi: {address}",
        "browser_failed": "Tarayıcı açılamadı. Terminaldeki adresi tarayıcıda açın.",
        "install_exclusive": "--install ile --uninstall birlikte verilemez",
        "not_beyin": "Uyarı: bu klasörde beyin.py yok. Arayüz Beyin'in yazdığı kayıtları gösterir; önce Beyin'i kurun.",
        "installed": "beyin-web kuruldu. Açmak için kısayola tıklayın:",
        "installed_plain": "beyin-web kuruldu, ama bu ortamda kısayol oluşturulamadı. Açmak için: beyin-web --open",
        "install_failed": "Kurulum tamamlanamadı. Klasör izinlerini denetleyip yeniden deneyin.",
        "uninstalled": "beyin-web kaldırıldı. Ayarlar ve vault'unuz yerinde duruyor. Silinenler:",
        "uninstall_failed": "Kaldırma tamamlanamadı. Arayüz açıksa kapatıp yeniden deneyin.",
        "shortcut_description": "Beyin'in web arayüzünü açar",
        "browser_tab": "Uygulama penceresi yerine tarayıcı sekmesinde aç",
    },
    "en": {
        "port_range": "the port must be between 0 and 65535",
        "idle_positive": "the idle exit time must be positive",
        "vault_missing": "Vault not found. Point --vault at an existing vault folder.",
        "plain_mode": "Beyin not found; running in plain mode.",
        "server_failed": "The server could not start. Check the settings and the available ports.",
        "address": "beyin-web address: {address}",
        "browser_failed": "The browser could not be opened. Open the address shown here in a browser.",
        "install_exclusive": "--install and --uninstall cannot be given together",
        "not_beyin": "Warning: this folder has no beyin.py. The interface shows what Beyin writes; install Beyin first.",
        "installed": "beyin-web is installed. Click the shortcut to open it:",
        "installed_plain": "beyin-web is installed, but no shortcut could be made here. To open it: beyin-web --open",
        "install_failed": "The installation could not finish. Check the folder permissions and try again.",
        "uninstalled": "beyin-web is removed. Your settings and your vault are untouched. Deleted:",
        "uninstall_failed": "The removal could not finish. Close the interface if it is open and try again.",
        "shortcut_description": "Opens the web interface of Beyin",
        "browser_tab": "Open in a browser tab instead of an app window",
    },
}


MESSAGES["tr"].update({
    "backup_limit": "En fazla 5 yedek tutulur. Yeni yedek için {dir} klasöründen birini silin.",
    "backup_written": "Yedek alındı: {path}",
    "backup_failed": "Yedek alınamadı: {reason}",
    "backup_exclusive": "--backup, --install veya --uninstall ile birlikte kullanılamaz.",
    "backup_view_directory": "--backup-view için --backup-dir gereklidir.",
    "backup_options": "--exclude-private ve --encrypt yalnızca --backup ile kullanılabilir.",
    "encrypt_terminal": "--encrypt parolayı yalnızca terminalden okur.",
    "password_prompt": "Parola: ",
    "password_repeat": "Parola (tekrar): ",
    "password_mismatch": "Parolalar aynı değil.",
    "password_weak": "Parola 10 ile 1024 karakter arasında olmalıdır.",
    "encryption_unavailable": "Parolalı yedek için cryptography kütüphanesi gerekir.",
})
MESSAGES["en"].update({
    "backup_limit": "At most 5 backups are kept. Delete one from {dir} to take a new backup.",
    "backup_written": "Backup written: {path}",
    "backup_failed": "Backup failed: {reason}",
    "backup_exclusive": "--backup cannot be combined with --install or --uninstall.",
    "backup_view_directory": "--backup-view requires --backup-dir.",
    "backup_options": "--exclude-private and --encrypt require --backup.",
    "encrypt_terminal": "--encrypt reads the password only from a terminal.",
    "password_prompt": "Password: ",
    "password_repeat": "Password (again): ",
    "password_mismatch": "The passwords do not match.",
    "password_weak": "The password must contain 10 to 1024 characters.",
    "encryption_unavailable": "Password-locked backups require cryptography.",
})


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    language_parser = argparse.ArgumentParser(prog="beyin-web", add_help=False)
    language_parser.add_argument("--lang", choices=LANGUAGES)
    language_args, _ = language_parser.parse_known_args(argv)
    parser = argparse.ArgumentParser(prog="beyin-web")
    parser.add_argument("--vault", type=Path)
    parser.add_argument("--port", type=int)
    parser.add_argument("--open", action="store_true")
    parser.add_argument(
        "--browser-tab", action="store_true",
        help=MESSAGES[language_args.lang or LANGUAGES[0]]["browser_tab"],
    )
    parser.add_argument("--idle-exit", type=int, metavar="MINUTES")
    parser.add_argument("--no-token", action="store_true")
    parser.add_argument("--no-beyin", action="store_true")
    parser.add_argument("--read-only", action="store_true")
    parser.add_argument("--lang", choices=LANGUAGES)
    parser.add_argument("--reuse", action="store_true")
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--backup", action="store_true")
    parser.add_argument("--exclude-private", action="store_true")
    parser.add_argument("--encrypt", action="store_true")
    parser.add_argument("--wipe-on-exit", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--backup-dir", type=Path)
    parser.add_argument("--backup-view", help=argparse.SUPPRESS)
    parser.add_argument("--home-port", type=int, default=7373, help=argparse.SUPPRESS)
    parser.add_argument(
        "--version", action="version", version=f"beyin-web {__version__}"
    )
    args = parser.parse_args(argv)
    text = MESSAGES[args.lang or LANGUAGES[0]]
    args.port_explicit = args.port is not None
    if args.port is None:
        args.port = 7374 if args.backup_view is not None else 7373
    if not 0 <= args.port <= 65535:
        parser.error(text["port_range"])
    if args.idle_exit is not None and args.idle_exit <= 0:
        parser.error(text["idle_positive"])
    if args.install and args.uninstall:
        parser.error(text["install_exclusive"])
    if args.backup and (args.install or args.uninstall):
        parser.error(text["backup_exclusive"])
    if (args.encrypt or args.exclude_private) and not args.backup:
        parser.error(text["backup_options"])
    if not 1 <= args.home_port <= 65535:
        parser.error(text["port_range"])
    if args.backup_view is not None:
        if args.backup_dir is None:
            parser.error(text["backup_view_directory"])
        args.read_only = True
        args.no_beyin = True
    return args


def resolve_vault(
    cli_value: str | Path | None,
    env: Mapping[str, str],
    cwd: Path,
    config_path: Path,
) -> Path | None:
    value: str | Path | None = cli_value or env.get("BEYIN_VAULT")
    if not value:
        try:
            config = json.loads(config_path.read_text(encoding="utf-8").lstrip("\ufeff"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            config = None
        if isinstance(config, dict):
            configured_value = config.get("vault")
            if isinstance(configured_value, str) and configured_value:
                value = configured_value
    if value:
        path = Path(value)
        return path if path.is_absolute() else cwd / path
    if (cwd / "beyin.py").is_file() or (cwd / ".obsidian").is_dir():
        return cwd
    return None


def notify(message: str) -> None:
    """Say why nothing opened. A shortcut runs without a console, so there the message is a dialog."""
    if sys.stderr is not None:
        print(message, file=sys.stderr)
    elif os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, "beyin-web", 0x10)
        except (AttributeError, OSError):
            pass


def find_running(settings: Settings) -> int | None:
    return running_state.find_running(settings.vault, settings.config_dir, settings.read_only)


def bind_server(
    settings: Settings, source: VaultSource, runtime: BeyinRuntime,
) -> ThreadingHTTPServer:
    first_port = 7374 if settings.backup_view is not None else settings.port
    for port in range(first_port, min(first_port + 20, 65535) + 1):
        try:
            return create_server(replace(settings, port=port), source, runtime)
        except OSError as error:
            # Windows also reports an exclusively occupied port as WSAEACCES.
            if error.errno != errno.EADDRINUSE and getattr(error, "winerror", None) not in {10013, 10048}:
                raise
    raise OSError(errno.EADDRINUSE, "ports_unavailable")


def open_address(address: str, app_window: bool = True) -> None:
    open_window(address, app_window)


def _watch_idle(server: BeyinHTTPServer, seconds: float, stopped: threading.Event) -> None:
    with server.activity:
        while not stopped.is_set():
            now = time.monotonic()
            remaining = seconds - (now - server.last_request)
            if server.closing_at is not None and server.last_seen < server.closing_at:
                remaining = min(remaining, 90 - (now - server.closing_at))
            if remaining <= 0:
                break
            server.activity.wait(min(remaining, 5))
        else:
            return
    server.shutdown()


def serve(server: ThreadingHTTPServer, idle_exit: int | None, *, wipe_on_exit: bool = False) -> None:
    watcher: threading.Thread | None = None
    stopped: threading.Event | None = None
    application = cast(BeyinHTTPServer, server)
    if idle_exit is not None:
        stopped = threading.Event()
        application.note_request()
        watcher = threading.Thread(
            target=_watch_idle, args=(application, idle_exit * 60, stopped), daemon=True,
        )
        watcher.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if stopped is not None:
            with application.activity:
                stopped.set()
                application.activity.notify_all()
        if watcher is not None:
            watcher.join()
        running_state.remove_running(application)
        server.server_close()
        if wipe_on_exit:
            from beyin_web.backup import wipe_encrypted_copy

            wipe_encrypted_copy(application.settings.vault)


def main(argv: Sequence[str] | None = None) -> int:
    # Piped to another program on Windows, stdout takes the ANSI code page, which has no "ı" or "İ";
    # a Turkish message must not crash the command after its work is done.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = parse_args(argv)
    directory = config_directory()
    if args.backup_view is not None and os.environ.get("BEYIN_WEB_BACKUP_CONFIG_DIR"):
        directory = Path(os.environ["BEYIN_WEB_BACKUP_CONFIG_DIR"])
    text = MESSAGES[resolve_language(args.lang, read_config(directory / "config.json"))]
    if args.uninstall:
        try:
            removed = uninstall()
        except (OSError, ValueError, subprocess.SubprocessError):
            notify(text["uninstall_failed"])
            return 2
        print("\n".join([text["uninstalled"], *removed]), flush=True)
        return 0
    vault = resolve_vault(args.vault, os.environ, Path.cwd(), directory / "config.json")
    if vault is None or not vault.is_dir():
        notify(text["vault_missing"])
        return 2
    if args.install:
        if not (vault / "beyin.py").is_file():
            notify(text["not_beyin"])
        try:
            shortcuts = install(vault.resolve(), directory, language=args.lang,
                                description=text["shortcut_description"])
        except (OSError, ValueError, subprocess.SubprocessError):
            notify(text["install_failed"])
            return 2
        print("\n".join([text["installed"], *shortcuts]) if shortcuts else text["installed_plain"], flush=True)
        return 0
    try:
        restored = (vault / ".beyin-web-restored").exists()
        settings = load_settings(
            vault.resolve(), directory,
            port=args.port if args.port_explicit else None,
            token_enabled=not args.no_token,
            idle_exit=args.idle_exit,
            open_browser=args.open,
            beyin_enabled=not args.no_beyin and not restored,
            read_only=args.read_only,
            language=args.lang,
            backup_dir=args.backup_dir,
        )
        if args.browser_tab:
            settings = replace(settings, app_window=False)
        if restored:
            settings = replace(settings, beyin_disabled_reason="restored")
        if args.backup_view is not None:
            from beyin_web.backup import backup_dir, extracted_dir, list_backups

            item = next((item for item in list_backups(backup_dir(settings))
                         if extracted_dir(item.id).resolve() == settings.vault), None)
            settings = replace(settings, backup_view={
                "label": args.backup_view,
                "created_at": item.created_at if item is not None else None,
                "home": f"http://127.0.0.1:{args.home_port}/",
            })
        if args.backup:
            from datetime import datetime
            from beyin_web.backup import backup_dir, create_backup

            try:
                password = None
                if args.encrypt:
                    if sys.stdin is None or not sys.stdin.isatty():
                        notify(text["encrypt_terminal"])
                        return 2
                    password = getpass.getpass(text["password_prompt"])
                    if password != getpass.getpass(text["password_repeat"]):
                        notify(text["password_mismatch"])
                        return 2
                item = create_backup(
                    settings.vault, backup_dir(settings), now=datetime.now().astimezone(),
                    beyin_version=BeyinRuntime(settings.vault, enabled=settings.beyin_enabled).stamped_version(),
                    exclude_private=args.exclude_private, password=password,
                )
            except (OSError, ValueError, RuntimeError, EOFError, KeyboardInterrupt) as error:
                if str(error) == "backup_limit":
                    notify(text["backup_limit"].format(dir=backup_dir(settings)))
                    return 1
                reason = str(error) if str(error) in {"backup_busy", "backup_dir_inside_vault"} else "backup_failed"
                if str(error) in {"password_weak", "encryption_unavailable"}:
                    notify(text[str(error)])
                    return 2
                notify(text["backup_failed"].format(reason=reason))
                return 2
            print(text["backup_written"].format(path=backup_dir(settings) / item.file), flush=True)
            return 0
        running = find_running(settings) if args.reuse else None
        if running is not None:
            address = f"http://127.0.0.1:{running}/"
            if settings.token_enabled:
                address += "?" + urlencode({"t": settings.token})
            print(text["address"].format(address=address), flush=True)
            if settings.open_browser:
                open_address(address, settings.app_window)
            return 0
        if settings.backup_view is None:
            from beyin_web.backup import sweep_encrypted_copies

            sweep_encrypted_copies(settings.config_dir)
        runtime = BeyinRuntime(settings.vault, enabled=settings.beyin_enabled)
        if not runtime.available and sys.stderr is not None:
            print(text["plain_mode"], file=sys.stderr)
        companion_dir = relative_companion_dir(
            health_summary(runtime.doctor() if runtime.available else None)["companion_dir"],
            settings.vault,
        )
        source = MarkdownSource(
            settings.vault, companion_dir=companion_dir,
        )
        server = bind_server(settings, source, runtime)
    except (OSError, ValueError):
        notify(text["server_failed"])
        return 2
    running_state.write_running(cast(BeyinHTTPServer, server))
    address = f"http://127.0.0.1:{server.server_address[1]}/"
    if settings.token_enabled:
        address += "?" + urlencode({"t": settings.token})
    print(text["address"].format(address=address), flush=True)
    if settings.open_browser:
        try:
            open_address(address, settings.app_window)
        except OSError:
            notify(text["browser_failed"])
    if args.wipe_on_exit:
        serve(server, settings.idle_exit, wipe_on_exit=True)
    else:
        serve(server, settings.idle_exit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
