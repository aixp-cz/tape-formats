// node validate_lab.mjs  — načte stejné soubory enginu jako laborator.html a ověří klíčová zjištění.
import { createRequire } from 'module';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';
const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
globalThis.window = globalThis;
globalThis.Z80 = new Function('window', fs.readFileSync(path.join(here, 'Z80.js'), 'utf8') + '\nreturn Z80;')(globalThis);
const L = n => require(path.join(here, n));
const rng = L('rng.js'), tape = L('tape.js'), ch = L('channels.js'), ideal = L('idealzx.js'), RL = L('romloader.js');
eval(fs.readFileSync(path.join(here, 'rom48.js'), 'utf8').replace(/^window\./m, 'globalThis.'));
const s = atob(globalThis.ZX48ROM_B64); const rom = Uint8Array.from(s, c => c.charCodeAt(0));
if (rom.length !== 16384) throw new Error('ROM size');
RL.setRom(rom);

const eq = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
const payloadFor = seed => { const r = rng.make(1000 + seed); return Uint8Array.from({ length: 64 }, () => (r.random() * 256) | 0); };
const halves = (p, pilot) => tape.toSeconds(tape.blockHalves(tape.makeBlock(0xFF, p), { pilot }));
function both(edges, p) {
  const r = RL.runLdBytes(edges, { flag: 0xFF, length: p.length });
  const d = ideal.decode(edges, p.length + 1);
  return { rom: r.ok && eq(r.bytes, p), reason: r.reason, ideal: !!d && d[0] === 0xFF && eq(d.subarray(1), p) };
}
let fails = 0;
const check = (name, cond, info) => { console.log((cond ? 'PASS ' : 'FAIL ') + name + '  ' + info); if (!cond) fails++; };

const p = payloadFor(0);
let r = both(ch.edgeChannel(halves(p, 2400), {}), p);
check('nominal: oba dekodéry OK', r.rom && r.ideal, JSON.stringify(r));
r = both(ch.edgeChannel(halves(p, 2400), { k: 1.30 }), p);
check('k=1,30: idealizovaný OK, ROM selže', r.ideal && !r.rom, JSON.stringify(r));
r = both(ch.edgeChannel(halves(p, 800), {}), p);
check('pilot 800: ROM selže (tape-end), idealizovaný OK', r.ideal && !r.rom && r.reason === 'tape-end', JSON.stringify(r));
let nr = 0, ni = 0; const N = 20;
for (let t = 0; t < N; t++) { const q = payloadFor(t); const x = both(ch.edgeChannel(halves(q, 2400), { J: 40e-6, seed: 5000 + t }), q); nr += x.rom; ni += x.ideal; }
check('J=40 µs, 20 pokusů: ROM > idealizovaný', nr > ni, `ROM ${nr}/${N}, idealizovaný ${ni}/${N}`);
// audio kanál: nominální bez šumu a 12 dB
const t0 = Date.now();
r = both(ch.audioChannel(halves(p, 2400), { fs: 44100, fc: 6000, snr_db: null }), p);
check('audio bez šumu: oba OK', r.rom && r.ideal, JSON.stringify(r) + ` (${Date.now() - t0} ms)`);
let ar = 0, ai = 0;
for (let t = 0; t < 8; t++) { const q = payloadFor(t); const x = both(ch.audioChannel(halves(q, 2400), { fc: 6000, snr_db: 12, seed: 100 + t }), q); ar += x.rom; ai += x.ideal; }
console.log(`info: audio SNR 12 dB, 8 pokusů: ROM ${ar}/8, idealizovaný ${ai}/8`);
console.log(fails ? `\n${fails} FAIL` : '\nVŠE OK');
process.exit(fails ? 1 : 0);
