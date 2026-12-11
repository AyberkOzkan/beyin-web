// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { consumeKey, get, startPulse, requestHeaders } from "./api.js";
import { LANGUAGES, chooseLanguage, storedLanguage, setMessages, t, formatDate, formatTime } from "./i18n.js";
import { el, icon, prepareIcons } from "./dom.js";
import { parseRoute, consumeQuiet } from "./router.js";
import { navigationIndex, shouldFocusMain, preserveFocus } from "./accessibility.js";
import { statusDot, illustrationSlot, setDrawings, setReadOnly, obsidianTarget } from "./components/index.js";
import { healthDrawer } from "./components/health-drawer.js";
import { settingsDrawer } from "./components/settings-drawer.js";
import { doodleLayer } from "./components/doodles.js";
import { storedCursor } from "./preferences.js";
import { indicatorState } from "./pages/memory-model.js";
import * as placeholder from "./pages/placeholder.js";
import * as showcase from "./pages/showcase.js";
import * as home from "./pages/home.js";
import * as projects from "./pages/projects.js";
import * as knowledge from "./pages/knowledge.js";
import * as record from "./pages/record.js";
import * as journal from "./pages/journal.js";
import * as graph from "./pages/graph.js";
import * as search from "./pages/search.js";
import * as memory from "./pages/memory.js";
import * as reports from "./pages/reports.js";
import * as goals from "./pages/goals.js";
import { quickJump } from "./components/quick-jump.js";
import { vaultSwitcher } from "./components/vault-switcher.js";
import { offlineScreen } from "./components/offline-screen.js";

consumeKey();

let jump;
let vaultCard;
let backupView;
let backupBanner;
let updateBackToTop = () => {};
const navigation = [
  ["home", "#/", "house"], ["projects", "#/projeler", "folder-kanban"], ["goals", "#/hedefler", "target"],
  ["knowledge", "#/bilgi", "book-open"], ["journal", "#/gunlukler", "calendar-days"],
  ["graph", "#/grafik", "waypoints"], ["search", "#/arama", "search"], ["memory", "#/hafiza", "brain"],
  ["reports", "#/raporlar", "scroll-text"],
];
const pages = { showcase, home, projects, knowledge, record, journal, graph, search, memory, reports, goals };
let currentPage;
let stopPulse = () => {};
let unauthorized = false;
let drawer;
let settings;
let doodles;
let translationsReady = false;
let currentRoute;
let cancelFocus = () => {};
let vaultObsidianUri;
let recordObsidianUri = null;
let language = LANGUAGES[0];
let offlineState = null;
let offlineArt;
let offlineTimer;
let retryPending = false;
let lastTry = new Date();
let pulseErrors = 0;
let lastProbe = -Infinity;
let probePending = false;

async function probeServer() {
  const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
  await fetch("/api/v1/proof?nonce=" + nonce, { cache: "no-store", credentials: "same-origin" });
}

function resumePulse() {
  pulseErrors = 0;
  stopPulse = startPulse({ onPulse: data => {
    pulseErrors = 0;
    return updatePulse(data);
  }, onError: error => {
    if (offlineState) return;
    if (error.code !== "unauthorized") document.getElementById("vault-pulse-error").hidden = false;
    pulseErrors = error.code === "network_error" ? pulseErrors + 1 : 0;
    if (pulseErrors >= 2) showOffline("lost");
  } });
}

async function retryOffline() {
  if (!offlineState || offlineState === "back" || retryPending || document.hidden) return;
  retryPending = true;
  const state = offlineState;
  try {
    await probeServer();
    const pulse = await get("/api/v1/pulse");
    if (offlineState !== state) return;
    clearInterval(offlineTimer);
    offlineState = null;
    document.getElementById("startup").replaceChildren();
    document.getElementById("shell").hidden = false;
    unauthorized = false;
    updatePulse(pulse);
    resumePulse();
    route();
  } catch (error) {
    if (error.code === "unauthorized") showOffline("back");
  } finally {
    lastTry = new Date();
    const status = document.querySelector(".offline-retry-time");
    if (status) status.textContent = t("offline.retry.status", { time: formatTime(lastTry) });
    retryPending = false;
  }
}

