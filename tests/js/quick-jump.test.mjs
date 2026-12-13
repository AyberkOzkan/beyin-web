// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { quickJump, quickJumpRows } from "../../beyin_web/static/js/components/quick-jump.js";
import { setMessages } from "../../beyin_web/static/js/i18n.js";

const pages = [
  { title: "Ana sayfa", href: "#/", icon: "house" },
  { title: "Günlükler", href: "#/gunlukler", icon: "calendar-days" },
  { title: "Proje Günlüğü", href: "#/projeler", icon: "folder-kanban" },
  { title: "Bilgi", href: "#/bilgi", icon: "book-open" },
];
const projects = Array.from({ length: 7 }, (_, i) => ({ name: `atlas-${i}`, title: `Atlas ${i}` }));
const records = Array.from({ length: 10 }, (_, i) => ({ rid: `r${i}`, title: `Atlas note ${i}`, kind: "note" }));

test("empty query shows every page and the first five projects, without records or search", () => {
  const rows = quickJumpRows("  ", pages, projects, records);
  assert.deepEqual(rows.map(row => row.kind), [...pages.map(() => "page"), ...Array(5).fill("project")]);
  assert.deepEqual(rows.slice(0, pages.length).map(row => row.href), pages.map(page => page.href));
});

test("Turkish folding matches word beginnings, including later words", () => {
  const rows = quickJumpRows("gun", pages, [], []);
  assert.deepEqual(rows.filter(row => row.kind === "page").map(row => row.title), ["Günlükler", "Proje Günlüğü"]);
  assert.equal(quickJumpRows("un", pages, [], []).filter(row => row.kind === "page").length, 0);
  assert.equal(quickJumpRows("ISIK", [{ title: "Işık", href: "#/" }], [], [])[0].kind, "page");
});

test("groups remain ordered and limited, with search always last", () => {
  const matchingPages = Array.from({ length: 5 }, (_, i) => ({ title: `Atlas page ${i}`, href: `#/page${i}` }));
  const rows = quickJumpRows("atl", matchingPages, projects, records);
  assert.deepEqual(rows.map(row => row.kind), [...Array(3).fill("page"), ...Array(5).fill("project"), ...Array(8).fill("note"), "search"]);
  assert.equal(rows[8].href, "#/not/r0");
  assert.deepEqual(rows.at(-1), { query: "atl", href: "#/arama?q=atl", icon: "search", kind: "search" });
});

test("projects match name or title and links encode query and identifiers", () => {
  const rows = quickJumpRows("çın", [], [{ name: "çınar / a", title: "Başlık" }, { name: "other", title: "Çınar" }], []);
  assert.equal(rows.filter(row => row.kind === "project").length, 2);
  assert.equal(rows[0].href, `#/projeler/${encodeURIComponent("çınar / a")}`);
  assert.equal(rows.at(-1).href, `#/arama?q=${encodeURIComponent("çın")}`);
});

test("single character queries do not include records; unmatched queries retain search", () => {
  assert.deepEqual(quickJumpRows("z", [], [], records).map(row => row.kind), ["search"]);
  assert.deepEqual(quickJumpRows("absent", pages, projects, []).map(row => row.kind), ["search"]);
});

