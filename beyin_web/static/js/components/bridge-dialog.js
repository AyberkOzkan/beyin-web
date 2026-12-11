// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { get, post } from "../api.js";
import { el, icon } from "../dom.js";
import { t } from "../i18n.js";

const agentName = harness => harness === "claude" ? "Claude Code" : "Codex";
const errorCodes = new Set(["bridge_other_vault", "bridge_unidentified", "bridge_existing", "bridge_config_invalid",
  "bridge_config_changed", "bridge_not_installed", "bridge_failed", "bridge_stale", "beyin_unavailable",
  "read_only", "root_missing", "bad_request", "bad_root", "unauthorized"]);

export function bridgeDialog() {
  let generation = 0;
  let opener;
  const content = el("div", { class: "bridge-content" });
  const message = el("p", { class: "bridge-message", role: "status" });
  const dialog = el("dialog", { id: "bridge-dialog", class: "bridge-dialog", "aria-labelledby": "bridge-title" },
    el("div", { class: "drawer-heading" }, el("h2", { id: "bridge-title" }, t("settings.bridge.title")),
      el("button", { type: "button", class: "icon-button", "aria-label": t("action.close"), onclick: () => dialog.close() }, icon("x"))),
    message, content);
  const button = (label, className, onclick) => el("button", { type: "button", class: `button ${className}`, onclick }, t(label));
  const errorMessage = error => t(`bridge.error.${errorCodes.has(error.code) ? error.code : "bridge_failed"}`);

  function showError(error, target = message) {
    target.setAttribute("role", "alert");
    target.textContent = errorMessage(error);
  }

  function renderRow(side, harness, state) {
    const row = el("li", { class: "bridge-row", "data-side": side, "data-harness": harness });
    const editor = el("div", { class: "bridge-editor" });
    const statusKey = !state.installed ? "none" : !state.vault_matches ? "otherVault" :
      ["other", "mixed"].includes(state.kind) ? "other" : "installed";
    row.append(el("div", { class: "row" }, el("strong", {}, agentName(harness)),
      el("span", { class: "bridge-status badge" }, t(`bridge.status.${statusKey}`, { count: state.roots.length }))),
      el("ul", { class: "bridge-installed-roots" }, state.roots.map(root => el("li", {}, el("code", {}, root)))),
      button("bridge.edit", "bridge-edit", () => edit(side, harness, state, editor)));
    if (state.installed && state.kind !== "other") {
      row.append(button("bridge.remove", "bridge-remove", () => {
        content.querySelectorAll(".bridge-editor").forEach(node => node.replaceChildren());
        editor.replaceChildren(el("p", {}, t("bridge.removeConfirm", { agent: agentName(harness), config: state.config })),
          button("bridge.remove", "bridge-remove-confirm", async event => {
            const trigger = event.currentTarget;
            const pendingGeneration = generation;
            trigger.disabled = true;
            try {
              const result = await post("/api/v1/bridges/uninstall", { side, harness });
              if (!dialog.open || generation !== pendingGeneration) return;
              row.replaceWith(renderRow(side, harness, result));
              message.textContent = t("bridge.removed");
            } catch (error) { if (dialog.open && generation === pendingGeneration) showError(error); }
            finally { trigger.disabled = false; }
          }), button("bridge.cancel", "bridge-cancel", () => editor.replaceChildren()));
      }));
    }
    if (["other", "mixed"].includes(state.kind)) row.append(el("p", { class: "muted" }, t("bridge.otherHint")));
    row.append(editor);
    return row;
  }

  function edit(side, harness, state, editor) {
    content.querySelectorAll(".bridge-editor").forEach(node => node.replaceChildren());
    let revision = 0;
    const roots = el("ul", { class: "bridge-roots" });
    const previewArea = el("div", { class: "bridge-preview-area" });
    const editorError = el("p", { role: "alert" });
    const invalidate = () => { revision += 1; previewArea.replaceChildren(); editorError.textContent = ""; };
    function addRoot(value = "") {
      invalidate();
      const field = el("input", { type: "text", value, maxlength: "4096", "aria-label": t("bridge.rootLabel") });
      const rootError = el("small", { role: "alert" });
      const item = el("li", {}, field, button("bridge.rootRemove", "bridge-root-remove", () => { item.remove(); invalidate(); }), rootError);
      field.addEventListener("input", () => { rootError.textContent = ""; invalidate(); });
      roots.append(item);
    }
    (state.roots.length ? state.roots : [""]).forEach(addRoot);
    editor.replaceChildren(el("p", {}, t("bridge.rootsHint")), roots,
      button("bridge.rootAdd", "bridge-root-add", () => {
        if (roots.children.length < 16) addRoot();
        else editorError.textContent = t("bridge.root.root_too_many");
      }),
      button("bridge.preview", "bridge-preview", async event => {
        const trigger = event.currentTarget;
        const pendingRevision = revision;
        const pendingGeneration = generation;
        const values = [...roots.querySelectorAll("input")].map(input => input.value);
        roots.querySelectorAll("small").forEach(node => { node.textContent = ""; });
        editorError.textContent = "";
        trigger.disabled = true;
        previewArea.replaceChildren();
        try {
          const preview = await post("/api/v1/bridges/preview", { side, harness, roots: values });
          if (!dialog.open || pendingGeneration !== generation || revision !== pendingRevision || !editor.isConnected) return;
          showPreview(preview, side, harness, editor, previewArea);
        } catch (error) {
          if (!dialog.open || pendingGeneration !== generation || revision !== pendingRevision) return;
          const detail = error.body?.error || error.data?.error || error.details?.error || error.details || error;
          const index = detail.index ?? error.index;
          const reason = detail.reason ?? error.reason;
          if (error.code === "bad_root" && Number.isInteger(index) && roots.children[index]) {
            roots.children[index].querySelector("small").textContent = t(`bridge.root.${reason}`);
          } else showError(error, editorError);
        } finally { trigger.disabled = false; }
      }), editorError, previewArea);
  }

  function showPreview(preview, side, harness, editor, area) {
    const replacement = ["other", "mixed"].includes(preview.existing.kind);
    const checkbox = el("input", { id: "bridge-replace", type: "checkbox" });
    const install = button("bridge.install", "bridge-install", async event => {
      const trigger = event.currentTarget;
      trigger.disabled = true;
      const pendingGeneration = generation;
      try {
        const result = await post("/api/v1/bridges/install", { token: preview.token, replace_existing: checkbox.checked });
        if (!dialog.open || generation !== pendingGeneration || !editor.isConnected) return;
        editor.closest(".bridge-row").replaceWith(renderRow(side, harness, result));
        message.setAttribute("role", "status");
        message.textContent = t("bridge.installed");
      } catch (error) {
        if (!dialog.open || generation !== pendingGeneration) return;
        if (error.code === "bridge_stale") message.textContent = t("bridge.stale");
        else showError(error);
        area.replaceChildren();
      }
    });
    install.disabled = replacement;
    checkbox.addEventListener("change", () => { install.disabled = !checkbox.checked; });
    area.replaceChildren(el("code", { class: "bridge-config" }, preview.config),
      el("p", { class: "bridge-counts" }, t("bridge.counts", preview)),
      el("details", {}, el("summary", {}, t("bridge.hooks")), el("pre", {}, JSON.stringify(preview.hooks, null, 2))),
      el("p", {}, t("bridge.backup")),
      ...(replacement ? [el("label", { for: "bridge-replace" }, checkbox, t("bridge.replace"))] : []), install);
  }

  async function load() {
    const pending = ++generation;
    content.textContent = t("bridge.loading");
    try {
      const data = await get("/api/v1/bridges");
      if (!dialog.open || pending !== generation) return;
      content.replaceChildren(...["wsl", "windows"].map(side => {
        const host = data[side];
        if (side === "windows" && !host.available) return el("p", { class: "bridge-windows-unavailable" }, t("bridge.windows.unavailable"));
        const section = el("section", { class: "bridge-side", "data-side": side }, el("h3", {}, t(`bridge.side.${side}`)));
        if (!host.available) section.append(el("p", {}, t("bridge.error.beyin_unavailable")));
        else section.append(el("ul", { class: "bridge-agents" }, ["claude", "codex"].map(harness => renderRow(side, harness, host[harness]))));
        return section;
      }));
    } catch (error) {
      if (!dialog.open || pending !== generation) return;
      content.replaceChildren(el("p", { role: "alert" }, errorMessage(error)), button("bridge.retry", "bridge-retry", () => void load()));
    }
  }

  dialog.addEventListener("close", () => { generation += 1; content.replaceChildren(); opener?.focus(); });
  dialog.addEventListener("click", event => {
    if (event.target !== dialog) return;
    const bounds = dialog.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) dialog.close();
  });
  return { root: dialog, open: () => {
    if (dialog.open) return;
    if (!document.querySelector("link[data-bridge-style]")) document.head.append(el("link", {
      rel: "stylesheet", href: "/static/css/bridge.css", "data-bridge-style": "true",
    }));
    opener = document.activeElement;
    message.textContent = "";
    dialog.showModal();
    void load();
  } };
}
