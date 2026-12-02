import sys, os, math, random, json, zlib, bisect
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audiocheck as ac
from audiocheck import FORMATS, FS, N, NAMES, TRIALS, get_signal, render, filt, detect

def lp(x, fc):
    w = math.tan(math.pi * fc / FS); q = math.sqrt(2.0)
    nrm = 1.0 / (1.0 + q * w + w * w)
    c0 = w * w * nrm; c1 = 2 * c0
    a1 = 2 * (w * w - 1) * nrm; a2 = (1 - q * w + w * w) * nrm
    z1 = z2 = 0.0; out = []
    for v in x:
        o = c0 * v + z1
        z1 = c1 * v - a1 * o + z2
        z2 = c0 * v - a2 * o
        out.append(o)
    return out

def rms(x): return math.sqrt(sum(v * v for v in x) / len(x))

def channel(fmt, fc, snr, t, mode="after", hyst=0.05):
    payload, d = get_signal(fmt, t % 4)
    x = render(d)
    y = filt(x, fc)
    r = random.Random(zlib.crc32(f"{fmt}|{fc}|{snr}|{mode}|{t}".encode()))
    sg = rms(y) / (10 ** (snr / 20.0))
    if mode == "after":
        y = [v + r.gauss(0, sg) for v in y]
    else:
        w = lp([r.gauss(0, 1.0) for _ in x], fc)
        k = sg / rms(w)
        y = [a + k * b for a, b in zip(y, w)]
    return payload, d, detect(y, hyst)

def dec(fmt, e):
    try: return FORMATS[fmt][1](e, N)
    except Exception: return None

def sweep_trial(a):
    fmt, fc, snr, t, mode, hyst = a
    p, d, e = channel(fmt, fc, snr, t, mode, hyst)
    return dec(fmt, e) == p

def run(pool, fc, snr, mode="after", hyst=0.05):
    jobs = [(f, fc, snr, t, mode, hyst) for f in NAMES for t in range(TRIALS)]
    res = pool.map(sweep_trial, jobs, chunksize=2)
    return {f: sum(res[i*TRIALS:(i+1)*TRIALS]) / TRIALS for i, f in enumerate(NAMES)}

def cross50(tab):
    """SNR (dB) where success crosses 50%, linear interp between steps; None if never >=50 / always."""
    out = {}
    snrs = sorted(tab, reverse=True)  # high to low
    for f in NAMES:
        res = None
        for a, b in zip(snrs, snrs[1:]):
            pa, pb = tab[a][f], tab[b][f]
            if pa >= 0.5 > pb:
                res = a - (a - b) * (pa - 0.5) / (pa - pb); break
        if res is None: res = (min(snrs) if tab[snrs[-1]][f] >= .5 else None)
        out[f] = None if res is None else round(res, 1)
    return out

