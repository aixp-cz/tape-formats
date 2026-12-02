import sys, os, random, json, math
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'sim'))
from channel import durations_to_edges, apply_channel

PILOT_HALVES = 800
def encode(payload, a, r):
    P = a * r * 2168/1710
    d = [P]*PILOT_HALVES + [a*667/855, a*735/855]
    x = 0
    for b in payload: x ^= b
    for b in list(payload)+[x]:
        for i in range(7, -1, -1):
            h = a*r if (b >> i) & 1 else a
            d += [h, h]
    return durations_to_edges(d)

def decode(e, n, a, r, theta):
    P = a*r*2168/1710
    lo, hi, sync_max = P*(1168/2168), P*(3168/2168), P*(1500/2168)
    fail = 2*a*r*1.55
    ne = len(e); cnt = 0; i = 0; found = False
    while i+1 < ne:
        x = e[i+1]-e[i]; i += 1
        if cnt >= 256 and x < sync_max:
            i += 1; found = True; break
        if lo <= x <= hi: cnt += 1
        else: cnt = 0
    if not found: return None
    out = []
    for _ in range(n+1):
        v = 0
        for _b in range(8):
            if i+2 >= ne: return None
            p = e[i+2]-e[i]; i += 2
            if p > fail: return None
            v = (v << 1) | (1 if p >= theta else 0)
        out.append(v)
    x = 0
    for b in out[:n]: x ^= b
    if x != out[n]: return None
    return bytes(out[:n])

SCEN = {
 'S1': dict(fs=None, J=5e-6, ks=[0.97, 1.0, 1.03]),
 'S2': dict(fs=44100, J=20e-6, ks=[0.95, 1.0, 1.05]),
}
TRIALS = 40
def passes(sc, a, r, theta_rule, theta=None):
    """a in seconds. returns min over k of success count"""
    S = SCEN[sc]
    if theta is None:
        p0, p1 = 2*a, 2*a*r
        theta = (p0+p1)/2 if theta_rule == 'arith' else math.sqrt(p0*p1)
    worst = TRIALS
    for k in S['ks']:
        ok = 0
        for t in range(TRIALS):
            rng = random.Random(1000*t + int(k*1000))
            pl = bytes(rng.randrange(256) for _ in range(64))
            e = encode(pl, a, r)
            e = apply_channel(e, rng, fs=S['fs'], k=k, a_w=0.003, a_f=0.001, J=S['J'])
            if decode(e, 64, a, r, theta) == pl: ok += 1
        worst = min(worst, ok)
        if worst < 38: return worst
    return worst

def minimal_a(sc, r, rule, theta_fn=None):
    ok = lambda us: passes(sc, us*1e-6, r, rule, theta_fn(us*1e-6) if theta_fn else None) >= 38
    lo, hi = 20, 20
    if ok(20): return 20
    hi = 40
    while not ok(hi):
        hi *= 2
        if hi > 5000: return None
    lo = hi//2
    while hi-lo > 1:
        m = (lo+hi)//2
        if ok(m): hi = m
        else: lo = m
    # sanity: next 3 above also pass
    return hi, all(ok(hi+d) for d in (2, 5, 10))

if __name__ == '__main__':
    res = {}
    RS = [1.3, 1.5, 1.75, 2.0, 2.5, 3.0]
    for sc in SCEN:
        res[sc] = {'sweep': [], 'zx_shape': None}
        print(f"\n== {sc} ==\nr     theta   min_a_us  stable  throughput_bps")
        for r in RS:
            for rule in ('arith', 'geom'):
                m = minimal_a(sc, r, rule)
                if m is None: print(r, rule, 'none'); continue
                a, stable = m
                tp = 1/(a*1e-6*(1+r))
                res[sc]['sweep'].append(dict(r=r, rule=rule, a_us=a, stable=stable, bps=tp))
                print(f"{r:<5} {rule:<6} {a:>8} {str(stable):>7} {tp:>10.0f}", flush=True)
        # ZX proportions: r=2, theta = 1.4035*P0 = 2.807a
        m = minimal_a(sc, 2.0, 'zxrom', lambda a: 2400/1710*2*a)
        a, stable = m
        res[sc]['zx_shape'] = dict(a_us=a, stable=stable, bps=1/(a*1e-6*3))
        print(f"ZX-shape r=2 theta=1.4035*P0: a={a} us stable={stable} bps={1/(a*1e-6*3):.0f}")
        # original ROM
        a0 = 855/3.5e6
        w = passes(sc, a0, 2.0, None, theta=2400/3.5e6)
        res[sc]['zx_rom'] = dict(a_us=a0*1e6, worst_success_of_40=w, passed=w >= 38, bps=1/(a0*3))
        print(f"ZX ROM (a=244.3us): worst-k success {w}/40 pass={w>=38} bps={1/(a0*3):.0f}")
        stab = [x for x in res[sc]['sweep'] if x['stable']] or res[sc]['sweep']
        best = max(stab, key=lambda x: x['bps'])
        res[sc]['best'] = best
        res[sc]['speedup_vs_rom'] = best['bps']/(1/(a0*3))
        res[sc]['zxshape_speedup_vs_rom'] = res[sc]['zx_shape']['bps']/(1/(a0*3))
        print("BEST", best, "speedup vs ROM", round(res[sc]['speedup_vs_rom'], 2), "ZX-shape speedup", round(res[sc]['zxshape_speedup_vs_rom'], 2))
    json.dump(res, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'results.json'), 'w'), indent=1)
