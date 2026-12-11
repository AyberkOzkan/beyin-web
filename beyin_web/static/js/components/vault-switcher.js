// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { ApiError, get, post, requestHeaders, parse } from "../api.js";
import { el, icon } from "../dom.js";
import { t, formatDate, formatTime } from "../i18n.js";
import { statusDot } from "./index.js";
import { switcherRows, lastBackupAge } from "./vault-switcher-model.js";

export function requestBackupPassword(operation, { restore = false, parent = document.body } = {}) {
  return new Promise((resolve, reject) => {
    const opener = document.activeElement;
    let busy = false;
    let completed = false;
    const field = el("input", { id: "backup-open-password", type: "password", autocomplete: "current-password" });
    const error = el("small", { role: "alert", class: "first-run-error", hidden: true });
    const cancel = el("button", { type: "button", class: "button backup-password-cancel", onclick: () => dialog.close() }, t("backup.create.cancel"));
    const confirm = el("button", { type: "button", class: "button backup-password-confirm", onclick: submit },
      t(restore ? "backup.password.restore" : "backup.password.open"));
    const dialog = el("dialog", { id: "backup-password-dialog", class: "backup-password-dialog",
      "aria-labelledby": "backup-password-title" },
    el("h2", { id: "backup-password-title" }, t("backup.password.title")),
    el("label", { for: field.id }, t("backup.create.password")), field, error,
    el("div", { class: "first-run-actions" }, cancel, confirm));
    async function submit() {
      if (busy) return;
      busy = cancel.disabled = confirm.disabled = true;
      error.hidden = true;
      try {
        const value = await operation(field.value);
        completed = true;
        field.value = "";
        dialog.close();
        resolve(value);
      } catch (failure) {
        const code = ["backup_password", "password_required", "encryption_unavailable", "backup_unverified",
          "backup_unsafe", "timeout", "not_found", "restore_target_exists"].includes(failure.code)
          ? failure.code : "backup_failed";
        error.textContent = t(`backup.error.${code}`);
        error.hidden = false;
        field.focus();
        field.select();
      } finally {
        busy = cancel.disabled = confirm.disabled = false;
      }
    }
    field.addEventListener("keydown", event => { if (event.key === "Enter") { event.preventDefault(); void submit(); } });
    dialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
    dialog.addEventListener("close", () => {
      field.value = "";
      dialog.remove();
      if (opener?.isConnected) {
        const popover = opener.closest("[popover]");
        if (popover && !popover.matches(":popover-open")) popover.showPopover();
        opener.focus();
      }
      if (!completed) reject(new ApiError("cancelled", "cancelled"));
    });
    parent.append(dialog);
    dialog.showModal();
    field.focus();
  });
}

