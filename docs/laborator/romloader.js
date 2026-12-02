/* Runs the REAL ZX Spectrum 48K ROM LD-BYTES (0x0556) on the vendored Z80 core, fed by tape edges.

   Loading (works in Node and browser, no bundler):
     Node:    const RL = require('./engine/romloader.js');     // auto-loads ../vendor/minzx/Z80.js + zx48.rom
              (from ESM: createRequire(import.meta.url))
     Browser: <script src="vendor/minzx/Z80.js"></script>       // defines global Z80
              <script src="engine/romloader.js"></script>
              await RomLab.romloader.loadRom('vendor/minzx/zx48.rom');   // or .setRom(Uint8Array(16384))
   (Z80.js refers to the browser global `window`; in Node it is evaluated inside new Function('window',...).)

   API (RomLab.romloader):
     setRom(uint8array16k), loadRom(url) -> Promise, setZ80(ctor)
     runLdBytes(edgeTimesSeconds, {flag=0xFF, length, dest=0x8000, initialLevel=0,
                                   maxTStates, recordBorder=false, onBorder})
        -> { ok, bytes (Uint8Array length), tstates, reason, edgesUsed, border? }
        ok     = carry flag on return from LD-BYTES (checksum + flag OK)
        reason = 'ok' | 'fail' (returned with carry reset: flag mismatch, timeout in a bit, bad checksum)
                 | 'tape-end' (no return and the tape ended; ROM keeps waiting for a leader) | 'maxT'
        edgesUsed = number of tape edges at/before the time of return (progress indicator)
        border = [[tstate, colour3bit], ...] of OUT (FE) when recordBorder
     EAR model: level(t) = initialLevel ^ (number of edges with time <= t) & 1, port 0xFE bit 6.
     Edge lists are as produced by channels.js (edges[0]=0 counts as an edge). No contention, no
     interrupts (INT never fired; LD-BYTES runs DI anyway). T-states are the Z80.js per-instruction
     counts, io_read time = instruction start + 8 T (approx. mid-IN). */
(function (root, factory) {
  const api = factory(root);
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.RomLab = root.RomLab || {}; root.RomLab.romloader = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function (root) {
  const HZ = 3500000, SENTINEL = 0xFFF0;
  let Z80ctor = null, rom = null, cpu = null;
  const ctx = { mem: new Uint8Array(65536), curT: 0, edgeT: null, p: 0, level0: 0, border: null, edges: 0 };

  function nodeLoad() {
    if (typeof process === 'undefined' || !process.versions || !process.versions.node) return;
    const req = typeof require === 'function' ? require : null; if (!req) return;
    const fs = req('fs'), path = req('path'), dir = path.join(__dirname, '..', 'vendor', 'minzx');
    if (!Z80ctor && fs.existsSync(path.join(dir, 'Z80.js'))) {
      const src = fs.readFileSync(path.join(dir, 'Z80.js'), 'utf8');
      Z80ctor = new Function('window', src + '\nreturn Z80;')(undefined);
    }
    if (!rom && fs.existsSync(path.join(dir, 'zx48.rom'))) rom = new Uint8Array(fs.readFileSync(path.join(dir, 'zx48.rom')));
  }
  function setRom(r) { if (r.length < 16384) throw new Error('ROM must be 16384 bytes'); rom = Uint8Array.from(r.subarray(0, 16384)); }
  function setZ80(c) { Z80ctor = c; cpu = null; }
  async function loadRom(url) { const b = await (await fetch(url)).arrayBuffer(); setRom(new Uint8Array(b)); }

  function getCpu() {
    if (cpu) return cpu;
    if (!Z80ctor) { if (typeof root.Z80 === 'function') Z80ctor = root.Z80; else nodeLoad(); }
    if (!Z80ctor) throw new Error('Z80 core not available (load vendor/minzx/Z80.js first)');
    const mem = ctx.mem;
    cpu = new Z80ctor({
      mem_read: a => { if (a === SENTINEL) ctx.done = true; return mem[a]; },
      mem_write: (a, v) => { if (a >= 0x4000) mem[a] = v; },
      io_read: port => {
        if (port & 1) return 0xFF;
        const t = ctx.curT + 8, e = ctx.edgeT, n = e.length;
        let p = ctx.p; while (p < n && e[p] <= t) p++; ctx.p = p;
        return 0xBF | (((ctx.level0 ^ (p & 1)) & 1) << 6) | 0x20 | 0x1F; // bits 0-4,5,7 = 1
      },
      io_write: (port, v) => { if (ctx.border && !(port & 1)) ctx.border.push([ctx.curT, v & 7]); }
    });
    return cpu;
  }

  function runLdBytes(edges, o = {}) {
    if (!rom) nodeLoad();
    if (!rom) throw new Error('ROM not loaded (setRom/loadRom)');
    const c = getCpu(), mem = ctx.mem, length = o.length | 0, dest = o.dest != null ? o.dest : 0x8000;
    mem.fill(0); mem.set(rom, 0);
    const n = edges.length, edgeT = new Float64Array(n);
    for (let i = 0; i < n; i++) edgeT[i] = edges[i] * HZ;
    ctx.edgeT = edgeT; ctx.p = 0; ctx.level0 = o.initialLevel ? 1 : 0; ctx.curT = 0;
    ctx.border = o.recordBorder ? [] : null;
    const lastT = n ? edgeT[n - 1] : 0;
    const maxT = o.maxTStates != null ? o.maxTStates : lastT + 400000;
    c.reset();
    const st = c.getState();
    st.a = o.flag != null ? o.flag & 255 : 0xFF; st.d = (length >> 8) & 255; st.e = length & 255;
    st.ix = dest & 0xFFFF; st.flags.C = 1; st.flags.Z = 0;
    st.sp = 0xFF00 - 2; st.pc = 0x0556; st.iy = 0x5C3A;
    mem[0xFF00 - 2] = SENTINEL & 255; mem[0xFF00 - 1] = SENTINEL >> 8; // return address
    c.setState(st);
    let t = 0, reason = 'maxT';
    ctx.done = false;
    for (;;) {
      ctx.curT = t; t += c.run_instruction();
      if (ctx.done) { reason = 'ret'; break; }
      if (t > maxT) { reason = t > lastT + 400000 && t > lastT ? 'tape-end' : 'maxT'; break; }
    }
    const fin = c.getState();
    let ok = false;
    if (reason === 'ret') { ok = !!fin.flags.C; reason = ok ? 'ok' : 'fail'; }
    let used = ctx.p; while (used < n && edgeT[used] <= t) used++;
    const res = { ok, bytes: mem.slice(dest, dest + length), tstates: t, reason, edgesUsed: used };
    if (ctx.border) res.border = ctx.border;
    return res;
  }
  return { setRom, loadRom, setZ80, runLdBytes, HZ, _ctx: ctx };
});