function showOffline(state) {
  // A request that fails after "Close the interface" must not turn the closed screen into a lost one.
  if (offlineState === "stopped" && state === "lost") return;
  offlineState = state;
  lastTry = new Date();
  unauthorized = true;
  clearInterval(offlineTimer);
  jump?.close();
  stopPulse();
  currentPage?.destroy();
  currentPage = null;
  cancelFocus();
  drawer?.close();
  settings?.close();
  document.querySelectorAll("dialog[open]").forEach(dialog => dialog.close());
  document.getElementById("shell").hidden = true;
  const screen = offlineScreen({ state, art: offlineArt ?? null, lastTry, onRetry: retryOffline });
  document.getElementById("startup").replaceChildren(screen);
  screen.querySelector("h1").focus();
  if (state !== "back") offlineTimer = setInterval(retryOffline, 5000);
}

async function prepareOffline(drawings) {
  if (!drawings?.["hero-palace"]?.includes("/static/img/hero-palace-03.svg")) return;
  try {
    const response = await fetch("/static/img/hero-palace-03.svg", {
      cache: "no-store", credentials: "same-origin",
      headers: requestHeaders({ "X-Beyin-Web-Background": "1" }),
    });
    if (response.ok) offlineArt = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(await response.text());
  } catch { /* The component can still try the original illustration URL. */ }
}

async function registerOfflineWorker() {
  try {
    if (!navigator.serviceWorker) return;
    await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    const registration = await navigator.serviceWorker.ready;
    registration.active?.postMessage({ type: "refresh-offline" });
  } catch { /* Offline support is optional when the browser cannot register a worker. */ }
}

function updateObsidianLink() {
  const actions = document.querySelector(".topbar-actions");
  let link = actions.querySelector(".obsidian-link");
  const target = obsidianTarget(vaultObsidianUri, recordObsidianUri);
  if (!target) { link?.remove(); return; }
  if (!link) {
    link = el("a", { class: "button obsidian-link" },
      icon("external-link"), el("span", { class: "obsidian-link-text" }, t("shell.openObsidian")));
    actions.prepend(link);
  }
  link.setAttribute("href", target.href);
  link.setAttribute("aria-label", t(target.labelKey));
}

