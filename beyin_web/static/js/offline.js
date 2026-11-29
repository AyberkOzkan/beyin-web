// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { storedLanguage, setMessages, t, formatTime } from "./i18n.js";
import { prepareIcons } from "./dom.js";
import { offlineScreen } from "./components/offline-screen.js";

const stored = storedLanguage();
const language = ["tr", "en"].includes(stored) ? stored : navigator.language.toLowerCase().startsWith("tr") ? "tr" : "en";
setMessages(await (await fetch(`/static/i18n/${language}.json`)).json());
document.documentElement.lang = language;
await prepareIcons();
let pending = false;
async function onRetry() {
  if (pending || document.hidden) return;
  pending = true;
  try {
    const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, "0")).join("");
    await fetch("/api/v1/proof?nonce=" + nonce, { cache: "no-store", credentials: "same-origin" });
    location.reload();
  } catch {
    document.querySelector(".offline-retry-time").textContent = t("offline.retry.status", { time: formatTime(new Date()) });
  } finally { pending = false; }
}
const screen = offlineScreen({ state: "lost", lastTry: new Date(), onRetry });
document.getElementById("startup").replaceChildren(screen);
screen.querySelector("h1").focus();
setInterval(onRetry, 5000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) void onRetry(); });
