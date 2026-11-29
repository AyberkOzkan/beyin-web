# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Produce a local, script-free UI tour report without enabling Beyin or writes."""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.e2e.support import Settings, MarkdownSource, BeyinRuntime, cached_edge_driver, create_server
from tests.e2e.tour import Finding, TourResult, partition_known, run_tour


def snapshot(folder: Path) -> set[tuple[str, int, int]]:
    """Record metadata only; never follow directory symlinks or modify vault files."""
    if not folder.exists():
        return set()
    result: set[tuple[str, int, int]] = set()

    def failed(error: OSError) -> None:
        raise error

    for directory, _, files in os.walk(folder, followlinks=False, onerror=failed):
        for name in files:
            path = Path(directory) / name
            stat = path.stat()
            result.add((path.relative_to(folder).as_posix(), stat.st_size, stat.st_mtime_ns))
    return result


def output_path(value: str | None, vault: Path, state: Path) -> Path:
    default = ROOT / "design" / "screenshots" / "tour" / datetime.now().strftime("%Y%m%d-%H%M%S")
    path = Path(value).expanduser().resolve() if value else default.resolve()
    if path.is_relative_to(ROOT) and not path.is_relative_to((ROOT / "design").resolve()):
        raise ValueError("Depo içindeki --out yalnızca design/ altında olabilir.")
    if path.is_relative_to(vault) or path.is_relative_to(state):
        raise ValueError("Rapor vault veya Beyin durum klasörüne yazılamaz.")
    # An existing output can contain vault content from a previous run; do not overwrite it.
    if path.exists() and any(path.iterdir()):
        raise ValueError("--out boş bir klasör olmalı; önceki raporun üzerine yazılmaz.")
    return path


def open_browser(show: bool) -> Any:
    from selenium import webdriver
    from selenium.webdriver.edge.service import Service

    executable = cached_edge_driver()
    if executable is None:
        raise RuntimeError("Yerel Edge sürücüsü bulunamadı; ağdan indirme kapalı.")
    options = webdriver.EdgeOptions()
    if not show:
        options.add_argument("--headless=new")
    for flag in ("--window-size=1672,941", "--disable-background-networking",
                 "--disable-component-update", "--no-first-run"):
        options.add_argument(flag)
    options.set_capability("goog:loggingPrefs", {"browser": "ALL"})
    return webdriver.Edge(service=Service(executable_path=executable), options=options)


def run_mode(driver: Any, vault: Path, language: str, destination: Path, url: str | None = None) -> TourResult:
    if url:
        width, height = (1672, 941) if language == "tr" else (1280, 800)
        # The external server has one default language. Reapply this tour's browser
        # preference on navigation, including run_tour's initial storage reset.
        source = "try { localStorage.setItem('beyin-web.language', " + json.dumps(language) + "); } catch (error) {}"
        script = driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": source})
        try:
            return run_tour(driver, url.rstrip("/"), language, width, height,
                            screenshots=destination, detail_limit=3)
        finally:
            driver.execute_cdp_cmd("Page.removeScriptToEvaluateOnNewDocument", {"identifier": script["identifier"]})
            driver.get("about:blank")
    settings = Settings(vault=vault, port=0, token_enabled=False, read_only=True, language=language)
    source = MarkdownSource(vault, min_interval=0)
    # Use the same explicit disabled-runtime path as PageTestCase(beyin=False).
    runtime = BeyinRuntime(vault, enabled=False)
    server = create_server(settings, source, runtime)
    address = server.server_address
    if address[0] != "127.0.0.1":
        server.server_close()
        raise RuntimeError(f"Tur sunucusu yalnızca 127.0.0.1'e bağlanmalı: {address[0]}")
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        width, height = (1672, 941) if language == "tr" else (1280, 800)
        return run_tour(driver, f"http://127.0.0.1:{address[1]}", language, width, height,
                        screenshots=destination, detail_limit=3)
    finally:
        try:
            driver.get("about:blank")
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()


CSS = """body{font:16px/1.5 system-ui,sans-serif;max-width:1200px;margin:2rem auto;padding:0 1rem;color:#202020;background:#fafafa}
a{color:#23579a}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:.5rem;text-align:left}
.ok{background:#dff0df}.bad,.warning{background:#ffe1e1;color:#8b1111}.warning{padding:1rem;border:2px solid #ad1919}
.known{color:#737373}.shots{display:flex;gap:1rem;align-items:flex-start}.shots figure{flex:1;min-width:0;margin:0}
.shots img{width:100%;height:auto;border:1px solid #ccc}section{margin:2rem 0;border-top:1px solid #ccc}
li{overflow-wrap:anywhere;margin:.4rem 0}code{white-space:pre-wrap}small{color:#555}
@media(max-width:700px){.shots{display:block}}\n"""