function route() {
  if (unauthorized) return;
  const next = parseRoute(location.hash);
  const { page, params } = next;
  const main = document.getElementById("main");
  if (shouldFocusMain(currentRoute, next)) {
    cancelFocus();
    cancelFocus = () => {};
    main.focus({ preventScroll: true });
  } else if (main.contains(document.activeElement) && document.activeElement !== main) {
    cancelFocus();
    cancelFocus = preserveFocus(main);
  }
  // A second render can arrive before an async control has returned; keep its pending restoration.
  currentRoute = next;
  currentPage?.destroy();
  currentPage = pages[page] || placeholder;
  currentPage.render(main, { ...params, page });
  updateBackToTop();
  doodles?.update(page);
  document.title = t("shell.documentTitle", { page: t(`page.${page}.title`) });
  document.querySelectorAll(".nav-link").forEach(link => {
    if (link.dataset.page === page || (page === "record" && link.dataset.page === "knowledge")) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
}

function showLogin() {
  unauthorized = true;
  stopPulse();
  if (!translationsReady) { location.replace("/login"); return; }
  currentPage?.destroy();
  cancelFocus();
  drawer?.close();
  settings?.close();
  document.getElementById("shell").hidden = true;
  document.getElementById("startup").replaceChildren(el("section", { class: "login-screen card", id: "login-screen" },
    el("h1", {}, t("login.title")), el("p", {}, t("login.message"))));
}

function showStopped() {
  showOffline("stopped");
}

import { firstRunDialog } from "./components/first-run-dialog.js";

let lastBeyinStamp;
let firstRunShown = false;
let pendingFirstRun = null;
let firstRunWindow;

function showPendingFirstRun() {
  if (unauthorized || firstRunShown || !pendingFirstRun || document.querySelector("dialog[open], [popover]:popover-open")) return;
  firstRunShown = true;
  firstRunWindow.show(pendingFirstRun);
  pendingFirstRun = null;
}

function updateBackupTitle() {
  const prefix = t("backup.titlePrefix");
  if (backupView && !document.title.startsWith(prefix)) document.title = prefix + document.title;
  else if (!backupView && document.title.startsWith(prefix)) document.title = document.title.slice(prefix.length);
}

function updateBackupView(view) {
  backupView = view;
  const banner = document.getElementById("backup-banner");
  banner.hidden = !view;
  document.getElementById("shell").classList.toggle("backup-view", Boolean(view));
  if (view) {
    backupBanner.label.textContent = view.label;
    backupBanner.full.textContent = t("backup.banner.full", { date: formatDate(view.created_at) });
  }
  updateBackupTitle();
}

function updatePulse(data) {
  const stamp = data.beyin.stamp;
  const changed = Boolean(lastBeyinStamp && stamp && lastBeyinStamp !== stamp);
  if (changed) {
    const notice = document.getElementById("beyin-update-notice");
    notice.replaceChildren(
      icon("refresh-cw"),
      el("span", { class: "beyin-update-full" }, t("shell.beyinUpdated", { from: lastBeyinStamp, to: stamp })),
      el("span", { class: "beyin-update-short" }, t("shell.beyinUpdatedShort")),
      el("button", { type: "button", class: "icon-button", "aria-label": t("action.close"), onclick: () => {
        lastBeyinStamp = stamp;
        notice.hidden = true;
      } }, icon("x")));
    notice.hidden = false;
  }
  lastBeyinStamp = stamp;
  vaultObsidianUri = data.obsidian_uri;
  updateObsidianLink();
  const indicator = document.querySelector(".local-status");
  const status = indicatorState(data);
  indicator.setAttribute("aria-label", t(status.key));
  indicator.replaceChildren(statusDot(status.tone, t(status.key)), t("shell.local"));
  let memoryNotice = document.querySelector(".memory-limit-notice");
  const memoryFiles = data.memory_over_limit || [];
  if (memoryFiles.length) {
    if (!memoryNotice) {
      memoryNotice = el("a", { class: "memory-limit-notice", href: "#/hafiza?bolum=sinir",
        "aria-label": t("memory.limit.notice") },
      icon("triangle-alert"), el("span", {}, t("memory.limit.notice")));
      indicator.after(memoryNotice);
    }
    memoryNotice.title = t("memory.limit.noticeDetail", { files: memoryFiles.join(", ") });
  } else memoryNotice?.remove();
  document.getElementById("brand-version").textContent = t("shell.version", { version: data.app_version });
  vaultCard.update(data);
  document.getElementById("vault-pulse-error").hidden = true;
  updateBackupView(data.backup_view);
  pendingFirstRun = data.first_run ?? null;
  showPendingFirstRun();
  if (changed) document.dispatchEvent(new CustomEvent("beyin:changed", { detail: data }));
  return changed;
}

function buildShell(pulse) {
  const skip = document.getElementById("skip-content");
  skip.textContent = t("shell.skipContent");
  skip.addEventListener("click", event => {
    event.preventDefault();
    document.getElementById("main").focus();
  });
  document.querySelector(".sidebar").setAttribute("aria-label", t("shell.sidebar"));
  document.getElementById("topbar").setAttribute("aria-label", t("shell.topbar"));
  document.getElementById("main").setAttribute("aria-label", t("shell.main"));
  setDrawings(pulse.drawings);
  setReadOnly(pulse.read_only);
  doodles = doodleLayer(document.querySelector(".workspace"), document.getElementById("main"));
  const sidebarArt = illustrationSlot("sidebar-tree");
  document.getElementById("sidebar-art").replaceChildren(...(sidebarArt ? [sidebarArt] : []));
  const brand = document.getElementById("brand");
  // The same pencil brain as the shortcut icon, so the page and the desktop look like one thing.
  brand.replaceChildren(el("img", { class: "brand-mark", src: "/static/brand-mark.svg", alt: "" }),
    el("span", {}, el("span", { class: "brand-name" }, t("shell.brand")),
    el("small", { id: "brand-version", class: "brand-version" }, t("state.loading"))));
  const nav = document.getElementById("navigation");
  nav.setAttribute("aria-label", t("shell.navigation"));
  nav.replaceChildren(...navigation.map(([page, href, name]) => el("a", { class: "nav-link", href, "data-page": page }, icon(name), t(`page.${page}.title`))));
  nav.addEventListener("keydown", event => {
    const links = [...nav.querySelectorAll("a")];
    const current = links.indexOf(document.activeElement);
    const index = navigationIndex(event.key, current, links.length);
    if (current < 0 || index < 0) return;
    event.preventDefault();
    links[index].focus();
  });
  const platform = navigator.userAgentData?.platform || navigator.platform;
  const shortcut = /Mac/i.test(platform) ? "⌘K" : t("shell.searchShortcut");
  const search = el("button", { id: "global-search", type: "button", class: "global-search",
    "aria-label": t("shell.searchLabel"), "aria-haspopup": "dialog" }, icon("search"),
    el("span", { class: "global-search-placeholder" }, t("shell.searchPlaceholder")), el("kbd", {}, shortcut));
  search.addEventListener("click", () => jump.open());
  drawer = healthDrawer();
  settings = settingsDrawer({ language, onStopped: showStopped });
  jump = quickJump({ pages: navigation.map(([page, href, icon]) => ({ title: t(`page.${page}.title`), href, icon })) });
  document.body.append(drawer.root, settings.root, jump.root);
  firstRunWindow = firstRunDialog({ onDone: () => { pendingFirstRun = null; } });
  document.body.append(firstRunWindow.root);
  for (const root of [drawer.root, settings.root, jump.root]) {
    root.addEventListener("close", () => setTimeout(showPendingFirstRun, 0));
    new MutationObserver(() => setTimeout(showPendingFirstRun, 0)).observe(root, { attributes: true });
  }
  document.addEventListener("toggle", () => setTimeout(showPendingFirstRun, 0), true);
  document.getElementById("topbar").replaceChildren(
    search,
    el("div", { id: "beyin-update-notice", class: "beyin-update-notice", role: "status", hidden: true }),
    el("div", { class: "topbar-actions" },
      el("button", { type: "button", class: "local-status", "aria-haspopup": "dialog", onclick: drawer.open },
        statusDot("active", t("shell.local")), t("shell.local")),
    el("button", { type: "button", class: "icon-button settings-button", "aria-haspopup": "dialog", "aria-label": t("shell.settings"),
      title: t("shell.settings"), onclick: settings.open }, icon("settings"))));
  const main = document.getElementById("main");
  if (!main.hasAttribute("tabindex")) main.setAttribute("tabindex", "-1");
  main.addEventListener("focusin", event => {
    const target = event.target;
    if (!(target instanceof Element) || target === main || target.closest("dialog")) return;
    const rect = target.getBoundingClientRect();
    const bottom = document.getElementById("topbar").getBoundingClientRect().bottom;
    // Restoring focus after a dialog must also clear the sticky bar.
    if (rect.top < bottom && rect.bottom > 0) window.scrollBy(0, rect.top - bottom - 8);
  });
  const backToTop = el("button", { id: "back-to-top", class: "back-to-top", type: "button", hidden: true,
    "aria-label": t("shell.backToTop"), title: t("shell.backToTop"), onclick: () => {
      window.scrollTo({ top: 0, behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      main.focus({ preventScroll: true });
    } }, icon("arrow-up"));
  document.getElementById("shell").append(backToTop);
  let scrollFrame = null;
  updateBackToTop = () => {
    if (scrollFrame !== null) return;
    scrollFrame = requestAnimationFrame(() => {
      scrollFrame = null;
      backToTop.hidden = window.scrollY <= window.innerHeight;
    });
  };
  window.addEventListener("scroll", updateBackToTop, { passive: true });
  window.addEventListener("resize", updateBackToTop);
  vaultCard = vaultSwitcher({});
  document.getElementById("vault-status").replaceChildren(vaultCard.root,
    el("small", { id: "vault-pulse-error", role: "alert", hidden: true }, t("shell.pulseError")));
  backupBanner = { label: el("strong", {}), full: el("span", { class: "backup-banner-full" }) };
  document.getElementById("backup-banner").replaceChildren(
    icon("eye-off"),
    el("span", { class: "backup-badge" }, icon("lock"), t("backup.banner.badge")),
    el("span", { class: "backup-banner-copy" }, backupBanner.label, backupBanner.full),
    el("button", { type: "button", class: "backup-banner-home", onclick: () => {
      if (backupView) location.href = backupView.home;
    } }, icon("arrow-left"), t("backup.banner.home")));
  // Routes set their own title, so retain the viewing prefix after every navigation.
  new MutationObserver(updateBackupTitle).observe(document.querySelector("title"), { childList: true, subtree: true, characterData: true });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape") { drawer.close(); settings.close(); jump.close(); return; }
    const target = event.target;
    const typing = target instanceof Element && (target.closest("input, textarea, select") || target.isContentEditable);
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (drawer.root.open || settings.root.open || unauthorized) return;
      jump.toggle();
    } else if (event.key === "/" && !typing && !event.ctrlKey && !event.altKey && !event.metaKey) {
      if (drawer.root.open || settings.root.open || unauthorized) return;
      event.preventDefault();
      jump.open();
    }
  });
  document.addEventListener("beyin:health", drawer.open);
  document.addEventListener("beyin:record", event => {
    recordObsidianUri = event.detail?.obsidianUri ?? null;
    updateObsidianLink();
  });
  // A page that refreshes itself exports handlesChanges; the others are simply rendered again.
  document.addEventListener("beyin:changed", event => {
    if (event.detail?.memoryCompact) void get("/api/v1/pulse").then(updatePulse).catch(() => {});
    if (!currentPage?.handlesChanges) route();
  });
  window.addEventListener("hashchange", event => {
    if (consumeQuiet(event.newURL)) return;
    route();
  });
  document.getElementById("startup").replaceChildren();
  document.getElementById("shell").hidden = false;
  updatePulse(pulse);
  route();
  resumePulse();
  void prepareOffline(pulse.drawings);
  if (pulse.drawings?.["hero-palace"]?.includes("/static/img/hero-palace-03.svg")) void registerOfflineWorker();
}

document.documentElement.dataset.cursor = storedCursor();
document.addEventListener("beyin:unauthorized", () => { if (!offlineState) showLogin(); });
document.addEventListener("visibilitychange", () => { if (!document.hidden) void retryOffline(); });
document.addEventListener("beyin:network-error", async () => {
  if (offlineState || unauthorized || !translationsReady || !vaultCard || probePending || Date.now() - lastProbe < 2000) return;
  lastProbe = Date.now();
  probePending = true;
  try { await probeServer(); }
  catch { if (!offlineState && !unauthorized) showOffline("lost"); }
  finally { probePending = false; }
});
try {
  // The server names the default language, so the pulse is read before any text is.
  const pulse = await get("/api/v1/pulse");
  language = chooseLanguage(storedLanguage(), pulse.language);
  setMessages(await get(`/static/i18n/${language}.json`));
  document.documentElement.lang = language;
  translationsReady = true;
  // Load the faces the first screen uses before drawing it: a face swapped in later moves the page, and Turkish
  // letters (ş, ğ, İ) live in a separate file the browser fetches only once such a letter is on screen.
  await Promise.race([
    Promise.all(['16px "Source Serif 4"', 'italic 16px "Source Serif 4"', '16px "EB Garamond"']
      .map(font => document.fonts.load(font, "Aaİışğ"))).catch(() => {}),
    new Promise(resolve => setTimeout(resolve, 1500)),
  ]);
  await prepareIcons();
  if (!unauthorized) buildShell(pulse);
} catch (error) {
  if (!unauthorized) {
    const startup = document.getElementById("startup");
    const message = el("p", { class: "login-screen", role: "alert" }, error.message);
    startup.replaceChildren(message);
  }
}
