# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
"""Shared, read-only browser tour used by the gate and the local vault report."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import monotonic
from typing import Any, Callable


@dataclass(frozen=True)
class Finding:
    check: str
    route: str
    mode: str
    selector: str
    detail: str


@dataclass(frozen=True)
class Known:
    check: str
    route: str
    selector: str
    reason: str


# Exact selector, or a short substring of Finding.detail; never blanket exemptions.
KNOWN: tuple[Known, ...] = (
    Known("clipped_text", "#/", "section#home-counts",
          "Bilgi Kasam kartındaki balon çizimi bilerek kartın altından 8 px taşıyor (home.css: bottom: -8px); sayaçlar kesilmiyor."),
)
ROUTES = ("#/", "#/projeler", "#/hedefler", "#/bilgi", "#/gunlukler",
          "#/grafik", "#/arama", "#/arama?q=atlas", "#/hafiza", "#/raporlar")
ROOT = Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def translations() -> tuple[list[str], list[str]]:
    """Read keys and long, differing Turkish UI strings from the shipped catalogues."""
    folder = ROOT / "beyin_web" / "static" / "i18n"
    tr = json.loads((folder / "tr.json").read_text(encoding="utf-8-sig"))
    en = json.loads((folder / "en.json").read_text(encoding="utf-8-sig"))

    def differing(left: Any, right: Any) -> list[str]:
        if isinstance(left, str):
            return [left] if len(left) >= 12 and left != right else []
        if isinstance(left, dict):
            return [s for k, v in left.items() for s in differing(v, right.get(k) if isinstance(right, dict) else None)]
        if isinstance(left, list):
            return [s for i, v in enumerate(left) for s in differing(v, right[i] if isinstance(right, list) and i < len(right) else None)]
        return []

    return list(tr), sorted(set(differing(tr, en)))


# Every browser check receives the same visibility and selector rules. No app imports.
JS = r"""
const scope = document.querySelector(arguments[0] || 'body');
const interactive = 'a[href],button,input,select,textarea,summary,[role="button"],[tabindex]:not([tabindex="-1"])';
const topLayer = e => {
  try { return e.matches(':popover-open,:modal') || e===document.fullscreenElement; }
  catch (_) { return false; }
};
const visible = e => {
  if (!(e instanceof Element) || !e.isConnected) return false;
  // A missing sprite reference has no own geometry; its SVG viewport is still visible.
  const r = (e.tagName.toLowerCase()==='use' ? e.closest('svg') : e)?.getBoundingClientRect();
  if (!r || r.width <= 0 || r.height <= 0) return false;
  // Skip navigation is deliberately off screen until keyboard focus reveals it.
  if(e.matches('a[href="#main"]') && e!==document.activeElement && (r.bottom<=0 || r.right<=0))return false;
  for (let p=e; p; p=p.parentElement) {
    const s=getComputedStyle(p);
    if (p.hidden || p.getAttribute('aria-hidden') === 'true' || s.display === 'none' ||
        s.visibility === 'hidden' || s.visibility === 'collapse') return false;
    // Screen-reader-only text and its children have nonzero layout boxes but no paint.
    const clip=s.clip.match(/^rect\((.*)\)$/);
    if(clip) {
      const edges=clip[1].split(/[,\s]+/).map(parseFloat);
      if(edges.length===4 && edges.every(Number.isFinite) && (edges[2]<=edges[0] || edges[1]<=edges[3]))return false;
    }
    if(/^inset\(50%(?:\s+50%){0,3}\)$/.test(s.clipPath))return false;
    if (p.tagName === 'DIALOG' && !p.hasAttribute('open')) return false;
    if (p.hasAttribute('popover')) {
      try { if (!p.matches(':popover-open')) return false; } catch (_) { return false; }
    }
    if (p.tagName === 'DETAILS' && !p.open) {
      const summary=p.querySelector(':scope > summary');
      if (!summary || !(summary === e || summary.contains(e))) return false;
    }
  }
  return true;
};
const css = (e, classes=true) => {
  if (!e) return 'body';
  const parts=[];
  for (let p=e; p && parts.length<(classes ? 4 : 12); p=p.parentElement) {
    let part=p.tagName.toLowerCase();
    if (p.id) { parts.unshift(part+'#'+CSS.escape(p.id)); break; }
    if(classes)part += [...p.classList].slice(0,2).map(c=>'.'+CSS.escape(c)).join('');
    if (p.parentElement) {
      const peers=[...p.parentElement.children].filter(n=>n.tagName===p.tagName);
      if (peers.length>1) part+=':nth-of-type('+(peers.indexOf(p)+1)+')';
    }
    parts.unshift(part);
  }
  return parts.join(' > ');
};
const nodes = selector => scope ? [scope,...scope.querySelectorAll(selector)].filter(e=>e.matches(selector)&&visible(e)) : [];
const row = (e,detail) => ({selector:css(e),detail:String(detail)});
const covered = e => {
  // An inline link can wrap: the union rectangle's centre may be blank paragraph space.
  const fragments=[...e.getClientRects()].filter(r=>r.width>0&&r.height>0);
  const r=fragments.length>1 ? fragments[Math.floor(fragments.length/2)] : e.getBoundingClientRect();
  const x=r.left+r.width/2, y=r.top+r.height/2;
  if (x<0 || y<0 || x>=innerWidth || y>=innerHeight) return 'outside viewport';
  const top=document.elementFromPoint(x,y);
  return top && (top===e || e.contains(top)) ? '' : 'covered by '+css(top);
};
const saveScroll = () => {
  const items=[document.scrollingElement,...document.querySelectorAll('*')]
    .filter(e=>e && (e.scrollTop || e.scrollLeft));
  const saved=items.map(e=>[e,e.scrollLeft,e.scrollTop]);
  return () => {
    for (const e of document.querySelectorAll('*')) {
      if ((e.scrollTop || e.scrollLeft) && !items.includes(e)) e.scrollTo({left:0,top:0,behavior:'instant'});
    }
    for (const [e,x,y] of saved) e.scrollTo({left:x,top:y,behavior:'instant'});
  };
};
"""


def finding(driver: Any, check: str, selector: str, detail: str) -> Finding:
    return Finding(check, str(getattr(driver, "_tour_route", "#/")),
                   str(getattr(driver, "_tour_mode", "tr-1672")), selector, detail)


def rows(driver: Any, check: str, result: Any) -> list[Finding]:
    """Validate the JS boundary, including every returned entry, before using it."""
    if not isinstance(result, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("selector"), str)
        or not isinstance(item.get("detail"), str) for item in result
    ):
        return [finding(driver, check, "body", f"Invalid JavaScript result: {str(result)[:180]}")]
    return [finding(driver, check, item["selector"], item["detail"]) for item in result]


def evaluate(driver: Any, check: str, code: str, *args: Any, asynchronous: bool = False) -> list[Finding]:
    try:
        execute = driver.execute_async_script if asynchronous else driver.execute_script
        result = execute(JS + code, getattr(driver, "_tour_scope", "body"), *args)
        return rows(driver, check, result)
    except Exception as error:
        return [finding(driver, check, "body", f"JavaScript check failed: {error}"[:500])]


def wait_settled(driver: Any) -> list[Finding]:
    return evaluate(driver, "settled", r"""
