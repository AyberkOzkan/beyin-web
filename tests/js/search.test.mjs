// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { readSearchState, searchHash, searchApiParams, showPhraseHint, highlightParts, debounce,
  requestGate, commitSearchHistory, searchKinds } from "../../beyin_web/static/js/pages/search-model.js";
import { render, destroy, handlesChanges } from "../../beyin_web/static/js/pages/search.js";
import { setMessages } from "../../beyin_web/static/js/i18n.js";

const messages = JSON.parse(readFileSync(new URL("../../beyin_web/static/i18n/tr.json", import.meta.url), "utf8"));
setMessages(messages);

class TestNode extends EventTarget {
  constructor(tag = "#text", text = "") {
    super();
    this.tagName = tag === "#text" ? tag : tag.toUpperCase();
    this.children = [];
    this.attributes = new Map();
    this.parentElement = null;
    this._text = text;
    this.classList = {
      add: (...names) => this.setAttribute("class", [...new Set([...this.className.split(/\s+/).filter(Boolean), ...names])].join(" ")),
      contains: name => this.className.split(/\s+/).includes(name),
      toggle: name => {
        const names = this.className.split(/\s+/).filter(Boolean);
        const index = names.indexOf(name);
        if (index < 0) names.push(name); else names.splice(index, 1);
        this.setAttribute("class", names.join(" "));
        return index < 0;
      },
    };
  }
  get className() { return this.getAttribute("class") || ""; }
  get id() { return this.getAttribute("id") || ""; }
  set id(value) { this.setAttribute("id", value); }
  get type() { return this.getAttribute("type") || ""; }
  get disabled() { return this.hasAttribute("disabled"); }
  set disabled(value) { if (value) this.setAttribute("disabled", ""); else this.attributes.delete("disabled"); }
  get hidden() { return this.hasAttribute("hidden"); }
  set hidden(value) { if (value) this.setAttribute("hidden", ""); else this.attributes.delete("hidden"); }
  get value() { return this._value || ""; }
  set value(value) { this._value = String(value); }
  get textContent() {
    return this.tagName === "#text" ? this._text : this.children.map(child => child.textContent).join("");
  }
  set textContent(value) {
    this.replaceChildren();
    this._text = String(value);
    if (this.tagName !== "#text" && this._text) this.append(new TestNode("#text", this._text));
  }
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
    if (name === "value") this.value = value;
  }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  hasAttribute(name) { return this.attributes.has(name); }
  append(...nodes) {
    for (const node of nodes) {
      node.parentElement = this;
      this.children.push(node);
    }
  }
  replaceChildren(...nodes) {
    for (const child of this.children) child.parentElement = null;
    this.children = [];
    this.append(...nodes);
  }
  contains(node) { return node === this || this.children.some(child => child.contains(node)); }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
  querySelectorAll(selector) {
    return this.children.flatMap(child => [
      ...(child.tagName.toLowerCase() === selector.toLowerCase() ? [child] : []),
      ...child.querySelectorAll(selector),
    ]);
  }
  closest() { return null; }
  focus() { document.activeElement = this; }
  click() { this.dispatchEvent(new Event("click")); }
}

const descendants = root => [root, ...root.children.flatMap(descendants)];
const byClass = (root, name) => descendants(root).find(node => node.classList.contains(name));
const allByClass = (root, name) => descendants(root).filter(node => node.classList.contains(name));
const jsonResponse = (data, status = 200) => new Response(JSON.stringify(data), {
  status, headers: { "Content-Type": "application/json" },
});

async function withSearchDom(run) {
  const names = ["Node", "document", "fetch", "location", "history"];
  const originals = names.map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]);
  const document = Object.assign(new EventTarget(), {
    createElement: tag => new TestNode(tag),
    createElementNS: (_, tag) => new TestNode(tag),
    createTextNode: text => new TestNode("#text", text),
    activeElement: null,
    body: new TestNode("body"),
    documentElement: new TestNode("html"),
  });
  const location = {
    origin: "http://search.test", pathname: "/", search: "", hash: "#/arama",
    get href() { return `${this.origin}/${this.hash}`; },
    replace(hash) { this.hash = hash; },
  };
  globalThis.Node = TestNode;
  globalThis.document = document;
  globalThis.location = location;
  globalThis.history = {
    state: { retained: true },
    replaceState() {},
    pushState() {},
  };
  try {
    await run(new TestNode("main"));
  } finally {
    destroy();
    for (const [name, descriptor] of originals) {
      if (descriptor) Object.defineProperty(globalThis, name, descriptor);
      else delete globalThis[name];
    }
  }
}

