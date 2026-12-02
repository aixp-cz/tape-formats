/* ZX Spectrum TAP block -> half-pulse list (T-states, 3.5 MHz).
   API (RomLab.tape):
     makeBlock(flag, payload)  -> Uint8Array [flag, ...payload, xor]
     blockHalves(blockBytes, {pilot, pause}) -> number[] half-pulse durations in T
         (pilot halves of 2168, sync 667+735, each bit = two equal halves 855 / 1710, MSB first)
     defaultPilot(flag) -> 8063 if flag<128 else 3223
     parseTap(bytes) -> [Uint8Array block (flag..checksum), ...]
     toSeconds(halvesT, scale=1) -> number[] seconds
     halvesToEdges(halvesSeconds) -> [0, t1, t2, ...] cumulative edge times */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.RomLab = root.RomLab || {}; root.RomLab.tape = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  const T = { PILOT: 2168, SYNC1: 667, SYNC2: 735, B0: 855, B1: 1710, HZ: 3500000 };
  function makeBlock(flag, payload) {
    const out = new Uint8Array(payload.length + 2);
    out[0] = flag; let x = flag;
    for (let i = 0; i < payload.length; i++) { out[i + 1] = payload[i]; x ^= payload[i]; }
    out[payload.length + 1] = x;
    return out;
  }
  function defaultPilot(flag) { return flag < 128 ? 8063 : 3223; }
  function blockHalves(block, opts = {}) {
    const pilot = opts.pilot != null ? opts.pilot : defaultPilot(block[0]);
    const d = [];
    for (let i = 0; i < pilot; i++) d.push(T.PILOT);
    d.push(T.SYNC1, T.SYNC2);
    for (let k = 0; k < block.length; k++) {
      const b = block[k];
      for (let i = 7; i >= 0; i--) { const h = (b >> i) & 1 ? T.B1 : T.B0; d.push(h, h); }
    }
    if (opts.pause) d.push(opts.pause); // optional trailing half (silence tail)
    return d;
  }
  function parseTap(bytes) {
    const blocks = []; let p = 0;
    while (p + 2 <= bytes.length) {
      const n = bytes[p] | (bytes[p + 1] << 8); p += 2;
      if (n < 2 || p + n > bytes.length) throw new Error('bad TAP block length');
      blocks.push(Uint8Array.from(bytes.subarray(p, p + n))); p += n;
    }
    return blocks;
  }
  function toSeconds(halvesT, scale = 1) { return halvesT.map(h => h * scale / T.HZ); }
  function halvesToEdges(h) { const e = [0]; let t = 0; for (const x of h) { t += x; e.push(t); } return e; }
  return { T, makeBlock, blockHalves, defaultPilot, parseTap, toSeconds, halvesToEdges };
});
