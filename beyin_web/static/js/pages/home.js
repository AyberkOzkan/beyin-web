// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { get } from "../api.js";
import { el, icon } from "../dom.js";
import { t, messageList, formatDate, formatTime, relativeTime } from "../i18n.js";
import { badge, errorState, skeleton, statusDot, illustrationSlot } from "../components/index.js";
import { preserveFocus } from "../accessibility.js";
import { greetingKey, firstSentence, dailyQuote, weeklyBars, changeKey, sinceSummary, visitWindow, markVisit } from "./home-model.js";

const definitions = [
  ["counts", "layers"], ["last_session", "history"], ["recent", "file-text", "#/bilgi"],
  ["projects", "folder-kanban", "#/projeler"], ["threads", "message-square", "#/hafiza?bolum=konular"],
  ["week", "activity"], ["tasks", "list-todo"], ["upcoming", "calendar-days"],
];
let active;

function recordVisit() {
  try { markVisit(window.localStorage, new Date()); } catch { /* access itself may be blocked */ }
}

function heading(key, name, href) {
  return el("div", { class: "card-title" }, icon(name), el("h2", { id: `home-title-${key}` }, t(`home.${key}.title`)),
    href && el("a", { class: "home-all", href }, t("home.viewAll"), icon("arrow-right")));
}

function section(key, name, href) {
  const title = heading(key, name, href);
  // The last session's heading ends up inside its full-card link, in the body; it starts there too, so the body
  // does not jump up by a heading's height when the data arrives.
  return el("section", { class: `card home-${key}`, id: `home-${key}`, "aria-labelledby": `home-title-${key}` },
    key === "last_session" ? el("div", { class: "home-body" }, title, skeleton(3)) : [title, el("div", { class: "home-body" }, skeleton(3))]);
}

function empty(key) {
  return el("p", { class: "home-empty muted" }, t(`home.${key}.empty`));
}

function time(value, includeTime = false) {
  if (!value) return null;
  // Date-only values represent calendar days, not UTC midnight in the browser's zone.
  const date = value.length === 10 ? `${value}T12:00:00` : value;
  return el("time", { datetime: value, class: "muted" }, includeTime ?
    t("home.dateTime", { date: formatDate(date), time: formatTime(date) }) : formatDate(date));
}

function row(href, title, description = "", leading = "file-text", trailing = null, quiet = false) {
  return el("a", { href, class: `home-row${quiet ? " home-quiet" : ""}` },
    typeof leading === "string" ? icon(leading) : leading,
    el("div", { class: "home-row-copy" }, el("strong", {}, title), description && el("small", {}, description)), trailing);
}

function greeting(data) {
  const name = data.display_name?.trim() || "";
  return [el("div", { class: "home-welcome-main" }, el("div", { class: "home-welcome-copy" },
    el("h1", {}, t(greetingKey(data.period, name), { name })), el("p", {}, t("home.subtitle"))),
  el("div", { class: "home-welcome-aside" }, illustrationSlot("hero-palace"),
    el("blockquote", {}, dailyQuote(messageList("home.quotes")))))];
}

function counts(data) {
  const names = [["notes", "file-text"], ["knowledge", "book-open"], ["open_tasks", "list-todo"], ["receipts", "scroll-text"]];
  return [el("div", { class: "home-counts-body" }, el("div", { class: "home-counters" }, names.map(([key, name]) => {
    const value = data?.[key] || { total: 0, last_7_days: 0 };
    return el("div", { class: "home-counter", "data-counter": key }, icon(name),
      el("strong", { class: "home-number" }, value.total), el("span", {}, t(`home.count.${key}`)),
      el("small", { class: value.last_7_days > 0 ? "home-increase" : "" }, t(changeKey(value.last_7_days), { count: value.last_7_days })));
  })), illustrationSlot("card-window", undefined, "home-counts")), !names.some(([key]) => data?.[key]?.total) ? empty("counts") : null];
}

function lastSession(data) {
  if (!data) return [empty("last_session")];
  return [el("a", { class: "home-session-link", href: "#/hafiza?bolum=oturum" },
    el("strong", { class: "home-session-label" }, data.label), time(data.time || data.date, Boolean(data.time)),
    el("span", { class: "home-next-label" }, t("home.nextStep")),
    el("p", {}, data.next_step || t("home.noNextStep")))];
}

function recent(data) {
  return data.length ? data.map(record => row(`#/not/${encodeURIComponent(record.rid)}`, record.title, "", "file-text",
    el("time", { datetime: record.mtime, class: "home-relative muted" }, relativeTime(record.mtime)))) : [empty("recent")];
}

