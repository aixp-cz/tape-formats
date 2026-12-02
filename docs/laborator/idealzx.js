/* Idealized ZX decoder, port of sim/formats.py zx_decode (thresholds in T-states).
   RomLab.idealzx.decode(edgesSeconds, n, s=1) -> Uint8Array(n) | null   (edges[0]=tape start)
   Decodes n bytes then checks an (n+1)th XOR byte, i.e. for a TAP block pass n = 1+payloadLen
   (flag included) and slice(1). */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.RomLab = root.RomLab || {}; root.RomLab.idealzx = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  const ZX_T = 1 / 3500000, PILOT_LO = 1168, PILOT_HI = 3168, PILOT_MIN = 256,
        SYNC_MAX = 1500, BIT_SPLIT = 2400, BIT_FAIL = 5300;
  function decode(edges, n, s = 1.0) {
    const inv = 1 / (ZX_T * s), ne = edges.length;
    let cnt = 0, i = 0, found = false;
    while (i + 1 < ne) {
      const x = (edges[i + 1] - edges[i]) * inv; i++;
      if (cnt >= PILOT_MIN && x < SYNC_MAX) { i++; found = true; break; }
      if (x >= PILOT_LO && x <= PILOT_HI) cnt++; else cnt = 0;
    }
    if (!found) return null;
    const out = new Uint8Array(n + 1);
    for (let k = 0; k < n + 1; k++) {
      let v = 0;
      for (let b = 0; b < 8; b++) {
        if (i + 2 >= ne) return null;
        const p = (edges[i + 2] - edges[i]) * inv; i += 2;
        if (p > BIT_FAIL) return null;
        v = (v << 1) | (p >= BIT_SPLIT ? 1 : 0);
      }
      out[k] = v;
    }
    let x = 0; for (let k = 0; k < n; k++) x ^= out[k];
    if (x !== out[n]) return null;
    return out.slice(0, n);
  }
  return { decode };
});