const done=arguments[arguments.length-1];
let frames=0, finished=false;
const finish=value=>{if(!finished){finished=true;clearTimeout(timer);done(value);}};
const timer=setTimeout(()=>finish([row(document.querySelector('#main'),'Page did not settle within 5000 ms')]),5000);
const tick=()=>{
  if(finished)return;
  const main=document.querySelector('#main'), shell=document.querySelector('#shell');
  // A hidden section may keep its loading skeleton; only what the reader can see has to settle.
  const pending=main ? [...main.querySelectorAll('[aria-busy="true"],.skeleton')].some(e=>e.getClientRects().length>0 && !e.closest('[hidden]')) : true;
  // Before the shell is shown the page is empty, with nothing busy and no text to load fonts for: that is not settled.
  const ready=main && shell && !shell.hidden && main.firstElementChild && !pending &&
    main.getAttribute('aria-busy')!=='true' && document.fonts?.status==='loaded';
  frames=ready ? frames+1 : 0;
  if(frames>=2)finish([]); else requestAnimationFrame(tick);
};
requestAnimationFrame(tick);
""", asynchronous=True)


def check_console(driver: Any) -> list[Finding]:
    try:
        entries = driver.get_log("browser")
        if not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
            return [finding(driver, "console", "body", "Invalid browser log result")]
        return [finding(driver, "console", "body", str(e.get("message", ""))[:800])
                for e in entries if e.get("level") == "SEVERE"]
    except Exception as error:
        return [finding(driver, "console", "body", f"Browser log unavailable: {error}"[:500])]


def check_page_overflow(driver: Any) -> list[Finding]:
    return evaluate(driver, "page_overflow", """