async function settleRender() {
  for (let turn = 0; turn < 4; turn++) await new Promise(resolve => setImmediate(resolve));
}

test("search module exposes the page contract", () => {
  assert.equal(typeof render, "function");
  assert.equal(typeof destroy, "function");
  assert.equal(handlesChanges, true);
});

test("search addresses round trip and omit defaults and unknown modes and kinds", () => {
  const defaults = { q: "", kip: "notlar", tur: "", proje: "" };
  assert.deepEqual(readSearchState("#/arama"), defaults);
  assert.equal(searchHash(defaults), "#/arama");
  assert.equal(searchHash({ q: "  ", kip: "notlar", tur: "unknown" }), "#/arama");
  assert.deepEqual(readSearchState("#/arama?q=Atlas&kip=unknown&tur=unknown&other=ignored"), { ...defaults, q: "Atlas" });
  for (const kip of ["notlar", "beyin"]) {
    for (const tur of ["", ...searchKinds]) {
      const state = { q: "Çalışma & soru? # + 🧠", kip, tur, proje: "çınar / atlas" };
      assert.deepEqual(readSearchState(searchHash(state)), state);
      if (kip === "notlar") assert.doesNotMatch(searchHash(state), /kip=/);
      if (!tur) assert.doesNotMatch(searchHash(state), /tur=/);
    }
  }
  assert.equal(searchHash({ q: " Atlas ", page: "search" }), "#/arama?q=Atlas");
});

test("search state translates only the agreed API parameters", () => {
  assert.deepEqual(searchApiParams({ q: "Atlas" }), { q: "Atlas", mode: "local" });
  assert.deepEqual(searchApiParams({ q: "  soru  ", kip: "beyin", tur: "knowledge", proje: "atlas" }),
    { q: "soru", mode: "beyin", kind: "knowledge", project: "atlas" });
  assert.deepEqual(searchApiParams({ kip: "unknown", tur: "fact", proje: "", other: "ignored" }), { q: "", mode: "local" });
});

test("quoted queries pass through addresses and both API modes unchanged", () => {
  for (const q of ['"son oturum" beyin', '“son oturum”', '"son oturum', '""']) {
    for (const kip of ["notlar", "beyin"]) {
      const state = readSearchState(searchHash({ q, kip }));
      assert.equal(state.q, q);
      assert.deepEqual(searchApiParams(state), { q, mode: kip === "beyin" ? "beyin" : "local" });
    }
  }
});

test("phrase hint appears only in local search, including defaults and mode fallback", () => {
  assert.equal(showPhraseHint(), true);
  assert.equal(showPhraseHint({ kip: "notlar" }), true);
  assert.equal(showPhraseHint({ kip: "unknown" }), true);
  assert.equal(showPhraseHint("#/arama?q=%22son+oturum%22"), true);
  assert.equal(showPhraseHint({ kip: "beyin" }), false);
  assert.equal(showPhraseHint("#/arama?kip=beyin"), false);
});

test("highlight parts merge overlapping and adjacent ranges, clamp bounds and preserve text", () => {
  assert.deepEqual(highlightParts("abcdefghij", [[4, 7], [1, 4], [2, 5], [8, 99], [-5, -1], [9, 8], [1, 1], [30, 40]]), [
    { text: "a", marked: false }, { text: "bcdefg", marked: true },
    { text: "h", marked: false }, { text: "ij", marked: true },
  ]);
  assert.deepEqual(highlightParts("abc", [[-2, 1], [1, 99]]), [{ text: "abc", marked: true }]);
  assert.deepEqual(highlightParts("<script>&çalışma", [[9, 16], null, [NaN, 3], [1.5, 3], ["0", 2]]), [
    { text: "<script>&", marked: false }, { text: "çalışma", marked: true },
  ]);
  assert.deepEqual(highlightParts("🧠 çalışma", [[2, 9]]), [{ text: "🧠 ", marked: false }, { text: "çalışma", marked: true }]);
  assert.deepEqual(highlightParts("abc"), [{ text: "abc", marked: false }]);
  assert.deepEqual(highlightParts("", [[0, 5]]), []);
  const golden = JSON.parse(readFileSync(new URL("../fixtures/golden/search.json", import.meta.url), "utf8"));
  for (const record of golden.results) {
    const parts = highlightParts(record.snippet, record.highlights);
    assert.equal(parts.map(part => part.text).join(""), record.snippet);
    assert.ok(parts.some(part => part.marked && part.text.toLocaleLowerCase("tr-TR") === "atlas"));
  }
});

