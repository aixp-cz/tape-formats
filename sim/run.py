"""Experiments A-E. Usage: python run.py [--quick] [--trials R] [--workers W]"""
import argparse
import json
import os
import random
import sys
import time
import zlib
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from formats import FORMATS
from channel import durations_to_edges, apply_channel

N = 256
NPAYLOADS = 8
NAMES = list(FORMATS)
_cache = {}


def get_signal(fmt, idx, s=1.0):
    key = (fmt, idx, s)
    v = _cache.get(key)
    if v is None:
        r = random.Random(1000 + idx)
        payload = bytes(r.randrange(256) for _ in range(N))
        d, dt = FORMATS[fmt][0](payload, s)
        v = (payload, durations_to_edges(d), dt)
        _cache[key] = v
    return v


def run_point(task):
    """task: (fmt, tag, R, params) -> success rate"""
    fmt, tag, R, p = task
    s = p.get("s", 1.0)
    dec = FORMATS[fmt][1]
    ok = 0
    for t in range(R):
        payload, edges, _ = get_signal(fmt, t % NPAYLOADS, s)
        rng = random.Random(zlib.crc32(f"{fmt}|{tag}|{t}".encode()))
        e = apply_channel(edges, rng, fs=p.get("fs"), k=p.get("k", 1.0),
                          a_w=p.get("aw", 0.0), a_f=p.get("af", 0.0), J=p.get("J", 0.0))
        try:
            got = dec(e, N, s)
        except Exception:
            got = None
        if got == payload:
            ok += 1
    return ok / R


def sweep(pool, fmts, tag, points, R):
    """points: list of (label, params). Returns {fmt: [rate per point]}"""
    tasks = [(f, f"{tag}|{lab}", R, p) for f in fmts for lab, p in points]
    res = pool.map(run_point, tasks, chunksize=1)
    out = {}
    i = 0
    for f in fmts:
        out[f] = res[i:i + len(points)]
        i += len(points)
    return out


INF = float("inf")


def _sym(name, d, lo, hi):
    return {"symbol": name, "nominal": d, "lo": lo, "hi": hi,
            "k_min": d / hi if hi != INF else 0.0,
            "k_max": d / lo if lo > 0 else None}   # None = unbounded