const e=document.documentElement, delta=e.scrollWidth-e.clientWidth;
return delta>0 ? [row(e,`scrollWidth=${e.scrollWidth}, clientWidth=${e.clientWidth}, excess=${delta}px`)] : [];
""")


def check_clipped_text(driver: Any) -> list[Finding]:
    return evaluate(driver, "clipped_text", r"""
const out=[];
for(const e of nodes('*')) {
  if(!(e.innerText || '').trim())continue;
  const s=getComputedStyle(e), reasons=[];
  if(['hidden','clip'].includes(s.overflowX) && e.scrollWidth>e.clientWidth+1 && s.textOverflow!=='ellipsis')
    reasons.push(`horizontal ${e.scrollWidth}>${e.clientWidth}px`);
  const clamp=s.getPropertyValue('-webkit-line-clamp');
  if(['hidden','clip'].includes(s.overflowY) && e.scrollHeight>e.clientHeight+1 && (!clamp || clamp==='none' || clamp==='0'))
    reasons.push(`vertical ${e.scrollHeight}>${e.clientHeight}px`);
  for(let p=topLayer(e) ? null : e.parentElement;p;p=p.parentElement) {
    if(getComputedStyle(p).overflowX!=='visible') {
      const excess=e.getBoundingClientRect().right-p.getBoundingClientRect().right;
      if(excess>1)reasons.push(`right edge exceeds ${css(p)} by ${excess.toFixed(1)}px`);
      break;
    }
    // A top-layer host clips its contents, but its DOM ancestors do not clip it.
    if(topLayer(p))break;
  }
  if(reasons.length)out.push(row(e,reasons.join('; ')));
}
return out;
""")


def check_raw_text(driver: Any) -> list[Finding]:
    keys, turkish = translations()
    return evaluate(driver, "raw_text", r"""
