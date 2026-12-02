"""Encoders/decoders for 1980s cassette formats.

encode(payload, s=1.0) -> (durations_seconds, data_time_seconds)
decode(edges, n, s=1.0) -> bytes (n payload bytes) or None on failure
s only scales ZX timing+thresholds (turbo experiment).
"""
from functools import reduce

# ----------------------------------------------------------------- helpers
def xor_all(bs, init=0):
    r = init
    for b in bs:
        r ^= b
    return r


# =========================================================== 1. ZX Spectrum
ZX_T = 1.0 / 3_500_000
ZX_PILOT_HALVES = 800          # real ROM: 3223 (header) / 8063 (data); 800 for speed
ZX_PILOT = 2168
ZX_SYNC1, ZX_SYNC2 = 667, 735
ZX_B0, ZX_B1 = 855, 1710       # half-pulse lengths
# decoder constants (in T units)
ZX_PILOT_LO, ZX_PILOT_HI = 2168 - 1000, 2168 + 1000
ZX_PILOT_MIN = 256             # pilot half-pulses needed before sync accepted
ZX_SYNC_MAX = 1500             # half-pulse below this after pilot => sync1
ZX_BIT_SPLIT = 2400            # full period < => 0
ZX_BIT_FAIL = 5300             # full period > => timeout


def zx_encode(payload, s=1.0):
    T = ZX_T * s
    d = [ZX_PILOT * T] * ZX_PILOT_HALVES + [ZX_SYNC1 * T, ZX_SYNC2 * T]
    n0 = len(d)
    h0, h1 = ZX_B0 * T, ZX_B1 * T
    for b in list(payload) + [xor_all(payload)]:
        for i in range(7, -1, -1):
            h = h1 if (b >> i) & 1 else h0
            d.append(h)
            d.append(h)
    return d, sum(d[n0:])


def zx_decode(edges, n, s=1.0):
    T = ZX_T * s
    ne = len(edges)
    cnt = 0
    i = 0           # half-pulse index; half i = edges[i+1]-edges[i]
    found = False
    inv = 1.0 / T
    while i + 1 < ne:
        x = (edges[i + 1] - edges[i]) * inv
        i += 1
        if cnt >= ZX_PILOT_MIN and x < ZX_SYNC_MAX:
            i += 1      # skip sync2
            found = True
            break
        if ZX_PILOT_LO <= x <= ZX_PILOT_HI:
            cnt += 1
        else:
            cnt = 0
    if not found:
        return None
    out = []
    for _ in range(n + 1):
        v = 0
        for _b in range(8):
            if i + 2 >= ne:
                return None
            p = (edges[i + 2] - edges[i]) * inv
            i += 2
            if p > ZX_BIT_FAIL:
                return None
            v = (v << 1) | (1 if p >= ZX_BIT_SPLIT else 0)
        out.append(v)
    if xor_all(out[:n]) != out[n]:
        return None
    return bytes(out[:n])


# ============================================================ 2. Kansas City
KCS_LEADER_S = 0.5             # real: 2 s
KCS_THR = 1.0 / (2 * 1697.0)   # half-period threshold (geometric midpoint 1200/2400)
KCS_BAUD = 300
KCS_LEADER_MIN = 100           # consecutive short halves to accept leader


def _frame_bits(b):
    return [0] + [(b >> i) & 1 for i in range(8)] + [1, 1]


def kcs_encode(payload, s=1.0):
    h_long = 1.0 / 2400.0   # half of 1200 Hz
    h_short = 1.0 / 4800.0  # half of 2400 Hz
    d = [h_short] * int(KCS_LEADER_S * 4800)
    n0 = len(d)
    for b in payload:
        for bit in _frame_bits(b):
            if bit:
                d.extend([h_short] * 16)    # 8 cycles 2400 Hz
            else:
                d.extend([h_long] * 8)      # 4 cycles 1200 Hz
    return d, sum(d[n0:])


