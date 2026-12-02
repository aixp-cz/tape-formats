#!/usr/bin/env python3
"""TAP -> exact pulse list (+ WAV) and round-trip verification.

Mirrors the firmware encoder (main/tap_encoder.c): half-pulse stream, quantised to
RMT ticks (default 10 MHz), pause split into <=32767-tick halves.

  python tap2pulses.py demo.tap [--turbo 100] [--res-hz 10000000] [--pause-ms 1000]
                       [--pulses out.csv] [--wav out.wav]

Exit code 0 only if the pulses decode back to exactly the original TAP bytes.
"""
import argparse, struct, sys, wave

Z80 = 3_500_000
PILOT, S1, S2, B0, B1 = 2168, 667, 735, 855, 1710
N_HDR, N_DATA = 8063, 3223
MAX_DUR = 32767


def ticks(t, turbo, res):
    num, den = t * 100 * res, turbo * Z80
    return (num + den // 2) // den          # round half up, same as firmware


def parse_tap(data):
    blocks, p = [], 0
    while p < len(data):
        if p + 2 > len(data):
            raise ValueError("truncated length")
        n = data[p] | data[p + 1] << 8
        p += 2
        if n < 2 or p + n > len(data):
            raise ValueError("bad block length")
        blocks.append(data[p:p + n])
        p += n
    return blocks


def block_halves(blk, turbo, res, pause_ms):
    """List of (level, ticks) halves, exactly as tap_encoder.c produces them."""
    tp, t1, t2, t0, tb1 = (ticks(x, turbo, res) for x in (PILOT, S1, S2, B0, B1))
    for v in (tp, t1, t2, t0, tb1):
        assert 1 <= v <= MAX_DUR, "duration out of RMT range"
    n_pilot = N_HDR if blk[0] < 128 else N_DATA
    pt = pause_ms * (res // 1000)
    k = -(-pt // MAX_DUR)
    dh = n_pilot + 2 + 16 * len(blk)
    if pt and (dh + k) & 1:
        k += 1
    if not pt:
        k = dh & 1
        pt = k
    out = []
    for i in range(dh + k):
        if i < n_pilot:
            out.append((1 - (i & 1), tp))
        elif i == n_pilot:
            out.append((1 - (i & 1), t1))
        elif i == n_pilot + 1:
            out.append((1 - (i & 1), t2))
        elif i < dh:
            j = i - (n_pilot + 2)
            bit = (blk[j >> 4] >> (7 - ((j & 15) >> 1))) & 1
            out.append((1 - (i & 1), tb1 if bit else t0))
        else:
            p = i - dh
            base, rem = divmod(pt, k)
            out.append((0, max(1, base + (1 if p < rem else 0))))
    assert len(out) % 2 == 0
    return out


def decode(halves, turbo, res):
    """Decode a half-pulse stream (level, ticks) back to TAP blocks. Pause halves
    (level low, merged) end each block."""
    # merge consecutive equal-level halves (pause) and convert to T-states (unscaled)
    merged = []
    for lv, d in halves:
        if merged and merged[-1][0] == lv:
            merged[-1][1] += d
        else:
            merged.append([lv, d])
    to_t = lambda d: d * Z80 * turbo / (100.0 * res)
    blocks, i, n = [], 0, len(merged)
    while i < n:
        # pilot: run of ~2168 T
        j = i
        while j < n and abs(to_t(merged[j][1]) - PILOT) < 200:
            j += 1
        npil = j - i
        if npil < 100:
            i += 1
            continue
        # sync1, sync2
        assert abs(to_t(merged[j][1]) - S1) < 150 and abs(to_t(merged[j + 1][1]) - S2) < 150, "bad sync"
        j += 2
        bits = []
        # data until a long (pause) half
        while j + 1 < n and to_t(merged[j][1]) < 3000 and to_t(merged[j + 1][1]) < 3500:
            a, b = to_t(merged[j][1]), to_t(merged[j + 1][1])
            assert abs(a - b) < 200, "bit halves differ"
            bits.append(1 if a > (B0 + B1) / 2 else 0)
            j += 2
        assert len(bits) % 8 == 0
        blk = bytes(int("".join(map(str, bits[k:k + 8])), 2) for k in range(0, len(bits), 8))
        expected_pilot = N_HDR if blk[0] < 128 else N_DATA
        assert npil == expected_pilot, f"pilot length {npil} != {expected_pilot}"
        blocks.append(blk)
        i = j + 1 if j < n else j   # skip the pause half
    return blocks


def write_wav(path, all_halves, res, rate=44100):
    """Square wave +/-0.8 FS, 16-bit mono. Edges placed with sub-sample accuracy
    by accumulating time; sample = level at sample instant."""
    edges, t = [], 0
    for lv, d in all_halves:
        edges.append((t, lv))
        t += d
    total = t
    nsamp = int(total * rate / res) + 1
    buf = bytearray()
    ei, cur = 0, 0
    for s in range(nsamp):
        ts = s * res // rate            # ticks at this sample
        while ei < len(edges) and edges[ei][0] <= ts:
            cur = edges[ei][1]
            ei += 1
        buf += struct.pack("<h", 26000 if cur else -26000)
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(bytes(buf))
    return nsamp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tap")
    ap.add_argument("--turbo", type=int, default=100)
    ap.add_argument("--res-hz", type=int, default=10_000_000)
    ap.add_argument("--pause-ms", type=int, default=1000)
    ap.add_argument("--pulses")
    ap.add_argument("--wav")
    a = ap.parse_args()

    raw = open(a.tap, "rb").read()
    blocks = parse_tap(raw)
    all_h, per_block = [], []
    for b in blocks:
        h = block_halves(b, a.turbo, a.res_hz, a.pause_ms)
        per_block.append(h)
        all_h += h

    # error analysis (ns): firmware ticks vs ideal T-states * 285.714 ns / (turbo/100)
    tick_ns = 1e9 / a.res_hz
    worst = 0.0
    for name, t in (("pilot", PILOT), ("sync1", S1), ("sync2", S2), ("bit0", B0), ("bit1", B1)):
        ideal_ns = t * 1e9 / Z80 * 100 / a.turbo
        err = ticks(t, a.turbo, a.res_hz) * tick_ns - ideal_ns
        worst = max(worst, abs(err))
        print(f"  {name:6s} {t:5d} T -> {ticks(t, a.turbo, a.res_hz):6d} ticks, error {err:+7.1f} ns")
    print(f"  worst per-pulse error {worst:.1f} ns (bound: 0.5 tick = {tick_ns/2:.1f} ns)")

    if a.pulses:
        with open(a.pulses, "w") as f:
            f.write("block,level,ticks,tstates\n")
            for bi, h in enumerate(per_block):
                for lv, d in h:
                    f.write(f"{bi},{lv},{d},{d * Z80 * a.turbo / (100.0 * a.res_hz):.2f}\n")
    if a.wav:
        n = write_wav(a.wav, all_h, a.res_hz)
        print(f"  wrote {a.wav}: {n} samples @44100 Hz ({n/44100:.2f} s)")

    total_halves = len(all_h)
    total_ticks = sum(d for _, d in all_h)
    print(f"{len(blocks)} blocks, {total_halves} half-pulses, {total_ticks / a.res_hz:.3f} s total")

    # round trip: decode the quantised pulse list and compare with source
    dec = decode(all_h, a.turbo, a.res_hz)
    ok = dec == blocks
    # checksums
    for i, b in enumerate(blocks):
        x = 0
        for c in b:
            x ^= c
        print(f"  block {i}: {len(b)} bytes flag 0x{b[0]:02X} xor {'OK' if x == 0 else 'BAD'}")
    out = b"".join(struct.pack("<H", len(b)) + b for b in dec)
    print("ROUND-TRIP", "OK (decoded bytes identical to TAP)" if ok and out == raw else "FAILED")
    return 0 if ok and out == raw else 1


if __name__ == "__main__":
    sys.exit(main())
