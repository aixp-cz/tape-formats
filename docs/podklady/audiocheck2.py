"""Audio check 2: pink noise, dropouts, azimuth/HF loss, frequency-domain decoders, worn tape.
Python stdlib only. Reuses ../audiocheck/audiocheck.py (render, detect, get_signal) and ../sim."""
import sys, os, math, random, json, zlib, time
from multiprocessing import Pool
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "audiocheck"))
sys.path.insert(0, os.path.join(HERE, "..", "sim"))
import audiocheck as A
from formats import FORMATS
from channel import speed_wow, durations_to_edges

FS = A.FS; N = A.N; TRIALS = A.TRIALS
DECS = ["ZX", "Apple2", "C64", "MSX1200", "KCS300", "MSX_freq", "KCS_freq"]
SRC = {"MSX_freq": "MSX1200", "KCS_freq": "KCS300"}
FC = 4000.0
SNRS = list(range(30, -1, -3))

# ------------------------------------------------------------- filters / noise
def chain(x, fc, faz=None):
    k = math.tan(math.pi * 100.0 / FS)
    b0 = 1.0 / (1.0 + k); a1 = (1.0 - k) / (1.0 + k)
    y = [0.0] * len(x); px = py = 0.0
    for n, v in enumerate(x):
        py = b0 * (v - px) + a1 * py; px = v; y[n] = py
    w = math.tan(math.pi * fc / FS); q = math.sqrt(2.0)
    nrm = 1.0 / (1.0 + q * w + w * w)
    c0 = w * w * nrm; c1 = 2 * c0
    a1 = 2 * (w * w - 1) * nrm; a2 = (1 - q * w + w * w) * nrm
    z1 = z2 = 0.0
    out = [0.0] * len(y)
    for n, v in enumerate(y):
        o = c0 * v + z1; z1 = c1 * v - a1 * o + z2; z2 = c0 * v - a2 * o; out[n] = o
    if faz:
        k = math.tan(math.pi * faz / FS)
        g = k / (1 + k); p = (k - 1) / (k + 1)   # 1st-order LP (bilinear)
        py = px = 0.0
        o2 = [0.0] * len(out)
        for n, v in enumerate(out):
            py = g * (v + px) - p * py; px = v; o2[n] = py
        out = o2
        k = math.tan(math.pi * 1000.0 / FS); a = (k - 1) / (k + 1)  # 1st-order all-pass @1 kHz
        py = px = 0.0
        o2 = [0.0] * len(out)
        for n, v in enumerate(out):
            py = a * v + px - a * py; px = v; o2[n] = py
        out = o2
    return out

def white(n, r):
    g = r.gauss
    return [g(0.0, 1.0) for _ in range(n)]

def pink(n, r):
    """Paul Kellet refined pink filter on white noise."""
    g = r.gauss
    b0 = b1 = b2 = b3 = b4 = b5 = b6 = 0.0
    out = [0.0] * n
    for i in range(n):
        w = g(0.0, 1.0)
        b0 = 0.99886 * b0 + w * 0.0555179
        b1 = 0.99332 * b1 + w * 0.0750759
        b2 = 0.96900 * b2 + w * 0.1538520
        b3 = 0.86650 * b3 + w * 0.3104856
        b4 = 0.55000 * b4 + w * 0.5329522
        b5 = -0.7616 * b5 - w * 0.0168980
        out[i] = b0 + b1 + b2 + b3 + b4 + b5 + b6 + w * 0.5362
        b6 = w * 0.115926
    return out

def rms(x): return math.sqrt(sum(v * v for v in x) / len(x))

def dropout_gain(n, rate, r):
    g = [1.0] * n
    if rate <= 0: return g
    dur = n / FS; t = 0.0
    depth = 10 ** (-20 / 20.0)
    ramp = int(0.001 * FS)
    while True:
        t += r.expovariate(rate)
        if t >= dur: break
        L = int(r.uniform(0.002, 0.020) * FS); s = int(t * FS)
        for i in range(L):
            j = s + i
            if j >= n: break
            e = min(i, L - 1 - i)
            f = 0.5 * (1 - math.cos(math.pi * e / ramp)) if e < ramp else 1.0
            gv = 1.0 - (1.0 - depth) * f
            if gv < g[j]: g[j] = gv
    return g

