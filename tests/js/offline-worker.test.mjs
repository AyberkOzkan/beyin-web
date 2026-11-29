// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const root = new URL("../../beyin_web/static/", import.meta.url);
const source = readFileSync(new URL("sw.js", root), "utf8");
function worker(fetch) {
  const listeners = {}, entries = new Map(), writes = [], requests = [], deleted = [];
  let claimed = false, skipped = false;
  const cache = {
    match: async key => entries.get(key)?.clone(),
    put: async (key, response) => { writes.push(key); entries.set(key, response); },
  };
  const context = vm.createContext({
    URL, Response,
    fetch: (...args) => { requests.push(args); return fetch(...args); },
    caches: {
      open: async () => cache,
      keys: async () => ["beyin-web-offline-v0", "beyin-web-offline-v1", "other-cache"],
      delete: async name => { deleted.push(name); return true; },
    },
    self: {
      location: { origin: "http://127.0.0.1:7373" },
      addEventListener: (type, listener) => { listeners[type] = listener; },
      skipWaiting: async () => { skipped = true; },
      clients: { claim: async () => { claimed = true; } },
    },
  });
  vm.runInContext(source, context);
  return {
    entries, writes, requests, deleted,
    assets: Array.from(vm.runInContext("OFFLINE_ASSETS", context)),
    get claimed() { return claimed; }, get skipped() { return skipped; },
    async lifecycle(type, data) {
      let work;
      listeners[type]({ data, waitUntil: promise => { work = promise; } });
      await work;
    },
    response(path, mode = "cors", method = "GET") {
      let result;
      listeners.fetch({ request: { url: "http://127.0.0.1:7373" + path, mode, method }, respondWith: promise => { result = promise; } });
      return result;
    },
  };
}

test("worker falls back only on rejected navigation or exact static asset requests", async () => {
  const offline = worker(async () => { throw new TypeError("offline"); });
  offline.entries.set("/static/offline.html", new Response("offline document"));
  offline.entries.set("/favicon.png", new Response("icon"));
  assert.equal(await (await offline.response("/#/goals", "navigate")).text(), "offline document");
  assert.equal(await (await offline.response("/favicon.png")).text(), "icon");
  assert.equal(offline.response("/api/v1/pulse"), undefined);
  assert.equal(offline.response("/favicon.png?x"), undefined);
  assert.equal(offline.response("/static/index.html"), undefined);
  assert.equal(offline.response("/favicon.png", "cors", "POST"), undefined);
  assert.deepEqual(offline.writes, []);
  const online = worker(async () => new Response("session expired", { status: 401 }));
  online.entries.set("/static/offline.html", new Response("stale"));
  assert.equal((await online.response("/", "navigate")).status, 401);
  assert.equal((await online.response("/favicon.png")).status, 401);
  assert.deepEqual(online.writes, []);
});

test("worker installs only complete 200 downloads, preserving the previous cache on 404 or rejection", async () => {
  for (const failure of ["404", "network"]) {
    const app = worker(async path => {
      if (path === "/static/css/base.css") {
        if (failure === "network") throw new TypeError("offline");
        return new Response("missing", { status: 404 });
      }
      return new Response("new");
    });
    app.entries.set("/static/offline.html", new Response("previous"));
    await app.lifecycle("install");
    assert.deepEqual(app.writes, []);
    assert.equal(await app.entries.get("/static/offline.html").text(), "previous");
    assert.equal(app.skipped, true);
  }
  const app = worker(async () => new Response("asset"));
  await app.lifecycle("install");
  assert.deepEqual(app.writes, app.assets);
  for (const [, options] of app.requests) {
    assert.equal(options.cache, "no-store");
    assert.equal(options.credentials, "same-origin");
    assert.equal(options.headers["X-Beyin-Web-Background"], "1");
  }
  await app.lifecycle("activate");
  assert.deepEqual(app.deleted, ["beyin-web-offline-v0"]);
  assert.equal(app.claimed, true);
  await app.lifecycle("message", { type: "unrelated" });
  assert.equal(app.writes.length, app.assets.length);
  await app.lifecycle("message", { type: "refresh-offline" });
  assert.equal(app.writes.length, app.assets.length * 2);
});

test("offline entry points and every transitive module import are included in the worker assets", () => {
  const app = worker(async () => new Response("asset"));
  const visited = new Set();
  function visit(url) {
    if (visited.has(url.href)) return;
    visited.add(url.href);
    const path = "/static/" + url.href.slice(root.href.length);
    assert.ok(app.assets.includes(path), path);
    const text = readFileSync(url, "utf8");
    for (const match of text.matchAll(/^import\s+(?:[^;]*?\s+from\s+)?["']([^"']+)["'];/gm)) visit(new URL(match[1], url));
  }
  visit(new URL("js/offline.js", root));
  visit(new URL("js/components/offline-screen.js", root));
  assert.equal(visited.size, 4);
  assert.ok(!app.assets.some(path => path.startsWith("/api/")));
});

test("worker drains response bodies before waiting for downloads queued behind them", { timeout: 2000 }, async () => {
  let connection = Promise.resolve();
  const app = worker(() => {
    const previous = connection;
    let release;
    connection = new Promise(resolve => { release = resolve; });
    return previous.then(() => {
      const response = new Response("asset");
      const clone = response.clone.bind(response);
      response.clone = () => {
        const copy = clone();
        const arrayBuffer = copy.arrayBuffer.bind(copy);
        copy.arrayBuffer = async () => {
          const body = await arrayBuffer();
          release();
          return body;
        };
        return copy;
      };
      return response;
    });
  });
  await app.lifecycle("install");
  assert.equal(app.skipped, true);
  assert.deepEqual(app.writes, app.assets);
  for (const path of app.assets) assert.equal(await app.entries.get(path).text(), "asset");
});
