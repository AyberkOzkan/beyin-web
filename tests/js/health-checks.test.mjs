// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { checkRows } from "../../beyin_web/static/js/components/health-checks.js";
import { receiptText } from "../../beyin_web/static/js/components/receipt-text.js";

const translate = (key, params) => ({ key, ...params });

test("missing checks produce no rows for older Beyin versions", () => {
  assert.deepEqual(checkRows({}, translate), []);
  assert.deepEqual(checkRows({ pending_events: null, automatic_model_calls: null, git_backup: null }, translate), []);
});

test("zero counts and disabled model calls remain visible", () => {
  const rows = checkRows({ pending_events: 0, secrets_redacted: 0, review_due: 0,
    automatic_model_calls: false, knowledge_days: 0, receipts_since_knowledge: 0 }, translate);
  assert.equal(rows.length, 5);
  assert.equal(rows[0].value, 0);
  assert.equal(rows.find(row => row.label.endsWith("automaticModelCalls")).value.key, "health.checks.off");
  assert.deepEqual(rows.find(row => row.label.endsWith("knowledge")).value,
    { key: "health.checks.freshness", days: 0, count: 0 });
  assert.equal(checkRows({ knowledge_days: 3, receipts_since_knowledge: null }, translate).length, 0);
});

test("task warnings, legacy explanation and independent ZIP hint", () => {
  const rows = checkRows({ strict_task_issues: 2, legacy_done_tasks: 1,
    git_backup: { status: "missing", reason: "not_git_repository" } }, translate);
  assert.equal(rows[0].warning, true);
  assert.equal(rows[0].value.count, 2);
  assert.equal(rows[1].description.key, "health.checks.legacyExplanation");
  assert.equal(rows[2].value.key, "health.checks.notRepository");
  assert.equal(rows[2].description.key, "health.checks.zipIndependent");
  assert.equal(checkRows({ git_backup: { status: "ok", reason: "" } }, translate)[0].value.key, "health.checks.backupPresent");
  assert.equal(checkRows({ git_backup: { status: "unknown", reason: "other" } }, translate)[0].value, "unknown");
});

test("timeline selects the private source count instead of receipt text", () => {
  assert.deepEqual(receiptText({ summary: "Must stay hidden", withheld_private: 2 }, translate),
    { key: "receipt.withheld", count: 2 });
  assert.equal(receiptText({ summary: "Visible", withheld_private: 0 }, translate), "Visible");
  assert.equal(receiptText({ summary: "Older receipt" }, translate), "Older receipt");
});
