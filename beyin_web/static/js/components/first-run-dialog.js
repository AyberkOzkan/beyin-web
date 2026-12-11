// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { get, post } from "../api.js";
import { el, icon } from "../dom.js";
import { t, formatDate } from "../i18n.js";
import { requestBackupPassword } from "./vault-switcher.js";

export function firstRunDialog({ onDone = () => {} } = {}) {
  let newest;
  let selected;
  let busy = false;
  let restored = false;
  let opener;
  const description = el("p", { class: "first-run-description" });
  const error = el("p", { class: "first-run-error", role: "alert", hidden: true });
  const success = el("p", { class: "first-run-success", role: "status", hidden: true });
  const cards = [ ["open", "book-open"], ["restore", "refresh-cw"] ].map(([name, symbol]) =>
    el("button", { type: "button", class: "first-run-choice", "data-choice": name, "aria-pressed": "false",
      onclick: () => {
        selected = name;
        cards.forEach(card => card.setAttribute("aria-pressed", String(card.dataset.choice === name)));
        proceed.disabled = busy;
      } }, icon(symbol), el("span", {}, el("strong", {}, t(`backup.firstRun.${name}.title`)),
      el("span", {}, t(`backup.firstRun.${name}.description`)))));
  const choices = el("div", { class: "first-run-choices" }, cards);
  const later = el("button", { type: "button", class: "button first-run-later", onclick: dismiss }, t("backup.firstRun.later"));
  const proceed = el("button", { type: "button", class: "button first-run-proceed", disabled: true, onclick: run }, t("backup.firstRun.continue"));
  const done = el("button", { type: "button", class: "button first-run-done", hidden: true, onclick: close }, t("backup.firstRun.done"));
  const root = el("dialog", { class: "first-run-dialog", "aria-labelledby": "first-run-title", tabindex: "-1" },
    el("h2", { id: "first-run-title" }, t("backup.firstRun.title")), description, choices, error, success,
    el("div", { class: "first-run-actions" }, later, proceed, done));
  root.addEventListener("cancel", event => {
    event.preventDefault();
    if (restored) close();
    else void dismiss();
  });
  root.addEventListener("close", () => { opener?.focus(); onDone(); });
  root.addEventListener("keydown", event => {
    if (event.key !== "Tab") return;
    const buttons = [...root.querySelectorAll("button:not(:disabled)")].filter(button => button.getClientRects().length);
    event.preventDefault();
    if (!buttons.length) { root.focus(); return; }
    const current = buttons.indexOf(document.activeElement);
    const next = current < 0 ? (event.shiftKey ? buttons.length - 1 : 0)
      : (current + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length;
    buttons[next].focus();
  });

  function close() { root.close(); }

  function setBusy(value) {
    busy = value;
    cards.forEach(card => { card.disabled = value; });
    later.disabled = value;
    proceed.disabled = value || !selected;
    root.setAttribute("aria-busy", String(value));
  }

  function showError(failure) {
    const code = ["backup_unverified", "backup_unsafe", "timeout", "backup_failed", "not_found", "read_only", "restore_target_exists"].includes(failure.code)
      ? failure.code : "backup_failed";
    error.textContent = t(`backup.error.${code}`);
    error.hidden = false;
  }

  async function dismiss() {
    if (busy) return;
    error.hidden = true;
    setBusy(true);
    try {
      await post("/api/v1/backups/first-run/dismiss");
      close();
    } catch (failure) {
      // The shared JSON client rejects an empty 204; confirm dismissal before closing.
      if (failure.code === "invalid_response") {
        try {
          const pulse = await get("/api/v1/pulse");
          if (pulse.first_run === null) { close(); return; }
        } catch { /* Keep the dialog open when dismissal cannot be confirmed. */ }
      }
      showError(failure);
    }
    finally { setBusy(false); }
  }

  async function run() {
    if (busy || !selected) return;
    error.hidden = true;
    setBusy(true);
    try {
      const endpoint = `/api/v1/backups/${encodeURIComponent(newest.id)}/${selected}`;
      let result;
      try { result = await post(endpoint); }
      catch (failure) {
        // A password-locked backup answers password_required before any work is done.
        if (failure.code !== "password_required") throw failure;
        result = await requestBackupPassword(value => post(endpoint, { password: value }),
          { restore: selected === "restore" });
      }
      if (selected === "open") { location.href = result.url; return; }
      restored = true;
      choices.hidden = description.hidden = later.hidden = proceed.hidden = true;
      success.textContent = t("backup.firstRun.success", { vault_name: result.vault_name });
      success.hidden = done.hidden = false;
      done.focus();
    } catch (failure) { if (failure.code !== "cancelled") showError(failure); }
    finally { setBusy(false); }
  }

  function show(firstRun) {
    newest = firstRun.newest;
    opener = document.activeElement;
    description.replaceChildren(
      el("code", {}, firstRun.dir), t("backup.firstRun.summary", { count: firstRun.count }),
      el("strong", {}, newest.label), t("backup.firstRun.date", { date: newest.created_at ? formatDate(newest.created_at) : t("backup.firstRun.unknownDate") }));
    root.showModal();
  }

  return { root, show };
}
