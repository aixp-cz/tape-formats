"""Audio-domain channel robustness check (stdlib only). Reuses ../sim/formats.py unchanged."""
import sys, os, math, random, json, zlib, time
from multiprocessing import Pool
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sim"))
from formats import FORMATS

FS = 44100
N = 64
TRIALS = 20
NAMES = ["ZX", "Apple2", "C64", "MSX1200", "KCS300"]
BPS = {"ZX": 1357, "Apple2": 1325, "MSX1200": 873, "C64": 443, "KCS300": 218}
_cache = {}

def get_signal(fmt, trial):
    k = (fmt, trial)
    if k not in _cache:
        r = random.Random(1000 + trial)
        payload = bytes(r.randrange(256) for _ in range(N))
        d, _ = FORMATS[fmt][0](payload)
        _cache[k] = (payload, d)
    return _cache[k]

def render(durs):
    """+1 start level, flip at each edge; sample-accurate rounding (coincident flips cancel)."""
    t = 0.0
    idx = []
    for d in durs:
        t += d
        idx.append(int(round(t * FS)))
    total = idx[-1] + 1 + int(0.01 * FS)
    x = [0.0] * total
    lvl = 1.0
    prev = 0
    for i in idx:
        if i > prev:
            if lvl > 0:
                for n in range(prev, i): x[n] = 1.0
            else:
                for n in range(prev, i): x[n] = -1.0
            prev = i
        lvl = -lvl
    lvl_end = lvl
    for n in range(prev, total): x[n] = lvl_end
    return x

def filt(x, fc):
    # 1st-order HP @100 Hz (bilinear)
    k = math.tan(math.pi * 100.0 / FS)
    b0 = 1.0 / (1.0 + k); a1 = (1.0 - k) / (1.0 + k)
    y = [0.0] * len(x)
    px = 0.0; py = 0.0
    for n, v in enumerate(x):
        py = b0 * (v - px) + a1 * py
        px = v
        y[n] = py
    # 2nd-order Butterworth LP biquad
    w = math.tan(math.pi * fc / FS)
    q = math.sqrt(2.0)
    nrm = 1.0 / (1.0 + q * w + w * w)
    c0 = w * w * nrm; c1 = 2 * c0
    a1 = 2 * (w * w - 1) * nrm
    a2 = (1 - q * w + w * w) * nrm
    z1 = z2 = 0.0
    out = [0.0] * len(y)
    for n, v in enumerate(y):
        o = c0 * v + z1
        z1 = c1 * v - a1 * o + z2
        z2 = c0 * v - a2 * o
        out[n] = o
    return out

def detect(x, hyst=0.05):
    rms = math.sqrt(sum(v * v for v in x) / len(x))
    h = hyst * rms
    edges = [0.0]
    state = 0
    last_zc = None
    inv = 1.0 / FS
    px = x[0]
    for n in range(1, len(x)):
        v = x[n]
        if (px < 0) != (v < 0) and px != v:
            last_zc = (n - 1 + px / (px - v)) * inv
        if v > h:
            if state < 0 and last_zc is not None: edges.append(last_zc)
            state = 1
        elif v < -h:
            if state > 0 and last_zc is not None: edges.append(last_zc)
            state = -1
        px = v
    return edges

def trial(args):
    fmt, fc, snr, inv, t = args
    payload, d = get_signal(fmt, t % 4)
    x = render(d)
    if inv: x = [-v for v in x]
    y = filt(x, fc)
    if snr is not None:
        rms = math.sqrt(sum(v * v for v in y) / len(y))
        sg = rms / (10 ** (snr / 20.0))
        r = random.Random(zlib.crc32(f"{fmt}|{fc}|{snr}|{inv}|{t}".encode()))
        g = r.gauss
        y = [v + g(0.0, sg) for v in y]
    e = detect(y)
    try:
        got = FORMATS[fmt][1](e, N)
    except Exception:
        got = None
    return got == payload

def run(pool, fc, snr, inv=False, fmts=NAMES):
    jobs = [(f, fc, snr, inv, t) for f in fmts for t in range(TRIALS)]
    res = pool.map(trial, jobs, chunksize=2)
    return {f: sum(res[i * TRIALS:(i + 1) * TRIALS]) / TRIALS for i, f in enumerate(fmts)}

if __name__ == "__main__":
    t0 = time.time()
    out = {"fs": FS, "payload": N, "trials": TRIALS, "bps": BPS}
    with Pool() as p:
        out["sanity_fc8k_nonoise"] = run(p, 8000, None)
        print("sanity", out["sanity_fc8k_nonoise"], flush=True)
        out["C_inverted_fc6k_snr30"] = run(p, 6000, 30, True)
        out["C_normal_fc6k_snr30"] = run(p, 6000, 30, False)
        print("C", out["C_inverted_fc6k_snr30"], out["C_normal_fc6k_snr30"], flush=True)
        A = {}
        for snr in range(30, -1, -3):
            A[snr] = run(p, 6000, snr); print("A", snr, A[snr], flush=True)
        out["A_snr_sweep_fc6k"] = {str(k): v for k, v in A.items()}
        out["A_snr_at_50pct"] = {}
        for f in NAMES:
            thr = None
            for snr in sorted(A):  # ascending: lowest SNR with >=50% (report first dB where it is >=50 going up)
                pass
            ok = [s for s in A if A[s][f] >= 0.5]
            out["A_snr_at_50pct"][f] = min(ok) if ok else None  # lowest tested SNR still >=50%
        B = {}
        for fc in [1500, 2000, 3000, 4000, 6000, 10000]:
            B[fc] = run(p, fc, 20); print("B", fc, B[fc], flush=True)
        out["B_bw_sweep_snr20"] = {str(k): v for k, v in B.items()}
    out["elapsed_s"] = time.time() - t0
    json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.json"), "w"), indent=1)
    print("done", out["elapsed_s"])
