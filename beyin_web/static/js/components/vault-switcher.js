// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { get, post } from "../api.js";
import { el, icon } from "../dom.js";
import { t, formatDate, formatTime } from "../i18n.js";
import { statusDot } from "./index.js";
import { switcherRows, lastBackupAge } from "./vault-switcher-model.js";

export function vaultSwitcher({ onError = () => {} } = {}) {
  let pulse;
  let listing = null;
  let request = 0;
  let viewMode;
  let running = false;
  const entries = new Map();
  const mark = el("span", { class: "vault-mark" });
  const name = el("strong", {});
  const records = el("p", { id: "vault-records" });
  const viewDate = el("p", { class: "vault-view-date muted", hidden: true });
  const scan = el("span", { class: "muted" });
  const scanDate = el("small", {});
  const rows = el("div", { class: "vault-switch", role: "group", "aria-label": t("backup.switch.label") });
  const remainingRows = el("div", { class: "vault-switch vault-switch-remaining" });
  const allBackups = el("details", { class: "vault-all-backups", hidden: true },
    el("summary", {}, t("backup.switch.all")), remainingRows);
  const result = el("small", { class: "vault-backup-result", role: "status", hidden: true });
  const age = el("small", { class: "vault-backup-age muted" });
  const backupText = el("span", {}, t("backup.now"));
  const backupButton = el("button", { type: "button", class: "vault-backup-button", onclick: create },
    icon("shield-check"), backupText);
  const actions = el("div", { class: "vault-backup-actions" },
    el("div", { class: "vault-backup-toolbar" }, backupButton, age), result);
  const popup = el("div", { id: "vault-switcher-popover", class: "vault-popover", popover: "auto", role: "dialog",
    "aria-label": t("backup.switch.label") }, viewDate, rows, allBackups, actions);
  const triggerLabel = el("span", {}, t("backup.switch.button"));
  const trigger = el("button", { type: "button", class: "vault-trigger", popovertarget: "vault-switcher-popover",
    "aria-label": t("backup.switch.label"), "aria-haspopup": "dialog", "aria-expanded": "false" },
    icon("shield-check"), triggerLabel);
  const root = el("div", { class: "vault-switcher" },
    el("p", { class: "vault-name" }, mark, name),
    el("div", { class: "vault-summary" }, records, el("p", { class: "vault-scan" }, scan, scanDate)), trigger, popup);
  popup.addEventListener("toggle", () => {
    trigger.setAttribute("aria-expanded", String(popup.matches(":popover-open")));
  });

  function text(node, value) {
    if (node.textContent !== value) node.textContent = value;
  }

  function backupAge() {
    const days = lastBackupAge(listing?.last, new Date());
    if (days == null) return null;
    return days === 0 ? t("backup.age.today") : days === 1
      ? t("backup.age.yesterday") : t("backup.age.days", { count: days });
  }

  function updateAge() {
    const label = backupAge();
    text(age, label == null ? t("backup.last.none") : t("backup.last", { age: label }));
    text(triggerLabel, label == null ? t("backup.switch.button") : t("backup.switch.buttonAge", { age: label }));
  }

  function renderRows() {
    const active = new Set();
    const models = switcherRows(pulse, listing);
    // The compact model caps each batch; the disclosure still exposes the full listing.
    for (let offset = 5; offset < (listing?.items?.length ?? 0); offset += 5) {
      models.push(...switcherRows(pulse, { items: listing.items.slice(offset, offset + 5) }).slice(1));
    }
    allBackups.hidden = models.length <= 4;
    if (allBackups.hidden) allBackups.open = false;
    models.forEach((row, index) => {
      const key = `${row.kind}:${row.id}`;
      active.add(key);
      let entry = entries.get(key);
      if (!entry) {
        const label = el("span", {});
        const error = el("small", { class: "vault-switch-error", role: "alert", hidden: true });
        const button = el("button", { type: "button", onclick: () => open(entry) },
          icon(row.kind === "home" ? "house" : "layers"), label);
        entry = { root: el("div", { class: "vault-switch-row" }, button, error), button, label, error, busy: false };
        entries.set(key, entry);
      }
      entry.row = row;
      text(entry.label, row.kind === "home" ? t("backup.switch.here")
        : `${row.label} · ${formatDate(row.date, { day: "numeric", month: "short" })}`);
      if (row.current) entry.button.setAttribute("aria-current", "true");
      else entry.button.removeAttribute("aria-current");
      entry.button.disabled = row.current || entry.busy;
      const container = index <= 3 ? rows : remainingRows;
      const position = index <= 3 ? index : index - 4;
      if (container.children[position] !== entry.root) container.insertBefore(entry.root, container.children[position] ?? null);
    });
    for (const [key, entry] of entries) {
      if (!active.has(key)) { entry.root.remove(); entries.delete(key); }
    }
    updateAge();
  }

  async function refresh() {
    const current = ++request;
    let next = null;
    try { next = await get("/api/v1/backups"); } catch { /* Listing failures leave the home row available. */ }
    if (current !== request) return;
    listing = next;
    renderRows();
  }

  async function open(entry) {
    if (entry.busy || entry.row.current) return;
    if (entry.row.kind === "home") {
      if (pulse?.backup_view) location.href = pulse.backup_view.home;
      return;
    }
    entry.busy = true;
    entry.button.disabled = true;
    entry.button.setAttribute("aria-busy", "true");
    entry.error.hidden = true;
    try {
      const { url } = await post(`/api/v1/backups/${encodeURIComponent(entry.row.id)}/open`);
      location.href = url;
    } catch (error) {
      const code = ["backup_unverified", "backup_unsafe", "timeout", "backup_failed", "not_found"].includes(error.code)
        ? error.code : "backup_failed";
      text(entry.error, t(`backup.error.${code}`));
      entry.error.hidden = false;
      onError(error);
    } finally {
      entry.busy = false;
      entry.button.disabled = entry.row.current;
      entry.button.removeAttribute("aria-busy");
    }
  }

  async function create() {
    if (running || pulse?.backup_view) return;
    running = true;
    backupButton.disabled = true;
    backupButton.setAttribute("aria-busy", "true");
    text(backupText, t("backup.running"));
    result.hidden = true;
    try {
      await post("/api/v1/backups");
      await refresh();
      result.setAttribute("role", "status");
      text(result, t("backup.done"));
    } catch (error) {
      result.setAttribute("role", "alert");
      text(result, t(error.code === "backup_busy" ? "backup.error.backup_busy" : "backup.error.backup_failed"));
      onError(error);
    } finally {
      running = false;
      backupButton.disabled = false;
      backupButton.removeAttribute("aria-busy");
      text(backupText, t("backup.now"));
      result.hidden = false;
    }
  }

  function update(data) {
    pulse = data;
    const view = data.backup_view;
    if (viewMode !== Boolean(view)) {
      viewMode = Boolean(view);
      mark.replaceChildren(view ? icon("layers") : statusDot("active", t("shell.local")));
      if (view) actions.remove();
      else if (!popup.contains(actions)) popup.append(actions);
    }
    text(name, view ? view.label : data.vault_name);
    if (records.dataset.count !== String(data.records)) records.dataset.count = String(data.records);
    text(records, t("shell.recordCount", { count: data.records }));
    viewDate.hidden = !view;
    if (view) text(viewDate, t("backup.viewDate", { date: formatDate(view.created_at) }));
    text(scan, t("shell.lastScan", { time: formatTime(data.scanned_at) }));
    text(scanDate, formatDate(data.scanned_at));
    renderRows();
  }

  document.addEventListener("beyin:changed", refresh);
  renderRows();
  void refresh();
  return { root, update };
}