test("debounce waits 250 ms after the last edit and supports immediate flush and cleanup", context => {
  context.mock.timers.enable({ apis: ["setTimeout"] });
  const values = [];
  const delayed = debounce(value => values.push(value));
  delayed("A");
  context.mock.timers.tick(200);
  delayed("Atlas");
  context.mock.timers.tick(249);
  assert.deepEqual(values, []);
  context.mock.timers.tick(1);
  assert.deepEqual(values, ["Atlas"]);
  delayed("next");
  delayed.flush();
  delayed.flush();
  context.mock.timers.tick(250);
  assert.deepEqual(values, ["Atlas", "next"]);
  delayed("destroyed");
  delayed.cancel();
  context.mock.timers.tick(1000);
  assert.deepEqual(values, ["Atlas", "next"]);
});

test("older responses and failures cannot replace a new request or an edited query", async () => {
  const gate = requestGate();
  const displayed = [];
  const pending = [];
  const request = () => {
    const current = gate.issue();
    return new Promise(resolve => pending.push(resolve)).then(value => { if (current()) displayed.push(value); });
  };
  const first = request();
  const second = request();
  pending[1]("new");
  await second;
  pending[0]("old");
  await first;
  assert.deepEqual(displayed, ["new"]);
  const third = request();
  gate.invalidate();
  pending[2]("arrived during debounce or after destroy");
  await third;
  assert.deepEqual(displayed, ["new"]);
  const oldFailure = gate.issue();
  gate.issue();
  assert.equal(oldFailure(), false);
});

test("Enter restores the prior committed query before adding the new preview to history", () => {
  const entries = ["#/arama?q=Atlas"];
  const history = {
    state: { preserved: true },
    replaceState(state, title, hash) { assert.equal(state, this.state); entries[entries.length - 1] = hash; },
    pushState(state, title, hash) { assert.equal(state, this.state); entries.push(hash); },
  };
  history.replaceState(history.state, "", "#/arama?q=next");
  commitSearchHistory(history, "#/arama?q=Atlas", "#/arama?q=next");
  assert.deepEqual(entries, ["#/arama?q=Atlas", "#/arama?q=next"]);
  history.replaceState(history.state, "", "#/arama?q=third");
  commitSearchHistory(history, "#/arama?q=next", "#/arama?q=third");
  assert.deepEqual(entries, ["#/arama?q=Atlas", "#/arama?q=next", "#/arama?q=third"]);
});

test("render shows the blank-query hint and pulse and project errors", async () => withSearchDom(async root => {
  const paths = [];
  globalThis.fetch = async url => {
    const path = new URL(url).pathname;
    paths.push(path);
    return jsonResponse({ error: { code: "http_error" } }, 503);
  };
  render(root);
  await settleRender();
  const page = root.children[0];
  assert.equal(byClass(byClass(page, "search-results"), "state-title").textContent, messages["search.hintTitle"]);
  const errorStates = descendants(page).filter(node => node.getAttribute("role") === "alert");
  assert.equal(errorStates.length, 2);
  assert.ok(errorStates.some(node => node.textContent.includes(messages["search.pulseError"])));
  assert.ok(errorStates.some(node => node.textContent.includes(messages["search.projectsError"])));
  assert.deepEqual(paths.sort(), ["/api/v1/projects", "/api/v1/pulse"]);
}));

test("render shows search errors, retries, and displays the no-results empty state", async () => withSearchDom(async root => {
  let searchCalls = 0;
  const paths = [];
  globalThis.fetch = async url => {
    const request = new URL(url);
    paths.push(request.pathname);
    if (request.pathname === "/api/v1/pulse") return jsonResponse({ beyin: { available: true } });
    if (request.pathname === "/api/v1/projects") return jsonResponse({ projects: [] });
    if (request.pathname === "/api/v1/search") {
      searchCalls++;
      return searchCalls === 1 ? jsonResponse({ error: { code: "http_error" } }, 500) : jsonResponse({ results: [] });
    }
    throw new Error(`Unexpected request: ${request.pathname}`);
  };
  render(root, { q: "retry-query" });
  await settleRender();
  let page = root.children[0];
  assert.equal(searchCalls, 1, paths.join(", "));
  assert.ok(byClass(page, "search-results").textContent.includes(messages["search.error"]));
  const retry = byClass(page, "search-results").querySelector("button");
  assert.ok(retry);
  retry.click();
  await settleRender();
  page = root.children[0];
  assert.equal(searchCalls, 2);
  assert.equal(byClass(byClass(page, "search-results"), "state-title").textContent, messages["search.noResultsTitle"]);
  assert.ok(byClass(page, "search-results").textContent.includes(messages["search.noResults"]));
}));

