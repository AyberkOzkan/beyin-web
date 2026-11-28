// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { projectHandoff, taskHandoff } from "../../beyin_web/static/js/handoff.js";

const load = path => JSON.parse(readFileSync(new URL(path, import.meta.url), "utf8"));
const project = load("../fixtures/golden/project.json");
const record = load("../fixtures/golden/record.json");
const messages = { tr: load("../../beyin_web/static/i18n/tr.json"), en: load("../../beyin_web/static/i18n/en.json") };
function options(language = "tr") {
  return {
    t(key, variables = {}) {
      let value = messages[language][key];
      if (typeof value === "object") value = value[variables.count === 1 ? "one" : "other"];
      assert.equal(typeof value, "string", key);
      return value.replace(/\{(\w+)\}/g, (_, name) => variables[name]);
    },
    formatDate: value => value.slice(0, 10),
  };
}
const tr = options();
const projectEnding = "Bu kaynakları Beyin'den oku ve atlas projesinde kaldığımız yerden devam et.";
const taskEnding = "Bu kaynakları Beyin'den oku ve bu görevde kaldığımız yerden devam et.";
function taskRecord() {
  const task = project.tasks[2];
  return { ...structuredClone(record), ...task.record, meta: {
    status: task.status, owner: task.owner, next_action: task.next_action,
  }, body: "- [x] First\r\n- [X] Second\r\n- [ ] Third\r\n- [ ] Fourth\r\n" };
}

test("project golden data produces the expected context, open tasks and receipt lines", () => {
  const before = structuredClone(project);
  const block = projectHandoff(project, tr);
  assert.ok(block.startsWith("## Beyin: atlas projesi\nDurum: 2/5 görev tamam · son etkinlik 2026-01-07\n"));
  assert.ok(block.includes("Proje notu: notes/atlas.md\n> Atlas, Deniz'in Ocak 2026 için hazırladığı sentetik projedir."));
  assert.ok(block.includes("### Açık görevler\n- [active] Atlas A3: Örnekleri doğrula · sonraki adım: İkinci örneği doğrula. · tasks/atlas-a3.md\n- [waiting]"));
  assert.ok(block.includes("- [blocked] Atlas A5: Eksik girdiyi edin · tasks/atlas-a5.md"));
  assert.ok(block.includes("### Son işler\n- 2026-01-06 · atlas: Akşam değerlendirmesi tamamlandı. · kaynaklar: notes/atlas.md"));
  assert.ok(block.includes("### Bilgi notları\n- Kavram bir · knowledge/concepts/kavram-bir.md"));
  assert.ok(block.endsWith(projectEnding));
  assert.doesNotMatch(block, /Atlas A[126]:|\[done\]|\[cancelled\]/);
  assert.deepEqual(project, before);
});

test("only the four open states are included, in page order, capped at twenty", () => {
  const statuses = ["blocked", "inbox", "active", "waiting", "done", "cancelled", "unknown", "", null];
  const data = { project: { name: "atlas" }, tasks: statuses.map((status, index) => ({ status, title: `Item ${index}` })) };
  const block = projectHandoff(data, tr);
  assert.deepEqual([...block.matchAll(/^- \[([^\]]+)\]/gm)].map(match => match[1]), statuses.slice(0, 4));
  data.tasks = Array.from({ length: 24 }, (_, index) => ({ status: "inbox", title: `Task ${index + 1}` }));
  const capped = projectHandoff(data, tr);
  assert.equal([...capped.matchAll(/^- \[inbox\]/gm)].length, 20);
  assert.ok(capped.includes("- [inbox] Task 20\n…ve 4 görev daha"));
  assert.doesNotMatch(capped, /Task 21/);
});

test("record golden data and a task record retain source paths and task fields", () => {
  const noteBlock = taskHandoff(record, tr);
  assert.ok(noteBlock.includes("Yol: notes/atlas.md"));
  assert.ok(noteBlock.includes("- knowledge/concepts/kavram-bir.md"));
  assert.ok(noteBlock.includes("- 2026-01-06 · atlas: Akşam değerlendirmesi tamamlandı. · kaynaklar: notes/atlas.md"));
  const task = taskRecord();
  const block = taskHandoff(task, tr);
  assert.ok(block.startsWith("## Beyin: Atlas A3: Örnekleri doğrula görevi\nDurum: active\nSahip: Deniz\nSonraki adım: İkinci örneği doğrula.\nProje: atlas\nYol: tasks/atlas-a3.md\nKontrol listesi: 2/4"));
  assert.ok(block.endsWith(taskEnding));
  assert.equal(task.kind, "task");
});

test("receipts use the latest five instants, a single line, 200 characters and four refs", () => {
  const receipts = Array.from({ length: 7 }, (_, index) => ({
    time: `2026-01-0${index + 1}T12:00:00Z`, summary: `Receipt ${index + 1}\r\nNext\nLine\rEnd ${"s".repeat(210)}`,
    refs: Array.from({ length: 6 }, (_, ref) => ({ path: `notes/ref-${ref}.md` })),
  }));
  const data = { project: { name: "atlas", summary: "z".repeat(350) }, receipts };
  const block = projectHandoff(data, tr);
  const rows = block.split("\n").filter(line => /^- 2026/.test(line));
  assert.equal(rows.length, 5);
  assert.match(rows[0], /2026-01-07 · Receipt 7 Next Line End /);
  assert.match(rows.at(-1), /2026-01-03/);
  for (const row of rows) {
    const summary = row.split(" · ")[1];
    assert.equal(summary.length, 200);
    assert.ok(summary.endsWith("…"));
    assert.ok(row.endsWith("notes/ref-3.md"));
  }
  assert.equal(block.split("\n").find(line => line.startsWith("> ")).length, 302);
  const offsetOrder = projectHandoff({ receipts: [
    { time: "2026-01-07T12:00:00+03:00", summary: "Earlier" },
    { time: "2026-01-07T10:00:00Z", summary: "Later" },
  ] }, tr);
  assert.ok(offsetOrder.indexOf("Later") < offsetOrder.indexOf("Earlier"));
});