def kcs_decode(edges, n, s=1.0):
    ne = len(edges)
    thr = KCS_THR
    Tb = 1.0 / KCS_BAUD
    nh = ne - 1
    # find first long half after >= LEADER_MIN shorts
    q = 0
    cnt = 0
    while q < nh:
        if edges[q + 1] - edges[q] > thr:
            if cnt >= KCS_LEADER_MIN:
                break
            cnt = 0
        else:
            cnt += 1
        q += 1
    if q >= nh:
        return None
    out = bytearray()
    for bi in range(n):
        t0 = edges[q]
        p = q
        bits = []
        p9 = p
        for c in range(11):
            if c == 9:
                p9 = p
            end = t0 + (c + 1) * Tb
            lt = 0.0
            st = 0.0
            got = False
            while p < nh:
                a = edges[p]
                b = edges[p + 1]
                if 0.5 * (a + b) >= end:
                    break
                if b - a > thr:
                    lt += b - a
                else:
                    st += b - a
                got = True
                p += 1
            if not got:
                return None
            bits.append(0 if lt > st else 1)
        if bits[0] != 0 or bits[9] != 1 or bits[10] != 1:
            return None
        v = 0
        for i in range(8):
            v |= bits[1 + i] << i
        out.append(v)
        if bi == n - 1:
            break
        # resync: first long half at/after the stop-bit cells
        # (a start bit = 8 long halves; require 3 consecutive longs so a single
        #  noisy short half in the stop bits doesn't fake a start)
        q = p9
        while q + 2 < nh and not (edges[q + 1] - edges[q] > thr and
                                  edges[q + 2] - edges[q + 1] > thr and
                                  edges[q + 3] - edges[q + 2] > thr):
            q += 1
        if q + 2 >= nh:
            return None
    return bytes(out)


# ================================================================== 3. MSX
MSX_LEADER_S = 0.5


def msx_encode(payload, s=1.0):
    h_long = 1.0 / 2400.0   # 1 cycle 1200 Hz = 2 halves
    h_short = 1.0 / 4800.0  # 2 cycles 2400 Hz = 4 halves
    d = [h_short] * int(MSX_LEADER_S * 4800)
    n0 = len(d)
    for b in payload:
        for bit in _frame_bits(b):
            if bit:
                d.extend([h_short] * 4)
            else:
                d.extend([h_long] * 2)
    return d, sum(d[n0:])


def msx_decode(edges, n, s=1.0):
    thr = KCS_THR
    nh = len(edges) - 1
    h = [edges[i + 1] - edges[i] for i in range(nh)]
    q = 0
    cnt = 0
    while q < nh:
        if h[q] > thr:
            if cnt >= KCS_LEADER_MIN:
                break
            cnt = 0
        else:
            cnt += 1
        q += 1
    if q >= nh:
        return None
    p = q
    out = bytearray()
    for _ in range(n):
        bits = []
        for _b in range(11):
            if p >= nh:
                return None
            if h[p] > thr:
                if p + 1 >= nh or h[p + 1] <= thr:
                    return None
                bits.append(0)
                p += 2
            else:
                if p + 3 >= nh or h[p + 1] > thr or h[p + 2] > thr or h[p + 3] > thr:
                    return None
                bits.append(1)
                p += 4
        if bits[0] != 0 or bits[9] != 1 or bits[10] != 1:
            return None
        v = 0
        for i in range(8):
            v |= bits[1 + i] << i
        out.append(v)
    return bytes(out)


# ================================================== 3b. MSX, BIOS-style window
MSXW_TB = 1.0 / 1200
MSXW_WIN = (0.125, 0.875)   # window = 0.75 bit time, centred on the bit (see note)
MSXW_MIN_EDGES_FOR_1 = 3


def msxwin_decode(edges, n, s=1.0):
    """Edge counting in a window of 0.75*Tb per bit, fixed clock from the start-bit
    edge, resync at each start bit. NOTE: the window is centred in the bit
    ([0.125,0.875]*Tb after the bit boundary) instead of starting right at the
    boundary, because a 1-bit's 3rd edge lies exactly at 0.75*Tb (coin flip)."""
    from bisect import bisect_left
    ne = len(edges)
    nh = ne - 1
    thr = KCS_THR
    Tb = MSXW_TB
    q = 0
    cnt = 0
    while q + 1 < nh:
        if edges[q + 1] - edges[q] > thr:
            if edges[q + 2] - edges[q + 1] > thr and cnt >= KCS_LEADER_MIN:
                break
            cnt = 0
        else:
            cnt += 1
        q += 1
    if q + 1 >= nh:
        return None
    out = bytearray()
    for bi in range(n):
        t0 = edges[q]
        bits = []
        for c in range(11):
            b0 = t0 + c * Tb
            ws = b0 + MSXW_WIN[0] * Tb
            we = b0 + MSXW_WIN[1] * Tb
            if we > edges[-1]:
                return None
            cntw = bisect_left(edges, we) - bisect_left(edges, ws)
            bits.append(1 if cntw >= MSXW_MIN_EDGES_FOR_1 else 0)
        if bits[0] != 0 or bits[9] != 1 or bits[10] != 1:
            return None
        v = 0
        for i in range(8):
            v |= bits[1 + i] << i
        out.append(v)
        if bi == n - 1:
            break
        q = bisect_left(edges, t0 + 9.9 * Tb)
        while q + 2 < ne and not (edges[q + 1] - edges[q] > thr and edges[q + 2] - edges[q + 1] > thr):
            q += 1
        if q + 2 >= ne:
            return None
    return bytes(out)


