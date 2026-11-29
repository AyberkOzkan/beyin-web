// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { offlineScreen } from "../../beyin_web/static/js/components/offline-screen.js";
import { setMessages, formatTime } from "../../beyin_web/static/js/i18n.js";

class TestNode {
  constructor(tag, text = "") { this.tag = tag; this.text = text; this.attributes = {}; this.children = []; this.listeners = {}; }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  append(...children) { this.children.push(...children); }
  get textContent() { return this.text + this.children.map(child => child.textContent).join(""); }
}
function nodes(node) { return [node, ...node.children.flatMap(nodes)]; }
const find = (node, tag) => nodes(node).filter(child => child.tag === tag);

test("offline screen renders the three translated states with lost-only controls and safe emphasis", () => {
  const original = { document: globalThis.document, Node: globalThis.Node };
  globalThis.Node = TestNode;
  globalThis.document = {
    createElement: tag => new TestNode(tag),
    createElementNS: (namespace, tag) => new TestNode(tag),
    createTextNode: text => new TestNode("#text", text),
  };
  try {
    for (const language of ["tr", "en"]) {
      const messages = JSON.parse(readFileSync(new URL(`../../beyin_web/static/i18n/${language}.json`, import.meta.url), "utf8"));
      setMessages(messages);
      for (const state of ["lost", "back", "stopped"]) {
        let retries = 0;
        const lastTry = new Date("2026-11-29T12:34:00Z");
        const root = offlineScreen({ state, lastTry, art: "data:image/svg+xml,test", onRetry: () => { retries++; } });
        const all = nodes(root);
        assert.equal(root.tag, "section");
        assert.equal(root.attributes.id, "offline-screen");
        assert.equal(root.attributes.class, "offline-screen");
        assert.equal(root.attributes.role, "alert");
        assert.equal(root.attributes["data-state"], state);
        for (const key of ["badge", "title", "lead"]) assert.ok(root.textContent.includes(messages[`offline.${state}.${key}`]));
        assert.equal(find(root, "h1")[0].textContent, messages[`offline.${state}.title`]);
        assert.equal(find(root, "h1")[0].attributes.tabindex, "-1");
        assert.equal(find(root, "img")[0].attributes.src, "data:image/svg+xml,test");
        assert.equal(find(root, "img")[0].attributes.alt, "");
        assert.equal(find(root, "details").length, state === "lost" ? 1 : 0);
        assert.equal(find(root, "button").length, state === "lost" ? 1 : 0);
        if (state === "back") {
          assert.ok(root.textContent.includes(messages["offline.back.note"]));
          assert.equal(find(root, "ol").length, 0);
        } else {
          assert.equal(find(root, "strong")[0].textContent, "Beyin Web");
          assert.equal(find(root, "ol")[0].children.length, 2);
          assert.ok(!root.textContent.includes("**"));
        }
        if (state === "lost") {
          const details = find(root, "details")[0];
          assert.equal(details.attributes.open, undefined);
          assert.equal(find(details, "li").length, 3);
          assert.ok(root.textContent.includes(formatTime(lastTry)));
          assert.ok(all.some(node => node.attributes.href?.endsWith("#refresh-cw")));
          find(root, "button")[0].listeners.click();
          assert.equal(retries, 1);
        }
      }
      const fallback = offlineScreen({ state: "stopped" });
      assert.equal(find(fallback, "img")[0].attributes.src, "/static/img/hero-palace-03.svg");
      // The page passes null when it could not keep the drawing: nothing may be requested from the server.
      assert.equal(find(offlineScreen({ state: "lost", art: null, lastTry: new Date(), onRetry() {} }), "img").length, 0);
      setMessages({ ...messages, "offline.steps.shortcut": "Before **<img onerror=bad>** after" });
      const hostile = offlineScreen({ state: "stopped" });
      assert.equal(find(hostile, "strong")[0].textContent, "<img onerror=bad>");
      assert.equal(find(hostile, "img").length, 1);
    }
  } finally {
    Object.assign(globalThis, original);
    setMessages(JSON.parse(readFileSync(new URL("../../beyin_web/static/i18n/tr.json", import.meta.url), "utf8")));
  }
});