# ------------------------------------------------------------- frequency decoder
def freq_decode(y, n, Tb):
    """Per-bit-cell tone discrimination 1200 vs 2400 Hz (Goertzel-equivalent via prefix sums of
    the complex demodulated signal). Start edge found from leader->first 1200 Hz transition,
    refined by max(D_after - D_before); re-synced at every frame's start bit."""
    L = len(y)
    P = {}
    for f in (1200.0, 2400.0):
        w = 2 * math.pi * f / FS
        cr, ci = math.cos(w), -math.sin(w)
        zr, zi = 1.0, 0.0
        pr = [0.0] * (L + 1); pi_ = [0.0] * (L + 1)
        sr = si = 0.0
        for i, v in enumerate(y):
            sr += v * zr; si += v * zi
            pr[i + 1] = sr; pi_[i + 1] = si
            zr, zi = zr * cr - zi * ci, zr * ci + zi * cr
        P[f] = (pr, pi_)
    p1r, p1i = P[1200.0]; p2r, p2i = P[2400.0]
    def D(a, b):
        a = int(round(a)); b = int(round(b))
        if a < 0 or b > L or b <= a: return 0.0
        e1 = (p1r[b] - p1r[a]) ** 2 + (p1i[b] - p1i[a]) ** 2
        e2 = (p2r[b] - p2r[a]) ** 2 + (p2i[b] - p2i[a]) ** 2
        return (e1 - e2) / (e1 + e2 + 1e-12)       # >0: 1200 Hz (bit 0), <0: 2400 Hz (bit 1)
    def refine(lo, hi):
        best = None; bd = lo
        d = int(lo)
        while d <= hi:
            sc = D(d, d + Tb) - D(d - Tb, d)
            if best is None or sc > best: best = sc; bd = d
            d += 1
        return bd
    step = max(1, int(Tb / 4)); pos = int(Tb); run = 0; found = None
    while pos + Tb < L:
        if D(pos, pos + Tb) < 0: run += 1
        else:
            if run >= 20: found = pos; break
            run = 0
        pos += step
    if found is None: return None
    s = refine(found - 0.7 * Tb, found + 0.2 * Tb)
    out = bytearray()
    for bi in range(n):
        bits = [0 if D(s + c * Tb, s + (c + 1) * Tb) > 0 else 1 for c in range(11)]
        if bits[0] != 0 or bits[9] != 1 or bits[10] != 1: return None
        v = 0
        for i in range(8): v |= bits[1 + i] << i
        out.append(v)
        if bi == n - 1: break
        nom = s + 11 * Tb
        s = refine(nom - 0.35 * Tb, nom + 0.35 * Tb)
    return bytes(out)

# ------------------------------------------------------------- experiments
def points(exp):
    if exp == "sanity": return [dict(label="clean", snr=None)]
    if exp == "E0_white": return [dict(label=s, snr=s) for s in SNRS]
    if exp == "E1_pink": return [dict(label=s, snr=s, noise="pink") for s in SNRS]
    if exp == "E2_dropout": return [dict(label=r, snr=20, rate=r) for r in (0, 0.5, 1, 2, 5)]
    if exp == "E3_azimuth": return [dict(label=str(f), snr=20, faz=f) for f in (None, 3000, 2000, 1500)]
    if exp == "E5_worn": return [dict(label=s, snr=s, noise="pink", rate=1, faz=3000, wow=True) for s in SNRS]
    raise ValueError(exp)

