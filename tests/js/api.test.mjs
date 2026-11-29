// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { get, ApiError, startPulse } from "../../beyin_web/static/js/api.js";

let keyModule = 0;

async function withKeyEnvironment(run, { hash = "#/", storedKey = null, blockedStorage = false } = {}) {
  const originals = Object.fromEntries(["location", "history", "localStorage", "fetch", "document"].map(name => [name, globalThis[name]]));
  const stored = new Map(storedKey == null ? [] : [["beyin-web-key", storedKey]]);
  const replacements = [];
  const requests = [];
  globalThis.location = { origin: "http://127.0.0.1:7373", pathname: "/", search: "?view=home", hash };
  globalThis.history = { replaceState: (...args) => { replacements.push(args); } };
  globalThis.localStorage = {
    getItem(name) { if (blockedStorage) throw new Error("storage blocked"); return stored.get(name) ?? null; },
    setItem(name, value) { if (blockedStorage) throw new Error("storage blocked"); stored.set(name, value); },
  };
  globalThis.document = new EventTarget();
  globalThis.fetch = async (url, options) => { requests.push({ url, options }); return new Response("{}"); };
  try {
    const api = await import(`../../beyin_web/static/js/api.js?key-test=${++keyModule}`);
    await run({ api, stored, replacements, requests });
  } finally {
    for (const [name, value] of Object.entries(originals)) {
      if (value === undefined) delete globalThis[name];
      else globalThis[name] = value;
    }
  }
}

test("consumeKey stores the fragment key, removes it from the URL and sends it on GET and POST", async () => {
  const key = "new_api_key_0123456789-ABC";
  await withKeyEnvironment(async ({ api, stored, replacements, requests }) => {
    api.consumeKey();
    assert.equal(stored.get("beyin-web-key"), key);
    assert.deepEqual(replacements, [[null, "", "/?view=home#/"]]);
    await api.get("/api/v1/pulse");
    await api.post("/api/v1/goals", { title: "Goal" });
    assert.deepEqual(requests.map(request => request.options.headers["X-Beyin-Web-Key"]), [key, key]);
    assert.equal(requests[1].options.headers["X-Beyin-Web"], "1");
  }, { hash: `#bw-key=${key}`, storedKey: "previous_api_key_0123456789" });
});

test("consumeKey leaves invalid fragments and stored keys unchanged", async () => {
  const key = "stored_api_key_0123456789";
  for (const hash of ["#bw-key=kisa", "#/projeler", `#bw-key=${"a".repeat(257)}`, "#bw-key=invalid.key.0123456789"]) {
    await withKeyEnvironment(async ({ api, stored, replacements, requests }) => {
      api.consumeKey();
      assert.deepEqual(replacements, [], hash);
      assert.equal(location.hash, hash);
      assert.equal(stored.get("beyin-web-key"), key);
      await api.get("/api/v1/pulse");
      assert.equal(requests[0].options.headers["X-Beyin-Web-Key"], key);
    }, { hash, storedKey: key });
  }
});

test("pagehide sends a keepalive control write only while pulse is started", async () => {
  const key = "closing_api_key_0123456789";
  await withKeyEnvironment(async ({ api, requests }) => {
    const originalWindow = globalThis.window;
    globalThis.window = new EventTarget();
    document.hidden = true;
    let stop;
    try {
      window.dispatchEvent(new Event("pagehide"));
      assert.equal(requests.length, 0, "the login page does not notify closing");
      await api.post("/api/v1/example", {});
      const postHeaders = requests[0].options.headers;
      requests.length = 0;
      stop = api.startPulse();
      window.dispatchEvent(new Event("pagehide"));
      assert.equal(requests.length, 1);
      assert.equal(requests[0].url, "/api/v1/closing");
      assert.equal(requests[0].options.method, "POST");
      assert.equal(requests[0].options.keepalive, true);
      assert.equal(requests[0].options.credentials, "same-origin");
      assert.equal(requests[0].options.body, "{}");
      assert.deepEqual(requests[0].options.headers, postHeaders);
      assert.equal(postHeaders["Content-Type"], "application/json");
      assert.equal(postHeaders["X-Beyin-Web"], "1");
      assert.equal(postHeaders["X-Beyin-Web-Key"], key);
      stop();
      window.dispatchEvent(new Event("pagehide"));
      assert.equal(requests.length, 1, "stopping pulse removes the closing listener");
    } finally {
      stop?.();
      if (originalWindow === undefined) delete globalThis.window;
      else globalThis.window = originalWindow;
    }
  }, { storedKey: key });
});

