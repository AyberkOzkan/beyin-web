// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { get } from "../api.js";
import { el, icon } from "../dom.js";
import { t } from "../i18n.js";
import { searchFold } from "../fold.js";
import { debounce, requestGate } from "../pages/search-model.js";

const recordIcons = { task: "list-todo", knowledge: "book-open", fact: "book-open", receipt: "scroll-text", memory: "brain" };
const matches = (value, query) => searchFold(value).split(/[^\p{L}\p{N}]+/u).some(word => word.startsWith(query));

export function quickJumpRows(query, pages, projects, records) {
  const value = query.trim();
  const folded = searchFold(value);
  const rows = pages.filter(page => !folded || matches(page.title, folded))
    .slice(0, folded ? 3 : pages.length).map(page => ({ ...page, kind: "page" }));
  rows.push(...projects.filter(project => !folded || matches(project.name, folded) || matches(project.title, folded))
    .slice(0, 5).map(project => ({ title: project.title || project.name, href: `#/projeler/${encodeURIComponent(project.name)}`, icon: "folder-kanban", kind: "project" })));
  if (value.length >= 2) rows.push(...records.slice(0, 8).map(record => ({ title: record.title, href: `#/not/${encodeURIComponent(record.rid)}`, icon: recordIcons[record.kind] || "file-text", kind: record.kind === "fact" ? "knowledge" : record.kind })));
  if (value) rows.push({ query: value, href: `#/arama?q=${encodeURIComponent(value)}`, icon: "search", kind: "search" });
  return rows;
}

export function quickJump({ pages }) {
  let opener;
  let projects = [];
  let records = [];
  let rows = [];
  let selected = 0;
  let dirty = true;
  let projectRequest;
  let failed = false;
  const gate = requestGate();
  const input = el("input", { type: "search", role: "combobox", autocomplete: "off", placeholder: t("quickJump.placeholder"),
    "aria-label": t("quickJump.title"), "aria-expanded": "false", "aria-controls": "quick-jump-list", "aria-autocomplete": "list" });
  const list = el("div", { id: "quick-jump-list", role: "listbox", "aria-label": t("quickJump.title") });
  const dialog = el("dialog", { class: "quick-jump", "aria-labelledby": "quick-jump-title" },
    el("h2", { id: "quick-jump-title", class: "quick-jump-heading" }, t("quickJump.title")), input, list);

  function select(index) {
    selected = rows.length ? (index + rows.length) % rows.length : 0;
    list.querySelectorAll('[role="option"]').forEach((option, i) => option.setAttribute("aria-selected", String(i === selected)));
    if (rows.length) {
      input.setAttribute("aria-activedescendant", `quick-jump-option-${selected}`);
      list.querySelector(`#quick-jump-option-${selected}`)?.scrollIntoView({ block: "nearest" });
    } else input.removeAttribute("aria-activedescendant");
  }

  function go(row) {
    if (!row) return;
    location.hash = row.href;
    close();
  }

  function draw() {
    rows = quickJumpRows(input.value, pages, projects, records);
    const options = rows.map((row, index) => el("div", { id: `quick-jump-option-${index}`, class: "quick-jump-row", role: "option",
      "aria-selected": "false", "data-kind": row.kind, "data-href": row.href, onclick: () => go(row) }, icon(row.icon),
      el("span", { class: "quick-jump-label" }, row.kind === "search" ? t("quickJump.search", { query: row.query }) : row.title),
      el("span", { class: "quick-jump-kind" }, row.kind === "search" ? "" : t(`quickJump.${["page", "project", "task", "note", "knowledge"].includes(row.kind) ? row.kind : "note"}`))));
    if (failed) options.splice(Math.max(0, options.length - 1), 0, el("p", { class: "quick-jump-message", role: "status" }, t("quickJump.error")));
    if (!rows.length) options.push(el("p", { class: "quick-jump-message", role: "status" }, t("quickJump.empty")));
    list.replaceChildren(...options);
    select(0);
  }

  const searchRecords = debounce(async (query, current) => {
    try {
      const result = await get("/api/v1/search", { q: query, mode: "local", limit: 8 });
      if (!current() || !dialog.open) return;
      records = Array.isArray(result.results) ? result.results : [];
    } catch {
      if (!current() || !dialog.open) return;
      failed = true;
    }
    draw();
  }, 150);

  input.addEventListener("input", () => {
    searchRecords.cancel();
    const current = gate.issue();
    records = [];
    failed = false;
    draw();
    const query = input.value.trim();
    if (query.length >= 2) searchRecords(query, current);
  });
  input.addEventListener("keydown", event => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      select(selected + (event.key === "ArrowDown" ? 1 : -1));
    } else if (event.key === "Enter") {
      event.preventDefault();
      go(rows[selected]);
    }
  });
  function reset() {
    searchRecords.cancel();
    gate.invalidate();
    input.value = "";
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
    records = [];
    failed = false;
    opener?.focus();
  }
  function close() {
    if (dialog.open) { dialog.close(); reset(); }
  }
  function open() {
    if (dialog.open) return;
    opener = document.getElementById("global-search") || document.activeElement;
    dialog.showModal();
    input.setAttribute("aria-expanded", "true");
    draw();
    input.focus();
    if (dirty && !projectRequest) {
      dirty = false;
      projectRequest = get("/api/v1/projects").then(result => {
        projects = Array.isArray(result.projects) ? result.projects : [];
        if (dialog.open) draw();
      }).catch(() => { dirty = true; }).finally(() => { projectRequest = undefined; });
    }
  }
  dialog.addEventListener("cancel", event => { event.preventDefault(); close(); });
  dialog.addEventListener("close", () => { if (!dialog.open && input.getAttribute("aria-expanded") === "true") reset(); });
  dialog.addEventListener("click", event => {
    if (event.target !== dialog) return;
    const bounds = dialog.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) close();
  });
  document.addEventListener("beyin:changed", () => { dirty = true; });
  return { root: dialog, open, close, toggle: () => dialog.open ? close() : open() };
}
