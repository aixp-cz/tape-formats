"""Tape/playback channel model acting on edge-time lists.

A signal is a list of edge times [0, t1, t2, ...]; half-period i = e[i+1]-e[i].
Polarity alternates implicitly. Edge 0 (t=0) is the start of the tape and is
never moved.
"""
import math

MIN_GAP = 1e-9


def durations_to_edges(durs):
    e = [0.0]
    t = 0.0
    for d in durs:
        t += d
        e.append(t)
    return e


def quantize(edges, fs):
    """Round edge times to multiples of 1/fs. Edges that collapse onto the
    previous edge (zero-length half-period) are removed in pairs, which merges
    the two neighbouring same-polarity spans and keeps polarity alternation."""
    if not fs:
        return edges
    out = [0]
    rnd = round
    for t in edges[1:]:
        q = rnd(t * fs)
        if q == out[-1]:
            out.pop()
        else:
            out.append(q)
    if not out:
        out = [0]
    inv = 1.0 / fs
    return [q * inv for q in out]


def speed_wow(edges, k=1.0, a_w=0.0, a_f=0.0, phi_f=0.0, phi_w=0.0):
    """Playback speed factor k(t) = k*(1 + a_w sin(2pi 0.5 t + phi_w)
    + a_f sin(2pi 8 t + phi_f)), t = tape (nominal) time. Real time of an edge
    = integral of dtau / k(tau) (evaluated per half-period at its midpoint)."""
    if a_w == 0.0 and a_f == 0.0:
        if k == 1.0:
            return edges
        inv = 1.0 / k
        return [t * inv for t in edges]
    sin = math.sin
    w1 = math.pi          # 2*pi*0.5
    w2 = 16.0 * math.pi   # 2*pi*8
    out = [0.0]
    treal = 0.0
    prev = 0.0
    for tau in edges[1:]:
        mid = 0.5 * (tau + prev)
        kk = k * (1.0 + a_w * sin(w1 * mid + phi_w) + a_f * sin(w2 * mid + phi_f))
        treal += (tau - prev) / kk
        out.append(treal)
        prev = tau
    return out


def jitter(edges, sigma, rng):
    """Add gaussian noise (sigma seconds) to every edge but the first; clamp so
    edges never reorder (each edge >= previous + MIN_GAP)."""
    if sigma <= 0.0:
        return edges
    g = rng.gauss
    out = [edges[0]]
    prev = edges[0]
    for t in edges[1:]:
        t += g(0.0, sigma)
        if t <= prev:
            t = prev + MIN_GAP
        out.append(t)
        prev = t
    return out


def apply_channel(edges, rng, fs=None, k=1.0, a_w=0.0, a_f=0.0, J=0.0):
    """Order: (encode) -> quantize -> speed/wow -> jitter."""
    e = quantize(edges, fs)
    e = speed_wow(e, k, a_w, a_f,
                  rng.random() * 2 * math.pi if a_f else 0.0,
                  rng.random() * 2 * math.pi if a_w else 0.0)
    e = jitter(e, J, rng)
    return e