export function vaultSwitcher({ onError = () => {} } = {}) {
  let pulse;
  let listing = null;
  let request = 0;
  let viewMode;
  let running = false;
  let deleteEntry;
  let deleting = false;
  let deleted = false;
  let downloadEntry;
  let downloading = false;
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
  const backupButton = el("button", { type: "button", class: "vault-backup-button", onclick: askCreate },
    icon("shield-check"), backupText);
  const uploadText = el("span", {}, t("backup.upload"));
  const uploadButton = el("button", { type: "button", class: "vault-upload-button", onclick: () => fileInput.click() },
    icon("upload"), uploadText);
  const fileInput = el("input", { type: "file", accept: ".zip,.bwenc,application/zip,application/octet-stream", hidden: true, onchange: upload });
  const limit = el("small", { class: "vault-backup-limit", hidden: true }, t("backup.limit"));
  const toolbar = el("div", { class: "vault-backup-toolbar" }, backupButton, uploadButton, age);
  const syncText = el("span", {});
  const syncWarning = el("p", { class: "vault-backup-sync", role: "note", hidden: true }, icon("triangle-alert"), syncText);
  const actions = el("div", { class: "vault-backup-actions" },
    syncWarning, toolbar, fileInput, limit, result);
  const popup = el("div", { id: "vault-switcher-popover", class: "vault-popover", popover: "auto", role: "dialog",
    "aria-label": t("backup.switch.label") }, viewDate, rows, allBackups, actions);
  const triggerLabel = el("span", {}, t("backup.switch.button"));
  const trigger = el("button", { type: "button", class: "vault-trigger", popovertarget: "vault-switcher-popover",
    "aria-label": t("backup.switch.label"), "aria-haspopup": "dialog", "aria-expanded": "false" },
    icon("shield-check"), triggerLabel);
  const root = el("div", { class: "vault-switcher" },
    el("p", { class: "vault-name" }, mark, name),
    el("div", { class: "vault-summary" }, records, el("p", { class: "vault-scan" }, scan, scanDate)), trigger, popup);
  const deleteBody = el("p", {});
  const deleteError = el("small", { role: "alert", class: "first-run-error", hidden: true });
  const cancelDelete = el("button", { type: "button", class: "button backup-delete-cancel", onclick: () => deleteDialog.close() }, t("backup.delete.cancel"));
  const confirmDelete = el("button", { type: "button", class: "button backup-delete-confirm", onclick: removeBackup }, t("backup.delete.confirm"));
  const deleteDialog = el("dialog", { id: "backup-delete-dialog", class: "backup-delete-dialog",
    "aria-labelledby": "backup-delete-title", "aria-describedby": "backup-delete-body" },
    el("h2", { id: "backup-delete-title" }, t("backup.delete.title")), deleteBody, deleteError,
    el("div", { class: "first-run-actions" }, cancelDelete, confirmDelete));
  deleteBody.id = "backup-delete-body";
  root.append(deleteDialog);
  deleteDialog.addEventListener("cancel", event => { if (deleting) event.preventDefault(); });
  deleteDialog.addEventListener("close", () => {
    if (!deleted && deleteEntry?.deleteButton?.isConnected) {
      if (!popup.matches(":popover-open")) popup.showPopover();
      deleteEntry.deleteButton.focus();
    } else trigger.focus();
  });
  const downloadBody = el("p", { id: "backup-download-body" });
  const downloadError = el("small", { role: "alert", class: "first-run-error", hidden: true });
  const cancelDownload = el("button", { type: "button", class: "button backup-download-cancel", onclick: () => downloadDialog.close() }, t("backup.download.cancel"));
  const confirmDownload = el("button", { type: "button", class: "button backup-download-confirm", onclick: downloadBackup }, t("backup.download.confirm"));
  const downloadDialog = el("dialog", { id: "backup-download-dialog", class: "backup-download-dialog",
    "aria-labelledby": "backup-download-title", "aria-describedby": "backup-download-body" },
    el("h2", { id: "backup-download-title" }, t("backup.download.title")), downloadBody, downloadError,
    el("div", { class: "first-run-actions" }, cancelDownload, confirmDownload));
  root.append(downloadDialog);
  const excludePrivate = el("input", { id: "backup-exclude-private", type: "checkbox" });
  const encrypt = el("input", { id: "backup-encrypt", type: "checkbox", onchange: () => { passwordFields.hidden = !encrypt.checked; } });
  const password = el("input", { id: "backup-password", type: "password", autocomplete: "new-password" });
  const passwordRepeat = el("input", { id: "backup-password-repeat", type: "password", autocomplete: "new-password" });
  const passwordFields = el("div", { class: "stack", hidden: true },
    el("label", { for: password.id }, t("backup.create.password")), password,
    el("label", { for: passwordRepeat.id }, t("backup.create.passwordRepeat")), passwordRepeat,
    el("p", { class: "backup-create-warning" }, t("backup.create.passwordWarning")));
  const encryptionOption = el("div", {},
    el("label", { for: encrypt.id }, encrypt, icon("key-round"), t("backup.create.encrypt")), passwordFields);
  const noEncryption = el("small", { class: "backup-create-no-encryption" }, t("backup.create.encryptionUnavailable"));
  const createError = el("small", { role: "alert", class: "first-run-error", hidden: true });
  const cancelCreate = el("button", { type: "button", class: "button backup-create-cancel", onclick: () => createDialog.close() }, t("backup.create.cancel"));
  const confirmCreate = el("button", { type: "button", class: "button backup-create-confirm", onclick: create }, t("backup.create.confirm"));
  const createDialog = el("dialog", { id: "backup-create-dialog", class: "backup-create-dialog",
    "aria-labelledby": "backup-create-title" },
    el("h2", { id: "backup-create-title" }, t("backup.create.title")),
    el("label", { for: excludePrivate.id }, excludePrivate, t("backup.create.excludePrivate")),
    el("small", {}, t("backup.create.excludePrivateHint")), encryptionOption, noEncryption, createError,
    el("div", { class: "first-run-actions" }, cancelCreate, confirmCreate));
  root.append(createDialog);
  createDialog.addEventListener("cancel", event => { if (running) event.preventDefault(); });
  createDialog.addEventListener("close", () => {
    password.value = passwordRepeat.value = "";
    encrypt.checked = false;
    passwordFields.hidden = true;
    if (!popup.matches(":popover-open")) popup.showPopover();
    trigger.focus();
  });
  downloadDialog.addEventListener("cancel", event => { if (downloading) event.preventDefault(); });
  downloadDialog.addEventListener("close", () => {
    if (downloadEntry?.downloadButton?.isConnected) {
      if (!popup.matches(":popover-open")) popup.showPopover();
      downloadEntry.downloadButton.focus();
    } else trigger.focus();
  });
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

  function updateControls() {
    syncWarning.hidden = !listing?.sync || Boolean(pulse?.backup_view);
    if (!syncWarning.hidden) text(syncText, t("backup.sync", { service: listing.sync }));
    const full = listing != null && listing.items.length >= listing.limit;
    backupButton.disabled = uploadButton.disabled = running || full;
    limit.hidden = !full;
    if (pulse?.read_only || pulse?.backup_view) uploadButton.remove();
    else if (!toolbar.contains(uploadButton)) toolbar.insertBefore(uploadButton, age);
  }

  function errorText(error) {
    if (error.code === "backup_limit") return t("backup.limit");
    const code = ["backup_busy", "backup_exists", "backup_invalid", "backup_too_large", "backup_unsafe",
      "backup_in_use", "backup_minimum", "not_found", "read_only", "password_weak", "password_required", "backup_password", "encryption_unavailable"].includes(error.code) ? error.code : "backup_failed";
    return t(`backup.error.${code}`);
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
      entry.item = listing?.items.find(item => item.id === row.id);
      const encrypted = Boolean(entry.item?.encrypted);
      const glyph = entry.button.querySelector("svg");
      if (glyph) glyph.replaceWith(icon(encrypted ? "lock" : row.kind === "home" ? "house" : "layers"));
      entry.root.title = entry.item?.private_excluded ? t("backup.privateExcluded") : "";
      text(entry.label, row.kind === "home" ? t("backup.switch.here")
        : `${row.label} · ${formatDate(row.date, { day: "numeric", month: "short" })}`);
      entry.button.setAttribute("aria-label", `${entry.label.textContent}${encrypted ? ` · ${t("backup.encrypted")}` : ""}`);
      if (row.current) entry.button.setAttribute("aria-current", "true");
      else entry.button.removeAttribute("aria-current");
      entry.button.disabled = row.current || entry.busy;
      if (row.kind !== "home" && !row.current && !pulse?.backup_view) {
        if (!entry.downloadButton) {
          entry.downloadButton = el("button", { type: "button", class: "vault-download-button", onclick: () => askDownload(entry) }, icon("download"));
        }
        const label = t("backup.download.label", { label: entry.label.textContent });
        entry.downloadButton.setAttribute("aria-label", label);
        entry.downloadButton.title = label;
        if (!entry.root.contains(entry.downloadButton)) entry.root.insertBefore(entry.downloadButton, entry.deleteButton?.parentNode === entry.root ? entry.deleteButton : entry.error);
      } else entry.downloadButton?.remove();
      if (row.kind !== "home" && !row.current && !pulse?.backup_view && !pulse?.read_only) {
        if (!entry.deleteButton) {
          entry.deleteButton = el("button", { type: "button", class: "vault-delete-button", onclick: () => askDelete(entry) }, icon("trash-2"));
        }
        const minimum = (listing?.items.length ?? 0) <= 2;
        const label = minimum ? t("backup.delete.minimum") : t("backup.delete.label", { label: entry.label.textContent });
        entry.deleteButton.setAttribute("aria-disabled", String(minimum));
        entry.deleteButton.setAttribute("aria-label", label);
        entry.deleteButton.title = label;
        if (!entry.root.contains(entry.deleteButton)) entry.root.insertBefore(entry.deleteButton, entry.error);
      } else entry.deleteButton?.remove();
      const container = index <= 3 ? rows : remainingRows;
      const position = index <= 3 ? index : index - 4;
      if (container.children[position] !== entry.root) container.insertBefore(entry.root, container.children[position] ?? null);
    });
    for (const [key, entry] of entries) {
      if (!active.has(key)) { entry.root.remove(); entries.delete(key); }
    }
    updateAge();
    updateControls();
  }

  function askDownload(entry) {
    if (pulse?.backup_view || entry.row.current) return;
    downloadEntry = entry;
    downloadError.hidden = true;
    text(downloadBody, t(entry.item?.encrypted ? "backup.download.bodyEncrypted" : "backup.download.body", { label: entry.label.textContent }));
    downloadDialog.showModal();
    cancelDownload.focus();
  }

  async function downloadBackup() {
    if (downloading) return;
    downloading = cancelDownload.disabled = confirmDownload.disabled = true;
    downloadError.hidden = true;
    try {
      const { url } = await post(`/api/v1/backups/${encodeURIComponent(downloadEntry.row.id)}/download`);
      const link = el("a", { href: url, download: "", hidden: true });
      document.body.append(link);
      link.click();
      link.remove();
      downloadDialog.close();
      result.setAttribute("role", "status");
      text(result, t("backup.download.started", { label: downloadEntry.label.textContent }));
      result.hidden = false;
    } catch (error) {
      const code = ["backup_unverified", "not_found", "read_only"].includes(error.code) ? error.code : "backup_failed";
      text(downloadError, t(`backup.error.${code}`));
      downloadError.hidden = false;
      onError(error);
    } finally {
      downloading = cancelDownload.disabled = confirmDownload.disabled = false;
    }
  }

  function askDelete(entry) {
    if ((listing?.items.length ?? 0) <= 2 || pulse?.backup_view || pulse?.read_only || entry.row.current) return;
    deleteEntry = entry;
    deleted = false;
    deleteError.hidden = true;
    text(deleteBody, t("backup.delete.body", { label: entry.label.textContent }));
    deleteDialog.showModal();
    cancelDelete.focus();
  }

  async function removeBackup() {
    if (deleting) return;
    deleting = cancelDelete.disabled = confirmDelete.disabled = true;
    deleteError.hidden = true;
    try {
      await post(`/api/v1/backups/${encodeURIComponent(deleteEntry.row.id)}/delete`);
      deleted = true;
      await refresh();
      deleteDialog.close();
      result.setAttribute("role", "status");
      text(result, t("backup.deleted"));
      result.hidden = false;
    } catch (error) {
      text(deleteError, errorText(error));
      deleteError.hidden = false;
      onError(error);
    } finally {
      deleting = cancelDelete.disabled = confirmDelete.disabled = false;
    }
  }

  function sendUpload(file) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/v1/backups/upload");
      for (const [name, value] of Object.entries(requestHeaders({
        "Content-Type": /\.bwenc$/i.test(file.name) ? "application/octet-stream" : "application/zip", "X-Beyin-Web": "1", "X-Beyin-Web-File": encodeURIComponent(file.name),
      }))) xhr.setRequestHeader(name, value);
      xhr.upload.onprogress = event => {
        if (event.lengthComputable) text(uploadText, t("backup.uploading", { percent: Math.round(event.loaded / event.total * 100) }));
      };
      xhr.onload = () => {
        parse({ status: xhr.status, ok: xhr.status >= 200 && xhr.status < 300,
          json: async () => JSON.parse(xhr.responseText) }).then(resolve, reject);
      };
      xhr.onerror = xhr.onabort = xhr.ontimeout = () => reject(new ApiError("backup_failed", "backup_failed"));
      xhr.send(file);
    });
  }

  async function upload() {
    const file = fileInput.files?.[0];
    fileInput.value = "";
    if (!file || running || pulse?.backup_view || pulse?.read_only) return;
    result.hidden = true;
    try {
      if (!/\.(zip|bwenc)$/i.test(file.name)) throw new ApiError("backup_invalid", "backup_invalid");
      if (file.size > 2 * 1024 * 1024 * 1024) throw new ApiError("backup_too_large", "backup_too_large");
      running = true;
      updateControls();
      uploadButton.setAttribute("aria-busy", "true");
      text(uploadText, t("backup.uploading", { percent: 0 }));
      const item = await sendUpload(file);
      await refresh();
      text(result, t("backup.uploaded", { label: `${item.vault_name || item.file} · ${formatDate(item.created_at)}` }));
      result.setAttribute("role", "status");
    } catch (error) {
      text(result, errorText(error));
      result.setAttribute("role", "alert");
      onError(error);
    } finally {
      running = false;
      uploadButton.removeAttribute("aria-busy");
      text(uploadText, t("backup.upload"));
      updateControls();
      result.hidden = false;
    }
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
    let cancelled = false;
    try {
      const endpoint = `/api/v1/backups/${encodeURIComponent(entry.row.id)}/open`;
      let response;
      try { response = await post(endpoint); }
      catch (error) {
        if (error.code !== "password_required") throw error;
        response = await requestBackupPassword(value => post(endpoint, { password: value }), { parent: root });
      }
      const { url } = response;
      location.href = url;
    } catch (error) {
      if (error.code === "cancelled") { cancelled = true; return; }
      const code = ["encryption_unavailable", "backup_password", "password_required", "backup_unverified", "backup_unsafe", "timeout", "backup_failed", "not_found"].includes(error.code)
        ? error.code : "backup_failed";
      text(entry.error, t(`backup.error.${code}`));
      entry.error.hidden = false;
      onError(error);
    } finally {
      entry.busy = false;
      entry.button.disabled = entry.row.current;
      entry.button.removeAttribute("aria-busy");
      // The row was disabled while the password dialog was open, so the dialog could not hand focus back to it.
      if (cancelled && entry.button.isConnected) {
        if (!popup.matches(":popover-open")) popup.showPopover();
        entry.button.focus();
      }
    }
  }

  function askCreate() {
    if (running || pulse?.backup_view) return;
    if (listing?.encryption) {
      noEncryption.remove();
      createDialog.insertBefore(encryptionOption, createError);
    } else {
      encryptionOption.remove();
      createDialog.insertBefore(noEncryption, createError);
    }
    createError.hidden = true;
    excludePrivate.checked = encrypt.checked = false;
    password.value = passwordRepeat.value = "";
    passwordFields.hidden = true;
    createDialog.showModal();
    excludePrivate.focus();
  }

  async function create() {
    if (running || pulse?.backup_view) return;
    createError.hidden = true;
    const locked = Boolean(listing?.encryption && encrypt.checked);
    if (locked) {
      const length = [...password.value.normalize("NFC")].length;
      const key = length < 10 || length > 1024 ? "backup.create.passwordShort"
        : password.value !== passwordRepeat.value ? "backup.create.passwordMismatch" : null;
      if (key) {
        text(createError, t(key));
        createError.hidden = false;
        password.focus();
        return;
      }
    }
    running = cancelCreate.disabled = confirmCreate.disabled = true;
    updateControls();
    text(confirmCreate, t("backup.running"));
    result.hidden = true;
    try {
      const body = {};
      if (excludePrivate.checked) body.exclude_private = true;
      if (locked) body.password = password.value;
      await post("/api/v1/backups", body);
      password.value = passwordRepeat.value = "";
      createDialog.close();
      await refresh();
      result.setAttribute("role", "status");
      text(result, t("backup.done"));
      result.hidden = false;
    } catch (error) {
      text(createError, errorText(error));
      createError.hidden = false;
      onError(error);
    } finally {
      running = cancelCreate.disabled = confirmCreate.disabled = false;
      updateControls();
      text(confirmCreate, t("backup.create.confirm"));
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
