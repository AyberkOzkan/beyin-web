// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { greetingKey, firstSentence, dailyQuote, weeklyBars, changeKey, sinceSummary, visitWindow, markVisit } from "../../beyin_web/static/js/pages/home-model.js";
import { setMessages, t } from "../../beyin_web/static/js/i18n.js";

const messages = JSON.parse(readFileSync(new URL("../../beyin_web/static/i18n/tr.json", import.meta.url), "utf8"));
setMessages(messages);

test("greeting selects translated periods and optional names", () => {
  for (const period of ["morning", "day", "evening"]) {
    assert.equal(greetingKey(period), `home.greeting.${period}`);
    assert.equal(greetingKey(period, "  "), `home.greeting.${period}`);
    assert.equal(greetingKey(period, "Deniz"), `home.greeting.${period}Named`);
    assert.ok(Object.hasOwn(messages, greetingKey(period)));
  }
  assert.equal(greetingKey("unknown"), "home.greeting.day");
  assert.equal(t(greetingKey("morning", "Deniz"), { name: "Deniz" }), "Günaydın, Deniz.");
});

test("first sentence preserves punctuation and handles absent actions", () => {
  for (const [input, expected] of [[null, ""], ["", ""], ["   ", ""],
    ["İlk adımı yap. Sonra devam et.", "İlk adımı yap."],
    ["Bitti mi? Sonraki adım.", "Bitti mi?"], ["Dur! Bekle.", "Dur!"],
    ["İlk satır\nİkinci satır", "İlk satır"], ["  Tek cümle  ", "Tek cümle"],
    ["3.11 sürümünü dene. Devam et.", "3.11 sürümünü dene."], ["“Bitti.” Devam et.", "“Bitti.”"],
    ["`develop`'tan **dal** aç. Sonra PR.", "develop'tan dal aç."]]) {
    assert.equal(firstSentence(input), expected);
  }
});

test("daily quote cycles by calendar day including leap years", () => {
  const quotes = ["one", "two", "three", "four", "five"];
  assert.equal(dailyQuote(quotes, new Date(2026, 0, 1)), "one");
  assert.equal(dailyQuote(quotes, new Date(2026, 0, 2)), "two");
  assert.equal(dailyQuote(quotes, new Date(2026, 0, 6)), "one");
  assert.equal(dailyQuote(quotes, new Date(2024, 2, 1)), "one");
  assert.equal(dailyQuote(quotes, new Date(2025, 2, 1)), "five");
  assert.equal(dailyQuote(quotes, new Date(2026, 0, 12, 0)), dailyQuote(quotes, new Date(2026, 0, 12, 23)));
  assert.equal(dailyQuote([], new Date()), "");
});

test("weekly bars sort days and scale finite nonnegative counts", () => {
  assert.deepEqual(weeklyBars({ "2026-01-14": 4, "2026-01-12": 2, "2026-01-13": 0 }), [
    { date: "2026-01-12", count: 2, height: 50 }, { date: "2026-01-13", count: 0, height: 0 },
    { date: "2026-01-14", count: 4, height: 100 },
  ]);
  assert.deepEqual(weeklyBars({ day: 0 }, 80), [{ date: "day", count: 0, height: 0 }]);
  assert.deepEqual(weeklyBars({ day: 4 }, 80), [{ date: "day", count: 4, height: 80 }]);
  for (const value of [-2, NaN, Infinity]) assert.equal(weeklyBars({ day: value })[0].height, 0);
  assert.deepEqual(weeklyBars({}), []);
  const golden = JSON.parse(readFileSync(new URL("../fixtures/golden/home.json", import.meta.url), "utf8"));
  assert.equal(weeklyBars(golden.week.days).length, 7);
});

test("counter change selects plus text or no-change text", () => {
  assert.equal(t(changeKey(3), { count: 3 }), "+3 son 7 günde");
  assert.equal(t(changeKey(0), { count: 0 }), "son 7 günde değişiklik yok");
});

function storage(values = {}) {
  const items = new Map(Object.entries(values));
  return { getItem: key => items.get(key) ?? null, setItem: (key, value) => items.set(key, value) };
}

const now = new Date("2026-01-12T16:00:00+03:00");
const sinceKey = "beyin-web.home.since";
const lastVisitKey = "beyin-web.home.lastVisit";

