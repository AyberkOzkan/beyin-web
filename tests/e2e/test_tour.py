# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from tests.e2e.support import PageTestCase
from tests.e2e.tour import (
    Finding, check_assets, check_clipped_text, check_console, check_focus,
    check_names, check_overlap, check_page_overflow, check_raw_text,
    check_stability, partition_known, run_tour, start_stability, wait_settled,
)

_TOUR_TIMES: dict[str, float] = {}
_TOUR_FINDINGS: dict[str, list[Finding]] = {}


def assert_tour(case: PageTestCase, width: int, height: int) -> None:
    destination = os.environ.get("BEYIN_WEB_TOUR_SHOTS")
    result = run_tour(case.driver, case.base_url, case.language, width, height,
                      screenshots=Path(destination) if destination else None, require_details=True)
    _TOUR_TIMES[result.mode] = result.seconds
    _TOUR_FINDINGS[result.mode] = result.findings
    unexpected, _, _ = partition_known(result.findings)
    lines = [f"{f.check} {f.route} {f.mode} {f.selector} {f.detail}" for f in unexpected]
    total_seconds = sum(_TOUR_TIMES.values())
    if total_seconds > 90:
        lines.append(f"budget combined tours: {total_seconds:.2f}s > 90s ({_TOUR_TIMES})")
    if lines:
        case.fail("\n".join(lines[:60]) + (f"\n… {len(lines)-60} more findings" if len(lines)>60 else ""))


def tearDownModule() -> None:
    # A defect can affect just one language; unused entries are checked across both tours.
    if _TOUR_FINDINGS:
        _, _, unused = partition_known([f for items in _TOUR_FINDINGS.values() for f in items])
        if unused:
            raise AssertionError('\n'.join(f"unused KNOWN {k.check} {k.route} {k.selector}: {k.reason}" for k in unused))


class TourTrDesktop(PageTestCase):
    beyin = True
    language = "tr"

    def test_tour(self) -> None:
        assert_tour(self, 1672, 941)


class TourEnLaptop(PageTestCase):
    beyin = True
    language = "en"

    def test_tour(self) -> None:
        assert_tour(self, 1280, 800)