def theory(sim_ranges):
    """Predicted speed limits from decoder thresholds: symbol d accepted in [lo,hi]
    -> k_min=d/hi, k_max=d/lo (tape duration is d/k). Overall = max k_min, min k_max.
    Units: ZX in T, others in microseconds."""
    us = 1e6
    kh = 1 / (2 * 1697.0) * us   # KCS/MSX half threshold, us
    spec = {
        "ZX": [("pilot half (eff. lo=1500: below -> read as sync)", 2168, 1500, 3168),
               ("sync1 half", 667, 0, 1500),
               ("bit0 period", 1710, 0, 2400),
               ("bit1 period", 3420, 2400, 5300)],
        "MSX1200": [("short half", 1e6 / 4800, 0, kh), ("long half", 1e6 / 2400, kh, INF)],
        "C64": [("S cycle", 352, 0, 432), ("M cycle", 512, 432, 592), ("L cycle", 672, 592, INF)],
        "Apple2": [("header cycle", 1e6 / 770, 850, 2200), ("sync cycle", 450, 0, 750),
                   ("bit0 cycle", 500, 0, 750), ("bit1 cycle", 1000, 750, 1500)],
    }
    spec["KCS300"] = spec["MSX1200"]
    spec["MSXwin"] = spec["MSX1200"]
    spec["C64adapt"] = []     # ratio-based: no absolute threshold limit
    out = {}
    for f in NAMES:
        syms = [_sym(*x) for x in spec[f]]
        kmin = max([x["k_min"] for x in syms], default=0.0)
        kmax = min([x["k_max"] for x in syms if x["k_max"] is not None], default=None)
        extra = None
        if f == "KCS300":
            # fixed 1/300 s cell clock, worst case neighbour bit of opposite type, last cell i=10:
            # k <= 2(i+1)/(2i+1), k >= 2i/(2i+1)
            extra = {"rule": "clock drift, cell i=10 majority vote", "k_min": 20 / 21, "k_max": 22 / 21}
        if f == "MSXwin":
            # isolated 1-bit, last bit i=10, 3 own edges at (10+0.25m)/k must be in [10.125,10.875]Tb
            extra = {"rule": "window, own edges of bit 10 (isolated bit-1)",
                     "k_min": 10.75 / 10.875, "k_max": 10.25 / 10.125}
        if extra:
            kmin = max(kmin, extra["k_min"])
            kmax = extra["k_max"] if kmax is None else min(kmax, extra["k_max"])
        out[f] = {"symbols": syms, "extra_rule": extra, "pred_k_min": kmin, "pred_k_max": kmax,
                  "sim_range": sim_ranges.get(f)}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--trials", type=int, default=None)
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    a = ap.parse_args()
    R = a.trials or (8 if a.quick else 40)
    R_det = min(R, NPAYLOADS)   # exp A has no randomness except the payload
    t0 = time.time()
    results = {"meta": {"N": N, "R": R, "R_A": R_det, "quick": a.quick}}
    pool = Pool(a.workers)

    # throughput + sanity
    thr = {}
    for f in NAMES:
        payload, edges, dt = get_signal(f, 0)
        thr[f] = {"bits_per_s": N * 8 / dt, "data_time_s": dt}
    results["throughput"] = thr
    sanity = {}
    for f in NAMES:
        sanity[f] = {str(fs): run_point((f, "sanity", min(R, 8), {"fs": fs})) for fs in (None, 96000)}
    results["sanity_zero_impairment"] = sanity
    assert all(v == 1.0 for d in sanity.values() for v in d.values()), sanity

    # A speed
    step = 2 if a.quick else 1
    ks = [round(0.50 + 0.01 * i, 2) for i in range(0, 111, step)]
    A = sweep(pool, NAMES, "A", [(k, {"k": k}) for k in ks], R_det)
    ranges = {}
    for f in NAMES:
        r = dict(zip(ks, A[f]))
        # contiguous 100% range containing 1.0 (on the grid)
        k1 = 1.0
        if r.get(k1, 0) < 1.0:
            ranges[f] = None
            continue
        lo = hi = k1
        i = ks.index(k1)
        j = i
        while j - 1 >= 0 and A[f][j - 1] == 1.0:
            j -= 1
        lo = ks[j]
        j = i
        while j + 1 < len(ks) and A[f][j + 1] == 1.0:
            j += 1
        hi = ks[j]
        ranges[f] = [lo, hi]
    results["A_speed"] = {"k": ks, "success": A, "full_success_range": ranges}
    results["G_theory"] = theory(ranges)

    # B jitter
    Js = [j * 5 for j in range(0, 41, 2 if a.quick else 1)]  # microseconds
    B = sweep(pool, NAMES, "B", [(j, {"J": j * 1e-6}) for j in Js], R)
    j50 = {}
    for f in NAMES:
        j50[f] = None
        for j, v in zip(Js, B[f]):
            if v < 0.5:
                j50[f] = j
                break
    results["B_jitter"] = {"J_us": Js, "success": B, "J_below_50pct_us": j50}

    # C combined
    ks_c = [round(0.90 + 0.01 * i, 2) for i in range(0, 21, 2 if a.quick else 1)]
    C = sweep(pool, NAMES, "C", [(k, {"k": k, "aw": 0.003, "af": 0.001, "J": 20e-6}) for k in ks_c], R)
    results["C_combined"] = {"k": ks_c, "success": C,
                             "params": {"wow": 0.003, "flutter": 0.001, "J_us": 20}}

    # D quantization
    fss = [8000, 11025, 22050, 44100, 48000, 96000, None]
    D = sweep(pool, NAMES, "D", [(str(fs), {"fs": fs, "J": 10e-6}) for fs in fss], R)
    results["D_quant"] = {"fs": [str(x) for x in fss], "success": D, "params": {"k": 1, "J_us": 10}}

    # E ZX turbo
    ss = [1, 0.8, 0.6, 0.5, 0.4, 0.3, 0.25, 0.2, 0.15]
    fse = [22050, 44100, 48000, None]
    tasks = [("ZX", f"E|{s}|{fs}", R, {"s": s, "fs": fs, "J": 5e-6}) for fs in fse for s in ss]
    res = pool.map(run_point, tasks, chunksize=1)
    E = {}
    i = 0
    for fs in fse:
        E[str(fs)] = dict(zip([str(x) for x in ss], res[i:i + len(ss)]))
        i += len(ss)
    base = results["throughput"]["ZX"]["bits_per_s"]
    best = {}
    for fs in fse:
        okS = [s for s in ss if E[str(fs)][str(s)] >= 0.95]
        if okS:
            sm = min(okS)
            best[str(fs)] = {"s": sm, "bits_per_s": base / sm}
        else:
            best[str(fs)] = None
    results["E_zx_turbo"] = {"s": ss, "success": E, "smallest_s_ge95": best, "params": {"J_us": 5}}
    pool.close()
    results["meta"]["elapsed_s"] = time.time() - t0

    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "results.json"), "w") as fh:
        json.dump(results, fh, indent=1)
    summary(results)


