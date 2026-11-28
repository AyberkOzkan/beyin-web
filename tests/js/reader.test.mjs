// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { isUntrusted } from "../../beyin_web/static/js/components/reader.js";

test("reader marks each exact Beyin trust condition as untrusted", () => {
  for (const record of [
    { kind: "untrusted" },
    { kind: "note", meta: { trust: "untrusted" } },
    { kind: "note", meta: { trusted: false } },
    { kind: "note", meta: { status: "untrusted" } },
    { kind: "fact", meta: { trust: "untrusted", trusted: false, status: "untrusted" } },
  ]) assert.equal(isUntrusted(record), true, JSON.stringify(record));
});

test("reader does not coerce trust values or mark rejected inferences untrusted", () => {
  for (const record of [
    {}, { kind: "note" }, { meta: null },
    { kind: "Untrusted" }, { meta: { trust: "UNTRUSTED" } },
    { meta: { trust: " untrusted" } }, { meta: { status: "untrusted " } },
    { meta: { trusted: "false" } }, { meta: { trusted: 0 } }, { meta: { trusted: null } },
    { kind: "inference", meta: { validity: "rejected" } },
    { kind: "inference", meta: { status: "rejected" } },
  ]) assert.equal(isUntrusted(record), false, JSON.stringify(record));
});
