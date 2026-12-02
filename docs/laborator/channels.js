/* Channel models acting on half-pulse durations (seconds). Both return edge times
   in seconds, edges[0] = 0 (tape start), half i = e[i+1]-e[i].
   RomLab.channels.edgeChannel(halvesSeconds, {k=1, wow=0, flutter=0, J=0 (seconds sigma),
        fs=0 (quantise to 1/fs; 0=off), seed=1})
     port of sim/channel.py: quantize -> speed/wow(0.5 Hz)/flutter(8 Hz) -> gaussian jitter.
   RomLab.channels.audioChannel(halvesSeconds, {fs=44100, fc=6000, snr_db=null (null=no noise),
        noiseBeforeLP=true, hyst=0.05, seed=1, pink=false, invert=false})
     port of audiocheck: render +-1 square wave, 1st-order HP 100 Hz, noise (white, or pink),
     2nd-order Butterworth LP fc, SNR measured after LP (noise scaled to the filtered noise rms),
     zero-crossing with linear interpolation + Schmitt hysteresis +-hyst*RMS. */
(function (root, factory) {
  const rng = (typeof module === 'object' && module.exports) ? require('./rng.js') : root.RomLab.rng;
  const api = factory(rng);
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.RomLab = root.RomLab || {}; root.RomLab.channels = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function (rng) {
  const MIN_GAP = 1e-9;
  function toEdges(h) { const e = [0]; let t = 0; for (const x of h) { t += x; e.push(t); } return e; }

  function quantize(edges, fs) {
    if (!fs) return edges;
    const out = [0];
    for (let i = 1; i < edges.length; i++) {
      const q = Math.round(edges[i] * fs);
      if (q === out[out.length - 1]) out.pop(); else out.push(q);
    }
    if (!out.length) out.push(0);
    return out.map(q => q / fs);
  }
  function speedWow(edges, k, aw, af, phiF, phiW) {
    if (aw === 0 && af === 0) { if (k === 1) return edges; return edges.map(t => t / k); }
    const out = [0]; let treal = 0, prev = 0;
    for (let i = 1; i < edges.length; i++) {
      const tau = edges[i], mid = 0.5 * (tau + prev);
      const kk = k * (1 + aw * Math.sin(Math.PI * mid + phiW) + af * Math.sin(16 * Math.PI * mid + phiF));
      treal += (tau - prev) / kk; out.push(treal); prev = tau;
    }
    return out;
  }
  function jitter(edges, sigma, r) {
    if (sigma <= 0) return edges;
    const out = [edges[0]]; let prev = edges[0];
    for (let i = 1; i < edges.length; i++) {
      let t = edges[i] + r.gauss(0, sigma);
      if (t <= prev) t = prev + MIN_GAP;
      out.push(t); prev = t;
    }
    return out;
  }
  function edgeChannel(halves, o = {}) {
    const r = rng.make(o.seed != null ? o.seed : 1);
    const k = o.k != null ? o.k : 1, aw = o.wow || 0, af = o.flutter || 0;
    let e = quantize(toEdges(halves), o.fs || 0);
    const phiF = af ? r.random() * 2 * Math.PI : 0, phiW = aw ? r.random() * 2 * Math.PI : 0;
    e = speedWow(e, k, aw, af, phiF, phiW);
    return jitter(e, o.J || 0, r);
  }

  // ---- audio ----
  function render(halves, FS) {
    const idx = []; let t = 0;
    for (const d of halves) { t += d; idx.push(Math.round(t * FS)); }
    const total = idx[idx.length - 1] + 1 + Math.floor(0.01 * FS);
    const x = new Float64Array(total); let lvl = 1, prev = 0;
    for (const i of idx) { if (i > prev) { x.fill(lvl, prev, i); prev = i; } lvl = -lvl; }
    x.fill(lvl, prev, total);
    return x;
  }
  function hp(x, FS, fc) {
    const k = Math.tan(Math.PI * fc / FS), b0 = 1 / (1 + k), a1 = (1 - k) / (1 + k);
    const y = new Float64Array(x.length); let px = 0, py = 0;
    for (let n = 0; n < x.length; n++) { py = b0 * (x[n] - px) + a1 * py; px = x[n]; y[n] = py; }
    return y;
  }
  function lp(x, FS, fc) {
    const w = Math.tan(Math.PI * fc / FS), q = Math.SQRT2, nrm = 1 / (1 + q * w + w * w);
    const c0 = w * w * nrm, c1 = 2 * c0, a1 = 2 * (w * w - 1) * nrm, a2 = (1 - q * w + w * w) * nrm;
    let z1 = 0, z2 = 0; const out = new Float64Array(x.length);
    for (let n = 0; n < x.length; n++) {
      const v = x[n], o = c0 * v + z1; z1 = c1 * v - a1 * o + z2; z2 = c0 * v - a2 * o; out[n] = o;
    }
    return out;
  }
  function rms(x) { let s = 0; for (let i = 0; i < x.length; i++) s += x[i] * x[i]; return Math.sqrt(s / x.length); }
  function noise(n, r, pink) {
    const w = new Float64Array(n);
    if (!pink) { for (let i = 0; i < n; i++) w[i] = r.gauss(0, 1); return w; }
    let b0 = 0, b1 = 0, b2 = 0, b3 = 0, b4 = 0, b5 = 0, b6 = 0; // Paul Kellet pink filter
    for (let i = 0; i < n; i++) {
      const wn = r.gauss(0, 1);
      b0 = 0.99886 * b0 + wn * 0.0555179; b1 = 0.99332 * b1 + wn * 0.0750759;
      b2 = 0.96900 * b2 + wn * 0.1538520; b3 = 0.86650 * b3 + wn * 0.3104856;
      b4 = 0.55000 * b4 + wn * 0.5329522; b5 = -0.7616 * b5 - wn * 0.0168980;
      w[i] = b0 + b1 + b2 + b3 + b4 + b5 + b6 + wn * 0.5362; b6 = wn * 0.115926;
    }
    return w;
  }
  function detect(x, FS, hyst) {
    const h = hyst * rms(x), edges = [0]; let state = 0, lastZc = null, px = x[0];
    for (let n = 1; n < x.length; n++) {
      const v = x[n];
      if ((px < 0) !== (v < 0) && px !== v) lastZc = (n - 1 + px / (px - v)) / FS;
      if (v > h) { if (state < 0 && lastZc !== null) edges.push(lastZc); state = 1; }
      else if (v < -h) { if (state > 0 && lastZc !== null) edges.push(lastZc); state = -1; }
      px = v;
    }
    return edges;
  }
  function audioChannel(halves, o = {}) {
    const FS = o.fs || 44100, fc = o.fc || 6000, r = rng.make(o.seed != null ? o.seed : 1);
    const x = render(halves, FS);
    if (o.invert) for (let i = 0; i < x.length; i++) x[i] = -x[i];
    const xh = hp(x, FS, 100);
    const snr = o.snr_db == null ? null : o.snr_db;
    let y;
    if (snr == null) y = lp(xh, FS, fc);
    else if (o.noiseBeforeLP !== false) {
      const clean = lp(xh, FS, fc), sg = rms(clean) / Math.pow(10, snr / 20);
      const w = lp(noise(x.length, r, !!o.pink), FS, fc), kk = sg / rms(w);
      y = clean; for (let i = 0; i < y.length; i++) y[i] += kk * w[i];
    } else {
      y = lp(xh, FS, fc); const sg = rms(y) / Math.pow(10, snr / 20), w = noise(x.length, r, !!o.pink);
      const kk = sg / rms(w); for (let i = 0; i < y.length; i++) y[i] += kk * w[i];
    }
    return detect(y, FS, o.hyst != null ? o.hyst : 0.05);
  }
  return { edgeChannel, audioChannel, toEdges };
});
