// Validates the in-browser engine of docs/index.html (<script id="engine">) under Node.
// Usage: node validate_engine.mjs
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const html = fs.readFileSync(path.join(here, '..', 'index.html'), 'utf8');
const m = html.match(/<script id="engine">([\s\S]*?)<\/script>/);
if (!m) { console.error('engine block not found'); process.exit(2); }
const E = new Function(m[1] + '\n;return Engine;')();

let fail = 0;
const check = (cond, msg) => { console.log((cond ? 'OK   ' : 'FAIL ') + msg); if (!cond) fail++; };

// 1) zero impairment: 100 % for all formats (30 random payloads, 64 B, exact timing)
for (const f of E.ORDER) {
  const r = E.runTrials(f, {}, 30, 7, 64);
  check(r.ok === 30, `${f}: bez poruch ${r.ok}/30`);
}

// 2) speed edges, exact timing, no jitter. Expected limits from the Python simulation.
const expected = { ZX: [0.72, 1.42], Apple2: [0.67, 1.33], MSX1200: [0.71, 1.41], C64: [0.87, 1.13], KCS300: [0.97, 1.04] };
const NP = 6;
function okAt(f, k) {
  for (let s = 0; s < NP; s++) {
    const rng = E.makeRng(100 + s);
    const p = E.randomPayload(rng, 64);
    if (!E.trial(f, p, rng, { k }).ok) return false;
  }
  return true;
}
for (const f of E.ORDER) {
  const [lo, hi] = expected[f];
  let first = null, last = null;
  for (let i = 50; i <= 160; i++) { const k = i / 100; if (okAt(f, k)) { if (first === null) first = k; last = k; } }
  // contiguity
  let contiguous = true;
  for (let i = Math.round(first * 100); i <= Math.round(last * 100); i++) if (!okAt(f, i / 100)) contiguous = false;
  console.log(`     ${f}: simulated full-success range ${first}-${last} (expected ${lo}-${hi})`);
  check(Math.abs(first - lo) <= 0.0101 && Math.abs(last - hi) <= 0.0101, `${f}: meze rychlosti v toleranci +-0.01`);
  check(okAt(f, lo) && okAt(f, hi), `${f}: uspech uvnitr (k=${lo}, k=${hi})`);
  check(!okAt(f, +(lo - 0.01).toFixed(2)) && !okAt(f, +(hi + 0.01).toFixed(2)), `${f}: selhani tesne mimo (k=${(lo - 0.01).toFixed(2)}, k=${(hi + 0.01).toFixed(2)})`);
  check(contiguous, `${f}: pasmo je souvisle`);
}
console.log(fail ? `\n${fail} FAILED` : '\nALL PASSED');
process.exit(fail ? 1 : 0);