class TourChecksTests(PageTestCase):
    """Controlled defects must be found, and removing each defect must clear it."""

    def setUp(self) -> None:
        super().setUp()
        self.open()
        self.driver.set_script_timeout(7)
        self.driver._tour_mode = "tr-1672"
        self.driver._tour_route = "#/ [probes]"
        self.assertEqual(wait_settled(self.driver), [])
        self.driver._tour_scope = "#tour-probes"
        self.driver.execute_script("""
const root=document.createElement('section');root.id='tour-probes';
Object.assign(root.style,{position:'fixed',left:'300px',top:'150px',width:'450px',height:'300px',zIndex:'2147483647',background:'white'});
document.body.append(root);
""")
        self.addCleanup(self.driver.execute_script, "document.getElementById('tour-probes')?.remove()")

    def inject(self, code: str) -> None:
        self.driver.execute_script("const root=document.getElementById('tour-probes');" + code)

    def probe(self, check: Callable[[Any], list[Finding]], code: str,
              marker: str, ready: str = "return true") -> None:
        self.inject(code)
        self.wait_until(lambda d: d.execute_script(ready))
        found = check(self.driver)
        self.assertTrue(any(marker in f.selector or marker in f.detail for f in found), found)
        self.inject("root.replaceChildren()")
        clean = check(self.driver)
        self.assertFalse(any(marker in f.selector or marker in f.detail for f in clean), clean)

    def test_geometry_text_assets_and_names(self) -> None:
        self.probe(check_page_overflow, """
root.style.position='absolute';
const e=document.createElement('div');e.id='tour-overflow';e.textContent='overflow';
Object.assign(e.style,{position:'absolute',left:(document.documentElement.clientWidth+100)+'px',width:'200px',height:'40px'});root.append(e);
""", "excess=")
        self.probe(check_clipped_text, """
const e=document.createElement('div');e.id='tour-clipped';e.textContent='A very long deliberately clipped sentence';
Object.assign(e.style,{width:'30px',height:'20px',overflow:'hidden',whiteSpace:'nowrap'});root.append(e);
""", "tour-clipped")
        for text in ("backup.switch.label", "{count}", "undefined", "null", "NaN", "[object Object]", "Invalid Date"):
            self.probe(check_raw_text, "const e=document.createElement('p');e.id='tour-raw';e.textContent=" + repr(text) + ";root.append(e);", "tour-raw")
        self.probe(check_assets, """
const e=document.createElement('img');e.id='tour-image';e.alt='broken probe';e.width=40;e.height=40;
e.src='/static/__tour_missing_image__.png';root.append(e);
""", "tour-image", "return document.getElementById('tour-image')?.complete === true")
        self.probe(check_assets, """
const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
svg.setAttribute('width','40');svg.setAttribute('height','40');
const e=document.createElementNS(svg.namespaceURI,'use');e.id='tour-symbol';e.setAttribute('href','#__tour_missing_symbol__');
// A width/height on <use> alone has no geometry without its missing symbol.
const rect=document.createElementNS(svg.namespaceURI,'rect');rect.setAttribute('width','30');rect.setAttribute('height','30');
svg.append(e,rect);root.append(svg);
""", "tour-symbol")
        self.probe(check_overlap, """
for(let i=0;i<2;i++){const e=document.createElement('button');e.id='tour-overlap-'+i;e.textContent='probe '+i;
Object.assign(e.style,{position:'absolute',left:(30+i*10)+'px',top:'30px',width:'100px',height:'40px'});root.append(e);}
""", "tour-overlap")
        self.probe(check_names, """
const e=document.createElement('button');e.id='tour-nameless';
Object.assign(e.style,{width:'40px',height:'40px'});
const icon=document.createElementNS('http://www.w3.org/2000/svg','svg');icon.setAttribute('width','16');icon.setAttribute('height','16');
e.append(icon);root.append(e);
""", "tour-nameless")
        # The missing image legitimately logs SEVERE; keep it separate from the console probe.
        self.driver.get_log("browser")
        self.driver.execute_script("console.error('__tour_console_probe__')")
        self.assertTrue(any("__tour_console_probe__" in f.detail for f in check_console(self.driver)))
        self.assertFalse(any("__tour_console_probe__" in f.detail for f in check_console(self.driver)))

    def test_idle_movement_and_focus_ring(self) -> None:
        self.driver._tour_scope = "body"
        self.inject("""
const e=document.createElement('button');e.id='tour-moving';e.textContent='moving probe';
Object.assign(e.style,{position:'relative',left:'0px'});document.getElementById('main').append(e);
""")
        self.addCleanup(self.driver.execute_script, "document.getElementById('tour-moving')?.remove()")
        self.assertEqual(start_stability(self.driver), [])
        self.driver.execute_script("window.__tourProbeTimer=setTimeout(()=>{const e=document.getElementById('tour-moving');if(e)e.style.left='20px';},1000)")
        found = check_stability(self.driver)
        self.assertTrue(any("tour-moving" in f.selector and "Idle movement" in f.detail for f in found), found)
        self.driver.execute_script("clearTimeout(window.__tourProbeTimer);document.getElementById('tour-moving')?.remove()")
        start_stability(self.driver)
        self.assertFalse(any("tour-moving" in f.selector for f in check_stability(self.driver)))
        # Put the probe first in the document so a 30-Tab walk must reach it.
        self.driver.execute_script("""
const e=document.createElement('button');e.id='tour-focus';e.textContent='focus probe';
Object.assign(e.style,{position:'fixed',left:'320px',top:'180px',zIndex:'2147483647',outline:'none',boxShadow:'none'});
e.style.setProperty('outline','none','important');e.style.setProperty('box-shadow','none','important');
document.body.prepend(e);
""")
        self.addCleanup(self.driver.execute_script, "document.getElementById('tour-focus')?.remove()")
        found = check_focus(self.driver)
        self.assertTrue(any("tour-focus" in f.selector and "no outline" in f.detail for f in found), found)
        self.driver.execute_script("document.getElementById('tour-focus')?.remove()")
        self.assertFalse(any("tour-focus" in f.selector for f in check_focus(self.driver)))

    def test_visual_clipping_fragments_and_top_layer(self) -> None:
        self.inject("""
const e=document.createElement('div');e.id='tour-reader-only';
Object.assign(e.style,{position:'absolute',width:'1px',height:'1px',overflow:'hidden',clip:'rect(0px,0px,0px,0px)'});
const text=document.createElement('p');text.textContent='{count}';
const button=document.createElement('button');button.id='tour-hidden-control';
Object.assign(button.style,{width:'40px',height:'40px'});e.append(text,button);root.append(e);
""")
        for check in (check_clipped_text, check_raw_text, check_overlap, check_names):
            findings = check(self.driver)
            self.assertFalse(any("tour-reader-only" in f.selector or "tour-hidden-control" in f.selector for f in findings), findings)
        self.inject("""
const e=document.getElementById('tour-reader-only');
Object.assign(e.style,{clip:'auto',width:'200px',height:'100px',overflow:'visible'});
""")
        self.assertTrue(any("tour-hidden-control" in f.selector for f in check_names(self.driver)))
        self.assertTrue(any("Raw text: {count}" in f.detail for f in check_raw_text(self.driver)))
        self.inject("""
root.replaceChildren();
const p=document.createElement('p');p.style.width='75px';
const a=document.createElement('a');a.id='tour-wrapped';a.href='#main';a.textContent='Several words on several separate lines';
p.append(a);root.append(p);
""")
        self.assertGreater(self.driver.execute_script("return document.getElementById('tour-wrapped').getClientRects().length"), 1)
        findings = check_overlap(self.driver)
        self.assertFalse(any("tour-wrapped" in f.selector for f in findings), findings)
        self.inject("""
root.replaceChildren();root.style.overflow='hidden';root.style.width='50px';
const popup=document.createElement('div');popup.id='tour-top-layer';popup.setAttribute('popover','manual');
Object.assign(popup.style,{position:'fixed',inset:'auto',left:'800px',top:'150px',margin:'0px',width:'250px',height:'100px'});
popup.textContent='Visible popover outside its clipping DOM ancestor';root.append(popup);popup.showPopover();
""")
        self.addCleanup(self.driver.execute_script, "document.getElementById('tour-top-layer')?.hidePopover()")
        self.driver._tour_scope = "#tour-top-layer"
        findings = check_clipped_text(self.driver)
        self.assertFalse(any("tour-top-layer" in f.selector for f in findings), findings)
