// Node >= 18:  node run_rom_experiments.mjs   -> prints tables, writes results_rom.json
import { createRequire } from 'module';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
const require = createRequire(import.meta.url);
const here = path.dirname(fileURLToPath(import.meta.url));
const E = p => require(path.join(here, 'engine', p));
const rng = E('rng.js'), tape = E('tape.js'), ch = E('channels.js'), RL = E('romloader.js'), ideal = E('idealzx.js');

const T0 = Date.now();
const HZ = 3.5e6, HALF_S = 2168 / HZ;
const PILOT = 2400;   // default pilot halves for sweeps (800 is NOT enough for the ROM, see notes)
const eq = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
function payloadFor(seed, n = 64) { const r = rng.make(1000 + seed); return Uint8Array.from({ length: n }, () => (r.random() * 256) | 0); }
function mkHalves(payload, pilot) { return tape.toSeconds(tape.blockHalves(tape.makeBlock(0xFF, payload), { pilot })); }
let totalT = 0, totalRomMs = 0;
function rom(edges, payload, flag = 0xFF) {
  const t = Date.now();
  const r = RL.runLdBytes(edges, { flag, length: payload.length });
  totalRomMs += Date.now() - t; totalT += r.tstates;
  return r.ok && eq(r.bytes, payload);
}
function idl(edges, payload) {
  const d = ideal.decode(edges, payload.length + 1);
  return !!d && d[0] === 0xFF && eq(d.subarray(1), payload);
}
function pct(a) { return a.filter(Boolean).length / a.length; }
const out = { meta: { pilotSweep: PILOT, note: 'pilot 800 halves is insufficient for the real ROM: LD-START waits ~1.0 s (HL=0x0415 delay loop at 0x0571) after the first edge before counting leader pulses' } };

// ---------- S sanity
{
  const S = {};
  const p = payloadFor(0);
  const e = ch.edgeChannel(mkHalves(p, PILOT), {});
  S.random64 = rom(e, p);
  const tapPath = path.join(here, '..', 'firmware', 'tap-rmt', 'main', 'demo.tap');
  const blocks = tape.parseTap(fs.readFileSync(tapPath));
  S.demoBlocks = blocks.length; S.demo = [];
  for (const b of blocks) {
    const flag = b[0], payload = b.subarray(1, b.length - 1);
    const edges = ch.edgeChannel(tape.toSeconds(tape.blockHalves(b)), {}); // real pilot counts
    const r = RL.runLdBytes(edges, { flag, length: payload.length });
    S.demo.push({ flag, len: payload.length, ok: r.ok && eq(r.bytes, payload), tstates: r.tstates });
  }
  // minimal pilot count the ROM accepts (64 B, nominal)
  let minPilot = null;
  for (let pc = 1500; pc <= 2600; pc += 10) if (rom(ch.edgeChannel(mkHalves(p, pc), {}), p)) { minPilot = pc; break; }
  S.minPilotHalves = minPilot;
  out.S = S; console.log('S sanity', JSON.stringify(S));
}

// ---------- A speed sweep
function contiguous(map, center, key) { // map: array of {x, ok}; contiguous all-ok range around center
  const xs = map.map(m => m.x); let i = xs.findIndex(x => Math.abs(x - center) < 1e-9);
  if (i < 0 || !map[i][key]) return null;
  let lo = i, hi = i; while (lo > 0 && map[lo - 1][key]) lo--; while (hi < map.length - 1 && map[hi + 1][key]) hi++;
  return [xs[lo], xs[hi]];
}
{
  const rows = [];
  for (let ki = 60; ki <= 160; ki++) {
    const k = ki / 100, rOk = [], iOk = [];
    const pilot = Math.max(PILOT, Math.ceil(1.6 * k / HALF_S));
    for (let s = 0; s < 3; s++) {
      const p = payloadFor(s), e = ch.edgeChannel(mkHalves(p, pilot), { k });
      rOk.push(rom(e, p)); iOk.push(idl(e, p));
    }
    rows.push({ x: k, rom: pct(rOk), ideal: pct(iOk), romAll: rOk.every(Boolean), idealAll: iOk.every(Boolean) });
  }
  out.A = { rows, romRange: contiguous(rows, 1, 'romAll'), idealRange: contiguous(rows, 1, 'idealAll') };
  console.log('A speed range ROM', out.A.romRange, 'ideal', out.A.idealRange);
}

