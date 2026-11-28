// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
const routes = [
  [/^\/$/, "home", []],
  [/^\/projeler$/, "projects", []],
  [/^\/projeler\/([^/]+)$/, "projects", ["name"]],
  [/^\/bilgi$/, "knowledge", []],
  [/^\/bilgi\/([^/]+)$/, "knowledge", ["rid"]],
  [/^\/not\/([^/]+)$/, "record", ["rid"]],
  [/^\/gunlukler$/, "journal", []],
  [/^\/gunlukler\/(\d{4}-\d{2}-\d{2})$/, "journal", ["date"]],
  [/^\/grafik$/, "graph", []],
  [/^\/arama$/, "search", []],
  [/^\/hafiza$/, "memory", []],
  [/^\/raporlar$/, "reports", []],
  [/^\/hedefler$/, "goals", []],
  [/^\/projects$/, "projects", []],
  [/^\/projects\/([^/]+)$/, "projects", ["name"]],
  [/^\/knowledge$/, "knowledge", []],
  [/^\/knowledge\/([^/]+)$/, "knowledge", ["rid"]],
  [/^\/note\/([^/]+)$/, "record", ["rid"]],
  [/^\/journal$/, "journal", []],
  [/^\/journal\/(\d{4}-\d{2}-\d{2})$/, "journal", ["date"]],
  [/^\/graph$/, "graph", []],
  [/^\/search$/, "search", []],
  [/^\/memory$/, "memory", []],
  [/^\/reports$/, "reports", []],
  [/^\/goals$/, "goals", []],
  [/^\/_vitrin$/, "showcase", []],
];

const quietUrls = [];

export function replaceQuietly(hash, target = location) {
  if (target.hash === hash) return;
  quietUrls.push(new URL(hash, target.href).href);
  if (quietUrls.length > 20) quietUrls.shift();
  target.replace(hash);
}

export function consumeQuiet(url) {
  const index = quietUrls.indexOf(url);
  if (index < 0) return false;
  quietUrls.splice(index, 1);
  return true;
}

export function parseRoute(hash = "#/") {
  const source = hash.replace(/^#/, "") || "/";
  const separator = source.indexOf("?");
  const path = separator < 0 ? source : source.slice(0, separator);
  const query = new URLSearchParams(separator < 0 ? "" : source.slice(separator + 1));
  for (const [pattern, page, names] of routes) {
    const match = path.match(pattern);
    if (!match) continue;
    try {
      const params = Object.fromEntries(query);
      names.forEach((name, index) => { params[name] = decodeURIComponent(match[index + 1]); });
      return { page, params };
    } catch {
      break;
    }
  }
  return { page: "notFound", params: {} };
}
