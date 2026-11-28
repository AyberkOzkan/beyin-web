// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
// Where the margin doodles go. Pure: zones in, places out, so the rule can be tested without a page.

export function seeded(text) {
  let state = 2166136261;
  for (const char of String(text)) state = Math.imul(state ^ char.codePointAt(0), 16777619);
  return () => {
    state = (state + 0x6D2B79F5) | 0;
    let value = Math.imul(state ^ (state >>> 15), state | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

// A zone is a stretch of the page that nothing else uses. Small ones are left empty, large ones get a few
// doodles with room between them; the same seed always gives the same places, so nothing jumps on a redraw.
export function placeDoodles(zones, sources, seed) {
  const placed = [];
  const used = new Set();
  for (const zone of zones) {
    if (!sources.length || zone.width < 150 || zone.height < 120) continue;
    // A tall zone is taken in bands, a wide band in cells: one doodle at most in each, and not in every one.
    const bands = Math.max(1, Math.floor(zone.height / 300)), cells = Math.max(1, Math.min(4, Math.floor(zone.width / 340)));
    const high = Math.min(300, zone.height), wide = Math.min(340, zone.width);
    for (let band = 0; band < bands; band++) {
      for (let cell = 0; cell < cells; cell++) {
        const next = seeded(`${seed}:${zone.key}:${band}:${cell}`);
        const size = Math.round(Math.min(108, high - 28, wide - 56) * (0.72 + next() * 0.28));
        const skip = (band > 0 || cell > 0) && next() < 0.3;
        const x = zone.x + wide * cell + 24 + next() * Math.max(0, wide - size - 48);
        const y = zone.y + zone.height - high * (band + 1) + 12 + next() * Math.max(0, high - size - 24);
        const turn = Math.round((next() - 0.5) * 28);
        if (skip || size < 56) continue;
        // Each cell prefers its own drawing; on a clash it takes the next unused one, so one page shows no repeats
        // while there are drawings to spare, and a cell elsewhere changing moves nothing else.
        let index = Math.floor(next() * sources.length);
        for (let step = 0; step < sources.length && used.has(sources[index]); step++) index = (index + 1) % sources.length;
        used.add(sources[index]);
        placed.push({ source: sources[index], x: Math.round(x), y: Math.round(y), size, turn });
      }
    }
  }
  return placed;
}
