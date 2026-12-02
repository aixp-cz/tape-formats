/* Seeded PRNG (mulberry32 + Box-Muller). Identical in Node and browser.
   Usage: const r = RomLab.rng.make(seed); r.random(); r.gauss(mean, sigma) */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.RomLab = root.RomLab || {}; root.RomLab.rng = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  function hash(str) { // FNV-1a 32-bit, for string seeds
    let h = 0x811c9dc5;
    for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 0x01000193); }
    return h >>> 0;
  }
  function make(seed) {
    let s = (typeof seed === 'string' ? hash(seed) : (seed | 0)) >>> 0;
    function random() {
      s = (s + 0x6D2B79F5) >>> 0;
      let t = s;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    }
    function gauss(mean = 0, sigma = 1) {
      let u = random(); if (u < 1e-12) u = 1e-12;
      const v = random();
      return mean + sigma * Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
    }
    return { random, gauss };
  }
  return { make, hash };
});