test("visit window stays at the first visit until a new session", () => {
  const local = storage(), session = storage();
  assert.deepEqual(visitWindow(local, session, now), { since: null });
  assert.equal(session.getItem(sinceKey), "none");
  markVisit(local, now);
  assert.deepEqual(visitWindow(local, session, now), { since: null });
  const nextSession = storage();
  assert.deepEqual(visitWindow(local, nextSession, now), { since: now.toISOString() });
  markVisit(local, new Date(now.getTime() + 3600000));
  assert.deepEqual(visitWindow(local, nextSession, now), { since: now.toISOString() });
  assert.equal(nextSession.getItem(sinceKey), now.toISOString());
});

test("visit window and markVisit tolerate every storage failure", () => {
  const fail = () => { throw new Error("storage blocked"); };
  const brokenRead = { getItem: fail, setItem() {} };
  const brokenWrite = { getItem: () => null, setItem: fail };
  for (const [local, session] of [[brokenRead, storage()], [storage(), brokenRead],
    [storage({ [lastVisitKey]: now.toISOString() }), brokenWrite], [undefined, storage()], [storage(), undefined]]) {
    assert.deepEqual(visitWindow(local, session, now), { since: null });
  }
  assert.deepEqual(visitWindow(brokenRead, storage({ [sinceKey]: now.toISOString() }), now), { since: now.toISOString() });
  assert.doesNotThrow(() => markVisit(brokenWrite, now));
  assert.doesNotThrow(() => markVisit(undefined, now));
});

test("markVisit stores an ISO timestamp without moving the session window", () => {
  const local = storage();
  markVisit(local, now);
  assert.equal(local.getItem(lastVisitKey), "2026-01-12T13:00:00.000Z");
});

test("since summary omits first visits and zero counts and labels clamped windows", () => {
  const data = (receipts, changed, clamped = false) => ({ receipts: { total: receipts }, changed: { total: changed }, clamped });
  assert.equal(sinceSummary(null, t), "");
  assert.equal(sinceSummary(undefined, t), "");
  assert.equal(sinceSummary(data(0, 0), t), "Son bakıştan beri değişen bir şey yok.");
  assert.equal(sinceSummary(data(3, 5), t), "Son bakıştan beri: 3 iş geldi, 5 not değişti");
  assert.equal(sinceSummary(data(0, 2), t), "Son bakıştan beri: 2 not değişti");
  assert.equal(sinceSummary(data(2, 0), t), "Son bakıştan beri: 2 iş geldi");
  assert.equal(sinceSummary(data(3, 5, true), t), "Son 30 günde: 3 iş geldi, 5 not değişti");
  assert.equal(sinceSummary({ ...data(3, 5), unreceipted: { total: 2 } }, t),
    "Son bakıştan beri: 3 iş geldi, 5 not değişti (2 tanesi habersiz)");
  assert.equal(sinceSummary({ ...data(3, 5), unreceipted: { total: 0 } }, t),
    "Son bakıştan beri: 3 iş geldi, 5 not değişti");
  assert.equal(sinceSummary({ ...data(0, 2, true), unreceipted: { total: 1 } }, t),
    "Son 30 günde: 2 not değişti (1 tanesi habersiz)");
  const english = JSON.parse(readFileSync(new URL("../../beyin_web/static/i18n/en.json", import.meta.url), "utf8"));
  try {
    setMessages(english);
    assert.equal(sinceSummary(data(1, 1), t), "Since your last visit: 1 receipt arrived and 1 note changed");
    assert.equal(sinceSummary(data(3, 5), t), "Since your last visit: 3 receipts arrived and 5 notes changed");
    assert.equal(sinceSummary(data(0, 2, true), t), "In the last 30 days: 2 notes changed");
    assert.equal(sinceSummary(data(2, 0), t), "Since your last visit: 2 receipts arrived");
    assert.equal(sinceSummary(data(0, 0, true), t), "Nothing has changed since your last visit.");
    assert.equal(sinceSummary({ ...data(1, 1), unreceipted: { total: 1 } }, t),
      "Since your last visit: 1 receipt arrived and 1 note changed (1 without a receipt)");
    assert.equal(sinceSummary({ ...data(3, 5), unreceipted: { total: 2 } }, t),
      "Since your last visit: 3 receipts arrived and 5 notes changed (2 without a receipt)");
    assert.equal(sinceSummary({ ...data(3, 5), unreceipted: { total: 0 } }, t),
      "Since your last visit: 3 receipts arrived and 5 notes changed");
  } finally { setMessages(messages); }
});