test("pagehide swallows synchronous and asynchronous fetch failures", async () => {
  await withKeyEnvironment(async ({ api }) => {
    const originalWindow = globalThis.window;
    globalThis.window = new EventTarget();
    document.hidden = true;
    const stop = api.startPulse();
    try {
      for (const fetch of [() => { throw new TypeError("closed"); }, () => Promise.reject(new TypeError("closed"))]) {
        globalThis.fetch = fetch;
        window.dispatchEvent(new Event("pagehide"));
        await new Promise(resolve => setImmediate(resolve));
      }
    } finally {
      stop();
      if (originalWindow === undefined) delete globalThis.window;
      else globalThis.window = originalWindow;
    }
  });
});

test("consumeKey works in memory when localStorage cannot be read or written", async () => {
  const key = "memory_api_key_0123456789";
  await withKeyEnvironment(async ({ api, replacements, requests }) => {
    await api.get("/api/v1/pulse");
    assert.equal(requests[0].options.headers["X-Beyin-Web-Key"], undefined);
    api.consumeKey();
    assert.deepEqual(replacements, [[null, "", "/?view=home#/"]]);
    await api.get("/api/v1/pulse");
    assert.equal(requests[1].options.headers["X-Beyin-Web-Key"], key);
  }, { hash: `#bw-key=${key}`, blockedStorage: true });
});

test("a 401 emits unauthorized while retaining the key for the next request", async () => {
  const key = "stored_api_key_0123456789";
  await withKeyEnvironment(async ({ api, stored }) => {
    let unauthorized = 0;
    document.addEventListener("beyin:unauthorized", () => unauthorized++);
    const headers = [];
    globalThis.fetch = async (url, options) => {
      headers.push(options.headers);
      return headers.length === 1
        ? new Response('{"error":{"code":"unauthorized","message":"unauthorized"}}', { status: 401 })
        : new Response("{}");
    };
    await assert.rejects(api.get("/api/v1/pulse"), { code: "unauthorized" });
    assert.equal(unauthorized, 1);
    await api.get("/api/v1/pulse");
    assert.deepEqual(headers.map(header => header["X-Beyin-Web-Key"]), [key, key]);
    assert.equal(stored.get("beyin-web-key"), key);
  }, { storedKey: key });
});

test("API reuses ETags and cached JSON on 304", async () => {
  const original = globalThis.fetch;
  const requests = [];
  globalThis.fetch = async (url, options) => {
    requests.push({ url: String(url), options });
    return requests.length === 1 ? new Response('{"generation":1}', { headers: { ETag: '"1"' } }) : new Response(null, { status: 304 });
  };
  try {
    const first = await get("/api/v1/test-cache", { b: 2, a: "ışık" });
    assert.equal(await get("/api/v1/test-cache", { a: "ışık", b: 2 }), first);
    assert.equal(requests[1].options.headers["If-None-Match"], '"1"');
    assert.equal(requests[0].options.credentials, "same-origin");
  } finally { globalThis.fetch = original; }
});

test("API converts server and connection errors and rejects external requests", async () => {
  const original = globalThis.fetch;
  try {
    globalThis.fetch = async () => new Response('{"error":{"code":"not_found","message":"missing"}}', { status: 404 });
    await assert.rejects(get("/api/v1/test-error"), error => error instanceof ApiError && error.code === "not_found" && error.message === "missing");
    globalThis.fetch = async () => { throw new TypeError("offline"); };
    await assert.rejects(get("/api/v1/test-network"), { code: "network_error" });
    await assert.rejects(get("https://example.org"), { code: "bad_request" });
    await assert.rejects(get("//example.org"), { code: "bad_request" });
  } finally { globalThis.fetch = original; }
});