function sinceColumns(data) {
  const keys = ["receipts", "changed"];
  if (data.unreceipted?.total > 0) keys.push("unreceipted");
  const columns = keys.map(key => {
    const group = data[key];
    const items = group.items.map(item => key === "receipts" ?
      row(`#/gunlukler/${item.time.slice(0, 10)}`, item.withheld_private > 0 ?
        el("em", { class: "muted" }, t("receipt.withheld", { count: item.withheld_private })) : firstSentence(item.summary), "", "scroll-text",
        el("time", { datetime: item.time, class: "muted" }, formatTime(item.time))) :
      row(`#/not/${encodeURIComponent(item.rid)}`, item.title,
        badge(item.kind === "fact" ? "knowledge" : item.kind), key === "unreceipted" ? "eye-off" : "file-text",
        el("time", { datetime: item.mtime, class: "home-relative muted" }, relativeTime(item.mtime))));
    return el("section", { class: `home-since-column home-since-${key}`, "aria-labelledby": `home-since-${key}-title` },
      el("div", { class: "home-since-heading" }, el("h3", { id: `home-since-${key}-title` }, t(`home.since.${key}`)),
        el("span", { class: "muted home-since-total" }, t("home.since.total", { count: group.total }))),
      key === "unreceipted" && el("p", { class: "home-since-hint muted" }, t("home.since.unreceipted.hint")),
      items.length ? items : el("p", { class: "home-empty muted" }, t(`home.since.${key}.empty`)),
      group.total > items.length && el("p", { class: "home-since-more muted" }, t("home.since.more", { count: group.total - items.length })));
  });
  return el("div", { class: `home-since-columns${keys.length === 3 ? " home-since-three" : ""}`, id: "home-since-details", role: "region",
    "aria-label": t("home.since.title") }, columns);
}

function updateSince(state, data) {
  state.welcome.querySelector(".home-since")?.remove();
  state.welcome.querySelector(".home-since-columns")?.remove();
  if (state.since === null || !data) return;
  const changed = data.receipts.total > 0 || data.changed.total > 0;
  const line = el("p", { class: "home-since muted" }, changed && icon("history"),
    el("span", {}, sinceSummary(data, t)));
  state.welcome.append(line);
  if (!changed) return;
  const columns = sinceColumns(data);
  columns.hidden = !state.sinceExpanded;
  const toggle = el("button", { type: "button", class: "home-since-toggle", "aria-controls": columns.id,
    "aria-expanded": String(state.sinceExpanded), onclick: () => {
      state.sinceExpanded = !state.sinceExpanded;
      columns.hidden = !state.sinceExpanded;
      toggle.setAttribute("aria-expanded", String(state.sinceExpanded));
      toggle.textContent = t(state.sinceExpanded ? "home.since.hide" : "home.since.show");
    } }, t(state.sinceExpanded ? "home.since.hide" : "home.since.show"));
  line.append(toggle);
  state.welcome.append(columns);
}

function projects(data) {
  return data.length ? data.map(project => row(`#/projeler/${encodeURIComponent(project.name)}`, project.name,
    t("home.noteCount", { count: project.note_count }), "folder-kanban", time(project.last_activity), project.quiet)) : [empty("projects")];
}

function threads(data) {
  return data.length ? data.map(thread => row("#/hafiza?bolum=konular", thread.title, firstSentence(thread.next_step), "message-square",
    time(thread.status_date))) : [empty("threads")];
}

function tasks(data) {
  return [...(data.length ? data.map(task => row(`#/not/${encodeURIComponent(task.rid)}`, task.title,
    firstSentence(task.next_action), statusDot(task.status))) : [empty("tasks")]),
  el("a", { class: "home-footer-link", href: "#/projeler" }, t("home.allTasks"), icon("arrow-right"))];
}

function svgElement(tag, attributes = {}, text = null) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  if (text !== null) node.textContent = text;
  return node;
}

function week(data) {
  const bars = weeklyBars(data.days);
  const chart = svgElement("svg", { viewBox: "0 0 350 140", class: "home-chart", role: "img", "aria-label": t("home.week.chart") });
  const labels = messageList("home.week.days");
  chart.append(svgElement("line", { x1: 0, x2: 350, y1: 108, y2: 108, class: "home-chart-axis" }));
  bars.forEach((bar, index) => {
    const group = svgElement("g");
    group.append(svgElement("title", {}, t("home.week.bar", { date: formatDate(`${bar.date}T12:00:00`), count: bar.count })),
      svgElement("rect", { x: index * 50 + 12, y: 108 - bar.height, width: 26, height: bar.height, rx: 3, class: "home-chart-bar" }),
      svgElement("text", { x: index * 50 + 25, y: 134, "text-anchor": "middle" }, labels[index] || ""));
    chart.append(group);
  });
  return [el("div", { class: "home-week-content" }, chart,
    el("div", { class: "home-week-stats" },
      el("div", {}, icon("scroll-text"), el("p", {}, el("strong", { class: "home-number" }, data.receipts), el("span", {}, t("home.week.receipts")))),
      el("div", {}, icon("file-text"), el("p", {}, el("strong", { class: "home-number" }, data.changed), el("span", {}, t("home.week.changed")))))),
  !bars.some(bar => bar.count) && !data.changed ? empty("week") : null];
}

