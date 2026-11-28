// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { setMessages } from "../../beyin_web/static/js/i18n.js";
import { switcherRows, lastBackupAge } from "../../beyin_web/static/js/components/vault-switcher-model.js";

setMessages(JSON.parse(readFileSync(new URL("../../beyin_web/static/i18n/tr.json", import.meta.url), "utf8")));

const items = [
  { id: "new", vault_name: "İş Beyin", file: "new.zip", created_at: "2026-11-20T18:05:00+03:00" },
  { id: "old", vault_name: null, file: "old.zip", created_at: "2026-11-19T18:05:00+03:00" },
];
const listing = { dir: "/backups", items, last: items[0].created_at };

test("home is current on the main server and backups retain server order and labels", () => {
  assert.deepEqual(switcherRows({ backup_view: null }, listing), [
    { kind: "home", id: "home", label: "Bu makine", date: null, current: true },
    { kind: "backup", id: "new", label: "İş Beyin", date: items[0].created_at, current: false },
    { kind: "backup", id: "old", label: "old.zip", date: items[1].created_at, current: false },
  ]);
});

test("viewing selects a backup only when both label and creation time match", () => {
  const pulse = { backup_view: { label: "İş Beyin", created_at: items[0].created_at, home: "http://127.0.0.1:1/" } };
  assert.deepEqual(switcherRows(pulse, listing).map(row => row.current), [false, true, false]);
  for (const view of [
    { ...pulse.backup_view, label: "Other" },
    { ...pulse.backup_view, created_at: items[1].created_at },
  ]) {
    assert.ok(switcherRows({ backup_view: view }, listing).every(row => !row.current));
  }
});

test("missing listings leave only home, which stays selectable while viewing", () => {
  assert.equal(switcherRows({ backup_view: null }, null).length, 1);
  assert.equal(switcherRows({ backup_view: null }, null)[0].current, true);
  assert.equal(switcherRows({ backup_view: {} }, null)[0].current, false);
});

test("at most five backups appear without changing their order", () => {
  const seven = Array.from({ length: 7 }, (_, index) => ({ ...items[0], id: String(index) }));
  const rows = switcherRows({ backup_view: null }, { items: seven });
  assert.equal(rows.length, 6);
  assert.deepEqual(rows.slice(1).map(row => row.id), ["0", "1", "2", "3", "4"]);
});

test("backup age counts complete elapsed days and handles absent backups", () => {
  const now = new Date("2026-11-23T20:00:00+03:00");
  assert.equal(lastBackupAge("2026-11-23T18:05:00+03:00", now), 0);
  assert.equal(lastBackupAge("2026-11-20T18:05:00+03:00", now), 3);
  assert.equal(lastBackupAge("2026-11-20T21:00:00+03:00", now), 2);
  assert.equal(lastBackupAge(null, now), null);
});