def pct(x):
    return f"{100*x:3.0f}"


def summary(r):
    print(f"\n== meta: {r['meta']}")
    print("\n== Throughput (payload bit/s)")
    for f, v in r["throughput"].items():
        print(f"  {f:8s} {v['bits_per_s']:8.1f}")
    print("\n== A: 100%-success k range around 1.0")
    for f, v in r["A_speed"]["full_success_range"].items():
        print(f"  {f:8s} {v}")
    print("\n== B: first J (us) with success <50%")
    for f, v in r["B_jitter"]["J_below_50pct_us"].items():
        print(f"  {f:8s} {v}")
    print("\n== G: predicted [k_min,k_max] vs simulated 100% range")
    for f, v in r["G_theory"].items():
        pk = v["pred_k_max"]
        print(f"  {f:9s} pred [{v['pred_k_min']:.3f}, {('inf' if pk is None else format(pk, '.3f'))}]  sim {v['sim_range']}")
    B = r["B_jitter"]
    print("   J(us): " + " ".join(f"{j:3d}" for j in B["J_us"][::2]))
    for f in NAMES:
        print(f"  {f:8s}" + " ".join(pct(x) + " "[:0] for x in B["success"][f][::2]))
    C = r["C_combined"]
    print("\n== C: wow0.3% flutter0.1% J20us, success% vs k")
    print("   k:      " + " ".join(f"{k:4.2f}" for k in C["k"]))
    for f in NAMES:
        print(f"  {f:8s}" + " ".join(f" {pct(x)}" for x in C["success"][f]))
    D = r["D_quant"]
    print("\n== D: quantization fs (k=1, J=10us), success%")
    print("  " + " " * 8 + " ".join(f"{x:>6s}" for x in D["fs"]))
    for f in NAMES:
        print(f"  {f:8s}" + " ".join(f"{pct(x):>6s}" for x in D["success"][f]))
    E = r["E_zx_turbo"]
    print("\n== E: ZX turbo, J=5us, success% by scale s")
    print("  fs        " + " ".join(f"{s:>5}" for s in E["s"]))
    for fs, row in E["success"].items():
        print(f"  {fs:9s} " + " ".join(f"{pct(row[str(s)]):>5s}" for s in E["s"]))
    for fs, b in E["smallest_s_ge95"].items():
        print(f"  fs={fs}: best {b if b is None else (b['s'], round(b['bits_per_s']))}")
    print(f"\nelapsed {r['meta']['elapsed_s']:.1f}s")


if __name__ == "__main__":
    main()