function upcoming(data) {
  return data.map(item => row(`#/not/${encodeURIComponent(item.record.rid)}`, item.record.title,
    t(`home.upcoming.${item.field}`), "calendar", time(item.date)));
}

const builders = { counts, last_session: lastSession, recent, projects, threads, week, tasks, upcoming };

function update(state, data) {
  state.cancelFocus?.();
  state.cancelFocus = preserveFocus(state.root);
  const scroll = [window.scrollX, window.scrollY];
  const today = new Date();
  const greetingSignature = JSON.stringify([data.greeting, today.getFullYear(), today.getMonth(), today.getDate()]);
  const greetingChanged = state.signatures.get("greeting") !== greetingSignature;
  if (greetingChanged) {
    state.welcome.replaceChildren(...greeting(data.greeting));
    state.signatures.set("greeting", greetingSignature);
  }
  const sinceSignature = JSON.stringify(data.since);
  if (greetingChanged || state.signatures.get("since") !== sinceSignature) {
    updateSince(state, data.since);
    state.signatures.set("since", sinceSignature);
  }
  for (const [key, name, href] of definitions) {
    const signature = JSON.stringify(data[key]);
    if (state.signatures.get(key) === signature) continue;
    if (key === "upcoming" && !data.upcoming.length) {
      state.cards.get(key)?.remove();
      state.cards.delete(key);
    } else {
      let card = state.cards.get(key);
      if (!card) {
        card = section(key, name, href);
        state.cards.set(key, card);
        state.bottom.append(card);
      }
      const title = card.querySelector(".card-title") || heading(key, name, href);
      const body = card.querySelector(".home-body");
      // replaceChildren() would print a missing optional part as the text "null".
      body.replaceChildren(...builders[key](data[key]).filter(Boolean));
      if (key === "last_session") {
        // The visible heading and content share one full-card link.
        const link = card.querySelector(".home-session-link");
        if (link) link.prepend(title);
        else body.prepend(title);
      }
    }
    state.signatures.set(key, signature);
  }
  state.bottom.classList.toggle("home-no-upcoming", !data.upcoming.length);
  state.feedback.replaceChildren();
  state.root.setAttribute("aria-busy", "false");
  window.scrollTo(...scroll);
  recordVisit();
}

async function load(state) {
  if (state.pending) { state.reload = true; return; }
  state.pending = true;
  state.root.setAttribute("aria-busy", "true");
  try {
    const data = await get("/api/v1/home", { since: state.since });
    if (active === state) update(state, data);
  } catch (error) {
    if (active === state && error.code !== "unauthorized") {
      state.feedback.replaceChildren(errorState(t("home.error"), () => void load(state)));
      state.root.setAttribute("aria-busy", "false");
      if (!state.signatures.size) {
        state.welcome.replaceChildren(el("h1", {}, t("page.home.title")));
        // The last session's heading sits in its body; keep it.
        state.cards.forEach(card => {
          const body = card.querySelector(".home-body");
          body.replaceChildren(body.querySelector(":scope > .card-title") || "", el("p", { class: "muted" }, t("home.error")));
        });
      }
    }
  } finally {
    state.pending = false;
    if (state.reload && active === state) { state.reload = false; void load(state); }
  }
}

export const handlesChanges = true;

export function render(root) {
  destroy();
  const state = { root: el("div", { class: "home-page", "aria-busy": "true" }),
    welcome: el("header", { class: "home-welcome", id: "home-greeting" }, skeleton(2)),
    feedback: el("div", { class: "home-feedback" }), cards: new Map(), signatures: new Map(),
    sinceExpanded: false, pending: false, reload: false };
  active = state;
  state.since = null;
  try { state.since = visitWindow(window.localStorage, window.sessionStorage, new Date()).since; } catch { /* storage is optional */ }
  recordVisit();
  const summary = el("div", { class: "home-summary" });
  const middle = el("div", { class: "home-middle" });
  state.bottom = el("div", { class: "home-bottom" });
  definitions.forEach(([key, name, href], index) => {
    // Upcoming items only acquire a slot after the API confirms they exist.
    if (key === "upcoming") return;
    const card = section(key, name, href);
    state.cards.set(key, card);
    (index < 2 ? summary : index < 5 ? middle : state.bottom).append(card);
  });
  state.root.append(state.welcome, state.feedback, summary, middle, state.bottom);
  root.replaceChildren(state.root);
  state.changed = () => void load(state);
  document.addEventListener("beyin:changed", state.changed);
  state.hidden = () => { if (document.hidden) recordVisit(); };
  window.addEventListener("pagehide", recordVisit);
  document.addEventListener("visibilitychange", state.hidden);
  void load(state);
}

export function destroy() {
  active?.cancelFocus?.();
  if (active) {
    document.removeEventListener("beyin:changed", active.changed);
    document.removeEventListener("visibilitychange", active.hidden);
    window.removeEventListener("pagehide", recordVisit);
  }
  active = null;
}
