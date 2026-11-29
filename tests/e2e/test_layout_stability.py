# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any
from unittest.mock import patch

from tests.e2e.support import PageTestCase
from tests.support import add_goals


class LayoutStabilityTests(PageTestCase):
    beyin = False

    def frames(self) -> None:
        self.driver.execute_async_script(
            "const done = arguments[0]; requestAnimationFrame(() => requestAnimationFrame(() => done()));")

    def bounds(self, selector: str) -> dict[str, float]:
        return self.driver.execute_script(
            "const r = document.querySelector(arguments[0]).getBoundingClientRect();"
            "return {x: r.x, y: r.y, width: r.width, height: r.height};", selector)

    def assert_stable_transition(
        self, route: str, paths: tuple[str, ...], loading: str, ready: str,
        enrich: Callable[[str, dict[str, Any]], None] | None = None,
        anchor: str | None = None, same_bounds: bool = False, hidden: tuple[str, ...] = (),
    ) -> None:
        self.driver.set_window_size(1672, 941)
        self.open()
        self.wait_for('.home-page[aria-busy="false"]')
        self.wait_until(lambda driver: driver.execute_script("return document.fonts.status") == "loaded")
        original = self.server.api._build
        release = threading.Event()
        self.addCleanup(release.set)

        def held_page(path: str, *args: Any) -> dict[str, Any]:
            if any(path == prefix or path.startswith(prefix + "/") for prefix in paths):
                if not release.wait(15):
                    raise RuntimeError("layout_stability_response_not_released")
                data = original(path, *args)
                if enrich is not None:
                    enrich(path, data)
                return data
            return original(path, *args)

        with patch.object(self.server.api, "_build", side_effect=held_page):
            try:
                # The release tour switches hashes from Home; a fresh document hides some of these shifts.
                self.driver.execute_script("location.hash = arguments[0]", route)
                self.wait_for(loading)
                self.frames()
                before = self.bounds(anchor) if anchor else None
                for selector in hidden:
                    self.assertTrue(self.driver.execute_script(
                        "return document.querySelector(arguments[0]).hidden", selector), selector)
                self.driver.execute_script("""
                    window.__shift = 0; window.__moved = [];
                    window.__shiftObserver = new PerformanceObserver(list => {
                      for (const entry of list.getEntries()) if (!entry.hadRecentInput) {
                        window.__shift += entry.value;
                        for (const s of entry.sources) window.__moved.push(
                          `${s.node?.id || s.node?.className || s.node?.nodeName}: `
                          + `${Math.round(s.previousRect.x)},${Math.round(s.previousRect.y)}`
                          + ` ${Math.round(s.previousRect.width)}x${Math.round(s.previousRect.height)} -> `
                          + `${Math.round(s.currentRect.x)},${Math.round(s.currentRect.y)}`
                          + ` ${Math.round(s.currentRect.width)}x${Math.round(s.currentRect.height)}`);
                      }
                    });
                    window.__shiftObserver.observe({type: 'layout-shift'});
                """)
                release.set()
                self.wait_for(ready)
                self.wait_until(lambda driver: driver.execute_script(
                    "return ![...document.querySelectorAll('#main .skeleton')]"
                    ".some(node => node.getClientRects().length)"))
                self.frames()
                shift, moved = self.driver.execute_script(
                    "window.__shiftObserver.disconnect(); return [window.__shift, window.__moved]")
                self.assertLess(shift, 0.05, f"{route}: layout shift {shift}; moved: {moved}")
                if anchor and before is not None:
                    after = self.bounds(anchor)
                    for dimension in ("x", "y", "width", "height") if same_bounds else ("y",):
                        self.assertAlmostEqual(before[dimension], after[dimension], delta=2,
                                               msg=f"{anchor}: {before} -> {after}; moved: {moved}")
                for selector in hidden:
                    self.assertTrue(self.driver.execute_script(
                        "return document.querySelector(arguments[0]).hidden", selector), selector)
            finally:
                release.set()

    def test_reports_filling_after_hash_navigation_is_stable(self) -> None:
        def fuller_report(path: str, data: dict[str, Any]) -> None:
            # The real project row measures 1907px. Two fixture projects leave much less on screen
            # to be displaced by the week/month cards growing from their old 156px skeletons.
            projects = data["projects"]
            data["projects"] = [{**projects[index % len(projects)], "name": f"layout-{index}"}
                                for index in range(12)]

        self.assert_stable_transition(
            "/raporlar?hafta=2026-01-07", ("reports",), "#reports-week .skeleton",
            '.reports-page[aria-busy="false"] .reports-project', fuller_report,
            anchor="#reports-projects")

    def test_goals_without_theme_or_trash_keep_areas_in_place(self) -> None:
        add_goals(self.vault)

        def without_optional_cards(path: str, data: dict[str, Any]) -> None:
            if path == "goals":
                data["theme"] = None
            elif path == "goals/trash":
                data["items"] = []

        self.assert_stable_transition(
            "/hedefler", ("goals",), "#goals-areas .skeleton",
            '.goals-page[aria-busy="false"] .goals-areas', without_optional_cards,
            anchor="#goals-areas", same_bounds=True, hidden=("#goals-theme", "#goals-trash"))

    def test_journal_filling_and_default_day_redirect_are_stable(self) -> None:
        def without_sessions(path: str, data: dict[str, Any]) -> None:
            if path.startswith("journal/days/"):
                data["cards"] = []

        self.assert_stable_transition(
            "/gunlukler", ("journal",), "#journal-calendar .skeleton",
            '.journal-page[data-date="2026-01-12"][aria-busy="false"] .journal-receipt',
            without_sessions, anchor="#journal-month", hidden=("#journal-sessions",))

    def test_projects_keep_filters_and_context_in_place(self) -> None:
        self.assert_stable_transition(
            "/projeler/atlas", ("projects",), "#projects-list .skeleton",
            '.projects-page[aria-busy="false"] #projects-detail-title',
            anchor="#projects-list")