// ---------- B edge jitter
{
  const rows = [];
  for (let J = 0; J <= 80; J += 5) {
    const r = [], i = [];
    for (let t = 0; t < 20; t++) {
      const p = payloadFor(t), e = ch.edgeChannel(mkHalves(p, PILOT), { J: J * 1e-6, seed: 5000 + t });
      r.push(rom(e, p)); i.push(idl(e, p));
    }
    rows.push({ x: J, rom: pct(r), ideal: pct(i) });
  }
  out.B = rows; console.log('B done');
}

// ---------- C audio SNR
{
  out.C = {};
  for (const fc of [6000, 3000]) {
    const rows = [];
    for (let snr = 30; snr >= 0; snr -= 3) {
      const r = [], i = [];
      for (let t = 0; t < 20; t++) {
        const p = payloadFor(t), e = ch.audioChannel(mkHalves(p, PILOT), { fc, snr_db: snr, noiseBeforeLP: true, hyst: 0.05, seed: rng.hash(`${fc}|${snr}|${t}`) });
        r.push(rom(e, p)); i.push(idl(e, p));
      }
      rows.push({ x: snr, rom: pct(r), ideal: pct(i) });
    }
    out.C[fc] = rows; console.log('C fc', fc, 'done');
  }
}

// ---------- D synthetic bit periods
{
  const rows = [];
  const pilot = PILOT, nHalves = pilot + 2 + 3 * 16;
  for (let P = 1600; P <= 6000; P += 20) {
    const h = [];
    for (let i = 0; i < pilot; i++) h.push(2168);
    h.push(667, 735);
    for (let i = 0; i < 48; i++) h.push(P / 2);
    const edges = ch.edgeChannel(tape.toSeconds(h), {});
    const tt = Date.now();
    const r0 = RL.runLdBytes(edges, { flag: 0x00, length: 1 });
    const r1 = RL.runLdBytes(edges, { flag: 0xFF, length: 1 });
    totalRomMs += Date.now() - tt;
    totalT += r0.tstates + r1.tstates;
    const full = edges.length - 1;
    const d0 = r0.ok, d1 = r1.bytes[0] === 0xFF && r1.edgesUsed >= full;
    rows.push({ P, dec: d0 ? 0 : d1 ? 1 : null });
  }
  const firstDec0 = rows.find(r => r.dec === 0), lastDec0 = [...rows].reverse().find(r => r.dec === 0);
  const firstDec1 = rows.find(r => r.dec === 1), lastDec1 = [...rows].reverse().find(r => r.dec === 1);
  out.D = {
    firstPeriodDecodedAs0: firstDec0 && firstDec0.P, lastPeriodDecodedAs0: lastDec0 && lastDec0.P,
    firstPeriodDecodedAs1: firstDec1 && firstDec1.P, lastPeriodDecodedAs1: lastDec1 && lastDec1.P,
    failAbove: lastDec1 ? lastDec1.P + 20 : null, rows
  };
  console.log('D', JSON.stringify({ ...out.D, rows: undefined }));
}

out.elapsed_s = (Date.now() - T0) / 1000;
out.perf = { emulatedTStates: totalT, romWallMs: totalRomMs, MTps: totalT / 1e6 / (totalRomMs / 1000) };
fs.writeFileSync(path.join(here, 'results_rom.json'), JSON.stringify(out, null, 1));

// tables
const fmt = x => (100 * x).toFixed(0).padStart(3);
console.log('\nA speed k: rom/ideal success% (3 seeds), every 0.05');
console.log(out.A.rows.filter(r => Math.round(r.x * 100) % 5 === 0).map(r => `${r.x.toFixed(2)}:${fmt(r.rom)}/${fmt(r.ideal)}`).join('  '));
console.log('B jitter us: rom/ideal');
console.log(out.B.map(r => `${r.x}:${fmt(r.rom)}/${fmt(r.ideal)}`).join('  '));
for (const fc of Object.keys(out.C)) {
  console.log(`C fc=${fc} SNR dB: rom/ideal`);
  console.log(out.C[fc].map(r => `${r.x}:${fmt(r.rom)}/${fmt(r.ideal)}`).join('  '));
}
console.log('perf', out.perf, 'elapsed_s', out.elapsed_s);
