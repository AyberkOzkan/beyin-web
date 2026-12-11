// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
const cache = new Map();
const KEY_STORAGE = "beyin-web-key";
let apiKey = readStoredKey();

function readStoredKey() {
  try { return localStorage.getItem(KEY_STORAGE); }
  catch { return null; }
}

export function consumeKey() {
  const match = /^#bw-key=([A-Za-z0-9_-]{20,256})$/.exec(location.hash);
  if (!match) return;
  apiKey = match[1];
  try { localStorage.setItem(KEY_STORAGE, apiKey); }
  catch { /* The key still works for this page when storage is unavailable. */ }
  history.replaceState(null, "", location.pathname + location.search + "#/");
}

// A request sent this long after the last mouse, touch or key event is the page refreshing itself (the
// pulse, a reload after a vault change); the header tells the server not to count it as use, so an
// unattended tab does not keep --idle-exit from closing the server.
const INPUT_WINDOW = 10000;
let lastInput = Date.now();
for (const type of ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "scroll"]) {
  globalThis.document?.addEventListener(type, () => { lastInput = Date.now(); }, { capture: true, passive: true });
}

export function requestHeaders(headers) {
  if (apiKey) headers = { ...headers, "X-Beyin-Web-Key": apiKey };
  return Date.now() - lastInput > INPUT_WINDOW ? { ...headers, "X-Beyin-Web-Background": "1" } : headers;
}

export class ApiError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "ApiError";
    this.code = code;
  }
}

export async function get(path, params = {}) {
  if (!path.startsWith("/") || path.startsWith("//")) throw new ApiError("bad_request", "bad_request");
  const url = new URL(path, globalThis.location?.origin || "http://127.0.0.1");
  if (globalThis.location && url.origin !== location.origin) throw new ApiError("bad_request", "bad_request");
  for (const [name, value] of Object.entries(params)) {
    if (value != null) url.searchParams.set(name, String(value));
  }
  url.searchParams.sort();
  const key = url.href;
  const previous = cache.get(key);
  let response;
  try {
    response = await fetch(url, {
      credentials: "same-origin", cache: "no-store",
      headers: requestHeaders(previous?.etag ? { "If-None-Match": previous.etag } : {}),
    });
  } catch {
    if (globalThis.document) document.dispatchEvent(new CustomEvent("beyin:network-error"));
    throw new ApiError("network_error", "network_error");
  }
  if (response.status === 304 && previous) return previous.data;
  const data = await parse(response);
  // Keep long search sessions from retaining an unbounded number of responses.
  if (cache.size >= 128) cache.delete(cache.keys().next().value);
  cache.set(key, { etag: response.headers.get("ETag"), data });
  return data;
}

export async function parse(response) {
  if (response.status === 204 && response.ok) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && globalThis.document) {
      cache.clear();
      document.dispatchEvent(new CustomEvent("beyin:unauthorized"));
    }
    const error = new ApiError(data?.error?.code || "http_error", data?.error?.message || "http_error");
    error.details = data?.error;
    throw error;
  }
  if (data == null) throw new ApiError("invalid_response", "invalid_response");
  return data;
}

// The custom header and the JSON type mark a request as written by this page; the server refuses a write without them.
export async function post(path, body = {}) {
  if (!path.startsWith("/") || path.startsWith("//")) throw new ApiError("bad_request", "bad_request");
  let response;
  try {
    response = await fetch(path, {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: requestHeaders({ "Content-Type": "application/json", "X-Beyin-Web": "1" }), body: JSON.stringify(body),
    });
  } catch {
    if (globalThis.document) document.dispatchEvent(new CustomEvent("beyin:network-error"));
    throw new ApiError("network_error", "network_error");
  }
  return parse(response);
}

export function startPulse({ onPulse = () => {}, onError = () => {}, now = () => new Date() } = {}) {
  const page = globalThis.window;
  let stopped = false;
  let timer;
  let generation;
  let localDay;
  let localPeriod;
  let pending = false;

  async function poll() {
    if (stopped || document.hidden || pending) return;
    pending = true;
    try {
      const data = await get("/api/v1/pulse");
      if (stopped || document.hidden) return;
      const changed = onPulse(data);
      // A new local day or greeting period refreshes the page too (the home greeting and "today" move).
      const date = now();
      const day = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
      const hour = date.getHours();
      const period = hour < 12 ? "morning" : hour < 18 ? "day" : "evening";
      if (!changed && generation !== undefined && (generation !== data.generation || localDay !== day || localPeriod !== period)) {
        document.dispatchEvent(new CustomEvent("beyin:changed", { detail: data }));
      }
      generation = data.generation;
      localDay = day;
      localPeriod = period;
    } catch (error) {
      if (!stopped && !document.hidden) onError(error);
      if (error.code === "unauthorized") stop();
    } finally {
      pending = false;
      if (!stopped && !document.hidden) timer = setTimeout(poll, 5000);
    }
  }

  function visibilityChanged() {
    clearTimeout(timer);
    if (!document.hidden) void poll();
  }

  async function closing() {
    try {
      await fetch("/api/v1/closing", {
        method: "POST", keepalive: true, credentials: "same-origin",
        headers: requestHeaders({ "Content-Type": "application/json", "X-Beyin-Web": "1" }),
        body: "{}",
      });
    } catch { /* The page is going away; there is nothing to recover here. */ }
  }

  function stop() {
    stopped = true;
    clearTimeout(timer);
    document.removeEventListener("visibilitychange", visibilityChanged);
    page?.removeEventListener("pagehide", closing);
  }

  document.addEventListener("visibilitychange", visibilityChanged);
  void poll();
  page?.addEventListener("pagehide", closing);
  return stop;
}
