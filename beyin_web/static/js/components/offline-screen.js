// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import { el, icon } from "../dom.js";
import { t, formatTime } from "../i18n.js";

export function offlineScreen({ state, art, lastTry, onRetry }) {
  const shortcut = t("offline.steps.shortcut").split("**");
  // null: the page could not keep the drawing in memory and the server may be gone (or another one may answer
  // on the same port); draw nothing rather than ask it. Undefined: the offline page, served by the worker's cache.
  const screen = el("section", { id: "offline-screen", class: "offline-screen", "data-state": state, role: "alert" },
    art !== null && el("img", { class: "offline-art", src: art || "/static/img/hero-palace-03.svg", alt: "" }),
    el("div", { class: "offline-state" }, el("span", { class: "offline-dot", "aria-hidden": "true" }), t(`offline.${state}.badge`)),
    el("h1", { tabindex: "-1" }, t(`offline.${state}.title`)),
    el("p", { class: "offline-lead" }, t(`offline.${state}.lead`)),
    el("div", { class: "card offline-steps" }, state === "back"
      ? el("p", {}, t("offline.back.note"))
      : [el("h2", {}, t("offline.steps.title")), el("ol", {},
        el("li", {}, shortcut[0], el("strong", {}, shortcut[1]), shortcut[2]),
        el("li", {}, t("offline.steps.close")))]));
  if (state === "lost") {
    screen.append(
      el("details", { class: "offline-why" }, el("summary", {}, t("offline.why.summary")),
        el("ul", {}, ...["window", "idle", "restart"].map(key => el("li", {}, t(`offline.why.${key}`))))),
      el("div", { class: "offline-retry" },
        el("div", { class: "offline-retry-status" }, el("span", { class: "offline-retry-dot", "aria-hidden": "true" }),
          el("span", { class: "offline-retry-time" }, t("offline.retry.status", { time: formatTime(lastTry) }))),
        el("button", { class: "button offline-retry-button", type: "button", onclick: () => onRetry() },
          icon("refresh-cw"), t("offline.retry.button"))));
  }
  return screen;
}
