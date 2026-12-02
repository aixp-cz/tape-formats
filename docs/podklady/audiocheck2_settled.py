"""Settled-start rerun of E3/E5: 100 ms of the format's own leader prepended, chain run, leader edges discarded."""
import sys, os, math, random, json, zlib, time
from multiprocessing import Pool
import check2 as c
A = c.A; FS = c.FS; N = c.N; F = c.FORMATS
HERE = c.HERE

_orig = c.points
def points_patch(base):
    if base == "SANITY":
        return [dict(label="nonoise_faz3000", snr=None, faz=3000)]
    return _orig(base)
c.points = points_patch

def lead_K(d):
    s = 0.0
    for K in range(2, len(d), 2):
        s = sum(d[:K])
        if s >= 0.1: return K
    raise ValueError

def job(a):
    exp, dec, t = a
    base = {"E3_settled": "E3_azimuth", "E5_settled": "E5_worn"}.get(exp, "SANITY")
    fmt = c.SRC.get(dec, dec)
    payload, d0 = A.get_signal(fmt, t % 4)
    K = lead_K(d0)
    d = list(d0[:K]) + list(d0)
    seed = zlib.crc32(f"{exp}|{dec}|{t}".encode())
    res = {}
    cache = {}
    for pt in c.points(base):
        rate = pt.get("rate", 0); faz = pt.get("faz"); wow = pt.get("wow", False); nk = pt.get("noise", "white")
        durs = d
        e = c.durations_to_edges(d)
        if wow:
            r = random.Random(seed ^ 0x5A5A)
            e = c.speed_wow(e, 1.0, 0.003, 0.001, r.random() * 2 * math.pi, r.random() * 2 * math.pi)
            durs = [e[i + 1] - e[i] for i in range(len(e) - 1)]
        tb = e[K]                       # boundary time (leader -> original start)
        if wow not in cache: cache[wow] = A.render(durs)
        x = cache[wow]; n = len(x)
        ck = ("ref", wow, faz)
        if ck not in cache:
            ysn = c.chain(x, c.FC, faz)
            ed = A.detect(ysn, 0.05)
            # clean detected boundary edge: index K-1+extra (real edges), extra from count difference
            extra = (len(ed) - 1) - (len(e) - 1)
            tbd = ed[K + extra]          # ed[0] is placeholder 0.0 -> real edge i at ed[i+1]
            cache[ck] = (ysn, tbd)
        ys_nom, tbd = cache[ck]
        if rate > 0:
            g = c.dropout_gain(n, rate, random.Random(seed ^ int(rate * 1000) ^ 0x1234))
            ys = c.chain([p * q for p, q in zip(x, g)], c.FC, faz)
        else: ys = ys_nom
        if pt["snr"] is None: y = ys
        else:
            nkey = ("n", nk, faz)
            if nkey not in cache:
                r = random.Random(seed ^ 0xBEEF)
                yn = c.chain((c.pink if nk == "pink" else c.white)(n, r), c.FC, faz)
                cache[nkey] = (yn, c.rms(yn))
            yn, rn = cache[nkey]
            amp = c.rms(ys_nom) / (10 ** (pt["snr"] / 20.0)) / rn
            y = [u + amp * v for u, v in zip(ys, yn)]
        try:
            if dec in c.SRC:
                cut = int(round(tb * FS))
                got = c.freq_decode(y[cut:], N, FS / (1200.0 if dec == "MSX_freq" else 300.0))
            else:
                ed = A.detect(y, 0.05)
                thr = tbd + 0.5 * d[K]
                ee = [0.0] + [q - tbd for q in ed if q > thr]
                got = F[dec][1](ee, N)
        except Exception:
            got = None
        res[pt["label"]] = (got == payload)
    return exp, dec, res

if __name__ == "__main__":
    t0 = time.time()
    exps = ["E3_settled", "E5_settled", "SANITY_settled"]
    jobs = [(e, f, t) for e in exps for f in c.DECS for t in range(c.TRIALS)]
    raw = {}
    with Pool() as p:
        for exp, dec, res in p.imap_unordered(job, jobs, chunksize=1):
            for lab, ok in res.items():
                raw.setdefault(exp, {}).setdefault(str(lab), {}).setdefault(dec, []).append(ok)
    R = json.load(open(os.path.join(HERE, "results.json")))
    for exp in exps:
        R[exp if exp != "SANITY_settled" else "sanity_settled_nonoise_az3000"] = {lab: {f: sum(v) / len(v) for f, v in dd.items()} for lab, dd in raw[exp].items()}
    tab = {int(k): v for k, v in R["E5_settled"].items()}
    R["E5_settled_50pct_snr_dB"] = c.cross50(tab, sorted(tab, reverse=True))
    json.dump(R, open(os.path.join(HERE, "results.json"), "w"), indent=1)
    for k in ("sanity_settled_nonoise_az3000", "E3_settled", "E5_settled", "E5_settled_50pct_snr_dB"):
        print(k, json.dumps(R[k]))
    print(time.time() - t0)
