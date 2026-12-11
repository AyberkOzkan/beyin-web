// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { ApiError, post } from "../../beyin_web/static/js/api.js";

test("bridge preview errors retain the rejected row and reason for inline feedback", async context => {
  context.mock.method(globalThis, "fetch", async () => new Response(JSON.stringify({
    error: { code: "bad_root", index: 2, reason: "root_vault" },
  }), { status: 400 }));

  await assert.rejects(post("/api/v1/bridges/preview", {
    side: "wsl", harness: "claude", roots: ["/project/one", "/project/two", "/fixture/vault"],
  }), error => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.code, "bad_root");
    assert.deepEqual(error.details, { code: "bad_root", index: 2, reason: "root_vault" });
    return true;
  });
});
