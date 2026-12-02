import random
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from formats import FORMATS
from channel import durations_to_edges, apply_channel


def test_all():
    rng = random.Random(1)
    for name, (enc, dec) in FORMATS.items():
        for fs in (None, 96000):
            for trial in range(5):
                payload = bytes(rng.randrange(256) for _ in range(256))
                d, dt = enc(payload)
                e = apply_channel(durations_to_edges(d), rng, fs=fs)
                got = dec(e, len(payload))
                assert got == payload, f"{name} fs={fs} trial={trial} failed"
        print(f"{name}: OK  ({256*8/dt:.1f} bit/s)")


if __name__ == "__main__":
    test_all()
    print("ALL PASS")