def write_report(destination: Path, results: list[TourResult], warnings: list[str]) -> tuple[Path, int]:
    escape = html.escape
    all_findings = [f for result in results for f in result.findings]
    unexpected, known, unused = partition_known(all_findings)
    known_set = set(known)
    routes = list(dict.fromkeys([r for result in results for r in result.routes]
                               + [f.route for f in all_findings]))
    parts = ['<!doctype html><html lang="tr"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             '<title>Arayüz turu</title><link rel="stylesheet" href="report.css"></head><body>',
             '<h1>Arayüz turu</h1>']
    for warning in warnings:
        parts.append('<p class="warning">' + escape(warning) + '</p>')
    for item in unused:
        parts.append('<p class="warning">Kullanılmayan KNOWN: ' + escape(f"{item.check} {item.route} {item.selector}: {item.reason}") + '</p>')
    parts.append(f'<p>Toplam {len(all_findings)} bulgu; {len(unexpected)} yeni, {len(known)} bilinen. '
                 f'{len(unused)} kullanılmayan KNOWN satırı.</p>')
    parts.append('<p>Türkçe arayüz sızıntısı: #main dışında; #main içinde yalnızca [data-i18n], düğme, başlık ve etiketlerde aranır. '
                 'Kararlılık ve 30 adımlık Tab turu yalnızca tr-1672 kipinde çalışır. Bilinen bulgular soluk gösterilir.</p>')
    parts.append('<table><caption>Kip × rota — bulgu sayısı (bilinenler dahil)</caption><thead><tr><th>Rota</th>')
    parts.extend('<th>' + escape(r.mode) + f' · {r.seconds:.2f} sn</th>' for r in results)
    parts.append('</tr></thead><tbody>')
    for index, route in enumerate(routes):
        parts.append(f'<tr><th><a href="#route-{index}">{escape(route)}</a></th>')
        for result in results:
            count = sum(f.route == route for f in result.findings)
            present = route in result.routes or any(f.route == route for f in result.findings)
            parts.append(f'<td class="{"bad" if count else "ok"}">{count if present else "—"}</td>')
        parts.append('</tr>')
    parts.append('</tbody></table>')
    for index, route in enumerate(routes):
        parts.append(f'<section id="route-{index}"><h2>{escape(route)}</h2><div class="shots">')
        for result in results:
            image = result.screenshots.get(route)
            if image is not None:
                relative = image.relative_to(destination).as_posix()
                parts.append(f'<figure><a href="{escape(relative, quote=True)}"><img src="{escape(relative, quote=True)}" '
                             f'alt="{escape(result.mode, quote=True)} ekran görüntüsü" loading="lazy"></a><figcaption>{escape(result.mode)}</figcaption></figure>')
        parts.append('</div><ul>')
        selected = [f for f in all_findings if f.route == route]
        if not selected:
            parts.append('<li>Bulgu yok.</li>')
        for item in selected:
            style = ' class="known"' if item in known_set else ''
            text = f"{item.mode} · {item.check} · {item.selector} · {item.detail}"
            if item in known_set:
                from tests.e2e.tour import KNOWN, known_match
                text += ' · Bilinen: ' + '; '.join(k.reason for k in KNOWN if known_match(item, k))
            parts.append(f'<li{style}><code>{escape(text)}</code></li>')
        parts.append('</ul></section>')
    parts.append('</body></html>')
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "report.css").write_text(CSS, encoding="utf-8")
    report = destination / "index.html"
    report.write_text('\n'.join(parts), encoding="utf-8")
    return report, len(unexpected) + len(warnings) + len(unused)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Gerçek vault için salt okunur arayüz turu ve yerel HTML raporu.")
    parser.add_argument("--vault", required=True, type=Path)
    parser.add_argument("--url", help="Use an existing token-free server; vault is used only for metadata comparison")
    parser.add_argument("--out")
    parser.add_argument("--lang", default="tr,en", help="tr,en veya tek dil")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args(argv)
    vault = args.vault.expanduser().resolve()
    state = (Path.home() / ".local" / "state" / "beyin-v3").resolve()
    languages = list(dict.fromkeys(s.strip() for s in args.lang.split(',')))
    try:
        if not vault.is_dir():
            raise ValueError("--vault var olan bir klasör olmalı.")
        if not languages or any(s not in ("tr", "en") for s in languages):
            raise ValueError("--lang yalnızca tr ve en içerebilir.")
        destination = output_path(args.out, vault, state)
        before = {vault: snapshot(vault)} if args.url else {vault: snapshot(vault), state: snapshot(state)}
    except (ValueError, OSError) as error:
        print(f"Tur başlatılamadı: {error}", file=sys.stderr)
        return 1
    try:
        driver = open_browser(args.show)
    except Exception as error:
        print(f"Tarayıcı açılamadı: {error}", file=sys.stderr)
        return 3
    results: list[TourResult] = []
    warnings: list[str] = []
    try:
        for language in languages:
            try:
                results.append(run_mode(driver, vault, language, destination, args.url))
            except Exception as error:
                warnings.append(f"{language} turu tamamlanamadı: {error}")
    finally:
        try:
            driver.quit()
        except Exception as error:
            warnings.append(f"Tarayıcı kapatılamadı: {error}")
        for folder, original in before.items():
            try:
                after = snapshot(folder)
                if after != original:
                    removed, added = sorted(original-after), sorted(after-original)
                    warnings.insert(0, f"UYARI: Dosyalar değişti: {folder}. Önceki/silinen: {removed[:20]}; yeni/değişen: {added[:20]}. "
                                    f"Toplam fark: {len(removed)} önceki, {len(added)} sonraki kayıt.")
            except OSError as error:
                warnings.insert(0, f"UYARI: Son dosya karşılaştırması yapılamadı: {folder}: {error}")
    report, failures = write_report(destination, results, warnings)
    print(f"Rapor: {report}")
    print(f"Toplam bulgu: {sum(len(r.findings) for r in results)}; yeni bulgu/uyarı: {failures}")
    for result in results:
        print(f"{result.mode}: {result.seconds:.2f} sn")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