const keys=new Set(arguments[1] || []), turkish=arguments[2] || [], english=arguments[3], out=[];
const bad=/(?<![\p{L}\p{N}_])(?:undefined|null|NaN|Invalid Date)(?![\p{L}\p{N}_])|\[object|\{\p{L}[\p{L}\p{N}_]*\}/u;
for(const e of nodes('*')) {
  if(['SCRIPT','STYLE','NOSCRIPT'].includes(e.tagName))continue;
  // A note's own text is the vault owner's (a note about JSON may well say null); only the interface can leak.
  if(e.closest('.markdown-body,pre,code'))continue;
  const direct=[...e.childNodes].filter(n=>n.nodeType===Node.TEXT_NODE).map(n=>n.textContent || '').join(' ').trim();
  const text=(e.innerText || '').trim();
  if(keys.has(direct))out.push(row(e,'Translation key: '+direct));
  const match=direct.match(bad);
  if(match)out.push(row(e,'Raw text: '+match[0]));
  const ui=!e.closest('#main') || e.matches('[data-i18n],button,h1,h2,h3,h4,h5,h6,label');
  // Shell ancestors containing #main must not turn vault prose into UI text.
  const uiText=e.querySelector('#main') ? direct : text;
  if(english && ui && uiText) {
    const leak=turkish.find(s=>uiText.includes(s));
    if(leak)out.push(row(e,'Turkish UI text: '+leak));
  }
}
return out;
""", keys, turkish, str(getattr(driver, "_tour_mode", "")).startswith("en-"))


def check_assets(driver: Any) -> list[Finding]:
    return evaluate(driver, "assets", r"""
const done=arguments[arguments.length-1];
(async()=>{
  const out=[];
  for(const e of nodes('img'))if(!e.complete || !(e.naturalWidth>0))out.push(row(e,'Broken image: '+(e.getAttribute('src') || '')));
  window.__tourSprites ||= new Map();
  for(const e of nodes('svg use')) {
    const href=e.getAttribute('href') || e.getAttribute('xlink:href') || '';
    if(!href.includes('#'))continue;
    const url=new URL(href,document.baseURI), id=decodeURIComponent(url.hash.slice(1));
    if(!id) {out.push(row(e,'Empty sprite fragment: '+href));continue;}
    if(url.origin!==location.origin){out.push(row(e,'Non-local sprite: '+href));continue;}
    url.hash='';
    if(url.href===location.href.split('#')[0]) {
      if(!document.getElementById(id))out.push(row(e,'Missing sprite symbol: '+href));
      continue;
    }
    if(!window.__tourSprites.has(url.href)) {
      window.__tourSprites.set(url.href,fetch(url.href).then(async r=>{
        if(!r.ok)throw Error('HTTP '+r.status);
        const doc=new DOMParser().parseFromString(await r.text(),'image/svg+xml');
        return [...doc.querySelectorAll('symbol[id]')].map(n=>n.id);
      }).catch(error=>({error:String(error)})));
    }
    const ids=await window.__tourSprites.get(url.href);
    if(!Array.isArray(ids) || !ids.includes(id))out.push(row(e,'Missing sprite symbol: '+href+(ids.error ? ' ('+ids.error+')' : '')));
  }
  done(out);
})().catch(error=>done([row(scope,'Asset check failed: '+error)]));
""", asynchronous=True)


def check_overlap(driver: Any) -> list[Finding]:
    return evaluate(driver, "overlap", r"""
const elements=nodes(interactive), out=[], restore=saveScroll();
const boxes=elements.map(e=>e.getBoundingClientRect());
try {
  for(let i=0;i<elements.length;i++) {
    const e=elements[i], a=boxes[i];
    for(let j=i+1;j<elements.length;j++) {
      const other=elements[j], b=boxes[j];
      if(e.contains(other)||other.contains(e))continue;
      const area=Math.max(0,Math.min(a.right,b.right)-Math.max(a.left,b.left))*Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top));
      if(area>4)out.push(row(e,`Overlap ${area.toFixed(1)}px² with ${css(other)}`));
    }
    const r=e.getBoundingClientRect();
    if(r.top<0||r.left<0||r.bottom>innerHeight||r.right>innerWidth)e.scrollIntoView({block:'center',inline:'center',behavior:'instant'});
    let issue=covered(e);
    // A sticky bar covers whatever scrolls under it; a reader scrolls first, so centre the element and look again.
    if(issue){e.scrollIntoView({block:'center',inline:'center',behavior:'instant'});issue=covered(e);}
    if(issue)out.push(row(e,issue));
  }
}finally{restore();}
return out;
""")


def check_names(driver: Any) -> list[Finding]:
    return evaluate(driver, "names", r"""
return nodes(interactive).filter(e=>{
  const labelled=(e.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>document.getElementById(id)?.textContent || '').join(' ');
  const labels=[...(e.labels || [])].map(n=>n.innerText || '').join(' ');
  const alt=[...e.querySelectorAll('img[alt]')].map(n=>n.alt || '').join(' ');
  return ![e.getAttribute('aria-label'),labelled,e.getAttribute('title'),labels,alt,e.innerText,
    e.matches('input[type="image"]') ? e.getAttribute('alt') : ''].some(v=>typeof v==='string'&&v.trim());
}).map(e=>row(e,'Interactive element has no accessible name'));
""")


def start_stability(driver: Any) -> list[Finding]:
    return evaluate(driver, "stability", r"""
window.__tourObserver?.disconnect();
window.__tourShifts=0;
if(!window.PerformanceObserver || !PerformanceObserver.supportedEntryTypes?.includes('layout-shift'))
  return [row(scope,'layout-shift PerformanceObserver unavailable')];
const collect=entries=>{for(const e of entries)if(!e.hadRecentInput)window.__tourShifts+=e.value;};
window.__tourCollectShifts=collect;
window.__tourObserver=new PerformanceObserver(list=>collect(list.getEntries()));
window.__tourObserver.observe({type:'layout-shift',buffered:false});
return [];
""")


def check_stability(driver: Any) -> list[Finding]:
    return evaluate(driver, "stability", r"""
const done=arguments[arguments.length-1], out=[];
const selected=()=>[...new Set([
  ...document.querySelectorAll('#main h1,#main h2,#main h3,#main h4,#main .card,#main [class*="card"],#main button,#main > *'),
])].filter(visible).slice(0,400).concat([...document.querySelectorAll('.doodle-layer img')].filter(visible))
  .filter(e=>!(e.getAnimations?.() || []).length);