class TestNode extends EventTarget {
  constructor(tag = "#text", text = "") {
    super();
    this.tagName = tag.toUpperCase();
    this.text = text;
    this.children = [];
    this.attributes = new Map();
    this.value = "";
    this.open = false;
    this.namespaceURI = "http://www.w3.org/2000/svg";
    this.scrolls = [];
  }
  get textContent() { return this.text + this.children.map(child => child.textContent).join(""); }
  set textContent(value) { this.text = String(value); this.children = []; }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  removeAttribute(name) { this.attributes.delete(name); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  querySelectorAll(selector) {
    return this.children.flatMap(child => [
      ...(selector === '[role="option"]' && child.getAttribute("role") === "option" ? [child] : []),
      ...child.querySelectorAll(selector),
    ]);
  }
  querySelector(selector) {
    if (selector.startsWith("#")) {
      const id = selector.slice(1);
      return this.children.find(child => child.getAttribute("id") === id) || this.children.map(child => child.querySelector(selector)).find(Boolean) || null;
    }
    return this.querySelectorAll(selector)[0] || null;
  }
  focus() { globalThis.document.activeElement = this; }
  scrollIntoView(options) { this.scrolls.push(options); }
  showModal() { this.open = true; }
  close() { this.open = false; this.dispatchEvent(new Event("close")); }
  getBoundingClientRect() { return { left: 10, right: 90, top: 10, bottom: 90 }; }
}

function eventWith(type, properties = {}) {
  const event = new Event(type, { cancelable: true });
  for (const [name, value] of Object.entries(properties)) Object.defineProperty(event, name, { value });
  return event;
}

async function until(check, timeoutMs = 2000) {
  const deadline = Date.now() + timeoutMs;
  while (!check()) {
    if (Date.now() >= deadline) throw new Error(`Timed out after ${timeoutMs} ms waiting for condition`);
    await new Promise(resolve => setTimeout(resolve, 10));
  }
}

async function withQuickJumpEnvironment(run) {
  const names = ["Node", "document", "window", "location", "fetch"];
  const originals = Object.fromEntries(names.map(name => [name, globalThis[name]]));
  const translations = JSON.parse(readFileSync(new URL("../../beyin_web/static/i18n/tr.json", import.meta.url), "utf8"));
  const elements = new Map();
  const document = Object.assign(new EventTarget(), {
    activeElement: null,
    createElement: tag => new TestNode(tag),
    createElementNS: (_, tag) => new TestNode(tag),
    createTextNode: text => new TestNode("#text", text),
    getElementById: id => elements.get(id) || null,
  });
  globalThis.Node = TestNode;
  globalThis.document = document;
  globalThis.window = new EventTarget();
  globalThis.location = { origin: "http://localhost", hash: "#/" };
  setMessages(translations);
  try {
    await run({ document, elements, translations });
  } finally {
    for (const [name, value] of Object.entries(originals)) {
      if (value === undefined) delete globalThis[name];
      else globalThis[name] = value;
    }
    setMessages(translations);
  }
}

test("quick jump opens, retries project loading, searches, navigates, and resets focus", async () => withQuickJumpEnvironment(async ({ document, elements, translations }) => {
  const requests = [];
  let projectCalls = 0;
  globalThis.fetch = async url => {
    const requestUrl = new URL(url);
    requests.push(requestUrl);
    if (requestUrl.pathname === "/api/v1/projects") {
      projectCalls++;
      return projectCalls === 1
        ? { status: 503, ok: false, headers: { get: () => null }, json: async () => ({ error: { code: "unavailable" } }) }
        : { status: 200, ok: true, headers: { get: () => null }, json: async () => ({ projects: [{ name: "atlas", title: "Atlas project" }, { name: "atlas-2", title: "Atlas second" }] }) };
    }
    if (requestUrl.searchParams.get("q") === "den") {
      return { status: 200, ok: true, headers: { get: () => null }, json: async () => ({ results: [{ rid: "record-1", title: "Deniz note", kind: "note" }] }) };
    }
    if (requestUrl.searchParams.get("q") === "zz-fail") {
      return { status: 503, ok: false, headers: { get: () => null }, json: async () => ({ error: { code: "unavailable" } }) };
    }
    return { status: 200, ok: true, headers: { get: () => null }, json: async () => ({ results: [] }) };
  };
  const globalSearch = new TestNode("button");
  elements.set("global-search", globalSearch);
  const jump = quickJump({ pages: [{ title: "Atlas", href: "#/atlas", icon: "house" }] });
  const root = jump.root;
  const input = root.children.find(child => child.tagName === "INPUT");
  const list = root.children.find(child => child.getAttribute("role") === "listbox");
  assert.equal(input.getAttribute("role"), "combobox");
  assert.equal(input.getAttribute("aria-expanded"), "false");
  assert.equal(list.getAttribute("id"), "quick-jump-list");

  jump.open();
  assert.equal(jump.root.open, true);
  assert.equal(input.getAttribute("aria-expanded"), "true");
  assert.equal(document.activeElement, input);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(projectCalls, 1);
  assert.equal(list.children.some(child => child.getAttribute("data-kind") === "project"), false);

  jump.close();
  assert.equal(input.getAttribute("aria-expanded"), "false");
  assert.equal(input.value, "");
  assert.equal(document.activeElement, globalSearch);
  jump.open();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(projectCalls, 2);
  assert.ok(list.children.some(child => child.getAttribute("data-kind") === "project" && child.textContent.includes("Atlas project")));

  const options = () => list.querySelectorAll('[role="option"]');
  input.dispatchEvent(eventWith("keydown", { key: "ArrowUp" }));
  assert.equal(options()[2].getAttribute("aria-selected"), "true");
  assert.deepEqual(list.querySelector("#quick-jump-option-2").scrolls, [{ block: "nearest" }]);
  input.dispatchEvent(eventWith("keydown", { key: "ArrowDown" }));
  assert.equal(options()[0].getAttribute("aria-selected"), "true");
  const enter = eventWith("keydown", { key: "Enter" });
  input.dispatchEvent(enter);
  assert.equal(enter.defaultPrevented, true);
  assert.equal(location.hash, "#/atlas");
  assert.equal(jump.root.open, false);
  assert.equal(document.activeElement, globalSearch);

  jump.toggle();
  assert.equal(jump.root.open, true);
  jump.toggle();
  assert.equal(jump.root.open, false);
  jump.open();
  input.value = "den";
  input.dispatchEvent(eventWith("input"));
  await until(() => options().map(option => option.getAttribute("data-kind")).join(",") === "note,search");
  assert.deepEqual(options().map(option => option.getAttribute("data-kind")), ["note", "search"]);
  input.dispatchEvent(eventWith("keydown", { key: "ArrowDown" }));
  input.dispatchEvent(eventWith("keydown", { key: "ArrowDown" }));
  input.dispatchEvent(eventWith("keydown", { key: "Enter" }));
  assert.equal(location.hash, "#/not/record-1");
  assert.equal(jump.root.open, false);

  jump.open();
  input.value = "zz-fail";
  input.dispatchEvent(eventWith("input"));
  await until(() => list.children.some(child => child.getAttribute("role") === "status" && child.textContent === translations["quickJump.error"]));
  assert.ok(list.children.some(child => child.getAttribute("role") === "status" && child.textContent === translations["quickJump.error"]));
  const cancel = eventWith("cancel");
  jump.root.dispatchEvent(cancel);
  assert.equal(cancel.defaultPrevented, true);
  assert.equal(jump.root.open, false);
  assert.equal(input.value, "");
  assert.equal(document.activeElement, globalSearch);

  jump.open();
  const project = options().find(option => option.getAttribute("data-kind") === "project");
  project.dispatchEvent(new Event("click"));
  assert.equal(location.hash, "#/projeler/atlas");
  assert.equal(jump.root.open, false);

  jump.open();
  jump.root.dispatchEvent(eventWith("click", { target: jump.root, clientX: 20, clientY: 20 }));
  assert.equal(jump.root.open, true);
  jump.root.dispatchEvent(eventWith("click", { target: jump.root, clientX: 5, clientY: 20 }));
  assert.equal(jump.root.open, false);
  assert.deepEqual(requests.map(request => request.pathname), ["/api/v1/projects", "/api/v1/projects", "/api/v1/search", "/api/v1/search"]);
}));