test("knowledge is capped at five, outgoing task paths at eight, and missing fields have no headings", () => {
  const knowledge = Array.from({ length: 10 }, (_, index) => ({ title: `Note ${index}`, path: `knowledge/${index}.md` }));
  const block = projectHandoff({ knowledge }, tr);
  assert.equal([...block.matchAll(/^- Note /gm)].length, 5);
  const links = taskHandoff({ links_out: knowledge }, tr);
  assert.equal([...links.matchAll(/^- knowledge\//gm)].length, 8);
  assert.equal(projectHandoff({}, tr), tr.t("handoff.projectEnding", { name: "" }));
  assert.equal(taskHandoff({}, tr), taskEnding);
  assert.doesNotMatch(taskHandoff({ body: "No checklist" }, tr), /Kontrol listesi|###|undefined|null/);
});

test("checklist counts exclude fenced and indented code", () => {
  const block = taskHandoff({ body: "- [x] Done\n- [ ] Open\n\n```md\n- [x] Code\n```\n\n~~~\n- [x] Tilde\n~~~\n\n    - [x] Indented\n" }, tr);
  assert.ok(block.includes("Kontrol listesi: 1/2"));
});

test("context is at most 4000 characters, trimming knowledge before receipts and older receipts first", () => {
  const data = {
    project: { name: "atlas" },
    tasks: [{ status: "active", title: "t".repeat(2600) }],
    receipts: Array.from({ length: 3 }, (_, index) => ({ time: `2026-01-0${index + 1}`, summary: `Receipt ${index} ${"r".repeat(190)}` })),
    knowledge: [0, 1].map(index => ({ title: `Knowledge ${index} ${"k".repeat(500)}` })),
  };
  const partial = projectHandoff(data, tr);
  assert.ok(partial.length <= 4000);
  assert.ok(partial.includes("Knowledge 0"));
  assert.ok(!partial.includes("Knowledge 1"));
  for (const index of [0, 1, 2]) assert.ok(partial.includes(`Receipt ${index}`));
  data.tasks[0].title = "t".repeat(3400);
  const smaller = projectHandoff(data, tr);
  assert.ok(smaller.length <= 4000);
  assert.doesNotMatch(smaller, /Knowledge|### Bilgi notları|Receipt 0/);
  assert.ok(smaller.includes("Receipt 2"));
  assert.ok(smaller.endsWith(projectEnding));
  data.tasks[0].title = "t".repeat(10000);
  const huge = projectHandoff(data, tr);
  assert.ok(huge.length <= 4000);
  assert.ok(huge.endsWith(projectEnding));
  assert.doesNotMatch(huge, /### Son işler|### Bilgi notları/);
  const hugeTask = taskHandoff({ title: "T".repeat(10000), ...taskRecord(), meta: { next_action: "n".repeat(10000) } }, tr);
  assert.ok(hugeTask.length <= 4000);
  assert.ok(hugeTask.endsWith(taskEnding));
  assert.ok(projectHandoff({ project: { name: "p".repeat(10000) } }, tr).length <= 4000);
});

test("only relative paths and selected fields appear, without session, login or Obsidian data", () => {
  for (const data of [structuredClone(project), taskRecord()]) {
    data.obsidian_uri = "obsidian://open?path=C:/Users/private-user/vault";
    data.username = "private-user";
    data.session = "secret-session-value";
    data.receipts[0].session = "secret-receipt-session";
    data.receipts[0].refs.push({ path: "C:\\Users\\private-user\\vault\\note.md" }, { path: "/home/private-user/note.md" },
      { path: "\\\\server\\share\\note.md" }, { path: "../outside.md" });
    data.links_out = [{ path: "/vault/absolute.md" }, { path: "notes/relative.md" }];
    const block = data.kind === "task" ? taskHandoff(data, tr) : projectHandoff(data, tr);
    assert.doesNotMatch(block, /obsidian:\/\/|private-user|secret-session-value|secret-receipt-session|C:\\|\/home\/|\\\\server|\.\.\/|\/vault\//);
  }
  assert.doesNotMatch(taskHandoff({ path: "C:/vault/task.md" }, tr), /C:\//);
  assert.ok(taskHandoff({ path: "tasks/my task.md", title: "<b>Title</b> & text" }, tr).includes("<b>Title</b> & text"));
  assert.doesNotMatch(projectHandoff(project, tr), /`/);
});

test("English translation parameters produce English handoff instructions and labels", () => {
  const en = options("en");
  const block = projectHandoff(project, en);
  assert.ok(block.startsWith("## Beyin: atlas project\nStatus: 2/5 tasks complete · last activity 2026-01-07"));
  assert.ok(block.includes("### Open tasks"));
  assert.ok(block.includes("### Recent work"));
  assert.ok(block.includes("sources: notes/atlas.md"));
  assert.ok(block.endsWith("Read these sources from Beyin and continue where we left off in the atlas project."));
  const task = taskHandoff(taskRecord(), en);
  assert.ok(task.includes("Owner: Deniz\nNext action:"));
  assert.ok(task.includes("Checklist: 2/4"));
  assert.ok(task.endsWith("Read these sources from Beyin and continue where we left off in this task."));
});