setTimeout(()=>{
  window.__tourCollectShifts?.(window.__tourObserver?.takeRecords() || []);
  window.__tourObserver?.disconnect();
  const shift=window.__tourShifts;
  if(typeof shift!=='number'||!Number.isFinite(shift))out.push(row(scope,'Invalid layout-shift measurement'));
  else if(shift>0.1)out.push(row(document.querySelector('#main'),`Layout shift total=${shift.toFixed(4)} > 0.1`));
  const before=selected().map(e=>({e,selector:css(e),r:e.getBoundingClientRect()}));
  setTimeout(()=>{
    const after=new Set(selected());
    for(const {e,selector,r} of before) {
      if((e.getAnimations?.() || []).length)continue;
      if(!after.has(e)){out.push({selector,detail:'Element disappeared during 1500 ms idle'});continue;}
      const b=e.getBoundingClientRect(), dx=b.x-r.x, dy=b.y-r.y;
      if(Math.abs(dx)>1||Math.abs(dy)>1)out.push(row(e,`Idle movement dx=${dx.toFixed(1)}, dy=${dy.toFixed(1)}px`));
      after.delete(e);
    }
    for(const e of after)out.push(row(e,'Element appeared during 1500 ms idle'));
    done(out);
  },1500);
},300);
""", asynchronous=True)


def check_focus(driver: Any) -> list[Finding]:
    from selenium.webdriver import ActionChains
    from selenium.webdriver.common.keys import Keys

    result: list[Finding] = []
    result.extend(evaluate(driver, "focus", """
window.__tourFocusRestore=saveScroll();
window.__tourBodyTabindex=document.body.getAttribute('tabindex');
window.__tourFocusSeen=false;
document.body.setAttribute('tabindex','-1');document.body.focus();
return [];
"""))
    try:
        for step in range(30):
            ActionChains(driver).send_keys(Keys.TAB).perform()
            step_result = driver.execute_script(JS + r"""
const e=document.activeElement, out=[];
if(!e || e===document.body || e===document.documentElement)
  return window.__tourFocusSeen ? 'end' : [row(e,'Tab focus fell to body')];
window.__tourFocusSeen=true;
if(!visible(e))out.push(row(e,'Tab focus is hidden'));
const issue=covered(e); if(issue)out.push(row(e,'Tab focus '+issue));
// The ring may belong to a wrapper styled with :focus-within (filter boxes, search forms).
let ring=false;
for(let n=e, depth=0; n && n!==document.body && depth<3; n=n.parentElement, depth++) {
  const s=getComputedStyle(n);
  if((s.outlineStyle!=='none'&&parseFloat(s.outlineWidth)>0)||s.boxShadow!=='none'){ring=true;break;}
}
if(!ring)out.push(row(e,'Tab focus has no outline or box-shadow'));
return out;
""", getattr(driver, "_tour_scope", "body"))
            if step_result == "end":
                break
            result.extend(rows(driver, "focus", step_result))
    except Exception as error:
        result.append(finding(driver, "focus", "body", f"Tab traversal failed at step {step + 1}: {error}"[:500]))
    finally:
        driver.execute_script("""
