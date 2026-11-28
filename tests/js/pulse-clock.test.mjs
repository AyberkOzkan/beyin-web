// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";

test("pulse refreshes once for local day, greeting period, or generation changes", async () => {
  const originals = new Map(["document", "fetch", "CustomEvent", "setTimeout", "clearTimeout"]
    .map((key) => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
  const document = new EventTarget();
  document.hidden = false;
  let nextPoll;
  let generation = 1;
  let changed = 0;
  let clock = new Date(2026, 10, 27, 13, 0);
  document.addEventListener("beyin:changed", () => changed++);
  globalThis.document = document;
  globalThis.CustomEvent = class extends Event {
    constructor(type, options) {
      super(type);
      this.detail = options?.detail;
    }
  };
  globalThis.fetch = async () => ({
    ok: true, status: 200, headers: new Headers(),
    json: async () => ({ generation }),
  });
  globalThis.setTimeout = (callback) => { nextPoll = callback; return 1; };
  globalThis.clearTimeout = () => {};
  let stop;
  try {
    const { startPulse } = await import("../../beyin_web/static/js/api.js");
    stop = startPulse({ now: () => clock, onError: (error) => { throw error; } });
    await new Promise(setImmediate);
    assert.equal(changed, 0, "the first poll establishes the baseline");

    async function pollAt(date, expected) {
      clock = date;
      assert.equal(typeof nextPoll, "function");
      await nextPoll();
      assert.equal(changed, expected);
    }

    await pollAt(new Date(2026, 10, 27, 13, 30), 0);
    await pollAt(new Date(2026, 10, 28, 13, 30), 1);
    await pollAt(new Date(2026, 10, 28, 19, 0), 2);
    await pollAt(new Date(2026, 10, 28, 23, 59), 2);
    generation = 2;
    await pollAt(new Date(2026, 10, 29, 0, 0), 3);
    await pollAt(new Date(2026, 10, 29, 0, 1), 3);
    await pollAt(new Date(2026, 10, 29, 9, 0), 3);
    await pollAt(new Date(2026, 10, 29, 13, 0), 4);
    generation = 3;
    await pollAt(new Date(2026, 10, 29, 13, 1), 5);
  } finally {
    stop?.();
    for (const [key, descriptor] of originals) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  }
});