# ============================================================ 4. Commodore 64
C64_S, C64_M, C64_L = 352e-6, 512e-6, 672e-6   # full cycles
C64_THR_SM, C64_THR_ML = 432e-6, 592e-6
C64_PILOT1 = 300               # real: thousands
C64_PILOT2 = 60
C64_PILOT_MIN = 30


def _c64_unit(b):
    cyc = [C64_L, C64_M]
    ones = 0
    for i in range(8):
        if (b >> i) & 1:
            cyc += [C64_M, C64_S]
            ones += 1
        else:
            cyc += [C64_S, C64_M]
    if ones % 2 == 0:       # make total ones odd
        cyc += [C64_M, C64_S]
    else:
        cyc += [C64_S, C64_M]
    return cyc


def c64_encode(payload, s=1.0):
    block = list(payload) + [xor_all(payload)]
    cyc = [C64_S] * C64_PILOT1
    data_t = 0.0
    for copy in range(2):
        if copy == 1:
            cyc += [C64_S] * C64_PILOT2
            data_t += C64_PILOT2 * C64_S
        for b in block:
            u = _c64_unit(b)
            cyc += u
            data_t += sum(u)
    d = []
    for c in cyc:
        d.append(c / 2)
        d.append(c / 2)
    return d, data_t


def c64_decode(edges, n, s=1.0):
    ne = len(edges)
    cls = []
    for j in range(0, ne - 2, 2):
        c = edges[j + 2] - edges[j]
        cls.append(0 if c < C64_THR_SM else (1 if c <= C64_THR_ML else 2))
    nc = len(cls)
    # find pilot then first L
    cnt = 0
    i = 0
    while i < nc:
        if cls[i] == 2:
            if cnt >= C64_PILOT_MIN:
                break
            cnt = 0
        elif cls[i] == 0:
            cnt += 1
        else:
            cnt = 0
        i += 1
    if i >= nc:
        return None
    units = []
    # Each byte is exactly 20 pulses (marker L,M + 9 bit pairs); like the kernal,
    # bytes are read sequentially, a bad byte is flagged but the pulse count
    # keeps us in step. Between the two copies we re-find pilot + marker.
    for u_idx in range(2 * (n + 1)):
        if u_idx == n + 1:
            cnt = 0
            while i < nc:
                if cls[i] == 2:
                    if cnt >= C64_PILOT_MIN:
                        break
                    cnt = 0
                elif cls[i] == 0:
                    cnt += 1
                else:
                    cnt = 0
                i += 1
        u = cls[i:i + 20]
        i += 20
        if len(u) < 20:
            units.append(None)
            continue
        val = None
        if u[0] == 2 and u[1] == 1:
            v = 0
            ones = 0
            ok = True
            for b in range(9):
                a, c = u[2 + 2 * b], u[3 + 2 * b]
                if a == 0 and c == 1:
                    bit = 0
                elif a == 1 and c == 0:
                    bit = 1
                else:
                    ok = False
                    break
                if b < 8:
                    v |= bit << b
                ones += bit
            if ok and ones % 2 == 1:
                val = v
        units.append(val)
    A, B = units[:n + 1], units[n + 1:]
    res = []
    for j in range(n + 1):
        v = A[j] if A[j] is not None else B[j]
        if v is None:
            return None
        res.append(v)
    if xor_all(res[:n]) != res[n]:
        return None
    return bytes(res[:n])


# ======================================================= 4b. C64 adaptive
C64_CAL_W1 = 64      # pilot cycles averaged for first calibration
C64_CAL_W2 = 48      # second pilot only has 60 S cycles -> average last 48 of them
C64_STABLE = (0.8, 1.2)
C64_L_TRIG = C64_THR_ML / C64_S     # marker L trigger = 1.68 x calibrated S