test("render builds highlighted result cards, switches mode, and destroy aborts listeners", async () => withSearchDom(async root => {
  const urls = [];
  const longText = "x".repeat(601);
  globalThis.fetch = async url => {
    const request = new URL(url);
    urls.push(request);
    if (request.pathname === "/api/v1/pulse") return jsonResponse({ beyin: { available: true } });
    if (request.pathname === "/api/v1/projects") {
      return jsonResponse({ projects: [{ name: "atlas", title: "Atlas" }] });
    }
    if (request.pathname === "/api/v1/search" && request.searchParams.get("mode") === "beyin") {
      return jsonResponse({
        results: [{ rid: "brain-1", kind: "memory", title: "Memory result", text: longText, path: "memory.md" }],
        stale_count: 1, omitted: 2,
      });
    }
    if (request.pathname === "/api/v1/search") {
      return jsonResponse({ results: [
        { rid: "note/atlas 1", kind: "note", title: "Atlas guide", snippet: "Read Atlas today",
          highlights: [[5, 10]], path: "Atlas/notes.md", project: "Atlas", mtime: "2026-03-04" },
        { rid: "fact-2", kind: "fact", title: "Fact", snippet: "A useful fact", highlights: [], path: "facts.md" },
      ] });
    }
    throw new Error(`Unexpected request: ${request.pathname}`);
  };
  render(root, { q: "highlight-query", proje: "atlas" });
  await settleRender();
  const page = root.children[0];
  const cards = allByClass(page, "search-result");
  assert.equal(cards.length, 2);
  assert.equal(cards[0].getAttribute("data-rid"), "note/atlas 1");
  assert.equal(cards[0].querySelector("h2").textContent, "Atlas guide");
  assert.equal(cards[0].querySelector("a").getAttribute("href"), "#/not/note%2Fatlas%201");
  assert.deepEqual(descendants(cards[0]).filter(node => node.tagName === "MARK").map(node => node.textContent), ["Atlas"]);
  assert.equal(cards[0].querySelector("time").getAttribute("datetime"), "2026-03-04");
  assert.ok(byClass(cards[1], "tone-knowledge"));
  const summary = messages["search.summary"].replace("{count}", "2").replace(/[()]/g, "\\$&").replace("{seconds}", "\\d+[,.]\\d{2}");
  assert.match(byClass(page, "search-summary").textContent, new RegExp(`^${summary}$`));
  assert.ok(urls.some(url => url.pathname === "/api/v1/search" && url.searchParams.get("project") === "atlas"));

  const modes = byClass(page, "search-modes");
  const brainTab = descendants(modes).find(node => node.getAttribute("data-tab") === "beyin");
  assert.ok(brainTab);
  brainTab.click();
  await settleRender();
  assert.equal(brainTab.getAttribute("aria-selected"), "true");
  assert.ok(urls.some(url => url.pathname === "/api/v1/search" && url.searchParams.get("mode") === "beyin"));
  assert.equal(byClass(page, "search-explanation").textContent, messages["search.beyinDescription"]);
  assert.equal(byClass(page, "search-warning").getAttribute("role"), "status");
  assert.ok(byClass(page, "search-notices").textContent.includes(messages["search.omitted"].replace("{count}", "2")));
  const brainContent = byClass(page, "search-snippet");
  assert.ok(brainContent, byClass(page, "search-results").textContent);
  assert.equal(brainContent.textContent, longText);
  assert.ok(brainContent.classList.contains("search-collapsed"));
  const more = byClass(page, "search-more");
  more.click();
  assert.equal(brainContent.classList.contains("search-collapsed"), false);
  assert.equal(more.getAttribute("aria-expanded"), "true");

  const form = byClass(page, "search-form");
  const requestCount = urls.length;
  destroy();
  more.click();
  const submit = new Event("submit", { cancelable: true });
  form.dispatchEvent(submit);
  await settleRender();
  assert.equal(brainContent.classList.contains("search-collapsed"), false);
  assert.equal(submit.defaultPrevented, false);
  assert.equal(urls.length, requestCount);
}));