document.activeElement?.blur();window.__tourFocusRestore?.();
if(window.__tourBodyTabindex===null)document.body.removeAttribute('tabindex');
else document.body.setAttribute('tabindex',window.__tourBodyTabindex);
""")
    return result


CHECKS: tuple[Callable[[Any], list[Finding]], ...] = (
    check_page_overflow, check_clipped_text, check_raw_text, check_assets, check_overlap, check_names,
)


def known_match(item: Finding, known: Known) -> bool:
    return (item.check == known.check and item.route == known.route
            and (item.selector == known.selector or known.selector in item.detail))


def partition_known(findings: list[Finding]) -> tuple[list[Finding], list[Finding], list[Known]]:
    matched = {k for k in KNOWN if any(known_match(f, k) for f in findings)}
    return ([f for f in findings if not any(known_match(f, k) for k in KNOWN)],
            [f for f in findings if any(known_match(f, k) for k in KNOWN)],
            [k for k in KNOWN if k not in matched])


def route_slug(route: str) -> str:
    # A digest prevents different note/query URLs sharing the same sanitised filename.
    import hashlib
    return (re.sub(r"[^a-zA-Z0-9_-]+", "-", route).strip("-")[:70] or "home") + "-" + hashlib.sha256(route.encode()).hexdigest()[:8]


def navigate(driver: Any, route: str, stability: bool = False) -> list[Finding]:
    action = getattr(driver, "_tour_actions", {}).get(route)
    result: list[Finding] = []
    if action and getattr(driver, "_tour_family", "") != action[0]:
        result.extend(navigate(driver, action[0]))
        result.extend(check_console(driver))
    driver._tour_route = route
    driver._tour_scope = "body"
    driver.get_log("browser")
    if stability:
        result.extend(start_stability(driver))
    if action:
        control = driver.find_element("css selector", action[1])
        driver.execute_script("document.activeElement?.blur();arguments[0].click();window.scrollTo({left:0,top:0,behavior:'instant'})", control)
        driver._tour_family = action[0]
    else:
        driver.execute_script("document.activeElement?.blur(); location.hash=arguments[0]; window.scrollTo({left:0,top:0,behavior:'instant'})", route)
        driver._tour_family = route
    result.extend(wait_settled(driver))
    return result


def discover_links(driver: Any, selector: str) -> list[str]:
    value = driver.execute_script(JS + "return nodes(arguments[1]).map(e=>e.getAttribute('href') || '').filter(h=>h.startsWith('#/'));", "body", selector)
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        raise ValueError("Invalid route discovery result")
    return list(dict.fromkeys(value))


def discover_memory_tabs(driver: Any) -> list[str]:
    """Tabs may use local fragments or buttons; activate their actual DOM controls."""
    language = "en" if str(driver._tour_mode).startswith("en-") else "tr"
    messages = json.loads((ROOT / "beyin_web/static/i18n" / f"{language}.json").read_text(encoding="utf-8-sig"))
    titles = [messages[f"memory.{name}.title"] for name in ("identity", "rules", "last_session", "threads", "decisions")]
    value = driver.execute_script(JS + r"""
const titles=arguments[1], title=e=>(e.innerText || '').trim().replace(/\s*\(\d+\)\s*$/u,'');
let tabs=nodes('[role="tab"],[role="tablist"] a[href],.tabs a[href],.tabs button,a.tab[href],button.tab');
if(!tabs.length)tabs=nodes('a[href],button').filter(e=>titles.includes(title(e)));
return tabs.map((e,index)=>{
  const href=e.getAttribute('href') || '';
  return {route:href.startsWith('#/')&&href!=='#/hafiza' ? href : '#/hafiza [tab-'+(index+1)+']',
    selector:css(e,false),href,label:title(e),decisions:title(e)===titles[titles.length-1]};
});
""", "#main", titles)
    if not isinstance(value, list) or any(not isinstance(item, dict)
        or any(not isinstance(item.get(key), str) for key in ("route", "selector", "href", "label"))
        or not isinstance(item.get("decisions"), bool) for item in value):
        raise ValueError("Invalid memory tab discovery result")
    driver._tour_memory_decisions = ""
    actions = getattr(driver, "_tour_actions", {})
    for item in value:
        actions[item["route"]] = ("#/hafiza", item["selector"])
        if item["decisions"]:
            driver._tour_memory_decisions = item["route"]
    driver._tour_actions = actions
    return list(dict.fromkeys(item["route"] for item in value))


def doodle_snapshot(driver: Any) -> list[dict[str, Any]]:
    value = driver.execute_script(JS + "return nodes('.doodle-layer img').map(e=>{const r=e.getBoundingClientRect();return {src:e.getAttribute('src') || '',x:r.x,y:r.y};});", "body")
    if not isinstance(value, list) or any(not isinstance(v, dict) or not isinstance(v.get("src"), str)
        or any(not isinstance(v.get(k), (int, float)) for k in ("x", "y")) for v in value):
        raise ValueError("Invalid doodle snapshot result")
    return value


def check_memory_return(driver: Any, tabs: list[str], baseline: list[dict[str, Any]]) -> list[Finding]:
    if not tabs:
        return [finding(driver, "stability", "#main", "Memory tab links were not found")]
    decisions = getattr(driver, "_tour_memory_decisions", "")
    if not isinstance(decisions, str) or decisions not in tabs:
        return [finding(driver, "stability", "#main", "Decisions tab link was not found")]
    out = navigate(driver, decisions)
    out.extend(check_console(driver))
    out.extend(navigate(driver, tabs[0]))
    out.extend(check_console(driver))
    after = doodle_snapshot(driver)
    remaining = list(after)
    changed = len(after) != len(baseline)
    for before in baseline:
        match = next((item for item in remaining if item["src"] == before["src"]
                      and abs(item["x"]-before["x"]) <= 1 and abs(item["y"]-before["y"]) <= 1), None)
        if match is None:
            changed = True
        else:
            remaining.remove(match)
    if changed:
        out.append(finding(driver, "stability", ".doodle-layer img", f"Memory tab return changed doodles: before={baseline}, after={after}"))
    return out


def check_popups(driver: Any) -> list[Finding]:
    from selenium.webdriver import ActionChains
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support.ui import WebDriverWait

    result = navigate(driver, "#/")
    messages = json.loads((ROOT / "beyin_web/static/i18n" / ("en.json" if str(driver._tour_mode).startswith("en-") else "tr.json")).read_text(encoding="utf-8-sig"))
    for name, trigger, panel in (
        ("quick-jump", "#global-search", ".quick-jump[open]"),
        ("settings", "", ".settings-drawer[open]"),
        ("health", ".local-status", ".health-drawer[open]"),
        ("vault", "button.vault-trigger", ""),
    ):
        driver._tour_route = "#/ [" + name + "]"
        driver._tour_scope = "body"
        try:
            if name == "settings":
                label = messages["shell.settings"]
                opener = driver.execute_script(JS + "return nodes('button').find(e=>[e.getAttribute('aria-label'),e.title,e.innerText].some(s=>s?.trim()===arguments[1])) || document.querySelector('button.settings-trigger,button.settings-button');", "body", label)
            else:
                opener = driver.find_element("css selector", trigger)
            if opener is None:
                raise ValueError("Opening control not found")
            driver.execute_script("arguments[0].focus()", opener)
            driver.execute_script(JS + "window.__tourBeforePopup=new Set([...document.querySelectorAll('*')].filter(visible));", "body")
            driver.get_log("browser")
            if name == "quick-jump":
                ActionChains(driver).key_down(Keys.CONTROL).send_keys("k").key_up(Keys.CONTROL).perform()
            else:
                opener.click()
            panel = WebDriverWait(driver, 5, poll_frequency=0.05).until(lambda d: d.execute_script(JS + r"""