test("GET and POST announce network failures before rejecting, without announcing HTTP errors", async () => {
  await withKeyEnvironment(async ({ api }) => {
    const failures = [];
    document.addEventListener("beyin:network-error", () => failures.push("network"));
    globalThis.fetch = async () => { throw new TypeError("offline"); };
    for (const request of [() => api.get("/api/v1/network-event"), () => api.post("/api/v1/network-event")]) {
      const before = failures.length;
      await assert.rejects(request(), error => error.code === "network_error" && failures.length === before + 1);
    }
    globalThis.fetch = async () => new Response('{"error":{"code":"not_found"}}', { status: 404 });
    await assert.rejects(api.get("/api/v1/http-event"), { code: "not_found" });
    assert.equal(failures.length, 2);
  });
});

test("requests long after the last input are marked as background, so they do not keep the server up", async () => {
  const originals = { fetch: globalThis.fetch, document: globalThis.document, now: Date.now };
  let now = 1000;
  Date.now = () => now;
  const document = new EventTarget();
  globalThis.document = document;
  const headers = [];
  globalThis.fetch = async (url, options) => { headers.push(options.headers); return new Response("{}"); };
  try {
    // A fresh copy of the module, so its input listeners land on this document.
    const api = await import("../../beyin_web/static/js/api.js?input");
    const background = () => headers.at(-1)["X-Beyin-Web-Background"];
    await api.get("/api/v1/opened");
    assert.equal(background(), undefined);
    now += 10001;
    await api.get("/api/v1/pulse");
    assert.equal(background(), "1");
    await api.post("/api/v1/goals", {});
    assert.equal(background(), "1");
    assert.equal(headers.at(-1)["X-Beyin-Web"], "1");
    for (const type of ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "scroll"]) {
      now += 20000;
      document.dispatchEvent(new Event(type));
      now += 10000;
      await api.get("/api/v1/pulse", { t: type });
      assert.equal(background(), undefined, type);
    }
  } finally {
    Date.now = originals.now;
    globalThis.fetch = originals.fetch;
    if (originals.document === undefined) delete globalThis.document;
    else globalThis.document = originals.document;
  }
});

test("pulse suspends when hidden, resumes, emits changes and stops after unauthorized", async () => {
  const originals = { fetch: globalThis.fetch, document: globalThis.document, setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout };
  const document = new EventTarget();
  document.hidden = false;
  globalThis.document = document;
  let timer;
  let calls = 0;
  let changes = 0;
  let unauthorized = 0;
  document.addEventListener("beyin:changed", () => changes++);
  document.addEventListener("beyin:unauthorized", () => unauthorized++);
  globalThis.setTimeout = (callback, delay) => { assert.equal(delay, 5000); timer = callback; return 1; };
  globalThis.clearTimeout = () => { timer = null; };
  globalThis.fetch = async () => {
    calls++;
    if (calls === 3) return new Response('{"error":{"code":"unauthorized","message":"unauthorized"}}', { status: 401 });
    return new Response(JSON.stringify({ generation: calls }));
  };
  const settled = () => new Promise(resolve => setImmediate(resolve));
  const stop = startPulse();
  try {
    await settled();
    assert.equal(calls, 1);
    assert.equal(changes, 0);
    document.hidden = true;
    document.dispatchEvent(new Event("visibilitychange"));
    assert.equal(timer, null);
    document.hidden = false;
    document.dispatchEvent(new Event("visibilitychange"));
    await settled();
    assert.equal(changes, 1);
    await timer();
    assert.equal(unauthorized, 1);
    document.dispatchEvent(new Event("visibilitychange"));
    await settled();
    assert.equal(calls, 3);
  } finally {
    stop();
    for (const [key, value] of Object.entries(originals)) {
      if (value === undefined) delete globalThis[key];
      else globalThis[key] = value;
    }
  }
});
