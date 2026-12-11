// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { post } from "../api.js";
import { el } from "../dom.js";
import { t } from "../i18n.js";

export function compactDialog() {
  let preview;
  let busy = false;
  let request = 0;
  let opener;
  const body = el("div", { class: "stack", "aria-live": "polite" });
  const cancel = el("button", { type: "button", class: "button memory-compact-cancel", onclick: close }, t("memory.compact.cancel"));
  const confirm = el("button", { type: "button", class: "button memory-compact-confirm", disabled: true, onclick: apply }, t("memory.compact.confirm"));
  const again = el("button", { type: "button", class: "button memory-compact-again", hidden: true, onclick: load }, t("memory.compact.again"));
  const root = el("dialog", { id: "memory-compact-dialog", class: "memory-compact-dialog",
    "aria-labelledby": "memory-compact-title", tabindex: "-1" },
  el("h2", { id: "memory-compact-title" }, t("memory.compact.title")), body,
  el("p", { class: "memory-compact-note" }, t("memory.compact.parallel")),
  el("div", { class: "first-run-actions" }, cancel, again, confirm));

  function close() { if (!busy) root.close(); }
  function setBusy(value) {
    busy = value;
    root.setAttribute("aria-busy", String(value));
    cancel.disabled = again.disabled = value;
    const actionable = Object.values(preview?.files || {}).filter(file => ["planned", "needs_rewrite"].includes(file.status));
    confirm.disabled = value || preview?.status !== "dry_run" || !actionable.length;
    confirm.textContent = t(actionable.length && actionable.every(file => file.status === "needs_rewrite")
      ? "memory.compact.confirmBackup" : "memory.compact.confirm");
  }

  function row(name, file, applied) {
    const values = { entries: file.moved_entries ?? 0, before: file.chars ?? "?",
      after: file.chars_after ?? "?", limit: file.limit ?? "?" };
    const key = file.status === "planned" ? "planned" : file.status === "compacted" ? "done"
      : file.status === "needs_rewrite" ? "needsRewrite" : file.status === "needs_attention" ? "attention"
        : file.status === "conflict" ? "stale" : "within";
    const item = el("li", { class: "memory-compact-file", "data-status": file.status },
      el("strong", {}, name), el("p", {}, t(`memory.compact.${key}`, values)));
    if (!applied && file.decisions_planned) item.append(el("p", {}, t("memory.compact.decisions", { count: file.decisions_planned })));
    if (!applied && file.status === "planned" && file.within_limit_after === false) {
      item.append(el("p", {}, t("memory.compact.stillOver")));
    }
    const original = preview?.files?.[name];
    if (applied && (file.status === "needs_rewrite" || (file.status === "compacted" && original?.within_limit_after === false))) {
      const text = t("memory.compact.agentText", { file: name,
        chars: file.status === "needs_rewrite" ? file.chars_after ?? file.chars : file.chars_after,
        limit: file.limit });
      const area = el("textarea", { class: "memory-compact-agent", readonly: true,
        "aria-label": t("memory.compact.agentLabel"), rows: 6 });
      area.value = text;
      const status = el("small", { role: "status" });
      const copy = el("button", { type: "button", class: "button memory-compact-copy", onclick: async () => {
        copy.disabled = true;
        try {
          if (!navigator.clipboard?.writeText) throw new Error("clipboard_unavailable");
          await navigator.clipboard.writeText(text);
          if (root.open) status.textContent = t("handoff.copied");
        } catch {
          if (root.open) { area.focus(); area.select(); status.textContent = t("handoff.fallback"); }
        } finally { copy.disabled = false; }
      } }, t("memory.compact.copy"));
      item.append(area, copy, status);
    }
    return item;
  }

  function show(result, applied = false) {
    const stale = result.status === "conflict" || Object.values(result.files || {}).some(file => file.status === "conflict");
    body.replaceChildren(el("p", {}, t("memory.compact.archive")),
      el("ul", { class: "stack" }, Object.entries(result.files || {}).map(([name, file]) => row(name, file, applied))));
    if (stale) body.prepend(el("p", { role: "alert" }, t("memory.compact.stale")));
    again.hidden = !applied || !stale;
    confirm.hidden = applied;
  }

  function failure(error) {
    const key = ["compact_stale", "compact_nothing"].includes(error.code) ? "stale" : "error";
    body.replaceChildren(el("p", { role: "alert" }, t(`memory.compact.${key}`)));
    confirm.hidden = true;
    again.hidden = false;
  }

  async function load() {
    const current = ++request;
    preview = null;
    confirm.hidden = false;
    again.hidden = true;
    setBusy(true);
    body.replaceChildren(el("p", {}, t("state.loading")));
    try {
      const result = await post("/api/v1/memory/compact/preview", {});
      if (current !== request || !root.open) return;
      preview = result;
      show(result);
    } catch (error) { if (current === request && root.open) failure(error); }
    finally { if (current === request && root.open) setBusy(false); }
  }

  async function apply() {
    if (busy || confirm.disabled) return;
    const current = ++request;
    setBusy(true);
    try {
      const result = await post("/api/v1/memory/compact", { token: preview.token });
      if (current === request && root.open) show(result, true);
    } catch (error) { if (current === request && root.open) failure(error); }
    finally { if (current === request && root.open) setBusy(false); }
  }

  root.addEventListener("cancel", event => { event.preventDefault(); close(); });
  root.addEventListener("close", () => {
    request++;
    opener?.focus();
    document.dispatchEvent(new CustomEvent("beyin:changed", { detail: { memoryCompact: true } }));
  });
  return { root, open() { opener = document.activeElement; root.showModal(); void load(); },
    destroy() { request++; root.remove(); } };
}