const trigger=arguments[1], preferred=arguments[2];
const id=trigger?.getAttribute('aria-controls');
let target=id ? document.getElementById(id) : null;
if(target&&!visible(target))target=null;
target ||= preferred ? document.querySelector(preferred) : null;
if(target&&!visible(target))target=null;
target ||= [...document.querySelectorAll('[role="menu"],[role="listbox"],[role="dialog"],dialog[open],[popover]')].find(visible);
if(!target){
  const fresh=[...document.querySelectorAll('div,section,aside,ul')].filter(e=>visible(e)&&!window.__tourBeforePopup?.has(e)&&!e.contains(trigger));
  target=fresh.find(e=>!fresh.some(p=>p!==e&&p.contains(e)));
}
return target && visible(target) ? css(target) : '';
""", "body", opener, panel))
            if not isinstance(panel, str):
                raise ValueError("Invalid popup discovery result")
            WebDriverWait(driver, 5, poll_frequency=0.05).until(lambda d: d.find_element("css selector", panel).is_displayed())
            driver._tour_scope = panel
            result.extend(wait_popup_settled(driver))
            for check in (check_clipped_text, check_raw_text, check_overlap, check_names):
                result.extend(check(driver))
            result.extend(check_console(driver))
            ActionChains(driver).send_keys(Keys.ESCAPE).perform()
            try:
                WebDriverWait(driver, 2, poll_frequency=0.05).until(lambda d: not any(e.is_displayed() for e in d.find_elements("css selector", panel)))
            except Exception:
                result.append(finding(driver, "focus", panel, "Escape did not close popup"))
            if driver.switch_to.active_element != opener:
                result.append(finding(driver, "focus", trigger or "button", "Escape did not return focus to opening control"))
        except Exception as error:
            result.append(finding(driver, "popup", trigger or panel or "body", f"{name}: {error}"[:500]))
        finally:
            driver._tour_scope = "body"
            # Recover a failed overlay so all remaining routes still get checked.
            ActionChains(driver).send_keys(Keys.ESCAPE).perform()
    return result


def wait_popup_settled(driver: Any) -> list[Finding]:
    return evaluate(driver, "settled", r"""
