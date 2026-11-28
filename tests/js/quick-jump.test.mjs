// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { quickJumpRows } from "../../beyin_web/static/js/components/quick-jump.js";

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
