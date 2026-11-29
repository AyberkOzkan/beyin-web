// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
const OFFLINE_CACHE = "beyin-web-offline-v1";
const OFFLINE_ASSETS = [
  "/static/offline.html",
  "/static/css/offline.css",
  "/static/css/tokens.css",
  "/static/css/base.css",
  "/static/css/components.css",
  "/static/vendor/fonts/fonts.css",
  "/static/vendor/fonts/eb-garamond-latin-wght-normal.woff2",
  "/static/vendor/fonts/eb-garamond-latin-ext-wght-normal.woff2",
  "/static/vendor/fonts/source-serif-4-latin-wght-normal.woff2",
  "/static/vendor/fonts/source-serif-4-latin-ext-wght-normal.woff2",
  "/static/vendor/lucide-sprite.svg",
  "/static/img/hero-palace-03.svg",
  "/static/i18n/tr.json",
  "/static/i18n/en.json",
  "/static/js/offline.js",
  "/static/js/components/offline-screen.js",
  "/static/js/dom.js",
  "/static/js/i18n.js",
  "/favicon.png",
];

let refreshPending;
function refreshOffline() {
  // Install and the first page's refresh message can arrive together.
  if (refreshPending) return refreshPending;
  refreshPending = (async () => {
    try {
      const responses = await Promise.all(OFFLINE_ASSETS.map(async path => {
        const response = await fetch(path, {
          cache: "no-store", credentials: "same-origin", headers: { "X-Beyin-Web-Background": "1" },
        });
        // Drain each download before waiting for queued requests; retain the original for the cache.
        await response.clone().arrayBuffer();
        return response;
      }));
      if (responses.some(response => response.status !== 200)) return;
      const cache = await caches.open(OFFLINE_CACHE);
      await Promise.all(responses.map((response, index) => cache.put(OFFLINE_ASSETS[index], response)));
    } catch { /* Keep the last complete download when the server is unavailable. */ }
  })().finally(() => { refreshPending = null; });
  return refreshPending;
}

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    await refreshOffline();
    await self.skipWaiting();
  })());
});
self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names.filter(name => name.startsWith("beyin-web-offline-") && name !== OFFLINE_CACHE).map(name => caches.delete(name)));
    await self.clients.claim();
  })());
});
self.addEventListener("message", event => {
  if (event.data?.type === "refresh-offline") event.waitUntil(refreshOffline());
});

async function networkFirst(request, fallback) {
  try { return await fetch(request); }
  catch {
    const cache = await caches.open(OFFLINE_CACHE);
    return (await cache.match(fallback)) || Response.error();
  }
}

self.addEventListener("fetch", event => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.mode === "navigate") {
    event.respondWith(networkFirst(request, "/static/offline.html"));
  } else if (request.method === "GET" && url.origin === self.location.origin && !url.search && OFFLINE_ASSETS.includes(url.pathname)) {
    event.respondWith(networkFirst(request, url.pathname));
  }
});
