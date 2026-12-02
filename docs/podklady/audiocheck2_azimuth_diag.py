import sys, os, json, statistics as st
import check2 as c
A = c.A; F = c.FORMATS
HERE = os.path.dirname(os.path.abspath(__file__))
def chain_parts(x, fc, lp=None, ap=False):
    import math
    y = c.chain(x, fc, None)
    FS = c.FS
    if lp:
        k = math.tan(math.pi*lp/FS); g = k/(1+k); p = (k-1)/(k+1); py = px = 0.0; o = []
        for v in y: py = g*(v+px)-p*py; px = v; o.append(py)
        y = o
    if ap:
        k = math.tan(math.pi*1000/FS); a = (k-1)/(k+1); py = px = 0.0; o = []
        for v in y: py = a*v+px-a*py; px = v; o.append(py)
        y = o
    return y
def stats(v, thr=None):
    if not v: return None
    r = {"n": len(v), "mean_us": round(1e6*st.mean(v),1), "min_us": round(1e6*min(v),1), "max_us": round(1e6*max(v),1)}
    return r
out = {"stages_success_nonoise": {}, "measure": {}}
stages = [("none", None, False), ("LP3000", 3000, False), ("LP2000", 2000, False), ("allpass1k", None, True), ("LP3000+AP", 3000, True)]
for f in ["Apple2", "C64"]:
    for t in range(4):
        p, d = A.get_signal(f, t)
        x = A.render(d)
        for name, lp, ap in stages:
            y = chain_parts(x, 4000, lp, ap)
            ok = F[f][1](A.detect(y, 0.05), 64) == p
            out["stages_success_nonoise"].setdefault(f, {}).setdefault(name, []).append(ok)
    # detailed: trial 0, LP3000+AP
    p, d = A.get_signal(f, 0); x = A.render(d)
    nom_e = [0.0]
    for q in d: nom_e.append(nom_e[-1] + q)
    res = {}
    for name, lp, ap in [("none", None, False), ("LP3000", 3000, False), ("allpass1k", None, True), ("LP3000+AP", 3000, True)]:
        y = chain_parts(x, 4000, lp, ap)
        e = A.detect(y, 0.05)
        r = {"edges_nominal": len(nom_e), "edges_detected": len(e)}
        # nominal-aligned classification (index i of detected edge vs nominal edge i; valid if counts equal)
        if len(e) == len(nom_e):
            per = [e[i+2]-e[i] for i in range(0, len(e)-2, 2)]
            nper = [nom_e[i+2]-nom_e[i] for i in range(0, len(e)-2, 2)]
            groups = {}
            for a, b in zip(per, nper): groups.setdefault(round(b*1e6), []).append(a)
            r["period_by_nominal_us"] = {k: stats(v) for k, v in sorted(groups.items())}
            hi = [e[i+1]-e[i] for i in range(0, len(e)-1, 2)]; lo = [e[i+1]-e[i] for i in range(1, len(e)-1, 2)]
            r["mean_half_first_us"] = round(1e6*st.mean(hi), 2); r["mean_half_second_us"] = round(1e6*st.mean(lo), 2)
            # asymmetry per nominal symmetric halves
            r["max_abs_half_err_us"] = round(1e6*max(abs((e[i+1]-e[i])-(nom_e[i+1]-nom_e[i])) for i in range(len(e)-1)), 1)
        else:
            # find first index of mismatch by comparing period lists
            r["note"] = "edge count differs"
            per = [e[i+2]-e[i] for i in range(0, len(e)-2, 2)]
            r["first30_periods_us"] = [round(1e6*v) for v in per[:3]] + ["..."] + [round(1e6*v) for v in per[-3:]]
        # decoder give-up location
        got = F[f][1](e, 64)
        r["decode_ok"] = got == p
        res[name] = r
    out["measure"][f] = res
# DC shift check: mean level of filtered signal and hysteresis threshold, Apple LP3000+AP
for f in ["Apple2", "C64"]:
    p, d = A.get_signal(f, 0); x = A.render(d)
    y = chain_parts(x, 4000, 3000, True)
    import math
    rms = math.sqrt(sum(v*v for v in y)/len(y))
    out["measure"][f]["LP3000+AP"]["mean_level"] = round(sum(y)/len(y), 4)
    out["measure"][f]["LP3000+AP"]["hyst_thr"] = round(0.05*rms, 4)
print(json.dumps(out, indent=1))
r = json.load(open(os.path.join(HERE, "results.json"))); r["azimuth_diag"] = out
json.dump(r, open(os.path.join(HERE, "results.json"), "w"), indent=1)