def _c64_calibrate(cyc, start, w):
    """Find marker L after a stable run of >= w pilot cycles. Returns
    (index_of_marker, c) with c = mean(last w pilot cycles)/352us, or None."""
    nc = len(cyc)
    i = start + w
    if i > nc:
        return None
    s = sum(cyc[start:i])
    lo_f, hi_f = C64_STABLE
    while i < nc:
        m = s / w
        if cyc[i] > C64_L_TRIG * m:
            win = cyc[i - w:i]
            if min(win) >= lo_f * m and max(win) <= hi_f * m:
                return i, m / C64_S
        s += cyc[i] - cyc[i - w]
        i += 1
    return None


def _c64_units(cyc, i, count, c):
    t1, t2 = C64_THR_SM * c, C64_THR_ML * c
    nc = len(cyc)
    units = []
    for _ in range(count):
        u = cyc[i:i + 20]
        i += 20
        if len(u) < 20:
            units.append(None)
            continue
        k = [0 if x < t1 else (1 if x <= t2 else 2) for x in u]
        val = None
        if k[0] == 2 and k[1] == 1:
            v = 0
            ones = 0
            ok = True
            for b in range(9):
                a, cc = k[2 + 2 * b], k[3 + 2 * b]
                if a == 0 and cc == 1:
                    bit = 0
                elif a == 1 and cc == 0:
                    bit = 1
                else:
                    ok = False
                    break
                if b < 8:
                    v |= bit << b
                ones += bit
            if ok and ones % 2 == 1:
                val = v
        units.append(val)
    return units, i


def c64adapt_decode(edges, n, s=1.0):
    ne = len(edges)
    cyc = [edges[j + 2] - edges[j] for j in range(0, ne - 2, 2)]
    r = _c64_calibrate(cyc, 0, C64_CAL_W1)
    if r is None:
        return None
    i, c = r
    A, i = _c64_units(cyc, i, n + 1, c)
    r = _c64_calibrate(cyc, i, C64_CAL_W2)
    if r is None:
        B = [None] * (n + 1)
    else:
        i, c2 = r
        B, i = _c64_units(cyc, i, n + 1, c2)
    res = []
    for j in range(n + 1):
        v = A[j] if A[j] is not None else B[j]
        if v is None:
            return None
        res.append(v)
    if xor_all(res[:n]) != res[n]:
        return None
    return bytes(res[:n])


# ============================================================== 5. Apple II
AP_HDR_CYCLES = 200
AP_HDR_HALF = 1.0 / 770 / 2
AP_SYNC = (200e-6, 250e-6)
AP_H0, AP_H1 = 250e-6, 500e-6
AP_HDR_LO, AP_HDR_HI = 850e-6, 2200e-6   # header cycle acceptance window
AP_HDR_MIN = 50
AP_SYNC_MAX = 750e-6
AP_SPLIT = 750e-6
AP_FAIL = 1500e-6


def apple_encode(payload, s=1.0):
    d = [AP_HDR_HALF] * (2 * AP_HDR_CYCLES) + list(AP_SYNC)
    n0 = len(d)
    for b in list(payload) + [xor_all(payload, 0xFF)]:
        for i in range(7, -1, -1):
            h = AP_H1 if (b >> i) & 1 else AP_H0
            d.append(h)
            d.append(h)
    return d, sum(d[n0:])


def apple_decode(edges, n, s=1.0):
    ne = len(edges)
    j = 0
    cnt = 0
    found = False
    while j + 2 < ne:
        c = edges[j + 2] - edges[j]
        j += 2
        if cnt >= AP_HDR_MIN and c < AP_SYNC_MAX:
            found = True
            break
        if AP_HDR_LO <= c <= AP_HDR_HI:
            cnt += 1
        else:
            cnt = 0
    if not found:
        return None
    out = []
    for _ in range(n + 1):
        v = 0
        for _b in range(8):
            if j + 2 >= ne:
                return None
            c = edges[j + 2] - edges[j]
            j += 2
            if c > AP_FAIL:
                return None
            v = (v << 1) | (1 if c >= AP_SPLIT else 0)
        out.append(v)
    if xor_all(out[:n], 0xFF) != out[n]:
        return None
    return bytes(out[:n])


FORMATS = {
    "ZX": (zx_encode, zx_decode),
    "KCS300": (kcs_encode, kcs_decode),
    "MSX1200": (msx_encode, msx_decode),
    "C64": (c64_encode, c64_decode),
    "Apple2": (apple_encode, apple_decode),
    "C64adapt": (c64_encode, c64adapt_decode),
    "MSXwin": (msx_encode, msxwin_decode),
}