const done=arguments[arguments.length-1]; let ended=false,frames=0;
const finish=r=>{if(!ended){ended=true;clearTimeout(timer);done(r);}};
const timer=setTimeout(()=>finish([row(scope,'Popup did not settle within 5000 ms')]),5000);
const tick=()=>{if(ended)return;const ready=scope&&!scope.querySelector('[aria-busy="true"],.skeleton')&&scope.getAttribute('aria-busy')!=='true'&&document.fonts?.status==='loaded';
frames=ready?frames+1:0;if(frames>=2)finish([]);else requestAnimationFrame(tick);};requestAnimationFrame(tick);
""", asynchronous=True)


@dataclass
class TourResult:
    mode: str
    findings: list[Finding]
    screenshots: dict[str, Path]
    routes: list[str]
    seconds: float


def run_tour(driver: Any, base_url: str, language: str, width: int, height: int,
             *, screenshots: Path | None = None, detail_limit: int = 1,
             require_details: bool = False) -> TourResult:
    started = monotonic()
    driver._tour_mode = f"{language}-{width}"
    driver._tour_route = "#/"
    driver._tour_scope = "body"
    driver._tour_actions = {}
    driver._tour_family = ""
    driver.set_script_timeout(7)
    driver.set_window_size(width, height)
    # A page left by the previous test may still be loading from its stopped server; leave it before
    # clearing the log, or its refused requests land in this tour's console findings.
    driver.get("about:blank")
    driver.get_log("browser")
    driver.get(base_url + "/")
    # The server supplies the language; a previous tour's persisted choice must not win.
    driver.execute_script("localStorage.clear()")
    driver.refresh()
    findings: list[Finding] = wait_settled(driver) + check_console(driver)
    shots: dict[str, Path] = {}
    queue = list(ROUTES)
    visited: list[str] = []
    tabs: list[str] = []
    stability = language == "tr" and width == 1672
    if screenshots is not None:
        screenshots.mkdir(parents=True, exist_ok=True)
    while queue:
        route = queue.pop(0)
        if route in visited:
            continue
        visited.append(route)
        try:
            findings.extend(navigate(driver, route, stability))
            if route == "#/hafiza":
                tabs = discover_memory_tabs(driver)
                queue.extend(tabs)
                if require_details and not tabs:
                    findings.append(finding(driver, "discovery", "#main a[href]", "Synthetic memory tab links were not found"))
            if route in ("#/projeler", "#/bilgi"):
                prefix = route + "/"
                links = discover_links(driver, '#main a[href^="' + prefix + '"]')
                queue.extend(links[:detail_limit])
                # Knowledge can redirect to its first record before discovery.
                current = driver.execute_script("return location.hash")
                if not links and isinstance(current, str) and current.startswith(prefix) and current not in queue:
                    queue.append(current)
                if require_details and not links and not (isinstance(current, str) and current.startswith(prefix)):
                    findings.append(finding(driver, "discovery", "#main a[href]", "Synthetic detail page links were not found"))
            if stability:
                findings.extend(check_stability(driver))
            for check in CHECKS:
                findings.extend(check(driver))
            if language == "tr":
                findings.extend(check_focus(driver))
            findings.extend(check_console(driver))
            driver.execute_script("document.activeElement?.blur(); window.scrollTo({left:0,top:0,behavior:'instant'})")
            if screenshots is not None:
                path = screenshots / f"{driver._tour_mode}-{route_slug(route)}.png"
                if not driver.save_screenshot(str(path)):
                    findings.append(finding(driver, "screenshot", "body", "Screenshot could not be saved"))
                else:
                    shots[route] = path
            if route == "#/hafiza" and stability and tabs:
                baseline = doodle_snapshot(driver)
                findings.extend(check_memory_return(driver, tabs, baseline))
        except Exception as error:
            findings.append(finding(driver, "tour", "body", f"Route inspection failed: {error}"[:700]))
    findings.extend(check_popups(driver))
    # Multiple Tab cycles can visit the same failing control more than once.
    return TourResult(str(driver._tour_mode), list(dict.fromkeys(findings)), shots, visited, monotonic()-started)