def job(a):
    exp, dec, t = a
    fmt = SRC.get(dec, dec)
    payload, d = A.get_signal(fmt, t % 4)
    seed = zlib.crc32(f"{exp}|{dec}|{t}".encode())
    res = {}
    cache_sig = {}; cache_noise = {}; cache_ref = {}
    for pt in points(exp):
        rate = pt.get("rate", 0); faz = pt.get("faz"); wow = pt.get("wow", False); nk = pt.get("noise", "white")
        durs = d
        if wow:
            r = random.Random(seed ^ 0x5A5A)
            e = speed_wow(durations_to_edges(d), 1.0, 0.003, 0.001, r.random() * 2 * math.pi, r.random() * 2 * math.pi)
            durs = [e[i + 1] - e[i] for i in range(len(e) - 1)]
        if wow not in cache_sig: cache_sig[wow] = A.render(durs)
        x = cache_sig[wow]
        n = len(x)
        rk = (wow, faz)
        if rk not in cache_ref: cache_ref[rk] = chain(x, FC, faz)
        ys_nom = cache_ref[rk]
        if rate > 0:
            g = dropout_gain(n, rate, random.Random(seed ^ int(rate * 1000) ^ 0x1234))
            ys = chain([a_ * b_ for a_, b_ in zip(x, g)], FC, faz)
        else:
            ys = ys_nom
        if pt["snr"] is None: y = ys
        else:
            nkey = (nk, faz)
            if nkey not in cache_noise:
                r = random.Random(seed ^ 0xBEEF)
                nz = (pink if nk == "pink" else white)(n, r)
                yn = chain(nz, FC, faz)
                cache_noise[nkey] = (yn, rms(yn))
            yn, rn = cache_noise[nkey]
            amp = rms(ys_nom) / (10 ** (pt["snr"] / 20.0)) / rn
            y = [u + amp * v for u, v in zip(ys, yn)]
        try:
            if dec in SRC:
                got = freq_decode(y, N, FS / (1200.0 if dec == "MSX_freq" else 300.0))
            else:
                got = FORMATS[dec][1](A.detect(y, 0.05), N)
        except Exception:
            got = None
        res[pt["label"]] = (got == payload)
    return exp, dec, res

def cross50(tab, keys):
    """Interpolated SNR where success first drops below 50% (scanning from high SNR)."""
    out = {}
    for f in DECS:
        v = [tab[k][f] for k in keys]
        if v[0] < 0.5: out[f] = "<%s" % keys[0]; continue
        val = None
        for i in range(1, len(v)):
            if v[i] < 0.5:
                x0, x1 = keys[i - 1], keys[i]; y0, y1 = v[i - 1], v[i]
                val = x0 + (0.5 - y0) * (x1 - x0) / (y1 - y0); break
        out[f] = round(val, 1) if val is not None else "<=%s" % keys[-1]
    return out

EXPS = ["sanity", "E0_white", "E1_pink", "E2_dropout", "E3_azimuth", "E5_worn"]

if __name__ == "__main__":
    t0 = time.time()
    exps = sys.argv[1:] or EXPS
    jobs = [(e, f, t) for e in exps for f in DECS for t in range(TRIALS)]
    raw = {}
    with Pool() as p:
        for exp, dec, res in p.imap_unordered(job, jobs, chunksize=1):
            for lab, ok in res.items():
                raw.setdefault(exp, {}).setdefault(str(lab), {}).setdefault(dec, []).append(ok)
    out = {"fs": FS, "payload": N, "trials": TRIALS, "fc": FC, "hyst": 0.05, "decoders": DECS}
    for exp in exps:
        out[exp] = {lab: {f: sum(v) / len(v) for f, v in dd.items()} for lab, dd in raw[exp].items()}
    for exp in ("E0_white", "E1_pink", "E5_worn"):
        if exp in out:
            tab = {int(k): v for k, v in out[exp].items()}
            out[exp + "_50pct_snr_dB"] = cross50(tab, sorted(tab, reverse=True))
    out["elapsed_s"] = time.time() - t0
    json.dump(out, open(os.path.join(HERE, "results.json"), "w"), indent=1)
    for k, v in out.items():
        if k != "decoders": print(k, json.dumps(v))