def diag_trial(a):
    fmt, fc, snr, t = a
    p, d, e = channel(fmt, fc, snr, t)
    ce = [0.0]; s = 0.0
    for h in d: s += h; ce.append(s)
    ok = dec(fmt, e) == p
    sh = []
    for c in ce[1:200]:
        j = bisect.bisect_left(e, c)
        sh.append(min((e[k] - c for k in (j - 1, j) if 0 <= k < len(e)), key=abs))
    sh.sort(); delay = sh[len(sh) // 2] if sh else 0.0
    e = [e[0]] + [x - delay for x in e[1:]]
    # matching
    de = e; tol_m = []
    matched = []; missed = 0; used = set()
    for i in range(1, len(ce)):
        nb = [ce[i] - ce[i-1]] + ([ce[i+1] - ce[i]] if i + 1 < len(ce) else [])
        tol = 0.4 * min(nb)
        j = bisect.bisect_left(de, ce[i])
        best = None
        for k in (j - 1, j):
            if 0 <= k < len(de) and abs(de[k] - ce[i]) <= tol and k not in used:
                if best is None or abs(de[k] - ce[i]) < abs(de[best] - ce[i]): best = k
        if best is None: missed += 1
        else: used.add(best); matched.append((i, best, de[best] - ce[i]))
    spurious = len(de) - 1 - len(used) if de and de[0] == 0.0 else len(de) - len(used)
    errs = [m[2] for m in matched]
    mean = sum(errs) / len(errs) if errs else 0
    var = sum((x - mean) ** 2 for x in errs) / len(errs) if errs else 0
    res = dict(ok=ok, spurious=spurious, missed=missed, mean_us=mean * 1e6, rms_us=math.sqrt(var) * 1e6, n_clean=len(ce) - 1)
    if not ok:
        n0 = 0; acc = 0.0
        # header = durations before data; data time = dt
        dtot = ce[-1]
        _, dt = FORMATS[fmt][0](p)
        tsplit = dtot - dt
        i0 = bisect.bisect_left(ce, tsplit - 1e-9)
        # A: noisy header + clean data (shifted by mean offset); B: clean header + noisy data
        hdr_n = [x for x in e if x < tsplit - 0.5 * 1e-4 + mean]
        A = hdr_n + [c + mean for c in ce[i0:] if c + mean > (hdr_n[-1] if hdr_n else 0)]
        data_n = [x for x in e if x >= tsplit - 0.5e-4 + mean]
        B = ce[:i0] + [x - mean for x in data_n if x - mean > ce[i0 - 1]]
        res["hdr_ok_with_clean_data"] = dec(fmt, A) == p
        res["data_ok_with_clean_hdr"] = dec(fmt, B) == p
    return res

def diag(pool, fc, snr):
    jobs = [(f, fc, snr, t) for f in NAMES for t in range(TRIALS)]
    res = pool.map(diag_trial, jobs, chunksize=2)
    out = {}
    for i, f in enumerate(NAMES):
        r = res[i*TRIALS:(i+1)*TRIALS]; fl = [x for x in r if not x["ok"]]
        m = lambda k, L: round(sum(x[k] for x in L) / len(L), 2) if L else None
        out[f] = dict(success=sum(x["ok"] for x in r) / len(r), n_fail=len(fl),
            fail_header_broken=sum(1 for x in fl if not x["hdr_ok_with_clean_data"]),
            fail_data_broken=sum(1 for x in fl if not x["data_ok_with_clean_hdr"]),
            fail_neither_alone=sum(1 for x in fl if x["hdr_ok_with_clean_data"] and x["data_ok_with_clean_hdr"]),
            mean_spurious_all=m("spurious", r), mean_missed_all=m("missed", r),
            mean_spurious_fail=m("spurious", fl), mean_missed_fail=m("missed", fl),
            n_clean_edges=r[0]["n_clean"], rms_err_us_all=m("rms_us", r), rms_err_us_fail=m("rms_us", fl), mean_offset_us=m("mean_us", r), delay_removed_note="group delay (median of first 200 edges) removed before matching")
    return out

if __name__ == "__main__":
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.json")
    R = json.load(open(path))
    with Pool() as p:
        R["D1_failure_modes"] = {"snr12_fc6000": diag(p, 6000, 12), "snr20_fc1500": diag(p, 1500, 20), "snr20_fc2000": diag(p, 2000, 20)}
        print(json.dumps(R["D1_failure_modes"], indent=0), flush=True)
        for key, fc, mode, h in [("D2_noise_before_lpf_fc6k", 6000, "before", .05), ("D2_noise_before_lpf_fc3k", 3000, "before", .05), ("D3_hyst0.2_fc6k", 6000, "after", .2)]:
            tab = {s: run(p, fc, s, mode, h) for s in range(30, -1, -3)}
            R[key] = {"sweep": {str(k): v for k, v in tab.items()}, "snr_50pct_interp": cross50(tab)}
            print(key, R[key]["snr_50pct_interp"], flush=True)
            for s in sorted(tab, reverse=True): print(" ", s, tab[s])
        base = {s: R["A_snr_sweep_fc6k"][str(s)] for s in range(30, -1, -3)}
        R["A_snr_50pct_interp_baseline"] = cross50(base)
        print("baseline", R["A_snr_50pct_interp_baseline"])
    json.dump(R, open(path, "w"), indent=1)
